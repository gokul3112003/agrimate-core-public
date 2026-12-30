/**
 * The signed-in person's rights over their own data (ADR-0011):
 *   GET    /api/me                 profile
 *   PATCH  /api/me                 correct or complete it          (DPDP Act 2023 s.12(1),(2))
 *   GET    /api/me/data            everything held, as a JSON file  (s.11)
 *   GET    /api/me/sessions        signed-in devices                (ASVS 5.0 7.5.2)
 *   DELETE /api/me/sessions/:id    sign one device out
 *   DELETE /api/me                 erase the account                (s.12(3); withdraws consent, s.6(4))
 * Export, erasure and signing another device out need a recent code (requireRecentAuth).
 * Erasure keeps a sealed copy of only the records the law asks for (retainedOnErasure)
 * for the minimum period DPDP Rules 2025 r.8(3) sets, in retention_holds, which no
 * route reads; `npm run purge` deletes it after that.
 */
import express, { RequestHandler } from 'express';
import { query } from './db';
import { AuthRequest, requireRecentAuth } from './middleware/authMiddleware';
import { body, uuid, z } from './validate';
import { USER_COLUMNS } from './auth';
import { SessionStore } from './sessions';
import { AuditLog } from './audit';
import { NOTICE_VERSION, RETENTION_DAYS } from './privacy';

export const PROFILE_COLUMNS = `${USER_COLUMNS}, village, district, state, updated_at`;
export const LANGUAGES = ['en', 'hi', 'ta', 'te', 'pa', 'mr'] as const;

const text = (max: number) => z.union([z.string().trim().min(1, 'is empty: send null to clear it').max(max, `must be at most ${max} characters`), z.null()]);
const ProfileSchema = z.object({
    full_name: text(100).optional(),
    preferred_language: z.enum(LANGUAGES).optional(),
    village: text(100).optional(),
    district: text(100).optional(),
    state: text(50).optional(),
}).strict().refine((b) => Object.keys(b).length > 0, 'send at least one field to change');

const EraseSchema = z.object({
    confirm: z.literal('DELETE', { error: 'send "DELETE" to confirm' }),
}).strict();

export type MeDeps = {
    sessions: SessionStore;
    audit: AuditLog;
    authenticate: RequestHandler;
    /** The SMS gateway that receives phone numbers, named in the export; null for demo or none. */
    smsProcessor: string | null;
};

/** Every row the database holds about one person. Used for the export and the erasure hold. */
export async function collectPersonalData(userId: string) {
    const account = (await query(`SELECT ${PROFILE_COLUMNS} FROM users WHERE id = $1`, [userId])).rows[0];
    if (!account) return null;
    const [consents, sessions, listings, orders, farms, otp, events] = await Promise.all([
        query('SELECT notice_version, adult_confirmed, given_at FROM consents WHERE user_id = $1 ORDER BY given_at', [userId]),
        query(`SELECT id, created_at, last_seen_at, expires_at, revoked_at, revoked_reason FROM sessions
               WHERE user_id = $1 ORDER BY created_at`, [userId]),
        query(`SELECT id, crop_type, quantity_kg::float8 AS quantity_kg, quality_grade,
                      desired_price_per_kg::float8 AS price_per_kg, pickup_location, available_from_date,
                      status, created_at, updated_at
               FROM listings WHERE farmer_id = $1 ORDER BY created_at`, [userId]),
        query(`SELECT id, item_type, item_name, quantity::float8 AS quantity, unit, total_cost::float8 AS total_cost,
                      status, created_at, updated_at
               FROM orders WHERE farmer_id = $1 ORDER BY created_at`, [userId]),
        query(`SELECT f.id, f.name, f.land_size_acres::float8 AS land_size_acres, f.soil_type, f.primary_water_source,
                      f.latitude::float8 AS latitude, f.longitude::float8 AS longitude, f.created_at,
                      COALESCE((SELECT json_agg(json_build_object('id', c.id, 'crop_type', c.crop_type, 'season', c.season,
                          'sowing_date', c.sowing_date, 'expected_harvest_date', c.expected_harvest_date, 'status', c.status))
                          FROM crops c WHERE c.farm_id = f.id), '[]'::json) AS crops,
                      COALESCE((SELECT json_agg(json_build_object('id', s.id, 'device_id', s.device_id,
                          'sensor_type', s.sensor_type, 'readings', (SELECT count(*) FROM sensor_readings r WHERE r.sensor_id = s.id)))
                          FROM sensors s WHERE s.farm_id = f.id), '[]'::json) AS sensors
               FROM farms f WHERE f.farmer_id = $1 ORDER BY f.created_at`, [userId]),
        query(`SELECT created_at, expires_at, consumed_at, attempts, provider FROM otp_challenges
               WHERE phone_number = $1 ORDER BY created_at`, [account.phone_number]),
        query(`SELECT occurred_at, event, session_id, detail FROM audit_events
               WHERE user_id = $1 ORDER BY occurred_at`, [userId]),
    ]);
    return {
        account,
        consents: consents.rows,
        sessions: sessions.rows,
        listings: listings.rows,
        input_orders: orders.rows,
        farms: farms.rows,
        sign_in_codes: otp.rows,
        security_events: events.rows,
    };
}

type PersonalData = NonNullable<Awaited<ReturnType<typeof collectPersonalData>>>;

/**
 * What survives erasure, and why. Only records the law asks us to keep:
 * the account's registration details, consents, sign-in sessions and code
 * records (security logs and traffic data, DPDP Rules 2025 r.6(1)(e), r.8(3);
 * registration details, IT Rules 2021 r.3(1)(h)), and the listings and orders
 * (the processing r.8(3)'s own purchase example says to keep). Farms, crops
 * and sensors have no such reason and are not kept. Security events stay in
 * audit_events, so they are not copied here.
 */
export function retainedOnErasure(data: PersonalData) {
    const { account, consents, sessions, listings, input_orders, sign_in_codes } = data;
    return {
        basis: ['DPDP Rules 2025 r.8(3)', 'DPDP Rules 2025 r.6(1)(e)', 'IT (Intermediary Guidelines) Rules 2021 r.3(1)(h)'],
        account: {
            id: account.id, phone_number: account.phone_number, full_name: account.full_name, role: account.role,
            created_at: account.created_at, updated_at: account.updated_at,
        },
        consents, sessions, listings, input_orders, sign_in_codes,
    };
}

/**
 * Deletes the account and writes the sealed copy. One statement, so it all happens or none of it: the
 * user row goes (and with it, by ON DELETE CASCADE, sessions, consents, listings, orders, farms), so do
 * the sign-in code records, and the sealed copy is written. `erasedAt` is for repeating an earlier
 * erasure on a restored backup (afterRestore.ts): the sealed copy then expires when it first would have.
 */
export async function eraseAccount(userId: string, snapshot: PersonalData, erasedAt: Date | null = null) {
    const r = await query(
        `WITH gone AS (DELETE FROM users WHERE id = $1 RETURNING id, phone_number),
              codes AS (DELETE FROM otp_challenges WHERE phone_number IN (SELECT phone_number FROM gone) RETURNING id),
              hold AS (INSERT INTO retention_holds (user_ref, reason, snapshot, erase_after)
                       SELECT id, 'account_erased', $2::jsonb,
                              COALESCE($4::timestamptz, CURRENT_TIMESTAMP) + make_interval(days => $3)
                       FROM gone RETURNING erase_after)
         SELECT (SELECT count(*) FROM gone)::int AS users, (SELECT count(*) FROM codes)::int AS codes,
                (SELECT erase_after FROM hold) AS erase_after`,
        [userId, JSON.stringify(retainedOnErasure(snapshot)), RETENTION_DAYS, erasedAt]);
    return r.rows[0] as { users: number; codes: number; erase_after: Date | null } | undefined;
}

export function createMeRouter({ sessions, audit, authenticate, smsProcessor }: MeDeps) {
    const router = express.Router();
    router.use((req, res, next) => { res.setHeader('Cache-Control', 'no-store'); next(); });
    router.use(authenticate);

    router.get('/', async (req: AuthRequest, res, next) => {
        try {
            const r = await query(`SELECT ${PROFILE_COLUMNS} FROM users WHERE id = $1`, [req.user!.userId]);
            if (!r.rows[0]) return res.status(401).json({ error: 'This account no longer exists. Sign in again.' });
            res.json({ user: r.rows[0] });
        } catch (e) { next(e); }
    });

    router.patch('/', body(ProfileSchema), async (req: AuthRequest, res, next) => {
        // Column names come from the strict schema's keys, never from the client.
        const fields = Object.keys(req.body) as (keyof z.infer<typeof ProfileSchema>)[];
        const sets = fields.map((f, i) => `${f} = $${i + 2}`).join(', ');
        try {
            const r = await query(
                `UPDATE users SET ${sets}, updated_at = CURRENT_TIMESTAMP WHERE id = $1 RETURNING ${PROFILE_COLUMNS}`,
                [req.user!.userId, ...fields.map((f) => req.body[f])]);
            if (!r.rows[0]) return res.status(401).json({ error: 'This account no longer exists. Sign in again.' });
            await audit.record({ event: 'profile_updated', userId: req.user!.userId, sessionId: req.user!.sessionId,
                requestId: req.id, detail: { fields } });
            res.json({ user: r.rows[0] });
        } catch (e) { next(e); }
    });

    router.get('/data', requireRecentAuth(), async (req: AuthRequest, res, next) => {
        try {
            const data = await collectPersonalData(req.user!.userId);
            if (!data) return res.status(401).json({ error: 'This account no longer exists. Sign in again.' });
            await audit.record({ event: 'data_exported', userId: req.user!.userId, sessionId: req.user!.sessionId, requestId: req.id });
            res.setHeader('Content-Disposition', 'attachment; filename="agrimate-my-data.json"');
            res.json({
                generated_at: new Date().toISOString(),
                privacy_notice_version: NOTICE_VERSION,
                purposes: [
                    'Sign you in with a one-time code sent to your phone number.',
                    'Show your produce listings to buyers and keep your draft input orders.',
                    'Keep security records to detect and investigate misuse.',
                ],
                public: 'Active listings are shown to everyone with your name, crop, quantity and price.',
                shared_with: smsProcessor
                    ? [{ name: smsProcessor, role: 'SMS gateway (data processor)', data: ['phone number'], purpose: 'deliver sign-in codes' }]
                    : [],
                retention: `Kept while your account exists. After you delete it, your farms, crops and sensors are deleted at once. A sealed copy of your registration details, consents, sign-in records, listings and orders, and the security records, are kept for ${RETENTION_DAYS} days, as DPDP Rules 2025 rules 6(1)(e) and 8(3) require, then deleted.`,
                ...data,
            });
        } catch (e) { next(e); }
    });

    router.get('/sessions', async (req: AuthRequest, res, next) => {
        try {
            const live = await sessions.listLive(req.user!.userId);
            res.json({ sessions: live.map((s) => ({ ...s, current: s.id === req.user!.sessionId })) });
        } catch (e) { next(e); }
    });

    // Signing this device out is always allowed; signing another one out needs a recent code.
    const recent = requireRecentAuth();
    router.delete('/sessions/:id', (req: AuthRequest, res, next) => {
        if (req.params.id === req.user!.sessionId) return next();
        return recent(req, res, next);
    }, async (req: AuthRequest, res, next) => {
        const id = String(req.params.id);
        if (!uuid.safeParse(id).success) return res.status(404).json({ error: 'Session not found.' });
        try {
            const ok = await sessions.revoke(id, req.user!.userId, 'sign_out');
            if (!ok) return res.status(404).json({ error: 'Session not found.' });
            await audit.record({ event: 'session_revoked', userId: req.user!.userId, sessionId: req.user!.sessionId,
                requestId: req.id, detail: { ended: id } });
            res.json({ signedOut: 1, current: id === req.user!.sessionId });
        } catch (e) { next(e); }
    });

    router.delete('/', requireRecentAuth(), body(EraseSchema), async (req: AuthRequest, res, next) => {
        const { userId, sessionId } = req.user!;
        try {
            const snapshot = await collectPersonalData(userId);
            if (!snapshot) return res.status(401).json({ error: 'This account no longer exists. Sign in again.' });
            const row = await eraseAccount(userId, snapshot);
            await sessions.revokeAll(userId, 'account_erased'); // the cascade already did; this covers any other store
            await audit.record({ event: 'account_erased', userId, sessionId, requestId: req.id,
                detail: { listings: snapshot.listings.length, orders: snapshot.input_orders.length, codes: row?.codes ?? 0 } });
            res.json({ erased: true, sealedCopyDeletedAfter: row?.erase_after ?? null });
        } catch (e) {
            const err = e as { code?: string; constraint?: string };
            if (err.code === '23503' && /^transactions_/.test(String(err.constraint ?? ''))) {
                await audit.record({ event: 'account_erase_refused', userId, sessionId, requestId: req.id, detail: { constraint: err.constraint } });
                return res.status(409).json({ error: 'This account has sale records that must be settled first. Contact the grievance officer named in the privacy notice.' });
            }
            next(e);
        }
    });

    return router;
}
