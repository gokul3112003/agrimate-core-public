/**
 * Step-up before risky actions (ADR-0011, ASVS 5.0 7.5.2). Someone holding an
 * unlocked phone must not be able to download a farmer's data, delete the
 * account or sign the farmer's other devices out unless they can also receive a
 * fresh code on the account's number. Clock-driven, against a mocked database.
 */
import request from 'supertest';
import jwt from 'jsonwebtoken';
import { query } from '../src/db';
import { JWT_SECRET } from '../src/config';
import { MemorySessionStore, REAUTH_WINDOW_MS } from '../src/sessions';
import { ALICE, DEMO_CODE, DEMO_PHONE, makeApp } from './helpers';

jest.mock('../src/db', () => ({ query: jest.fn(), pool: { query: jest.fn() } }));
const mockQuery = query as jest.Mock;

let now = new Date('2026-12-08T00:00:00Z');
const clock = () => now;
const minutes = (m: number) => { now = new Date(now.getTime() + m * 60_000); };
let store: MemorySessionStore;

beforeEach(() => {
    now = new Date('2026-12-08T00:00:00Z');
    store = new MemorySessionStore(clock);
    mockQuery.mockReset();
    mockQuery.mockImplementation(async (sql: string) => {
        if (/SELECT phone_number FROM users WHERE id/.test(sql)) return { rows: [{ phone_number: DEMO_PHONE }] };
        if (/FROM users WHERE id/.test(sql)) return { rows: [{ id: ALICE, phone_number: DEMO_PHONE, role: 'FARMER' }] };
        if (/WITH gone AS/.test(sql)) return { rows: [{ users: 1, codes: 0, erase_after: '2027-12-08T00:00:00Z' }] };
        return { rows: [] };
    });
});

function setup() {
    const made = makeApp(undefined, { sessions: store }, clock);
    const token = () => {
        const sid = store.add(ALICE);
        const h = { Authorization: `Bearer ${jwt.sign({ userId: ALICE, role: 'FARMER', sid }, JWT_SECRET, { expiresIn: '30d' })}` };
        return { sid, h };
    };
    return { ...made, token };
}

const deleteRan = () => mockQuery.mock.calls.some(([s]) => /DELETE FROM users/.test(String(s)));

describe('a sign-in more than the window ago cannot take risky actions', () => {
    it('is 10 minutes by default', () => {
        expect(REAUTH_WINDOW_MS).toBe(10 * 60_000);
    });

    it('a fresh sign-in can export at once', async () => {
        const { app, token } = setup();
        const { h } = token();
        minutes(9);
        expect((await request(app).get('/api/me/data').set(h)).status).toBe(200);
    });

    it('export, erasure, sign-out-all and ending another device answer 403 reauth_required and change nothing', async () => {
        const { app, token } = setup();
        const phone = token();
        const laptop = token();
        minutes(11);
        for (const res of [
            await request(app).get('/api/me/data').set(phone.h),
            await request(app).delete('/api/me').set(phone.h).send({ confirm: 'DELETE' }),
            await request(app).post('/auth/sign-out-all').set(phone.h),
            await request(app).delete(`/api/me/sessions/${laptop.sid}`).set(phone.h),
        ]) {
            expect(res.status).toBe(403);
            expect(res.body.code).toBe('reauth_required');
        }
        expect(deleteRan()).toBe(false);
        expect(store.rows.get(laptop.sid)!.revoked_at).toBeNull();
        expect(store.rows.get(phone.sid)!.revoked_at).toBeNull();
    });

    it('signing this device out never needs a code', async () => {
        const { app, token } = setup();
        const phone = token();
        minutes(60);
        expect((await request(app).delete(`/api/me/sessions/${phone.sid}`).set(phone.h)).status).toBe(200);
        expect((await request(app).post('/auth/sign-out').set(token().h)).status).toBe(200);
    });

    it('ordinary use (profile, device list) needs no code', async () => {
        const { app, token } = setup();
        const { h } = token();
        minutes(60);
        expect((await request(app).get('/api/me').set(h)).status).toBe(200);
        expect((await request(app).get('/api/me/sessions').set(h)).status).toBe(200);
    });
});

describe('POST /auth/reauth/send-otp and /auth/reauth/verify-otp', () => {
    it('a right code opens the window for this session only, and it closes again', async () => {
        const { app, token, store: codes, audit } = setup();
        const phone = token();
        const laptop = token();
        minutes(30);
        const sent = await request(app).post('/auth/reauth/send-otp').set(phone.h).send({});
        expect(sent.status).toBe(200);
        expect(sent.body.demo).toBe(true);
        expect(codes.rows.map((r) => r.phone)).toEqual([DEMO_PHONE]);

        const ok = await request(app).post('/auth/reauth/verify-otp').set(phone.h).send({ otp: DEMO_CODE });
        expect(ok.status).toBe(200);
        expect(ok.body).toEqual({ confirmed: true, validForMinutes: 10 });
        expect((await request(app).get('/api/me/data').set(phone.h)).status).toBe(200);
        expect((await request(app).get('/api/me/data').set(laptop.h)).status).toBe(403);

        minutes(10);
        expect((await request(app).get('/api/me/data').set(phone.h)).body.code).toBe('reauth_required');
        expect(audit.events.map((e) => e.event)).toEqual(['reauthenticated', 'data_exported']);
    });

    it('sends to the account\'s own number, whatever the body says', async () => {
        const { app, token, store: codes } = setup();
        const res = await request(app).post('/auth/reauth/send-otp').set(token().h).send({ phoneNumber: '9876543210' });
        expect(res.status).toBe(200);
        expect(codes.rows.map((r) => r.phone)).toEqual([DEMO_PHONE]);
    });

    it('a wrong code answers 403 reauth_failed (not 401, which would sign the app out), is recorded, and opens nothing', async () => {
        const { app, token, audit } = setup();
        const { h } = token();
        minutes(30);
        await request(app).post('/auth/reauth/send-otp').set(h).send({});
        const res = await request(app).post('/auth/reauth/verify-otp').set(h).send({ otp: '000000' });
        expect(res.status).toBe(403);
        expect(res.body.code).toBe('reauth_failed');
        expect((await request(app).get('/api/me/data').set(h)).status).toBe(403);
        expect(audit.events.map((e) => e.event)).toEqual(['reauth_failed']);
    });

    it('a code is good once: a second verify with it fails', async () => {
        const { app, token } = setup();
        const { h } = token();
        await request(app).post('/auth/reauth/send-otp').set(h).send({});
        expect((await request(app).post('/auth/reauth/verify-otp').set(h).send({ otp: DEMO_CODE })).status).toBe(200);
        expect((await request(app).post('/auth/reauth/verify-otp').set(h).send({ otp: DEMO_CODE })).status).toBe(403);
    });

    it('needs a live session and a 6-digit code', async () => {
        const { app, token } = setup();
        expect((await request(app).post('/auth/reauth/send-otp').send({})).status).toBe(401);
        expect((await request(app).post('/auth/reauth/verify-otp').send({ otp: DEMO_CODE })).status).toBe(401);
        const { h } = token();
        expect((await request(app).post('/auth/reauth/verify-otp').set(h).send({ otp: '12' })).status).toBe(400);
        expect((await request(app).post('/auth/reauth/verify-otp').set(h).send({ otp: DEMO_CODE, phoneNumber: DEMO_PHONE })).status).toBe(400);
    });

    it('a signed-out session cannot be brought back with a code', async () => {
        const { app, token } = setup();
        const { sid, h } = token();
        await request(app).post('/auth/reauth/send-otp').set(h).send({});
        await store.revoke(sid, ALICE, 'sign_out');
        expect((await request(app).post('/auth/reauth/verify-otp').set(h).send({ otp: DEMO_CODE })).status).toBe(401);
        expect(store.rows.get(sid)!.revoked_at).not.toBeNull();
    });
});
