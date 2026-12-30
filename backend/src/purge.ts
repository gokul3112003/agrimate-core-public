/**
 * Retention clean-up (ADR-0011). Deletes what is past its retention period:
 * sealed copies of erased accounts after erase_after, and security events,
 * sign-in code records and ended sessions older than RETENTION_DAYS (365 by
 * default: DPDP Rules 2025 r.6(1)(e) and r.8(3) keep them one year, no longer).
 * Run it daily from the host's scheduler:
 *
 *   npm run purge            # or, in the image: node dist/purge.js
 */
import { Pool } from 'pg';
import { RETENTION_DAYS } from './privacy';

export type PurgeCounts = { retention_holds: number; audit_events: number; otp_challenges: number; sessions: number };

export async function purge(pool: Pool, days = RETENTION_DAYS): Promise<PurgeCounts> {
    const interval = 'make_interval(days => $1)';
    const holds = await pool.query('DELETE FROM retention_holds WHERE erase_after <= CURRENT_TIMESTAMP');
    const events = await pool.query(`DELETE FROM audit_events WHERE occurred_at < CURRENT_TIMESTAMP - ${interval}`, [days]);
    const codes = await pool.query(`DELETE FROM otp_challenges WHERE created_at < CURRENT_TIMESTAMP - ${interval}`, [days]);
    const sessions = await pool.query(
        `DELETE FROM sessions WHERE COALESCE(revoked_at, expires_at) < CURRENT_TIMESTAMP - ${interval}`, [days]);
    return {
        retention_holds: holds.rowCount ?? 0,
        audit_events: events.rowCount ?? 0,
        otp_challenges: codes.rowCount ?? 0,
        sessions: sessions.rowCount ?? 0,
    };
}

if (require.main === module) {
    // eslint-disable-next-line @typescript-eslint/no-require-imports
    const { pool } = require('./db');
    purge(pool)
        .then((n) => { console.log(`purge: ${JSON.stringify(n)} (retention ${RETENTION_DAYS} days)`); return pool.end(); })
        .catch(async (e) => { console.error(`purge failed: ${(e as Error).message}`); await pool.end(); process.exit(1); });
}
