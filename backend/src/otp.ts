/**
 * Phone OTP challenges (ADR-0009). Codes are 6 digits, valid 5 minutes, burnt
 * after 5 wrong tries; a number gets a new code at most every 30 seconds and
 * at most 5 times an hour. Only sha256(pepper:phone:code) is stored.
 *
 * Every counter that guards sign-in lives in the store, never in process memory, and is
 * changed atomically, so many API instances sharing one Postgres enforce one set of limits:
 *   - the per-number gap and hourly cap: `reserve` (one transaction under a per-number advisory lock),
 *   - the 5 tries per code: `takeAttempt` (one conditional UPDATE),
 *   - the per-IP caps: `hit` (one INSERT ... ON CONFLICT DO UPDATE).
 */
import crypto from 'crypto';
import { pool, query } from './db';
import { redact, SmsSendError, type SmsProvider } from './sms';

export const OTP_TTL_MINUTES = 5;
export const OTP_MAX_ATTEMPTS = 5;
export const OTP_RESEND_GAP_MS = 30_000;
export const OTP_MAX_PER_HOUR = 5;
const HOUR_MS = 3_600_000;

export type OpenChallenge = { id: string; codeHash: string; attempts: number };

export type ReserveInput = {
    phone: string; codeHash: string; expiresAt: Date; provider: string; now: Date;
    gapMs: number; maxPerHour: number;
};
export type Reservation =
    | { ok: true; id: string }
    | { ok: false; reason: 'hourly_limit' | 'resend_too_soon'; retryAfterSeconds: number };
export type HitResult = { allowed: boolean; count: number; retryAfterSeconds: number };

/** Storage behind the OTP rules. Postgres in the app, memory in unit tests. */
export interface OtpStore {
    /**
     * Check the resend gap and hourly cap for `phone` and, if both allow it, void its open codes and store
     * the new challenge, as one atomic step: of N concurrent requests for one number, one succeeds.
     */
    reserve(c: ReserveInput): Promise<Reservation>;
    /** Count one attempt on the newest open, unexpired challenge with tries left, and return it. */
    takeAttempt(phone: string, now: Date, maxAttempts: number): Promise<OpenChallenge | null>;
    /** Mark used; false when it was already used (a concurrent verify won). */
    consume(id: string, now: Date): Promise<boolean>;
    remove(id: string): Promise<void>;
    /**
     * Count one hit on `key` in the current fixed window of `windowMs` and say whether it is within `max`.
     * Atomic across instances. Keys must not hold raw personal data (hash IP addresses first).
     */
    hit(key: string, max: number, windowMs: number, now: Date): Promise<HitResult>;
}

export class PgOtpStore implements OtpStore {
    async reserve(c: ReserveInput): Promise<Reservation> {
        const client = await pool.connect();
        try {
            await client.query('BEGIN');
            // Serialises concurrent requests for this number; released at COMMIT or ROLLBACK.
            await client.query(`SELECT pg_advisory_xact_lock(hashtextextended($1, 0))`, [`otp:${c.phone}`]);
            const recent = await client.query(
                `SELECT created_at FROM otp_challenges WHERE phone_number = $1 AND created_at > $2 ORDER BY created_at DESC`,
                [c.phone, new Date(c.now.getTime() - HOUR_MS)]);
            const times: Date[] = recent.rows.map((r) => new Date(r.created_at));
            const denied = checkLimits(times, c.now, c.gapMs, c.maxPerHour);
            if (denied) { await client.query('ROLLBACK'); return denied; }
            await client.query(
                `UPDATE otp_challenges SET consumed_at = $2 WHERE phone_number = $1 AND consumed_at IS NULL`, [c.phone, c.now]);
            const ins = await client.query(
                `INSERT INTO otp_challenges (phone_number, code_hash, expires_at, provider, created_at)
                 VALUES ($1, $2, $3, $4, $5) RETURNING id`, [c.phone, c.codeHash, c.expiresAt, c.provider, c.now]);
            await client.query('COMMIT');
            return { ok: true, id: String(ins.rows[0].id) };
        } catch (e) {
            await client.query('ROLLBACK').catch(() => undefined);
            throw e;
        } finally {
            client.release();
        }
    }
    async takeAttempt(phone: string, now: Date, maxAttempts: number): Promise<OpenChallenge | null> {
        // One statement, so two concurrent wrong guesses both count.
        const r = await query(
            `UPDATE otp_challenges SET attempts = attempts + 1
             WHERE id = (SELECT id FROM otp_challenges
                         WHERE phone_number = $1 AND consumed_at IS NULL AND expires_at > $2
                         ORDER BY created_at DESC LIMIT 1)
               AND attempts < $3
             RETURNING id, code_hash, attempts`, [phone, now, maxAttempts]);
        if (r.rows.length === 0) return null;
        return { id: String(r.rows[0].id), codeHash: r.rows[0].code_hash, attempts: r.rows[0].attempts };
    }
    async consume(id: string, now: Date): Promise<boolean> {
        const r = await query(`UPDATE otp_challenges SET consumed_at = $2 WHERE id = $1 AND consumed_at IS NULL RETURNING id`, [id, now]);
        return r.rows.length === 1;
    }
    async remove(id: string): Promise<void> {
        await query(`DELETE FROM otp_challenges WHERE id = $1`, [id]);
    }
    async hit(key: string, max: number, windowMs: number, now: Date): Promise<HitResult> {
        const start = windowStart(now, windowMs);
        const r = await query(
            `INSERT INTO auth_rate_limits (key, window_start, hits) VALUES ($1, $2, 1)
             ON CONFLICT (key, window_start) DO UPDATE SET hits = auth_rate_limits.hits + 1
             RETURNING hits`, [key, start]);
        // Old windows are useless; sweep them now and then instead of running a separate job.
        if (Math.random() < 0.01) {
            query(`DELETE FROM auth_rate_limits WHERE window_start < $1`, [new Date(now.getTime() - 24 * HOUR_MS)])
                .catch(() => undefined);
        }
        return hitResult(Number(r.rows[0].hits), max, start, windowMs, now);
    }
}

function windowStart(now: Date, windowMs: number): Date {
    return new Date(Math.floor(now.getTime() / windowMs) * windowMs);
}
function hitResult(count: number, max: number, start: Date, windowMs: number, now: Date): HitResult {
    return { allowed: count <= max, count, retryAfterSeconds: Math.max(1, Math.ceil((start.getTime() + windowMs - now.getTime()) / 1000)) };
}

/** The shared rule: `recent` holds the creation times within the last hour, newest first. */
function checkLimits(recent: Date[], now: Date, gapMs: number, maxPerHour: number): Reservation | null {
    if (recent.length >= maxPerHour) {
        const wait = Math.ceil((recent[recent.length - 1].getTime() + HOUR_MS - now.getTime()) / 1000);
        return { ok: false, reason: 'hourly_limit', retryAfterSeconds: Math.max(wait, 1) };
    }
    if (recent.length && now.getTime() - recent[0].getTime() < gapMs) {
        const wait = Math.ceil((recent[0].getTime() + gapMs - now.getTime()) / 1000);
        return { ok: false, reason: 'resend_too_soon', retryAfterSeconds: Math.max(wait, 1) };
    }
    return null;
}

export class MemoryOtpStore implements OtpStore {
    rows: { id: string; phone: string; codeHash: string; expiresAt: Date; attempts: number; consumedAt: Date | null; createdAt: Date; provider: string }[] = [];
    readonly hits = new Map<string, { start: number; hits: number }>();
    private seq = 0;

    async reserve(c: ReserveInput): Promise<Reservation> {
        // No await between the check and the write, so this is atomic in one process.
        const since = c.now.getTime() - HOUR_MS;
        const recent = this.rows.filter((r) => r.phone === c.phone && r.createdAt.getTime() > since)
            .map((r) => r.createdAt).sort((a, b) => b.getTime() - a.getTime());
        const denied = checkLimits(recent, c.now, c.gapMs, c.maxPerHour);
        if (denied) return denied;
        this.rows.filter((r) => r.phone === c.phone && !r.consumedAt).forEach((r) => { r.consumedAt = c.now; });
        const id = String(++this.seq);
        this.rows.push({ id, phone: c.phone, codeHash: c.codeHash, expiresAt: c.expiresAt, provider: c.provider,
            createdAt: c.now, attempts: 0, consumedAt: null });
        return { ok: true, id };
    }
    async takeAttempt(phone: string, now: Date, maxAttempts: number) {
        const open = this.rows.filter((r) => r.phone === phone && !r.consumedAt && r.expiresAt > now)
            .sort((a, b) => b.createdAt.getTime() - a.createdAt.getTime())[0];
        if (!open || open.attempts >= maxAttempts) return null;
        open.attempts += 1;
        return { id: open.id, codeHash: open.codeHash, attempts: open.attempts };
    }
    async consume(id: string, now: Date) {
        const r = this.rows.find((x) => x.id === id);
        if (!r || r.consumedAt) return false;
        r.consumedAt = now;
        return true;
    }
    async remove(id: string) { this.rows = this.rows.filter((r) => r.id !== id); }
    async hit(key: string, max: number, windowMs: number, now: Date): Promise<HitResult> {
        const start = windowStart(now, windowMs);
        const cur = this.hits.get(key);
        const rec = cur && cur.start === start.getTime() ? cur : { start: start.getTime(), hits: 0 };
        rec.hits += 1;
        this.hits.set(key, rec);
        return hitResult(rec.hits, max, start, windowMs, now);
    }
}

export class OtpError extends Error {
    constructor(public readonly status: number, public readonly code: string, message: string,
        public readonly retryAfterSeconds?: number) { super(message); }
}

export function hashCode(pepper: string, phone: string, code: string): string {
    return crypto.createHash('sha256').update(`${pepper}:${phone}:${code}`).digest('hex');
}

/** Constant-time comparison of two hex digests. A malformed or different-length value is simply "not equal". */
export function sameHash(a: string, b: string): boolean {
    const x = Buffer.from(a, 'hex');
    const y = Buffer.from(b, 'hex');
    return x.length === y.length && x.length > 0 && crypto.timingSafeEqual(x, y);
}

const DECOY_HASH = crypto.randomBytes(32).toString('hex');

export class OtpService {
    constructor(private readonly store: OtpStore, readonly provider: SmsProvider | null,
        private readonly pepper: string, private readonly clock: () => Date = () => new Date(),
        private readonly log: (line: string) => void = (l) => console.error(l)) {}

    get providerName(): string | null { return this.provider?.name ?? null; }
    get demo(): boolean { return this.provider?.demo ?? false; }

    /** Count a hit on a per-IP (or similar) limit; shared by every instance through the store. */
    hitLimit(key: string, max: number, windowMs: number): Promise<HitResult> {
        return this.store.hit(key, max, windowMs, this.clock());
    }

    async start(phone: string) {
        if (!this.provider) throw new OtpError(503, 'sms_not_configured', 'SMS is not configured on this server, so no code can be sent.');
        if (!this.provider.accepts(phone)) {
            throw new OtpError(403, 'not_a_demo_number', 'This server runs a demo sign-in. Only the listed demo numbers can sign in; no SMS is sent.');
        }
        const now = this.clock();
        const code = this.provider.fixedCode(phone) ?? crypto.randomInt(0, 1_000_000).toString().padStart(6, '0');
        const r = await this.store.reserve({
            phone, codeHash: hashCode(this.pepper, phone, code), now,
            expiresAt: new Date(now.getTime() + OTP_TTL_MINUTES * 60_000), provider: this.provider.name,
            gapMs: OTP_RESEND_GAP_MS, maxPerHour: OTP_MAX_PER_HOUR,
        });
        if (!r.ok) {
            if (r.reason === 'hourly_limit') {
                throw new OtpError(429, 'hourly_limit', 'Too many codes for this number in the last hour. Try again later.', r.retryAfterSeconds);
            }
            throw new OtpError(429, 'resend_too_soon', `Wait ${r.retryAfterSeconds} seconds before asking for a new code.`, r.retryAfterSeconds);
        }
        try {
            const sent = await this.provider.send(phone, code, OTP_TTL_MINUTES);
            return { ...sent, expiresInSeconds: OTP_TTL_MINUTES * 60, resendAfterSeconds: OTP_RESEND_GAP_MS / 1000 };
        } catch (e) {
            const sms = e instanceof SmsSendError ? e : null;
            // Logs get the reason and the provider's request, never the number, the code or the key.
            this.log(redact(`[SMS] send failed provider=${this.provider.name} kind=${sms?.kind ?? 'error'} `
                + `outcome=${sms?.outcome ?? 'not_sent'} status=${sms?.status ?? '-'} detail=${(e as Error).message}`, [phone, code]));
            if (sms?.outcome === 'unknown') {
                // The gateway may have sent it: keep the code valid and counted, and say so.
                throw new OtpError(502, 'sms_unconfirmed',
                    'We could not confirm that the SMS was sent. If it arrives, enter the code. If not, ask again in 30 seconds.',
                    OTP_RESEND_GAP_MS / 1000);
            }
            await this.store.remove(r.id); // a code that never left doesn't count against the user
            throw new OtpError(502, 'sms_failed', 'The SMS could not be sent. Try again in a minute.');
        }
    }

    /** True when the code is right; the challenge is then used up. */
    async verify(phone: string, code: string): Promise<boolean> {
        if (!/^\d{6}$/.test(code)) return false;
        const now = this.clock();
        const c = await this.store.takeAttempt(phone, now, OTP_MAX_ATTEMPTS);
        // With no open challenge, still do the same hash and comparison so the answer time does not
        // tell a stranger whether this number has a code outstanding.
        const given = hashCode(this.pepper, phone, code);
        if (!c) { sameHash(DECOY_HASH, given); return false; }
        if (!sameHash(c.codeHash, given)) {
            if (c.attempts >= OTP_MAX_ATTEMPTS) await this.store.consume(c.id, now);
            return false;
        }
        return this.store.consume(c.id, now);
    }
}
