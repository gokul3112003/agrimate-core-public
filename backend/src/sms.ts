/**
 * Where OTP codes go (ADR-0009). The backend generates and verifies codes;
 * a provider only delivers them.
 *
 *   SMS_PROVIDER=msg91  MSG91_AUTH_KEY, MSG91_TEMPLATE_ID   real SMS (needs TRAI DLT registration)
 *   SMS_PROVIDER=demo   OTP_DEMO_NUMBERS, OTP_DEMO_CODE    no SMS; only listed numbers can sign in
 *   (unset)             development: code printed to the server log; production: 503
 */
import { maskPhone, normalizeIndianMobile } from './phone';
import { isManagedHost, productionConfigProblems } from './config';

/** `ref` is the provider's own request id, for support tickets; it is not secret. */
export type SendResult = { delivered: boolean; demo: boolean; note: string; ref?: string };

export interface SmsProvider {
    readonly name: 'msg91' | 'demo' | 'devlog';
    readonly demo: boolean;
    /** The code this provider wants verified for `phone`, or null to generate a random one. */
    fixedCode(phone: string): string | null;
    /** Whether this provider can sign `phone` in at all. */
    accepts(phone: string): boolean;
    send(phone: string, code: string, ttlMinutes: number): Promise<SendResult>;
}

export class SmsNotConfigured extends Error {}

/**
 * What a failed send means for the farmer, decided by the provider:
 *  - `not_sent`: the SMS certainly did not leave (we never reached the gateway, or it refused the request),
 *    so the code is void and the attempt does not count against the number's hourly allowance.
 *  - `unknown`: the request may have been processed (timeout, 5xx, unreadable answer). The code may still
 *    arrive, so it stays valid and the attempt counts.
 * `kind` is a stable label for logs and alerts; `message` never holds the phone number, code or key.
 */
export type SmsFailureKind = 'rejected' | 'misconfigured' | 'rate_limited' | 'unavailable' | 'timeout' | 'malformed';
export class SmsSendError extends Error {
    constructor(readonly kind: SmsFailureKind, readonly outcome: 'not_sent' | 'unknown', message: string,
        readonly status?: number) { super(message); this.name = 'SmsSendError'; }
}

/** Remove anything personal or secret from text that may reach a log or an error. */
export function redact(text: string, secrets: Array<string | undefined | null>): string {
    let out = String(text);
    for (const s of secrets) {
        if (!s || s.length < 4) continue;
        out = out.split(s).join('[redacted]');
        const digits = s.replace(/\D/g, '');
        if (digits.length >= 6 && digits !== s) out = out.split(digits).join('[redacted]');
    }
    // Whatever else looks like a phone number or a code (6+ digits in a row, with or without separators).
    return out.replace(/\+?\d[\d\s\-().]{4,}\d/g, '[digits]').replace(/\d{6,}/g, '[digits]');
}

export class DemoProvider implements SmsProvider {
    readonly name = 'demo' as const;
    readonly demo = true;
    constructor(private readonly numbers: Set<string>, private readonly code: string) {
        if (!/^\d{6}$/.test(code)) throw new SmsNotConfigured('OTP_DEMO_CODE must be 6 digits');
        if (numbers.size === 0) throw new SmsNotConfigured('OTP_DEMO_NUMBERS lists no valid Indian mobile number');
    }
    fixedCode(): string { return this.code; }
    accepts(phone: string): boolean { return this.numbers.has(phone); }
    async send(phone: string): Promise<SendResult> {
        return { delivered: false, demo: true, note: `Demo sign-in: no SMS sent to ${maskPhone(phone)}. Use the demo code.` };
    }
    describeNumbers(): string[] { return [...this.numbers]; }
}

export class DevLogProvider implements SmsProvider {
    readonly name = 'devlog' as const;
    readonly demo = true;
    fixedCode(): null { return null; }
    accepts(): boolean { return true; }
    async send(phone: string, code: string): Promise<SendResult> {
        // Development only: resolveProvider never returns this in production or on a managed host.
        console.log(`[DEV] No SMS sent. OTP for ${maskPhone(phone)} is ${code}`);
        return { delivered: false, demo: true, note: 'Development mode: the code is in the server log, no SMS sent.' };
    }
}

type FetchInit = { method?: string; headers?: Record<string, string>; body?: string; signal?: AbortSignal };
export type Fetch = (url: string, init?: FetchInit) => Promise<{ ok: boolean; status: number; text(): Promise<string> }>;

export type Msg91Options = {
    fetchImpl?: Fetch;
    /** Origin of the MSG91 API. Only tests change it (a local fake server). */
    baseUrl?: string;
    /** Whole-request budget, response body included. */
    timeoutMs?: number;
    /** Tries when the request provably never reached the gateway (connection refused, DNS). Never otherwise. */
    maxAttempts?: number;
    /** Wait between those tries. */
    retryDelayMs?: number;
};

/** Node/undici error codes that mean "no byte of the request was accepted by the gateway". */
const NEVER_SENT = new Set(['ECONNREFUSED', 'ENOTFOUND', 'EAI_AGAIN', 'ENETUNREACH', 'EHOSTUNREACH', 'UND_ERR_CONNECT_TIMEOUT']);

function causeCode(e: unknown): string | undefined {
    const err = e as { code?: string; cause?: { code?: string; cause?: { code?: string } } };
    return err?.code ?? err?.cause?.code ?? err?.cause?.cause?.code;
}

/**
 * MSG91 SendOTP v5, caller-supplied code. Contract read on 21 Dec 2026 from MSG91's
 * own OpenAPI file https://docs.msg91.com/otp/sendotp.openapi.yml:
 *
 *   POST https://control.msg91.com/api/v5/otp?template_id=..&mobile=91XXXXXXXXXX&otp=..&otp_expiry=<minutes>&otp_length=<4-9>
 *   headers  authkey: <key>   content-type: application/json
 *   body     optional JSON of template variables (Param1, ...); none are needed for an "##OTP##"-only template
 *   success  {"type":"success","request_id":"..."}
 *   failure  often HTTP 200 with {"type":"error","message":"..."} (bad template id), or 401 when the authkey is missing:
 *            so the body's `type`, not the HTTP status, decides.
 *
 * This replaces the legacy api.msg91.com/api/sendotp.php call, which MSG91's current docs no longer list.
 * The template must be DLT-approved and contain the ##OTP## variable (see ADR-0009 addendum).
 * Not yet exercised against a live account: compare the first real send with MSG91's OTP logs.
 *
 * MSG91 has no idempotency key, so a send is retried only when the request provably never left
 * (connection refused, DNS failure). A timeout or a 5xx is never retried: the SMS may already be on its way.
 */
export class Msg91Provider implements SmsProvider {
    readonly name = 'msg91' as const;
    readonly demo = false;
    static readonly URL = 'https://control.msg91.com';
    static readonly PATH = '/api/v5/otp';
    private readonly fetchImpl: Fetch;
    private readonly baseUrl: string;
    private readonly timeoutMs: number;
    private readonly maxAttempts: number;
    private readonly retryDelayMs: number;

    constructor(private readonly authKey: string, private readonly templateId: string, opts: Msg91Options = {}) {
        this.fetchImpl = opts.fetchImpl ?? (globalThis.fetch as unknown as Fetch);
        this.baseUrl = (opts.baseUrl ?? Msg91Provider.URL).replace(/\/+$/, '');
        this.timeoutMs = opts.timeoutMs ?? 8000;
        this.maxAttempts = Math.max(1, Math.min(opts.maxAttempts ?? 2, 3));
        this.retryDelayMs = opts.retryDelayMs ?? 250;
    }
    fixedCode(): null { return null; }
    accepts(): boolean { return true; }

    async send(phone: string, code: string, ttlMinutes: number): Promise<SendResult> {
        const secrets = [phone, phone.replace(/^\+/, ''), code, this.authKey];
        const q = new URLSearchParams({
            template_id: this.templateId, mobile: phone.replace(/^\+/, ''),
            otp: code, otp_expiry: String(ttlMinutes), otp_length: String(code.length),
        });
        const url = `${this.baseUrl}${Msg91Provider.PATH}?${q}`;
        for (let attempt = 1; ; attempt++) {
            try {
                return await this.once(url, phone, secrets);
            } catch (e) {
                const retriable = e instanceof SmsSendError && e.kind === 'unavailable' && e.outcome === 'not_sent' && e.status === undefined;
                if (!retriable || attempt >= this.maxAttempts) throw e;
                await new Promise((r) => setTimeout(r, this.retryDelayMs));
            }
        }
    }

    private async once(url: string, phone: string, secrets: string[]): Promise<SendResult> {
        let status: number;
        let text: string;
        try {
            const res = await this.fetchImpl(url, {
                method: 'POST',
                headers: { authkey: this.authKey, 'content-type': 'application/json', accept: 'application/json' },
                body: '{}',
                signal: AbortSignal.timeout(this.timeoutMs),
            });
            status = res.status;
            text = await res.text();
        } catch (e) {
            const name = (e as { name?: string })?.name;
            if (name === 'TimeoutError' || name === 'AbortError') {
                throw new SmsSendError('timeout', 'unknown', `MSG91 did not answer within ${this.timeoutMs} ms`);
            }
            const code = causeCode(e);
            if (code && NEVER_SENT.has(code)) throw new SmsSendError('unavailable', 'not_sent', `MSG91 unreachable (${code})`);
            // Anything else (reset mid-flight, TLS error after connect): it may have been processed.
            throw new SmsSendError('unavailable', 'unknown', `MSG91 request failed (${code ?? 'network error'})`);
        }

        let body: { type?: unknown; message?: unknown; request_id?: unknown } | null = null;
        if (text.length <= 65_536) {
            try { body = JSON.parse(text); } catch { body = null; }
        }
        const type = body && typeof body === 'object' ? body.type : undefined;
        const detail = body && typeof body.message === 'string' ? redact(body.message, secrets).slice(0, 120) : '';

        if (status === 401 || status === 403) {
            throw new SmsSendError('misconfigured', 'not_sent', `MSG91 refused the auth key (HTTP ${status}) ${detail}`.trim(), status);
        }
        if (status === 429) throw new SmsSendError('rate_limited', 'not_sent', 'MSG91 rate limit (HTTP 429)', status);
        if (status >= 500) throw new SmsSendError('unavailable', 'unknown', `MSG91 server error (HTTP ${status})`, status);
        if (status >= 400) throw new SmsSendError('rejected', 'not_sent', `MSG91 rejected the request (HTTP ${status}) ${detail}`.trim(), status);
        if (type === 'success') {
            const ref = typeof body?.request_id === 'string' ? body.request_id.slice(0, 64)
                : typeof body?.message === 'string' && /^[\w-]{8,64}$/.test(body.message) ? body.message : undefined;
            return { delivered: true, demo: false, note: `Code sent by SMS to ${maskPhone(phone)}.`, ref };
        }
        if (type === 'error') {
            // HTTP 200 with type:error: MSG91 refused (bad template id, DLT mismatch, no balance, IP not allowed...).
            throw new SmsSendError('rejected', 'not_sent', `MSG91 error: ${detail || 'no message'}`, status);
        }
        // 2xx but not JSON we understand: a proxy page, a truncated body. The send may have happened.
        throw new SmsSendError('malformed', 'unknown', `MSG91 answered HTTP ${status} with an unreadable body`, status);
    }
}

function intInRange(env: NodeJS.ProcessEnv, name: string, def: number, min: number, max: number, problems: string[]): number {
    const raw = env[name];
    if (raw === undefined || raw.trim() === '') return def;
    const n = /^\d+$/.test(raw.trim()) ? Number(raw.trim()) : NaN;
    if (!(n >= min && n <= max)) { problems.push(`${name} must be a whole number from ${min} to ${max}`); return def; }
    return n;
}

const PLACEHOLDER = /^(x+|0+|your[-_ ]?.*|change[-_ ]?me|replace[-_ ]?me|todo|placeholder|example|test|dummy|<.*>)$/i;

export function resolveProvider(env: NodeJS.ProcessEnv = process.env): SmsProvider | null {
    const production = env.NODE_ENV === 'production';
    const managed = isManagedHost(env);
    const choice = (env.SMS_PROVIDER || '').trim().toLowerCase();
    if (choice === 'msg91') {
        const problems: string[] = [];
        const authKey = (env.MSG91_AUTH_KEY || '').trim();
        const templateId = (env.MSG91_TEMPLATE_ID || '').trim();
        if (!authKey || !templateId) {
            throw new SmsNotConfigured('SMS_PROVIDER=msg91 needs MSG91_AUTH_KEY and MSG91_TEMPLATE_ID');
        }
        if (authKey.length < 16 || /\s/.test(authKey) || PLACEHOLDER.test(authKey)) {
            problems.push('MSG91_AUTH_KEY looks like a placeholder, not a real key');
        }
        if (!/^[A-Za-z0-9_-]{6,64}$/.test(templateId) || PLACEHOLDER.test(templateId)) {
            problems.push('MSG91_TEMPLATE_ID looks like a placeholder, not the id of the approved OTP template');
        }
        const timeoutMs = intInRange(env, 'MSG91_TIMEOUT_MS', 8000, 1000, 30000, problems);
        if (production) problems.push(...productionConfigProblems(env, true));
        if (problems.length) throw new SmsNotConfigured(`real SMS sign-in is misconfigured: ${problems.join('; ')}`);
        return new Msg91Provider(authKey, templateId, { timeoutMs });
    }
    if (choice === 'demo') {
        // Demo sign-in publishes its numbers and code on /auth/config. It is on only when someone says so:
        // outside production on a developer machine, or with ALLOW_DEMO_OTP=1 (exactly "1") anywhere else.
        const explicit = env.ALLOW_DEMO_OTP === '1';
        if (!explicit && (production || managed)) {
            throw new SmsNotConfigured(`SMS_PROVIDER=demo is refused in production unless ALLOW_DEMO_OTP=1${production ? '' : ' (this looks like a hosting platform)'}`);
        }
        const numbers = new Set((env.OTP_DEMO_NUMBERS || '').split(',')
            .map((n) => normalizeIndianMobile(n.trim())).filter((n): n is string => n !== null));
        return new DemoProvider(numbers, (env.OTP_DEMO_CODE || '').trim());
    }
    if (choice) throw new SmsNotConfigured(`unknown SMS_PROVIDER ${JSON.stringify(choice)} (use msg91 or demo)`);
    if (production) return null;
    if (managed) {
        // NODE_ENV forgotten on Cloud Run / Render: the dev provider would print every code to the log.
        throw new SmsNotConfigured('NODE_ENV is not "production" but this looks like a hosting platform; set NODE_ENV=production (or SMS_PROVIDER)');
    }
    return new DevLogProvider();
}
