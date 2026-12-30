/**
 * Server-side sessions (ADR-0011). A JWT alone can't be taken back, so every
 * token names a row here (`sid`) and the API refuses it once the row is
 * revoked, past its absolute lifetime or idle too long (ASVS 5.0 7.3, 7.4).
 * Postgres in the app; an in-memory store for unit tests, like OtpStore.
 */
import crypto from 'crypto';
import { query } from './db';
import { envInt } from './privacy';

/** Absolute lifetime: the same 7 days as the JWT (NIST SP 800-63B-4 AAL1: SHOULD be no more than 30 days). */
export const SESSION_TTL_MS = 7 * 24 * 3600 * 1000;
/** Idle limit: a phone left signed in for 3 days without use asks for a new code. */
export const SESSION_IDLE_MS = envInt('SESSION_IDLE_HOURS', 72) * 3600 * 1000;
/** At most this many live sessions per account; the oldest is ended when another starts (ASVS 7.1.2). */
export const MAX_SESSIONS = 10;
/** last_seen_at is written at most this often, not on every request. */
export const TOUCH_EVERY_MS = 5 * 60 * 1000;
/**
 * Export, erasure and signing other devices out need a sign-in or a fresh code
 * this recent (ASVS 5.0 7.5.2). 1 to 60 minutes; the code has to stay good long
 * enough for the action it was asked for.
 */
export const REAUTH_WINDOW_MS = envInt('REAUTH_WINDOW_MINUTES', 10) * 60 * 1000;

export type SessionView = { id: string; created_at: Date; last_seen_at: Date; expires_at: Date };
/** authAgeMs: how long ago this session's holder last proved they have the phone. */
export type CheckResult = { ok: true; authAgeMs: number } | { ok: false; reason: 'unknown' | 'revoked' | 'expired' | 'idle' };

export interface SessionStore {
    create(userId: string): Promise<{ id: string; expiresAt: Date }>;
    /** Is this session live for this user? Touches last_seen_at when it is stale. */
    check(id: string, userId: string): Promise<CheckResult>;
    /** End one session; false when it isn't this user's live session. */
    revoke(id: string, userId: string, reason: string): Promise<boolean>;
    /** End every live session of the user (optionally keeping one); returns how many ended. */
    revokeAll(userId: string, reason: string, keep?: string): Promise<number>;
    /** The holder just entered a fresh code: restart the recent-authentication clock. */
    reauthenticate(id: string, userId: string): Promise<boolean>;
    listLive(userId: string): Promise<SessionView[]>;
}

export class PgSessionStore implements SessionStore {
    constructor(private idleMs = SESSION_IDLE_MS, private ttlMs = SESSION_TTL_MS) {}

    async create(userId: string) {
        const id = crypto.randomUUID();
        const r = await query(
            `INSERT INTO sessions (id, user_id, expires_at)
             VALUES ($1, $2, CURRENT_TIMESTAMP + make_interval(secs => $3)) RETURNING expires_at`,
            [id, userId, this.ttlMs / 1000]);
        await query(
            `UPDATE sessions SET revoked_at = CURRENT_TIMESTAMP, revoked_reason = 'replaced'
             WHERE user_id = $1 AND revoked_at IS NULL AND id NOT IN (
                 SELECT id FROM sessions WHERE user_id = $1 AND revoked_at IS NULL
                 ORDER BY created_at DESC, id LIMIT $2)`, [userId, MAX_SESSIONS]);
        return { id, expiresAt: r.rows[0].expires_at as Date };
    }

    async check(id: string, userId: string): Promise<CheckResult> {
        const r = await query(
            `SELECT revoked_at IS NOT NULL AS revoked,
                    expires_at <= CURRENT_TIMESTAMP AS expired,
                    last_seen_at <= CURRENT_TIMESTAMP - make_interval(secs => $3) AS idle,
                    last_seen_at <= CURRENT_TIMESTAMP - make_interval(secs => $4) AS stale,
                    EXTRACT(EPOCH FROM (CURRENT_TIMESTAMP - authenticated_at)) * 1000 AS auth_age_ms
             FROM sessions WHERE id = $1 AND user_id = $2`,
            [id, userId, this.idleMs / 1000, TOUCH_EVERY_MS / 1000]);
        const s = r.rows[0];
        if (!s) return { ok: false, reason: 'unknown' };
        if (s.revoked) return { ok: false, reason: 'revoked' };
        if (s.expired) return { ok: false, reason: 'expired' };
        if (s.idle) {
            await query(`UPDATE sessions SET revoked_at = CURRENT_TIMESTAMP, revoked_reason = 'idle'
                         WHERE id = $1 AND revoked_at IS NULL`, [id]);
            return { ok: false, reason: 'idle' };
        }
        if (s.stale) await query('UPDATE sessions SET last_seen_at = CURRENT_TIMESTAMP WHERE id = $1', [id]);
        return { ok: true, authAgeMs: Math.max(0, Number(s.auth_age_ms)) };
    }

    async reauthenticate(id: string, userId: string) {
        const r = await query(
            `UPDATE sessions SET authenticated_at = CURRENT_TIMESTAMP, last_seen_at = CURRENT_TIMESTAMP
             WHERE id = $1 AND user_id = $2 AND revoked_at IS NULL AND expires_at > CURRENT_TIMESTAMP RETURNING id`,
            [id, userId]);
        return r.rows.length > 0;
    }

    async revoke(id: string, userId: string, reason: string) {
        const r = await query(
            `UPDATE sessions SET revoked_at = CURRENT_TIMESTAMP, revoked_reason = $3
             WHERE id = $1 AND user_id = $2 AND revoked_at IS NULL RETURNING id`, [id, userId, reason]);
        return r.rows.length > 0;
    }

    async revokeAll(userId: string, reason: string, keep?: string) {
        const r = await query(
            `UPDATE sessions SET revoked_at = CURRENT_TIMESTAMP, revoked_reason = $2
             WHERE user_id = $1 AND revoked_at IS NULL AND ($3::uuid IS NULL OR id <> $3::uuid) RETURNING id`,
            [userId, reason, keep ?? null]);
        return r.rows.length;
    }

    async listLive(userId: string) {
        const r = await query(
            `SELECT id, created_at, last_seen_at, expires_at FROM sessions
             WHERE user_id = $1 AND revoked_at IS NULL AND expires_at > CURRENT_TIMESTAMP
               AND last_seen_at > CURRENT_TIMESTAMP - make_interval(secs => $2)
             ORDER BY created_at DESC`, [userId, this.idleMs / 1000]);
        return r.rows as SessionView[];
    }
}

type MemSession = SessionView & { user_id: string; authenticated_at: Date; revoked_at: Date | null; revoked_reason: string | null };

/** Same rules as PgSessionStore, on a clock the test controls. */
export class MemorySessionStore implements SessionStore {
    readonly rows = new Map<string, MemSession>();
    constructor(private clock: () => Date = () => new Date(), private idleMs = SESSION_IDLE_MS,
        private ttlMs = SESSION_TTL_MS) {}

    /** Synchronous create, for test helpers that mint tokens up front. */
    add(userId: string, id: string = crypto.randomUUID()): string {
        const now = this.clock();
        this.rows.set(id, { id, user_id: userId, created_at: now, last_seen_at: now, authenticated_at: now,
            expires_at: new Date(now.getTime() + this.ttlMs), revoked_at: null, revoked_reason: null });
        const live = [...this.rows.values()].filter((s) => s.user_id === userId && !s.revoked_at)
            .sort((a, b) => b.created_at.getTime() - a.created_at.getTime());
        for (const s of live.slice(MAX_SESSIONS)) { s.revoked_at = now; s.revoked_reason = 'replaced'; }
        return id;
    }

    async create(userId: string) {
        const id = this.add(userId);
        return { id, expiresAt: this.rows.get(id)!.expires_at };
    }

    async check(id: string, userId: string): Promise<CheckResult> {
        const s = this.rows.get(id);
        const now = this.clock();
        if (!s || s.user_id !== userId) return { ok: false, reason: 'unknown' };
        if (s.revoked_at) return { ok: false, reason: 'revoked' };
        if (s.expires_at <= now) return { ok: false, reason: 'expired' };
        if (now.getTime() - s.last_seen_at.getTime() >= this.idleMs) {
            s.revoked_at = now; s.revoked_reason = 'idle';
            return { ok: false, reason: 'idle' };
        }
        if (now.getTime() - s.last_seen_at.getTime() >= TOUCH_EVERY_MS) s.last_seen_at = now;
        return { ok: true, authAgeMs: now.getTime() - s.authenticated_at.getTime() };
    }

    async reauthenticate(id: string, userId: string) {
        const s = this.rows.get(id);
        const now = this.clock();
        if (!s || s.user_id !== userId || s.revoked_at || s.expires_at <= now) return false;
        s.authenticated_at = now; s.last_seen_at = now;
        return true;
    }

    async revoke(id: string, userId: string, reason: string) {
        const s = this.rows.get(id);
        if (!s || s.user_id !== userId || s.revoked_at) return false;
        s.revoked_at = this.clock(); s.revoked_reason = reason;
        return true;
    }

    async revokeAll(userId: string, reason: string, keep?: string) {
        let n = 0;
        for (const s of this.rows.values()) {
            if (s.user_id === userId && !s.revoked_at && s.id !== keep) {
                s.revoked_at = this.clock(); s.revoked_reason = reason; n++;
            }
        }
        return n;
    }

    async listLive(userId: string) {
        const now = this.clock().getTime();
        return [...this.rows.values()]
            .filter((s) => s.user_id === userId && !s.revoked_at && s.expires_at.getTime() > now
                && now - s.last_seen_at.getTime() < this.idleMs)
            .sort((a, b) => b.created_at.getTime() - a.created_at.getTime())
            .map(({ id, created_at, last_seen_at, expires_at }) => ({ id, created_at, last_seen_at, expires_at }));
    }

    /** Remove every session of a user, as ON DELETE CASCADE does. */
    dropUser(userId: string) {
        for (const [id, s] of this.rows) if (s.user_id === userId) this.rows.delete(id);
    }
}
