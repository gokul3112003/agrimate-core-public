import crypto from 'crypto';
import dotenv from 'dotenv';
dotenv.config();

export const isProduction = process.env.NODE_ENV === 'production';

/**
 * True on a hosting platform that sets one of these variables itself (Cloud Run, Render, Fly, Heroku,
 * Kubernetes). A server there with NODE_ENV forgotten must not fall back to development behaviour
 * (codes printed to the log, demo sign-in) by accident.
 */
export function isManagedHost(env: NodeJS.ProcessEnv = process.env): boolean {
    return ['K_SERVICE', 'K_REVISION', 'RENDER', 'FLY_APP_NAME', 'DYNO', 'KUBERNETES_SERVICE_HOST']
        .some((k) => !!env[k]);
}

// ---------------------------------------------------------------------------------------------
// Secret strength
// ---------------------------------------------------------------------------------------------

/** Values that appeared in this repository's docs or history, and words nobody picks for a real key. */
const KNOWN_EXAMPLES = [
    'change-me-to-a-long-random-string', 'super-secret-key-change-me-in-production', 'test-pepper-0123456789', // claims-ok: a denylist of known-weak values, refused at boot
];
const HUMAN_WORDS = /change[-_ ]?me|replace|example|placeholder|your[-_ ]?(jwt|secret|key)|secret|password|passwd|demo|agrimate|default|insecure|dummy|sample|qwerty|do[-_ ]?not|1234567890|0123456789/i;

/** Shannon entropy in bits per character. */
function entropyPerChar(s: string): number {
    const counts = new Map<string, number>();
    for (const ch of s) counts.set(ch, (counts.get(ch) ?? 0) + 1);
    let h = 0;
    for (const n of counts.values()) { const p = n / s.length; h -= p * Math.log2(p); }
    return h;
}

/**
 * Why `secret` is not fit to sign tokens, in words; empty when it is fine. `openssl rand -hex 32`
 * (64 hex characters, about 3.9 bits per character) passes; a typed phrase or a documented example does not.
 */
export function weakSecretProblems(name: string, secret: string | undefined, minLength = 32): string[] {
    if (!secret) return [`${name} is not set`];
    const p: string[] = [];
    if (secret.length < minLength) p.push(`${name} must be at least ${minLength} characters`);
    if (KNOWN_EXAMPLES.some((e) => secret.toLowerCase() === e)) p.push(`${name} is an example value from the documentation`);
    else if (HUMAN_WORDS.test(secret)) p.push(`${name} contains a placeholder or guessable word; generate one with: openssl rand -hex 32`);
    if (new Set(secret).size < 10 || entropyPerChar(secret) < 3) p.push(`${name} is too repetitive to be random; generate one with: openssl rand -hex 32`);
    return p;
}

// ---------------------------------------------------------------------------------------------
// Proxy trust (decides which address the per-IP limits see)
// ---------------------------------------------------------------------------------------------

/**
 * TRUST_PROXY is a hop count: how many reverse proxies sit between the internet and this process
 * (Cloud Run or Render alone: 1; behind a load balancer as well: 2). Express then reads the client
 * address that many entries from the right of X-Forwarded-For, so values the client wrote on the left
 * cannot pick the rate-limit bucket. "true" would trust every entry, which lets anyone spoof an address, so it is refused.
 */
export function parseTrustProxy(env: NodeJS.ProcessEnv = process.env): { hops: number; problems: string[] } {
    const raw = (env.TRUST_PROXY ?? '').trim();
    if (raw === '') return { hops: 0, problems: [] };
    if (/^\d+$/.test(raw) && Number(raw) <= 5) return { hops: Number(raw), problems: [] };
    return { hops: 0, problems: [`TRUST_PROXY must be a number of proxy hops from 0 to 5, not ${JSON.stringify(raw.slice(0, 20))} ("true" would let clients spoof X-Forwarded-For)`] };
}

/**
 * Settings that make a production server unsafe to start. Called when real SMS sign-in is chosen,
 * so a real deployment fails at boot, not at the first farmer's request.
 */
export function productionConfigProblems(env: NodeJS.ProcessEnv, realSms: boolean): string[] {
    const problems = [...parseTrustProxy(env).problems];
    const pepper = env.OTP_PEPPER;
    if (pepper !== undefined && pepper !== '') problems.push(...weakSecretProblems('OTP_PEPPER', pepper, 16));
    if (realSms) {
        if (!env.DATABASE_URL && !env.DB_HOST) problems.push('DATABASE_URL is not set (codes and limits live in Postgres)');
        if (isManagedHost(env) && parseTrustProxy(env).hops < 1) {
            problems.push('TRUST_PROXY must be at least 1 on a hosting platform: otherwise every farmer shares one IP rate-limit bucket');
        }
    }
    return problems;
}

// ---------------------------------------------------------------------------------------------
// JWT
// ---------------------------------------------------------------------------------------------

export const JWT_TTL = '7d';
const JWT_TTL_MS = 7 * 24 * 3600 * 1000;
/** A previous key may stay valid this long at most: a token lives 7 days, plus a day of slack. */
export const MAX_ROTATION_WINDOW_MS = JWT_TTL_MS + 24 * 3600 * 1000;

export type JwtConfig = {
    secret: string;
    /** The key being retired: accepted for verifying only, never for signing, until `until`. */
    previous: { secret: string; until: Date } | null;
    /** Seconds of clock difference tolerated on exp and nbf. */
    clockToleranceSec: number;
};

/**
 * Reads JWT_SECRET, optional JWT_SECRET_PREVIOUS with JWT_SECRET_PREVIOUS_UNTIL (ISO date), and
 * JWT_CLOCK_TOLERANCE_SECONDS. In production any problem is fatal; elsewhere a weak or missing secret
 * is replaced by a random per-process one so tokens never rest on a guessable key.
 *
 * Rotating: set JWT_SECRET to a new value, move the old one to JWT_SECRET_PREVIOUS and set
 * JWT_SECRET_PREVIOUS_UNTIL to now + 7 days; signed-in farmers stay signed in. After that date the old key
 * is ignored, and the two variables can be removed. To cut everyone off at once, rotate without a previous key.
 */
export function resolveJwtConfig(env: NodeJS.ProcessEnv, production: boolean, now: Date = new Date()):
    { config: JwtConfig; problems: string[]; warnings: string[] } {
    const problems: string[] = [];
    const warnings: string[] = [];
    let secret = env.JWT_SECRET;
    const weak = weakSecretProblems('JWT_SECRET', secret);
    if (weak.length) {
        if (production) problems.push(...weak);
        else {
            if (secret) warnings.push(`[DEV] JWT_SECRET is not usable (${weak.join('; ')}); using a random per-process secret instead.`);
            secret = crypto.randomBytes(32).toString('hex');
        }
    }

    let previous: JwtConfig['previous'] = null;
    const prevSecret = env.JWT_SECRET_PREVIOUS;
    const prevUntilRaw = env.JWT_SECRET_PREVIOUS_UNTIL;
    if (prevSecret || prevUntilRaw) {
        const pp: string[] = [];
        if (!prevSecret) pp.push('JWT_SECRET_PREVIOUS_UNTIL is set without JWT_SECRET_PREVIOUS');
        else pp.push(...weakSecretProblems('JWT_SECRET_PREVIOUS', prevSecret));
        if (prevSecret && prevSecret === secret) pp.push('JWT_SECRET_PREVIOUS equals JWT_SECRET');
        const until = prevUntilRaw ? new Date(prevUntilRaw) : null;
        if (!until || Number.isNaN(until.getTime())) pp.push('JWT_SECRET_PREVIOUS needs JWT_SECRET_PREVIOUS_UNTIL, an ISO date such as 2027-01-05T00:00:00Z');
        else if (until.getTime() - now.getTime() > MAX_ROTATION_WINDOW_MS) {
            pp.push('JWT_SECRET_PREVIOUS_UNTIL is more than 8 days away; tokens last 7 days, so a longer window only keeps a retired key alive');
        }
        if (pp.length) {
            if (production) problems.push(...pp);
            else warnings.push(`[DEV] ignoring JWT_SECRET_PREVIOUS: ${pp.join('; ')}`);
        } else if (until!.getTime() <= now.getTime()) {
            warnings.push('JWT_SECRET_PREVIOUS_UNTIL has passed: the previous key is ignored. Remove both variables.');
        } else {
            previous = { secret: prevSecret!, until: until! };
        }
    }

    let clockToleranceSec = 10;
    const tol = env.JWT_CLOCK_TOLERANCE_SECONDS;
    if (tol !== undefined && tol.trim() !== '') {
        if (/^\d+$/.test(tol.trim()) && Number(tol) <= 60) clockToleranceSec = Number(tol);
        else (production ? problems : warnings).push('JWT_CLOCK_TOLERANCE_SECONDS must be a whole number from 0 to 60');
    }
    return { config: { secret: secret ?? '', previous, clockToleranceSec }, problems, warnings };
}

const jwtResolved = resolveJwtConfig(process.env, isProduction);
if (jwtResolved.problems.length) {
    throw new Error(`JWT settings refused in production: ${jwtResolved.problems.join('; ')}`);
}
jwtResolved.warnings.forEach((w) => console.warn(w));

export const JWT_CONFIG: JwtConfig = jwtResolved.config;
export const JWT_SECRET = JWT_CONFIG.secret;

// Pepper mixed into stored OTP hashes (ADR-0009). Derived from JWT_SECRET unless set. Pin OTP_PEPPER
// explicitly before rotating JWT_SECRET, or codes issued by an old instance fail on a new one for 5 minutes.
export const OTP_PEPPER = process.env.OTP_PEPPER && process.env.OTP_PEPPER.length >= 16
    ? process.env.OTP_PEPPER
    : crypto.createHash('sha256').update(`otp-pepper:${JWT_SECRET}`).digest('hex');

// Browser origins allowed to call the API (ADR-0010). Comma-separated.
export const CORS_ORIGINS = (process.env.CORS_ORIGINS || 'http://localhost:3001,http://localhost:3000')
    .split(',').map((o) => o.trim()).filter(Boolean);
