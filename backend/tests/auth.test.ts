import request from 'supertest';
import jwt from 'jsonwebtoken';
import { query } from '../src/db';
import { JWT_SECRET } from '../src/config';
import { ALICE, BOB, bearer, CONSENT, DEMO_CODE, DEMO_PHONE, makeApp, SESSIONS } from './helpers';
import { NOTICE_VERSION } from '../src/privacy';
import { MemorySessionStore, SessionStore } from '../src/sessions';

jest.mock('../src/db', () => ({ query: jest.fn(), pool: { query: jest.fn() } }));
const mockQuery = query as jest.Mock;

const USER = { id: ALICE, phone_number: DEMO_PHONE, role: 'FARMER', full_name: null, preferred_language: 'en', is_verified: true };

beforeEach(() => {
    mockQuery.mockReset();
    mockQuery.mockImplementation(async (sql: string) => (/INSERT INTO users/.test(sql) ? { rows: [USER] } : { rows: [] }));
});

describe('GET /auth/config', () => {
    it('tells the sign-in screen it is a demo, with the demo number and code', async () => {
        const res = await request(makeApp().app).get('/auth/config');
        expect(res.status).toBe(200);
        expect(res.body).toEqual({ provider: 'demo', demo: true, smsConfigured: true, demoNumbers: ['9999900001'], demoCode: DEMO_CODE,
            privacy: { noticeVersion: NOTICE_VERSION, contact: { email: null, officer: null, address: null } },
            session: { maxDays: 7, idleHours: 72, reauthMinutes: 10 } });
        expect(res.headers['cache-control']).toBe('no-store');
    });

    it('says SMS is not configured when there is no provider', async () => {
        const res = await request(makeApp(null).app).get('/auth/config');
        expect(res.body).toMatchObject({ provider: null, demo: false, smsConfigured: false });
        expect(res.body).not.toHaveProperty('demoCode');
    });
});

describe('POST /auth/send-otp', () => {
    it('accepts a demo number typed the way people type it, and says no SMS was sent', async () => {
        const res = await request(makeApp().app).post('/auth/send-otp').send({ ...CONSENT, phoneNumber: '99999 00001' });
        expect(res.status).toBe(200);
        expect(res.body).toMatchObject({ delivered: false, demo: true, expiresInSeconds: 300, resendAfterSeconds: 30 });
        expect(res.body.message).toMatch(/no SMS sent/);
    });

    it('refuses a number that is not on the demo list with 403', async () => {
        const res = await request(makeApp().app).post('/auth/send-otp').send({ ...CONSENT, phoneNumber: '9876543210' });
        expect(res.status).toBe(403);
        expect(res.body).toMatchObject({ code: 'not_a_demo_number', demo: true });
    });

    it.each([{}, { phoneNumber: '12345' }, { phoneNumber: '+14155550100' }, { phoneNumber: null }])(
        'rejects %j with 400 and a clear message', async (b) => {
            const res = await request(makeApp().app).post('/auth/send-otp').send(b);
            expect(res.status).toBe(400);
            expect(res.body.error).toMatch(/phoneNumber/);
        });

    it('rejects unknown fields', async () => {
        const res = await request(makeApp().app).post('/auth/send-otp').send({ ...CONSENT, phoneNumber: '9999900001', role: 'ADMIN' });
        expect(res.status).toBe(400);
        expect(res.body.error).toMatch(/Unrecognized key/);
    });

    it('answers 429 with Retry-After when a code is asked for again within 30 s', async () => {
        const { app } = makeApp();
        await request(app).post('/auth/send-otp').send({ ...CONSENT, phoneNumber: DEMO_PHONE });
        const res = await request(app).post('/auth/send-otp').send({ ...CONSENT, phoneNumber: DEMO_PHONE });
        expect(res.status).toBe(429);
        expect(res.body.code).toBe('resend_too_soon');
        expect(Number(res.headers['retry-after'])).toBeGreaterThan(0);
    });

    it('answers 503 when SMS is not configured, instead of claiming a code was sent', async () => {
        const res = await request(makeApp(null).app).post('/auth/send-otp').send({ ...CONSENT, phoneNumber: DEMO_PHONE });
        expect(res.status).toBe(503);
        expect(res.body.code).toBe('sms_not_configured');
    });

    it('limits each IP to 10 sign-in requests per 15 minutes', async () => {
        const { app } = makeApp(undefined, { authLimitMax: 10 });
        const codes: number[] = [];
        for (let i = 0; i < 11; i++) {
            codes.push((await request(app).post('/auth/verify-otp').send({ ...CONSENT, phoneNumber: DEMO_PHONE, otp: '000000' })).status);
        }
        expect(codes.slice(0, 10).every((c) => c === 401)).toBe(true);
        expect(codes[10]).toBe(429);
    });
});

describe('POST /auth/verify-otp', () => {
    async function signIn(app: ReturnType<typeof makeApp>["app"], otp: string | number = DEMO_CODE) {
        await request(app).post('/auth/send-otp').send({ ...CONSENT, phoneNumber: DEMO_PHONE });
        return request(app).post('/auth/verify-otp').send({ ...CONSENT, phoneNumber: DEMO_PHONE, otp });
    }

    it('signs in with the demo code: verified user upserted, 7-day HS256 token', async () => {
        const res = await signIn(makeApp().app);
        expect(res.status).toBe(200);
        expect(res.body).toMatchObject({ message: 'Signed in', user: USER, demo: true });

        const decoded = jwt.verify(res.body.token, JWT_SECRET, { algorithms: ['HS256'] }) as jwt.JwtPayload;
        expect(decoded).toMatchObject({ userId: ALICE, role: 'FARMER' });
        expect(decoded.sid).toMatch(/^[0-9a-f-]{36}$/);
        expect(decoded).not.toHaveProperty('phoneNumber'); // the token is readable by anyone holding it
        expect(decoded.exp! - decoded.iat!).toBe(7 * 24 * 3600);

        const [sql, params] = mockQuery.mock.calls.find(([s]) => /INSERT INTO users/.test(s))!;
        expect(sql).toMatch(/ON CONFLICT \(phone_number\) DO UPDATE SET is_verified = TRUE/);
        expect(params).toEqual([DEMO_PHONE]);
    });

    it('accepts the code as a number too', async () => {
        expect((await signIn(makeApp().app, Number(DEMO_CODE))).status).toBe(200);
    });

    it('rejects a wrong code with 401 and touches no user row', async () => {
        const res = await signIn(makeApp().app, '135790');
        expect(res.status).toBe(401);
        expect(mockQuery).not.toHaveBeenCalled();
    });

    it('rejects the right code when none was asked for', async () => {
        const res = await request(makeApp().app).post('/auth/verify-otp').send({ ...CONSENT, phoneNumber: DEMO_PHONE, otp: DEMO_CODE });
        expect(res.status).toBe(401);
    });

    it('rejects a code that is not 6 digits with 400', async () => {
        const res = await request(makeApp().app).post('/auth/verify-otp').send({ ...CONSENT, phoneNumber: DEMO_PHONE, otp: '12' });
        expect(res.status).toBe(400);
        expect(res.body.error).toMatch(/6 digits/);
    });

    it('returns 500 without a stack trace if the user upsert fails', async () => {
        mockQuery.mockRejectedValue(new Error('relation "users" does not exist'));
        const err = jest.spyOn(console, 'error').mockImplementation(() => undefined);
        const res = await signIn(makeApp().app);
        err.mockRestore();
        expect(res.status).toBe(500);
        expect(JSON.stringify(res.body)).not.toMatch(/relation|at Object|\.ts:/);
        expect(res.body.requestId).toEqual(res.headers['x-request-id']);
    });
});

describe('GET /auth/me', () => {
    it('returns the signed-in user', async () => {
        mockQuery.mockResolvedValueOnce({ rows: [USER] });
        const res = await request(makeApp().app).get('/auth/me').set(bearer(ALICE));
        expect(res.status).toBe(200);
        expect(res.body.user).toEqual(USER);
        expect(mockQuery.mock.calls[0][1]).toEqual([ALICE]);
    });

    it('answers 401 for a deleted account', async () => {
        mockQuery.mockResolvedValueOnce({ rows: [] });
        expect((await request(makeApp().app).get('/auth/me').set(bearer(ALICE))).status).toBe(401);
    });

    it.each([
        ['no header', {}],
        ['not Bearer', { Authorization: 'Basic abc' }],
        ['garbage token', { Authorization: 'Bearer not.a.jwt' }],
        ['expired token', bearer(ALICE, { expiresIn: -10 })],
        ['wrong secret (the old hard-coded one)', bearer(ALICE, {}, 'super-secret-key-change-me-in-production')],
    ])('answers 401 with %s', async (_name, headers) => {
        const res = await request(makeApp().app).get('/auth/me').set(headers as Record<string, string>);
        expect(res.status).toBe(401);
        expect(mockQuery).not.toHaveBeenCalled();
    });

    it('refuses an unsigned token (alg "none")', async () => {
        const none = jwt.sign({ userId: ALICE }, '', { algorithm: 'none' });
        const res = await request(makeApp().app).get('/auth/me').set({ Authorization: `Bearer ${none}` });
        expect(res.status).toBe(401);
    });

    it('refuses a token with no userId', async () => {
        const t = jwt.sign({ role: 'ADMIN' }, JWT_SECRET);
        const res = await request(makeApp().app).get('/auth/me').set({ Authorization: `Bearer ${t}` });
        expect(res.status).toBe(401);
    });
});

describe('consent before the phone number is used (DPDP Act s.6, s.9)', () => {
    it.each([
        ['no consent fields', { phoneNumber: DEMO_PHONE }, /noticeVersion/],
        ['an old notice version', { ...CONSENT, noticeVersion: '2025-01-01', phoneNumber: DEMO_PHONE }, /current privacy notice/],
        ['adult: false', { ...CONSENT, adult: false, phoneNumber: DEMO_PHONE }, /18 or older/],
        ['adult: "yes" (only true counts)', { ...CONSENT, adult: 'yes', phoneNumber: DEMO_PHONE }, /18 or older/],
    ])('send-otp refuses %s with 400 and sends nothing', async (_n, b, msg) => {
        const { app, store } = makeApp();
        const res = await request(app).post('/auth/send-otp').send(b);
        expect(res.status).toBe(400);
        expect(res.body.error).toMatch(msg);
        expect(store.rows).toHaveLength(0);
    });

    it('verify-otp refuses a missing consent before checking the code', async () => {
        const { app } = makeApp();
        await request(app).post('/auth/send-otp').send({ ...CONSENT, phoneNumber: DEMO_PHONE });
        const res = await request(app).post('/auth/verify-otp').send({ phoneNumber: DEMO_PHONE, otp: DEMO_CODE });
        expect(res.status).toBe(400);
        // the code was not spent: it still signs in once consent is sent
        const ok = await request(app).post('/auth/verify-otp').send({ ...CONSENT, phoneNumber: DEMO_PHONE, otp: DEMO_CODE });
        expect(ok.status).toBe(200);
    });

    it('records the accepted notice version for the user, once per version', async () => {
        const { app, audit } = makeApp();
        await request(app).post('/auth/send-otp').send({ ...CONSENT, phoneNumber: DEMO_PHONE });
        await request(app).post('/auth/verify-otp').send({ ...CONSENT, phoneNumber: DEMO_PHONE, otp: DEMO_CODE });
        const [sql, params] = mockQuery.mock.calls.find(([s]) => /INSERT INTO consents/.test(s))!;
        expect(sql).toMatch(/ON CONFLICT \(user_id, notice_version\) DO NOTHING/);
        expect(params).toEqual([ALICE, NOTICE_VERSION]);
        // the mock returns no row for the consent insert = already recorded, so no consent_given event
        expect(audit.events.map((e) => e.event)).toEqual(['sign_in']);
    });
});

describe('server-side sessions (ASVS 5.0 V7)', () => {
    // The OTP clock steps 31 s per sign-in so a second sign-in isn't refused as "resend too soon".
    let otpNow = Date.now();
    const otpApp = () => makeApp(undefined, {}, () => new Date(otpNow));
    async function signIn(app: ReturnType<typeof makeApp>['app']) {
        otpNow += 31_000;
        await request(app).post('/auth/send-otp').send({ ...CONSENT, phoneNumber: DEMO_PHONE });
        const r = await request(app).post('/auth/verify-otp').send({ ...CONSENT, phoneNumber: DEMO_PHONE, otp: DEMO_CODE });
        expect(r.status).toBe(200);
        return { Authorization: `Bearer ${r.body.token}` };
    }
    const me = (app: ReturnType<typeof makeApp>['app'], h: Record<string, string>) => {
        mockQuery.mockImplementationOnce(async () => ({ rows: [USER] }));
        return request(app).get('/auth/me').set(h);
    };

    it('every sign-in gets a new session, and the audit log records it without the phone number', async () => {
        const { app, audit } = makeApp();
        const a = await signIn(app);
        const sidA = (jwt.decode(a.Authorization.slice(7)) as jwt.JwtPayload).sid;
        expect(SESSIONS.rows.get(sidA)).toMatchObject({ user_id: ALICE, revoked_at: null });
        const signInEvent = audit.events.find((e) => e.event === 'sign_in')!;
        expect(signInEvent).toMatchObject({ userId: ALICE, sessionId: sidA });
        expect(JSON.stringify(audit.events)).not.toContain('99999');
    });

    it('a failed code is logged with a phone pseudonym, not the number', async () => {
        const { app, audit } = makeApp();
        await request(app).post('/auth/send-otp').send({ ...CONSENT, phoneNumber: DEMO_PHONE });
        await request(app).post('/auth/verify-otp').send({ ...CONSENT, phoneNumber: DEMO_PHONE, otp: '000000' });
        const e = audit.events.find((x) => x.event === 'sign_in_failed')!;
        expect(e.detail!.phoneRef).toMatch(/^[0-9a-f]{16}$/);
        expect(JSON.stringify(e)).not.toContain('9999900001');
    });

    it('sign-out ends this device only: its token answers 401 at once, the other device keeps working', async () => {
        const { app, audit } = otpApp();
        const phone1 = await signIn(app);
        const phone2 = await signIn(app);
        const out = await request(app).post('/auth/sign-out').set(phone1);
        expect(out.status).toBe(200);
        const after = await request(app).get('/auth/me').set(phone1);
        expect(after.status).toBe(401);
        expect(after.body.code).toBe('session_revoked');
        expect((await me(app, phone2)).status).toBe(200);
        expect(audit.events.map((e) => e.event)).toContain('sign_out');
    });

    it('sign-out-all ends every device of this user and no one else\'s', async () => {
        const { app } = otpApp();
        const phone1 = await signIn(app);
        const phone2 = await signIn(app);
        const bob = bearer(BOB);
        const out = await request(app).post('/auth/sign-out-all').set(phone2);
        expect(out.status).toBe(200);
        expect(out.body.signedOut).toBeGreaterThanOrEqual(2);
        expect((await request(app).get('/auth/me').set(phone1)).status).toBe(401);
        expect((await request(app).get('/auth/me').set(phone2)).status).toBe(401);
        expect((await me(app, bob)).status).toBe(200);
    });

    it('refuses a correctly signed token that has no session id (issued before sessions existed)', async () => {
        const res = await request(makeApp().app).get('/auth/me').set(bearer(ALICE, {}, undefined, null));
        expect(res.status).toBe(401);
        expect(mockQuery).not.toHaveBeenCalled();
    });

    it('refuses a session id that belongs to another user', async () => {
        const bobsSid = SESSIONS.add(BOB);
        const res = await request(makeApp().app).get('/auth/me').set(bearer(ALICE, {}, undefined, bobsSid));
        expect(res.status).toBe(401);
        expect(res.body.code).toBe('session_unknown');
    });

    describe('timeouts, on a clock the test moves', () => {
        let now = new Date('2026-12-08T00:00:00Z');
        const clock = () => now;
        const hours = (h: number) => { now = new Date(now.getTime() + h * 3600_000); };
        let store: MemorySessionStore;
        beforeEach(() => { now = new Date('2026-12-08T00:00:00Z'); store = new MemorySessionStore(clock); });
        const app = () => makeApp(undefined, { sessions: store }).app;
        const token = () => {
            const sid = store.add(ALICE);
            return { Authorization: `Bearer ${jwt.sign({ userId: ALICE, role: 'FARMER', sid }, JWT_SECRET, { expiresIn: '30d' })}` };
        };

        it('each use restarts the 72-hour idle limit', async () => {
            const h = token();
            hours(71);
            expect((await me(app(), h)).status).toBe(200);
            hours(71); // 142 h since sign-in, but used 71 h ago
            expect((await me(app(), h)).status).toBe(200);
        });

        it('signs out after 72 hours without use (ASVS 7.3.1)', async () => {
            const h = token();
            hours(72);
            const res = await request(app()).get('/auth/me').set(h);
            expect(res.status).toBe(401);
            expect(res.body.code).toBe('session_idle');
        });

        it('ends after 7 days even when used every day (ASVS 7.3.2)', async () => {
            const h = token();
            for (let d = 0; d < 6; d++) { hours(24); expect((await me(app(), h)).status).toBe(200); }
            hours(24);
            const res = await request(app()).get('/auth/me').set(h);
            expect(res.status).toBe(401);
            expect(res.body.code).toBe('session_expired');
        });

        it('keeps at most 10 live sessions: the 11th sign-in ends the oldest (ASVS 7.1.2)', async () => {
            const first = token();
            for (let i = 0; i < 10; i++) { hours(0.01); token(); }
            expect((await request(app()).get('/auth/me').set(first)).body.code).toBe('session_revoked');
            expect(await store.listLive(ALICE)).toHaveLength(10);
        });
    });

    it('answers 500, not a sign-out, when the session store is unreachable', async () => {
        const broken: SessionStore = { ...SESSIONS, check: async () => { throw new Error('ECONNREFUSED'); } } as unknown as SessionStore;
        const err = jest.spyOn(console, 'error').mockImplementation(() => undefined);
        const res = await request(makeApp(undefined, { sessions: broken }).app).get('/auth/me').set(bearer(ALICE));
        err.mockRestore();
        expect(res.status).toBe(500);
    });
});
