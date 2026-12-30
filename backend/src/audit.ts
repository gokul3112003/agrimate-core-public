/**
 * Security event log (ADR-0011; ASVS 5.0 V16, DPDP Rules 2025 r.6(1)(c),(e)).
 * Each event goes to the audit_events table, kept one year, and to one
 * `[SECURITY]` line on stdout for the host's log store. Events carry the user
 * and session ids, never a phone number, a code or a request body.
 */
import crypto from 'crypto';
import { query } from './db';
import { log } from './log';

export type AuditEventName =
    | 'sign_in' | 'sign_in_failed' | 'sign_out' | 'sign_out_all' | 'session_revoked'
    | 'consent_given' | 'profile_updated' | 'data_exported' | 'account_erased' | 'account_erase_refused'
    | 'reauthenticated' | 'reauth_failed';

export type AuditEvent = {
    event: AuditEventName;
    userId?: string | null;
    sessionId?: string | null;
    requestId?: string | null;
    detail?: Record<string, unknown>;
};

export interface AuditLog {
    record(e: AuditEvent): Promise<void>;
}

export class PgAuditLog implements AuditLog {
    async record(e: AuditEvent) {
        if (process.env.NODE_ENV !== 'test') {
            log.info(`[SECURITY] ${e.event}`, { requestId: e.requestId ?? '-', user: e.userId ?? '-', session: e.sessionId ?? '-',
                ...(e.detail && Object.keys(e.detail).length ? { detail: JSON.stringify(e.detail) } : {}) });
        }
        try {
            await query(
                `INSERT INTO audit_events (event, user_id, session_id, request_id, detail)
                 VALUES ($1, $2, $3, $4, $5::jsonb)`,
                [e.event, e.userId ?? null, e.sessionId ?? null, e.requestId ?? null, JSON.stringify(e.detail ?? {})]);
        } catch (err) {
            // The request already succeeded or failed on its own merits; the stdout line above is the fallback record.
            log.error(`[SECURITY] audit write failed for ${e.event}`, { error: (err as Error).message });
        }
    }
}

export class MemoryAuditLog implements AuditLog {
    readonly events: AuditEvent[] = [];
    async record(e: AuditEvent) { this.events.push(e); }
}

/**
 * A stable pseudonym for a phone number in failed sign-in events, so repeated
 * guessing against one number shows up without the number being logged.
 */
export function phoneRef(pepper: string, phone: string): string {
    return crypto.createHmac('sha256', pepper).update(`audit-phone:${phone}`).digest('hex').slice(0, 16);
}
