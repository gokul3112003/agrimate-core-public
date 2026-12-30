/**
 * QA attack suite against a real Postgres: IDOR, mass assignment, injection,
 * races (double-sell, double-cancel, concurrent OTP guesses), restarts.
 * Everything goes through HTTP, the way a hostile client would.
 */
import request from 'supertest';
import { createApp } from '../../src/app';
import { migrate } from '../../src/migrate';
import { OTP_MAX_ATTEMPTS, OtpService, PgOtpStore } from '../../src/otp';
import { DemoProvider } from '../../src/sms';
import { NOTICE_VERSION } from '../../src/privacy';
import { pool, wipe } from './db';

const ALICE_PHONE = '+919999900001';
const BOB_PHONE = '+919999900002';
const CODE = '246810';
const CONSENT = { noticeVersion: NOTICE_VERSION, adult: true };
let clockNow = new Date();
const clock = () => clockNow;
const provider = new DemoProvider(new Set([ALICE_PHONE, BOB_PHONE]), CODE);
const newApp = () => createApp(new OtpService(new PgOtpStore(), provider, 'pg-test-pepper-0123', clock),
    { apiLimitMax: 100_000, authLimitMax: 100_000, corsOrigins: [] });
let app = newApp();

async function signIn(phoneNumber: string): Promise<{ token: string; userId: string; h: Record<string, string> }> {
    clockNow = new Date(clockNow.getTime() + 31_000); // step past the resend gap
    const s = await request(app).post('/auth/send-otp').send({ ...CONSENT, phoneNumber });
    expect(s.status).toBe(200);
    const v = await request(app).post('/auth/verify-otp').send({ ...CONSENT, phoneNumber, otp: CODE });
    expect(v.status).toBe(200);
    return { token: v.body.token, userId: v.body.user.id, h: { Authorization: `Bearer ${v.body.token}` } };
}

async function newListing(h: Record<string, string>, crop = 'Paddy (ADT-43)') {
    const r = await request(app).post('/api/listings').set(h).send({ crop_type: crop, quantity_kg: 1200, price_per_kg: 28.5 });
    expect(r.status).toBe(201);
    return r.body.listing.listing_id as string;
}

beforeAll(async () => { await wipe(); await migrate(pool, () => undefined); });
afterAll(() => pool.end());

describe('sign-in on Postgres', () => {
    it('creates one verified user, and the same user for every way of typing the number', async () => {
        const a = await signIn(ALICE_PHONE);
        const b = await signIn('99999 00001');
        const c = await signIn('+91-99999-00001');
        expect(new Set([a.userId, b.userId, c.userId]).size).toBe(1);
        const u = await pool.query('SELECT phone_number, is_verified FROM users WHERE id = $1', [a.userId]);
        expect(u.rows[0]).toEqual({ phone_number: ALICE_PHONE, is_verified: true });
    });

    it('keeps the challenge across an API restart (state is in Postgres)', async () => {
        clockNow = new Date(clockNow.getTime() + 31_000);
        await request(app).post('/auth/send-otp').send({ ...CONSENT, phoneNumber: BOB_PHONE });
        app = newApp(); // "restart": new service, new in-process state
        const v = await request(app).post('/auth/verify-otp').send({ ...CONSENT, phoneNumber: BOB_PHONE, otp: CODE });
        expect(v.status).toBe(200);
    });

    it('stores only a hash of the code', async () => {
        const r = await pool.query('SELECT code_hash FROM otp_challenges');
        expect(r.rows.length).toBeGreaterThan(0);
        for (const row of r.rows) {
            expect(row.code_hash).toMatch(/^[0-9a-f]{64}$/);
            expect(row.code_hash).not.toContain(CODE);
        }
    });

    it('brute force: 30 concurrent wrong guesses spend at most 5 tries, and the right code is then dead', async () => {
        clockNow = new Date(clockNow.getTime() + 31_000);
        await request(app).post('/auth/send-otp').send({ ...CONSENT, phoneNumber: ALICE_PHONE });
        const guesses = Array.from({ length: 30 }, (_, i) => String(100000 + i));
        const res = await Promise.all(guesses.map((otp) => request(app).post('/auth/verify-otp').send({ ...CONSENT, phoneNumber: ALICE_PHONE, otp })));
        expect(res.every((r) => r.status === 401)).toBe(true);
        const row = await pool.query(`SELECT attempts, consumed_at FROM otp_challenges WHERE phone_number = $1 ORDER BY created_at DESC LIMIT 1`, [ALICE_PHONE]);
        expect(row.rows[0].attempts).toBeLessThanOrEqual(OTP_MAX_ATTEMPTS);
        expect(row.rows[0].consumed_at).not.toBeNull();
        const late = await request(app).post('/auth/verify-otp').send({ ...CONSENT, phoneNumber: ALICE_PHONE, otp: CODE });
        expect(late.status).toBe(401);
    });

    it('race: the same right code sent 10 times at once signs in exactly once', async () => {
        clockNow = new Date(clockNow.getTime() + 31_000);
        await request(app).post('/auth/send-otp').send({ ...CONSENT, phoneNumber: ALICE_PHONE });
        const res = await Promise.all(Array.from({ length: 10 }, () =>
            request(app).post('/auth/verify-otp').send({ ...CONSENT, phoneNumber: ALICE_PHONE, otp: CODE })));
        expect(res.filter((r) => r.status === 200)).toHaveLength(1);
        expect(res.filter((r) => r.status === 401)).toHaveLength(9);
    });

    it('expires a code after 5 minutes', async () => {
        clockNow = new Date(clockNow.getTime() + 31_000);
        await request(app).post('/auth/send-otp').send({ ...CONSENT, phoneNumber: BOB_PHONE });
        clockNow = new Date(clockNow.getTime() + 5 * 60_000);
        expect((await request(app).post('/auth/verify-otp').send({ ...CONSENT, phoneNumber: BOB_PHONE, otp: CODE })).status).toBe(401);
    });

    it('caps a number at 5 codes per hour, counting rows in Postgres', async () => {
        await pool.query('DELETE FROM otp_challenges');
        const codes = [];
        for (let i = 0; i < 6; i++) {
            clockNow = new Date(clockNow.getTime() + 31_000);
            codes.push((await request(app).post('/auth/send-otp').send({ ...CONSENT, phoneNumber: BOB_PHONE })).status);
        }
        expect(codes).toEqual([200, 200, 200, 200, 200, 429]);
        clockNow = new Date(clockNow.getTime() + 3_600_000);
    });
});

describe('marketplace on Postgres', () => {
    let alice: Awaited<ReturnType<typeof signIn>>;
    let bob: Awaited<ReturnType<typeof signIn>>;
    beforeAll(async () => { alice = await signIn(ALICE_PHONE); bob = await signIn(BOB_PHONE); });

    it("IDOR: Bob can't see, edit, sell or cancel Alice's listing, and gets the same 404 as for a missing one", async () => {
        const id = await newListing(alice.h);
        const missing = '99999999-9999-4999-8999-999999999999';

        const mine = await request(app).get('/api/listings/mine').set(bob.h);
        expect(mine.body.listings.map((l: any) => l.listing_id)).not.toContain(id);

        for (const [method, url, body] of [
            ['patch', `/api/listings/${id}`, { price_per_kg: 1 }],
            ['post', `/api/listings/${id}/status`, { status: 'PENDING_SALE' }],
            ['post', `/api/listings/${id}/status`, { status: 'CANCELLED' }],
        ] as const) {
            const theirs = await (request(app) as any)[method](url).set(bob.h).send(body);
            const none = await (request(app) as any)[method](url.replace(id, missing)).set(bob.h).send(body);
            expect(theirs.status).toBe(404);
            expect(theirs.body).toEqual(none.body);
        }
        const row = await pool.query('SELECT status, desired_price_per_kg::float8 AS p FROM listings WHERE id = $1', [id]);
        expect(row.rows[0]).toEqual({ status: 'ACTIVE', p: 28.5 }); // untouched
    });

    it('mass assignment: a body naming another farmer or a status is refused, nothing written', async () => {
        const before = (await pool.query('SELECT count(*)::int AS n FROM listings')).rows[0].n;
        const r = await request(app).post('/api/listings').set(bob.h)
            .send({ crop_type: 'Ragi', quantity_kg: 1, price_per_kg: 1, farmer_id: alice.userId, status: 'SOLD' });
        expect(r.status).toBe(400);
        expect((await pool.query('SELECT count(*)::int AS n FROM listings')).rows[0].n).toBe(before);
    });

    it('SQL injection in the crop name is stored as text', async () => {
        const evil = "Paddy'); DROP TABLE listings; --";
        const id = await newListing(alice.h, evil);
        const r = await pool.query('SELECT crop_type FROM listings WHERE id = $1', [id]);
        expect(r.rows[0].crop_type).toBe(evil);
        expect((await pool.query("SELECT to_regclass('public.listings') AS t")).rows[0].t).toBe('listings');
    });

    it('walks the whole lifecycle and refuses every illegal move on the real enum', async () => {
        const id = await newListing(alice.h);
        const move = (status: string) => request(app).post(`/api/listings/${id}/status`).set(alice.h).send({ status });
        expect((await move('SOLD')).status).toBe(409);           // ACTIVE -> SOLD skips PENDING_SALE
        expect((await move('PENDING_SALE')).status).toBe(200);
        expect((await request(app).patch(`/api/listings/${id}`).set(alice.h).send({ price_per_kg: 30 })).status).toBe(409);
        expect((await move('PENDING_SALE')).status).toBe(409);
        expect((await move('SOLD')).status).toBe(200);
        expect((await move('CANCELLED')).status).toBe(409);      // SOLD is final
        const feed = await request(app).get('/api/listings?limit=50');
        expect(feed.body.listings.map((l: any) => l.listing_id)).not.toContain(id); // sold leaves the feed
    });

    it('race: 20 concurrent "sold" requests on one listing, exactly one wins', async () => {
        const id = await newListing(alice.h);
        await request(app).post(`/api/listings/${id}/status`).set(alice.h).send({ status: 'PENDING_SALE' });
        const res = await Promise.all(Array.from({ length: 20 }, () =>
            request(app).post(`/api/listings/${id}/status`).set(alice.h).send({ status: 'SOLD' })));
        expect(res.filter((r) => r.status === 200)).toHaveLength(1);
        expect(res.filter((r) => r.status === 409)).toHaveLength(19);
    });

    it('race: "sold" and "cancelled" at once, exactly one wins and the row agrees', async () => {
        const id = await newListing(alice.h);
        await request(app).post(`/api/listings/${id}/status`).set(alice.h).send({ status: 'PENDING_SALE' });
        const res = await Promise.all(['SOLD', 'CANCELLED', 'SOLD', 'CANCELLED'].map((status) =>
            request(app).post(`/api/listings/${id}/status`).set(alice.h).send({ status })));
        const winners = res.filter((r) => r.status === 200);
        expect(winners).toHaveLength(1);
        const row = await pool.query('SELECT status FROM listings WHERE id = $1', [id]);
        expect(row.rows[0].status).toBe(winners[0].body.listing.listing_status);
    });

    it('edits quantity and price of an ACTIVE listing, and keeps the other field', async () => {
        const id = await newListing(alice.h);
        const r = await request(app).patch(`/api/listings/${id}`).set(alice.h).send({ quantity_kg: 900 });
        expect(r.status).toBe(200);
        expect(r.body.listing).toMatchObject({ quantity_kg: 900, price_per_kg: 28.5 });
    });

    it('the database refuses a non-positive quantity even if the API were bypassed', async () => {
        await expect(pool.query(
            `INSERT INTO listings (farmer_id, crop_type, quantity_kg, desired_price_per_kg, available_from_date)
             VALUES ($1, 'x', 0, 1, CURRENT_DATE)`, [alice.userId])).rejects.toThrow(/listings_quantity_positive/);
    });

    it('pages the public feed with ?before', async () => {
        const all = (await request(app).get('/api/listings?limit=50')).body.listings;
        expect(all.length).toBeGreaterThanOrEqual(3);
        const page = (await request(app).get(`/api/listings?limit=2&before=${encodeURIComponent(all[0].created_at)}`)).body.listings;
        expect(page.map((l: any) => l.listing_id)).toEqual(all.slice(1, 3).map((l: any) => l.listing_id));
    });
});

describe('input orders on Postgres', () => {
    let alice: Awaited<ReturnType<typeof signIn>>;
    let bob: Awaited<ReturnType<typeof signIn>>;
    beforeAll(async () => { alice = await signIn(ALICE_PHONE); bob = await signIn(BOB_PHONE); });

    it('stores the server-computed total, as a DRAFT', async () => {
        const r = await request(app).post('/api/inputs/order').set(alice.h).send({ input_id: 'i5', quantity: 3 });
        expect(r.status).toBe(201);
        const row = await pool.query('SELECT status, total_cost::float8 AS t, farmer_id FROM orders WHERE id = $1', [r.body.order.id]);
        expect(row.rows[0]).toEqual({ status: 'DRAFT', t: 799.5, farmer_id: alice.userId });
    });

    it("IDOR: Bob can't list or cancel Alice's order", async () => {
        const r = await request(app).post('/api/inputs/order').set(alice.h).send({ input_id: 'i1', quantity: 1 });
        const id = r.body.order.id;
        expect((await request(app).get('/api/inputs/orders/mine').set(bob.h)).body.orders.map((o: any) => o.id)).not.toContain(id);
        expect((await request(app).post(`/api/inputs/orders/${id}/cancel`).set(bob.h)).status).toBe(404);
        expect((await pool.query('SELECT status FROM orders WHERE id = $1', [id])).rows[0].status).toBe('DRAFT');
    });

    it('race: 15 concurrent cancels of one draft, exactly one succeeds', async () => {
        const r = await request(app).post('/api/inputs/order').set(alice.h).send({ input_id: 'i2', quantity: 2 });
        const res = await Promise.all(Array.from({ length: 15 }, () =>
            request(app).post(`/api/inputs/orders/${r.body.order.id}/cancel`).set(alice.h)));
        expect(res.filter((x) => x.status === 200)).toHaveLength(1);
        expect(res.filter((x) => x.status === 409)).toHaveLength(14);
    });

    it('a deleted user\'s token stops working', async () => {
        const carol = await (async () => {
            const phone = '+919999900003';
            const p2 = new DemoProvider(new Set([phone]), CODE);
            const a2 = createApp(new OtpService(new PgOtpStore(), p2, 'pg-test-pepper-0123', clock), { corsOrigins: [] });
            clockNow = new Date(clockNow.getTime() + 31_000);
            await request(a2).post('/auth/send-otp').send({ ...CONSENT, phoneNumber: phone });
            const v = await request(a2).post('/auth/verify-otp').send({ ...CONSENT, phoneNumber: phone, otp: CODE });
            return v.body;
        })();
        await pool.query('DELETE FROM users WHERE id = $1', [carol.user.id]);
        const me = await request(app).get('/auth/me').set({ Authorization: `Bearer ${carol.token}` });
        expect(me.status).toBe(401);
        // A token for a deleted user can't create rows either: the FK refuses it, answered as 401, not 500.
        const auth = { Authorization: `Bearer ${carol.token}` };
        const l = await request(app).post('/api/listings').set(auth)
            .send({ crop_type: 'Ragi', quantity_kg: 1, price_per_kg: 1 });
        expect(l.status).toBe(401);
        const o = await request(app).post('/api/inputs/order').set(auth).send({ input_id: 'i1', quantity: 1 });
        expect(o.status).toBe(401);
    });
});
