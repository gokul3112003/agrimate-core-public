/**
 * Sessions, consent, export, erasure and purge on a real Postgres (ADR-0011).
 * What the mocked tests can't show: ON DELETE CASCADE really removes every
 * row, the sealed copy is really written in the same statement, the idle and
 * session-cap rules hold in SQL, and purge deletes only what is past retention.
 */
import request from 'supertest';
import { createApp } from '../../src/app';
import { migrate } from '../../src/migrate';
import { OtpService, PgOtpStore } from '../../src/otp';
import { DemoProvider } from '../../src/sms';
import { NOTICE_VERSION } from '../../src/privacy';
import { purge } from '../../src/purge';
import { pool, wipe } from './db';

const PHONES = ['+919999900011', '+919999900012', '+919999900013', '+919999900014', '+919999900015'];
const CODE = '246810';
const CONSENT = { noticeVersion: NOTICE_VERSION, adult: true };
let clockNow = new Date();
const app = createApp(new OtpService(new PgOtpStore(), new DemoProvider(new Set(PHONES), CODE), 'pg-test-pepper-0123', () => clockNow),
    { apiLimitMax: 100_000, authLimitMax: 100_000, corsOrigins: [] });

async function signIn(phoneNumber: string) {
    clockNow = new Date(clockNow.getTime() + 13 * 60_000); // past the resend gap and the 5-per-hour cap
    expect((await request(app).post('/auth/send-otp').send({ ...CONSENT, phoneNumber })).status).toBe(200);
    const v = await request(app).post('/auth/verify-otp').send({ ...CONSENT, phoneNumber, otp: CODE });
    expect(v.status).toBe(200);
    return { userId: v.body.user.id as string, h: { Authorization: `Bearer ${v.body.token}` } };
}
const count = async (sql: string, params: unknown[] = []) => Number((await pool.query(sql, params)).rows[0].n);

beforeAll(async () => { await wipe(); await migrate(pool, () => undefined); });
afterAll(() => pool.end());

describe('consent and sessions in the database', () => {
    it('records the notice version once, and one session per sign-in', async () => {
        const a = await signIn(PHONES[0]);
        await signIn(PHONES[0]);
        expect(await count('SELECT count(*) n FROM consents WHERE user_id = $1 AND notice_version = $2', [a.userId, NOTICE_VERSION])).toBe(1);
        expect(await count('SELECT count(*) n FROM sessions WHERE user_id = $1 AND revoked_at IS NULL', [a.userId])).toBe(2);
        expect(await count(`SELECT count(*) n FROM audit_events WHERE user_id = $1 AND event = 'sign_in'`, [a.userId])).toBe(2);
        // no phone number anywhere in the audit log
        expect(await count(`SELECT count(*) n FROM audit_events WHERE detail::text LIKE '%99999000%'`)).toBe(0);
    });

    it('sign-out revokes the row; the token is refused from then on', async () => {
        const a = await signIn(PHONES[0]);
        expect((await request(app).post('/auth/sign-out').set(a.h)).status).toBe(200);
        const me = await request(app).get('/auth/me').set(a.h);
        expect(me.status).toBe(401);
        expect(me.body.code).toBe('session_revoked');
    });

    it('a session unused for 72 hours is refused and marked idle', async () => {
        const a = await signIn(PHONES[1]);
        await pool.query(`UPDATE sessions SET last_seen_at = CURRENT_TIMESTAMP - interval '73 hours' WHERE user_id = $1`, [a.userId]);
        const me = await request(app).get('/auth/me').set(a.h);
        expect(me.status).toBe(401);
        expect(me.body.code).toBe('session_idle');
        expect((await pool.query('SELECT revoked_reason FROM sessions WHERE user_id = $1', [a.userId])).rows[0].revoked_reason).toBe('idle');
    });

    it('a session past its 7 days is refused even if used a minute ago', async () => {
        const a = await signIn(PHONES[1]);
        await pool.query(`UPDATE sessions SET expires_at = CURRENT_TIMESTAMP - interval '1 second' WHERE user_id = $1 AND revoked_at IS NULL`, [a.userId]);
        expect((await request(app).get('/auth/me').set(a.h)).body.code).toBe('session_expired');
    });

    it('the 11th sign-in ends the oldest of 10 live sessions', async () => {
        const first = await signIn(PHONES[2]);
        for (let i = 0; i < 10; i++) await signIn(PHONES[2]);
        expect(await count('SELECT count(*) n FROM sessions WHERE user_id = $1 AND revoked_at IS NULL', [first.userId])).toBe(10);
        expect((await request(app).get('/auth/me').set(first.h)).body.code).toBe('session_revoked');
    });

    it('sign-out-all ends every device of one person and leaves others alone', async () => {
        const a1 = await signIn(PHONES[3]);
        const a2 = await signIn(PHONES[3]);
        const b = await signIn(PHONES[4]);
        expect((await request(app).post('/auth/sign-out-all').set(a1.h)).status).toBe(200);
        expect((await request(app).get('/auth/me').set(a1.h)).status).toBe(401);
        expect((await request(app).get('/auth/me').set(a2.h)).status).toBe(401);
        expect((await request(app).get('/auth/me').set(b.h)).status).toBe(200);
    });
});

describe('step-up before risky actions (ASVS 5.0 7.5.2)', () => {
    it('an old sign-in must enter a fresh code before export; the code restarts the clock in SQL', async () => {
        const a = await signIn(PHONES[4]);
        await pool.query(`UPDATE sessions SET authenticated_at = CURRENT_TIMESTAMP - interval '11 minutes' WHERE user_id = $1`, [a.userId]);
        const refused = await request(app).get('/api/me/data').set(a.h);
        expect(refused.status).toBe(403);
        expect(refused.body.code).toBe('reauth_required');
        expect((await request(app).post('/auth/sign-out-all').set(a.h)).status).toBe(403);

        clockNow = new Date(clockNow.getTime() + 13 * 60_000);
        expect((await request(app).post('/auth/reauth/send-otp').set(a.h).send({})).status).toBe(200);
        expect((await request(app).post('/auth/reauth/verify-otp').set(a.h).send({ otp: CODE })).status).toBe(200);
        expect((await request(app).get('/api/me/data').set(a.h)).status).toBe(200);
        const age = (await pool.query(`SELECT EXTRACT(EPOCH FROM CURRENT_TIMESTAMP - authenticated_at) AS s FROM sessions
                                       WHERE user_id = $1 AND revoked_at IS NULL`, [a.userId])).rows[0].s;
        expect(Number(age)).toBeLessThan(60);
        expect(await count(`SELECT count(*) n FROM audit_events WHERE user_id = $1 AND event = 'reauthenticated'`, [a.userId])).toBe(1);
    });
});

describe('export, correction and erasure', () => {
    it('PATCH keeps hostile text as data', async () => {
        const a = await signIn(PHONES[4]);
        const evil = "Robert'); DROP TABLE users; --";
        const r = await request(app).patch('/api/me').set(a.h).send({ full_name: evil, district: 'Madurai' });
        expect(r.status).toBe(200);
        expect(r.body.user).toMatchObject({ full_name: evil, district: 'Madurai' });
        expect(await count('SELECT count(*) n FROM users')).toBeGreaterThan(0);
    });

    it('the export holds the listings, orders, consent and code records, but no code hash', async () => {
        const a = await signIn(PHONES[4]);
        await request(app).post('/api/listings').set(a.h).send({ crop_type: 'Ragi', quantity_kg: 50, price_per_kg: 40 });
        await request(app).post('/api/inputs/order').set(a.h).send({ input_id: 'i5', quantity: 2 });
        const r = await request(app).get('/api/me/data').set(a.h);
        expect(r.status).toBe(200);
        expect(r.body.account.phone_number).toBe(PHONES[4]);
        expect(r.body.listings.map((l: { crop_type: string }) => l.crop_type)).toContain('Ragi');
        expect(r.body.input_orders).toHaveLength(1);
        expect(r.body.consents[0].notice_version).toBe(NOTICE_VERSION);
        expect(r.body.sign_in_codes.length).toBeGreaterThan(0);
        expect(JSON.stringify(r.body)).not.toMatch(/code_hash/);
        expect(r.body.security_events.map((e: { event: string }) => e.event)).toContain('sign_in');
    });

    it('erasure removes every row of the person in one go, seals a copy, and kills the token', async () => {
        const a = await signIn(PHONES[0]);
        const b = await signIn(PHONES[1]);
        await request(app).post('/api/listings').set(a.h).send({ crop_type: 'Paddy', quantity_kg: 100, price_per_kg: 25 });
        await request(app).post('/api/inputs/order').set(a.h).send({ input_id: 'i1', quantity: 1 });
        await request(app).post('/api/listings').set(b.h).send({ crop_type: 'Cotton', quantity_kg: 10, price_per_kg: 60 });

        const r = await request(app).delete('/api/me').set(a.h).send({ confirm: 'DELETE' });
        expect(r.status).toBe(200);
        const days = (new Date(r.body.sealedCopyDeletedAfter).getTime() - Date.now()) / 86_400_000;
        expect(days).toBeGreaterThan(364);
        expect(days).toBeLessThan(366);

        for (const t of ['listings', 'orders']) expect(await count(`SELECT count(*) n FROM ${t} WHERE farmer_id = $1`, [a.userId])).toBe(0);
        for (const t of ['sessions', 'consents']) expect(await count(`SELECT count(*) n FROM ${t} WHERE user_id = $1`, [a.userId])).toBe(0);
        expect(await count('SELECT count(*) n FROM users WHERE id = $1', [a.userId])).toBe(0);
        expect(await count('SELECT count(*) n FROM otp_challenges WHERE phone_number = $1', [PHONES[0]])).toBe(0);

        const hold = (await pool.query('SELECT reason, snapshot FROM retention_holds WHERE user_ref = $1', [a.userId])).rows;
        expect(hold).toHaveLength(1);
        expect(hold[0].reason).toBe('account_erased');
        expect(hold[0].snapshot.account.phone_number).toBe(PHONES[0]);
        expect(hold[0].snapshot.listings.map((l: { crop_type: string }) => l.crop_type)).toContain('Paddy');
        expect(hold[0].snapshot.input_orders).toHaveLength(1);
        expect(hold[0].snapshot).not.toHaveProperty('farms');
        expect(hold[0].snapshot).not.toHaveProperty('security_events');
        expect(await count(`SELECT count(*) n FROM audit_events WHERE user_id = $1 AND event = 'account_erased'`, [a.userId])).toBe(1);

        expect((await request(app).get('/auth/me').set(a.h)).status).toBe(401);
        // the other farmer is untouched
        expect((await request(app).get('/api/listings/mine').set(b.h)).body.listings.map((l: { crop_name: string }) => l.crop_name)).toContain('Cotton');
        // the phone number can register again as a new, empty account
        const again = await signIn(PHONES[0]);
        expect(again.userId).not.toBe(a.userId);
        expect((await request(app).get('/api/listings/mine').set(again.h)).body.listings).toEqual([]);
    });

    it('erasure is refused, and nothing changes, when a sale record points at a listing', async () => {
        const a = await signIn(PHONES[2]);
        const b = await signIn(PHONES[3]);
        const l = await request(app).post('/api/listings').set(a.h).send({ crop_type: 'Turmeric', quantity_kg: 5, price_per_kg: 120 });
        await pool.query(`INSERT INTO transactions (listing_id, buyer_id, agreed_price_per_kg, total_amount) VALUES ($1, $2, 120, 600)`,
            [l.body.listing.listing_id, b.userId]);
        const r = await request(app).delete('/api/me').set(a.h).send({ confirm: 'DELETE' });
        expect(r.status).toBe(409);
        expect(await count('SELECT count(*) n FROM users WHERE id = $1', [a.userId])).toBe(1);
        expect(await count('SELECT count(*) n FROM retention_holds WHERE user_ref = $1', [a.userId])).toBe(0);
        expect((await request(app).get('/auth/me').set(a.h)).status).toBe(200);
        await pool.query('DELETE FROM transactions');
    });
});

describe('purge deletes only what is past retention', () => {
    it('removes old events, codes, ended sessions and expired sealed copies; keeps the rest', async () => {
        const a = await signIn(PHONES[4]);
        const old = `CURRENT_TIMESTAMP - interval '366 days'`;
        await pool.query(`INSERT INTO audit_events (event, occurred_at) VALUES ('sign_in', ${old}), ('sign_in', CURRENT_TIMESTAMP)`);
        await pool.query(`INSERT INTO otp_challenges (phone_number, code_hash, expires_at, provider, created_at)
                          VALUES ('+919999999999', repeat('a', 64), ${old}, 'demo', ${old})`);
        await pool.query(`INSERT INTO retention_holds (user_ref, reason, snapshot, erase_after) VALUES
                          ($1, 'account_erased', '{}', CURRENT_TIMESTAMP - interval '1 day'),
                          ($1, 'account_erased', '{}', CURRENT_TIMESTAMP + interval '1 day')`, [a.userId]);
        await pool.query(`UPDATE sessions SET revoked_at = ${old} WHERE id = (SELECT id FROM sessions WHERE user_id = $1 LIMIT 1)`, [a.userId]);
        const liveBefore = await count('SELECT count(*) n FROM sessions WHERE revoked_at IS NULL');

        const n = await purge(pool, 365);
        expect(n).toEqual({ retention_holds: 1, audit_events: 1, otp_challenges: 1, sessions: 1 });
        expect(await count(`SELECT count(*) n FROM audit_events WHERE occurred_at < CURRENT_TIMESTAMP - interval '365 days'`)).toBe(0);
        expect(await count('SELECT count(*) n FROM retention_holds WHERE user_ref = $1', [a.userId])).toBe(1);
        expect(await count('SELECT count(*) n FROM sessions WHERE revoked_at IS NULL')).toBe(liveBefore);
        expect(await purge(pool, 365)).toEqual({ retention_holds: 0, audit_events: 0, otp_challenges: 0, sessions: 0 });
    });
});
