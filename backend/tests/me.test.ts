/**
 * The person's rights over their data (ADR-0011) against a mocked database:
 * the SQL each route sends and the HTTP answer. tests/pg/privacy.test.ts runs
 * the same flows on real Postgres (cascades, the sealed copy, purge).
 */
import request from 'supertest';
import { query } from '../src/db';
import { ALICE, BOB, bearer, makeApp, SESSIONS } from './helpers';
import { NOTICE_VERSION } from '../src/privacy';
import jwt from 'jsonwebtoken';

jest.mock('../src/db', () => ({ query: jest.fn(), pool: { query: jest.fn() } }));
const mockQuery = query as jest.Mock;
const sidOf = (h: { Authorization: string }) => (jwt.decode(h.Authorization.slice(7)) as jwt.JwtPayload).sid as string;

const PROFILE = { id: ALICE, phone_number: '+919999900001', role: 'FARMER', full_name: 'Muthu', preferred_language: 'ta',
    village: 'Melur', district: 'Madurai', state: 'Tamil Nadu' };

/** Answer each query by what it reads, like a tiny database holding Alice's rows. */
function fakeDb(overrides: Record<string, unknown[]> = {}) {
    const rows: [RegExp, unknown[]][] = [
        [/WITH gone AS/, [{ users: 1, codes: 1, erase_after: '2027-12-08T00:00:00Z' }]],
        [/^\s*UPDATE users/, [PROFILE]],
        [/FROM users WHERE id/, [PROFILE]],
        [/FROM consents/, [{ notice_version: NOTICE_VERSION, adult_confirmed: true, given_at: '2026-12-08T00:00:00Z' }]],
        [/FROM sessions/, []],
        [/FROM listings/, [{ id: 'l1', crop_type: 'Paddy', status: 'ACTIVE' }]],
        [/FROM orders/, [{ id: 'o1', item_name: 'Urea 46% N', status: 'DRAFT' }]],
        [/FROM farms/, []],
        [/FROM otp_challenges/, [{ created_at: '2026-12-08T00:00:00Z', consumed_at: '2026-12-08T00:01:00Z', attempts: 1, provider: 'demo' }]],
        [/FROM audit_events/, [{ event: 'sign_in' }]],
    ];
    mockQuery.mockImplementation(async (sql: string) => {
        for (const [k, v] of Object.entries(overrides)) if (new RegExp(k).test(sql)) return { rows: v };
        for (const [re, v] of rows) if (re.test(sql)) return { rows: v };
        return { rows: [] };
    });
}

beforeEach(() => { mockQuery.mockReset(); fakeDb(); });
const calls = () => mockQuery.mock.calls as [string, unknown[]][];

describe('every /api/me route needs a live session', () => {
    it.each([['get', '/api/me'], ['patch', '/api/me'], ['get', '/api/me/data'], ['get', '/api/me/sessions'], ['delete', '/api/me']])(
        '%s %s answers 401 without a token and reads nothing', async (method, url) => {
            const res = await (request(makeApp().app) as any)[method](url);
            expect(res.status).toBe(401);
            expect(mockQuery).not.toHaveBeenCalled();
        });
});

describe('GET /api/me/data (right to a summary of personal data, DPDP s.11)', () => {
    it('downloads every table that holds the person, as a no-store JSON attachment', async () => {
        const { app, audit } = makeApp();
        const res = await request(app).get('/api/me/data').set(bearer(ALICE));
        expect(res.status).toBe(200);
        expect(res.headers['content-disposition']).toBe('attachment; filename="agrimate-my-data.json"');
        expect(res.headers['cache-control']).toBe('no-store');
        expect(res.body).toMatchObject({
            privacy_notice_version: NOTICE_VERSION,
            account: PROFILE,
            listings: [{ id: 'l1' }], input_orders: [{ id: 'o1' }],
            consents: [{ notice_version: NOTICE_VERSION }],
            sign_in_codes: [{ attempts: 1 }], security_events: [{ event: 'sign_in' }],
            shared_with: [], // demo build: no SMS gateway receives the number
        });
        expect(res.body.retention).toMatch(/365 days/);
        // every query is scoped to the caller
        for (const [, params] of calls()) expect([ALICE, PROFILE.phone_number]).toContain(params[0]);
        // the stored code hash never leaves the database
        expect(calls().find(([s]) => /otp_challenges/.test(s))![0]).not.toMatch(/code_hash/);
        expect(audit.events.map((e) => e.event)).toEqual(['data_exported']);
    });

    it('names the SMS gateway that receives the phone number when sign-in is real', async () => {
        const msg91 = { name: 'msg91', demo: false, accepts: () => true, fixedCode: () => null, send: async () => ({ delivered: true, demo: false, note: '' }) };
        const res = await request(makeApp(msg91 as any).app).get('/api/me/data').set(bearer(ALICE));
        expect(res.body.shared_with).toEqual([expect.objectContaining({ name: 'msg91', data: ['phone number'] })]);
    });
});

describe('PATCH /api/me (correction, DPDP s.12)', () => {
    it('updates only the fields sent, with the column names fixed by the schema', async () => {
        const res = await request(makeApp().app).patch('/api/me').set(bearer(ALICE))
            .send({ full_name: '  Muthu  ', village: null, preferred_language: 'ta' });
        expect(res.status).toBe(200);
        const [sql, params] = calls().find(([s]) => /UPDATE users/.test(s))!;
        expect(sql).toMatch(/SET full_name = \$2, preferred_language = \$3, village = \$4, updated_at/);
        expect(sql).toMatch(/WHERE id = \$1/);
        expect(params).toEqual([ALICE, 'Muthu', 'ta', null]); // schema order, not body order
    });

    it.each([
        [{}, /at least one field/],
        [{ phone_number: '+919999900002' }, /Unrecognized key/],
        [{ role: 'ADMIN' }, /Unrecognized key/],
        [{ 'full_name = NULL, role': 'ADMIN' }, /Unrecognized key/],
        [{ full_name: '' }, /empty/],
        [{ full_name: 'x'.repeat(101) }, /at most 100/],
        [{ preferred_language: 'xx' }, /preferred_language/],
    ])('refuses %j with 400 and writes nothing', async (b, msg) => {
        const res = await request(makeApp().app).patch('/api/me').set(bearer(ALICE)).send(b);
        expect(res.status).toBe(400);
        expect(res.body.error).toMatch(msg);
        expect(calls().some(([s]) => /UPDATE users/.test(s))).toBe(false);
    });
});

describe('sessions: see and end signed-in devices (ASVS 5.0 7.5.2)', () => {
    it('lists live sessions and marks the current one', async () => {
        const h = bearer(ALICE);
        const res = await request(makeApp().app).get('/api/me/sessions').set(h);
        expect(res.status).toBe(200);
        const current = res.body.sessions.filter((s: { current: boolean }) => s.current);
        expect(current).toHaveLength(1);
        expect(current[0].id).toBe(sidOf(h));
    });

    it('ends another device of the same person: that token stops working', async () => {
        const { app } = makeApp();
        const phone = bearer(ALICE);
        const laptop = bearer(ALICE);
        const res = await request(app).delete(`/api/me/sessions/${sidOf(laptop)}`).set(phone);
        expect(res.status).toBe(200);
        expect((await request(app).get('/api/me/sessions').set(laptop)).status).toBe(401);
        expect((await request(app).get('/api/me/sessions').set(phone)).status).toBe(200);
    });

    it('cannot end someone else\'s session: 404, and it keeps working', async () => {
        const { app } = makeApp();
        const bob = bearer(BOB);
        const res = await request(app).delete(`/api/me/sessions/${sidOf(bob)}`).set(bearer(ALICE));
        expect(res.status).toBe(404);
        expect((await request(app).get('/api/me/sessions').set(bob)).status).toBe(200);
    });

    it('answers 404 for a session id that is not a UUID', async () => {
        expect((await request(makeApp().app).delete('/api/me/sessions/abc').set(bearer(ALICE))).status).toBe(404);
    });
});

describe('DELETE /api/me (erasure, DPDP s.12(3); withdraws consent, s.6(4))', () => {
    it('needs "DELETE" in the body', async () => {
        for (const b of [{}, { confirm: 'yes' }, { confirm: 'DELETE', extra: 1 }]) {
            const res = await request(makeApp().app).delete('/api/me').set(bearer(ALICE)).send(b);
            expect(res.status).toBe(400);
        }
        expect(calls().some(([s]) => /DELETE FROM users/.test(s))).toBe(false);
    });

    it('erases in one statement, seals a copy for 365 days, and ends every session', async () => {
        const { app, audit } = makeApp();
        const h = bearer(ALICE);
        const other = bearer(ALICE);
        const res = await request(app).delete('/api/me').set(h).send({ confirm: 'DELETE' });
        expect(res.status).toBe(200);
        expect(res.body).toEqual({ erased: true, sealedCopyDeletedAfter: '2027-12-08T00:00:00Z' });
        const [sql, params] = calls().find(([s]) => /WITH gone AS/.test(s))!;
        expect(sql).toMatch(/DELETE FROM users WHERE id = \$1/);
        expect(sql).toMatch(/DELETE FROM otp_challenges WHERE phone_number IN \(SELECT phone_number FROM gone\)/);
        expect(sql).toMatch(/INSERT INTO retention_holds/);
        expect(params[0]).toBe(ALICE);
        // Only what the law asks to keep: no farms, no profile extras, no copy of the security log.
        const held = JSON.parse(params[1] as string);
        expect(held).toMatchObject({ account: { id: ALICE, phone_number: PROFILE.phone_number, full_name: 'Muthu' },
            listings: [{ id: 'l1' }], input_orders: [{ id: 'o1' }], consents: [{ notice_version: NOTICE_VERSION }] });
        expect(Object.keys(held).sort()).toEqual(['account', 'basis', 'consents', 'input_orders', 'listings', 'sessions', 'sign_in_codes']);
        expect(held.account).not.toHaveProperty('village');
        expect(held.basis).toContain('DPDP Rules 2025 r.8(3)');
        expect(params[2]).toBe(365);
        expect(SESSIONS.rows.get(sidOf(h))!.revoked_at).not.toBeNull();
        expect(SESSIONS.rows.get(sidOf(other))!.revoked_at).not.toBeNull();
        expect((await request(app).get('/api/me').set(other)).status).toBe(401);
        expect(audit.events.map((e) => e.event)).toEqual(['account_erased']);
        expect(JSON.stringify(audit.events)).not.toContain(PROFILE.phone_number);
    });

    it('answers 409 and keeps the account (and its sessions) when sale records hold it', async () => {
        mockQuery.mockImplementation(async (sql: string) => {
            if (/WITH gone AS/.test(sql)) throw Object.assign(new Error('fk'), { code: '23503', constraint: 'transactions_listing_id_fkey' });
            if (/FROM users WHERE id/.test(sql)) return { rows: [PROFILE] };
            return { rows: [] };
        });
        const { app, audit } = makeApp();
        const h = bearer(ALICE);
        const res = await request(app).delete('/api/me').set(h).send({ confirm: 'DELETE' });
        expect(res.status).toBe(409);
        expect(SESSIONS.rows.get(sidOf(h))!.revoked_at).toBeNull();
        expect(audit.events.map((e) => e.event)).toEqual(['account_erase_refused']);
    });
});
