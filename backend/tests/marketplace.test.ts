/**
 * Listings and input orders against a mocked database. These tests check the
 * SQL each route sends (columns from migrations/0001_init.sql, the ownership
 * predicate, the lifecycle guard) and the HTTP answer. tests run against real
 * Postgres too: tests/pg/attack.test.ts (npm run test:pg).
 */
import request from 'supertest';
import { query } from '../src/db';
import { ALICE, BOB, bearer, LISTING, makeApp, ORDER } from './helpers';

jest.mock('../src/db', () => ({ query: jest.fn(), pool: { query: jest.fn() } }));
const mockQuery = query as jest.Mock;
const { app } = makeApp();
const asAlice = bearer(ALICE);
const asBob = bearer(BOB);
const ROW = { listing_id: LISTING, seller_id: ALICE, crop_name: 'Paddy (ADT-43)', quantity_kg: 1200, price_per_kg: 28.5, listing_status: 'ACTIVE' };

beforeEach(() => mockQuery.mockReset());
const calls = () => mockQuery.mock.calls as [string, unknown[]][];

describe('GET /api/listings (public feed)', () => {
    it('reads active listings with the schema column names, newest first, 20 by default', async () => {
        mockQuery.mockResolvedValueOnce({ rows: [ROW] });
        const res = await request(app).get('/api/listings');
        expect(res.status).toBe(200);
        expect(res.body).toEqual({ success: true, listings: [ROW] });
        const [sql, params] = calls()[0];
        expect(sql).toMatch(/JOIN users u ON l\.farmer_id = u\.id/);
        expect(sql).toMatch(/l\.status = 'ACTIVE'/);
        expect(sql).toMatch(/l\.crop_type AS crop_name/);
        expect(sql).toMatch(/l\.desired_price_per_kg::float8 AS price_per_kg/);
        expect(sql).toMatch(/ORDER BY l\.created_at DESC/);
        expect(sql).not.toMatch(/crop_id|user_id|seller_id\s*=/);
        expect(params).toEqual([20]);
    });

    it.each([['0', 1], ['500', 50], ['abc', 20], ['7', 7]])('clamps ?limit=%s to %d', async (limit, used) => {
        mockQuery.mockResolvedValueOnce({ rows: [] });
        await request(app).get(`/api/listings?limit=${limit}`);
        expect(calls()[0][1]).toEqual([used]);
    });

    it('pages back with ?before=<time>', async () => {
        mockQuery.mockResolvedValueOnce({ rows: [] });
        await request(app).get('/api/listings?before=2026-12-01T00:00:00Z');
        const [sql, params] = calls()[0];
        expect(sql).toMatch(/l\.created_at < \$2/);
        expect(params).toEqual([20, new Date('2026-12-01T00:00:00Z')]);
    });

    it.each(['-271821-04-20T00:00:00Z', '-000001-01-01T00:00:00Z', '+275760-09-13T00:00:00Z'])(
        'rejects ?before=%s, which PostgreSQL has no timestamp for or nobody means', async (before) => {
            const res = await request(app).get(`/api/listings?before=${encodeURIComponent(before)}`);
            expect(res.status).toBe(400);
            expect(mockQuery).not.toHaveBeenCalled();
        });

    it('rejects a ?before that is not a date', async () => {
        expect((await request(app).get('/api/listings?before=yesterday')).status).toBe(400);
        expect(mockQuery).not.toHaveBeenCalled();
    });

    it('returns 503, never sample listings, when the database is down', async () => {
        mockQuery.mockRejectedValueOnce(Object.assign(new Error('connect ECONNREFUSED 127.0.0.1:5432'), { code: 'ECONNREFUSED' })); // what pg throws
        const err = jest.spyOn(console, 'error').mockImplementation(() => undefined);
        const res = await request(app).get('/api/listings');
        err.mockRestore();
        expect(res.status).toBe(503);
        expect(res.body).toMatchObject({ code: 'database_unavailable', error: expect.stringMatching(/not available right now/) });
        expect(res.body.listings).toBeUndefined();
    });
});

describe('GET /api/listings/mine', () => {
    it('needs a token', async () => {
        expect((await request(app).get('/api/listings/mine')).status).toBe(401);
    });

    it("lists only the caller's listings, every status", async () => {
        mockQuery.mockResolvedValueOnce({ rows: [ROW] });
        const res = await request(app).get('/api/listings/mine').set(asAlice);
        expect(res.status).toBe(200);
        const [sql, params] = calls()[0];
        expect(sql).toMatch(/WHERE l\.farmer_id = \$1/);
        expect(sql).not.toMatch(/status = 'ACTIVE'/);
        expect(params).toEqual([ALICE]);
    });
});

describe('POST /api/listings', () => {
    const good = { crop_type: 'Paddy (ADT-43)', quantity_kg: 1200, price_per_kg: 28.5 };

    it('needs a token', async () => {
        expect((await request(app).post('/api/listings').send(good)).status).toBe(401);
        expect(mockQuery).not.toHaveBeenCalled();
    });

    it('inserts for the signed-in farmer only, whatever the body says', async () => {
        mockQuery.mockResolvedValueOnce({ rows: [{ id: LISTING }] }).mockResolvedValueOnce({ rows: [ROW] });
        const res = await request(app).post('/api/listings').set(asAlice).send(good);
        expect(res.status).toBe(201);
        expect(res.body).toEqual({ success: true, listing: ROW });
        const [sql, params] = calls()[0];
        expect(sql).toMatch(/INSERT INTO listings \(farmer_id, crop_type, quantity_kg, desired_price_per_kg, available_from_date\)/);
        expect(params).toEqual([ALICE, 'Paddy (ADT-43)', 1200, 28.5]);
    });

    it('trims the crop name', async () => {
        mockQuery.mockResolvedValueOnce({ rows: [{ id: LISTING }] }).mockResolvedValueOnce({ rows: [ROW] });
        await request(app).post('/api/listings').set(asAlice).send({ ...good, crop_type: '  Ragi  ' });
        expect(calls()[0][1]).toEqual([ALICE, 'Ragi', 1200, 28.5]);
    });

    it.each([
        ['missing crop', { quantity_kg: 1, price_per_kg: 1 }, /crop_type/],
        ['blank crop', { ...good, crop_type: '   ' }, /crop_type: is required/],
        ['crop over 100 chars', { ...good, crop_type: 'x'.repeat(101) }, /100 characters/],
        ['zero quantity', { ...good, quantity_kg: 0 }, /quantity_kg: must be more than 0/],
        ['a quantity stored as 0.00', { ...good, quantity_kg: 0.001 }, /quantity_kg: must be at least 0.01 kg/],
        ['a price stored as 0.00', { ...good, price_per_kg: 0.004 }, /price_per_kg: must be at least ₹0.01 per kg/],
        ['a character PostgreSQL cannot hold', { ...good, crop_type: 'Ra\0gi' }, /cannot be stored/],
        ['negative quantity', { ...good, quantity_kg: -5 }, /quantity_kg/],
        ['quantity over 1,000,000 kg', { ...good, quantity_kg: 1_000_001 }, /1,000,000/],
        ['quantity as a string', { ...good, quantity_kg: '1200' }, /quantity_kg/],
        ['zero price', { ...good, price_per_kg: 0 }, /price_per_kg/],
        ['price over ₹100,000/kg', { ...good, price_per_kg: 100_001 }, /100,000/],
        ['someone else as farmer_id (mass assignment)', { ...good, farmer_id: BOB }, /Unrecognized key/],
        ['a status (mass assignment)', { ...good, status: 'SOLD' }, /Unrecognized key/],
        ['the old crop_id alias', { crop_id: 'Paddy', quantity_kg: 1, price_per_kg: 1 }, /crop_type|Unrecognized/],
    ])('rejects %s with 400', async (_n, b, msg) => {
        const res = await request(app).post('/api/listings').set(asAlice).send(b);
        expect(res.status).toBe(400);
        expect(res.body.error).toMatch(msg);
        expect(mockQuery).not.toHaveBeenCalled();
    });

    it('accepts the limits themselves', async () => {
        mockQuery.mockResolvedValue({ rows: [{ id: LISTING }] });
        const res = await request(app).post('/api/listings').set(asAlice)
            .send({ crop_type: 'x'.repeat(100), quantity_kg: 1_000_000, price_per_kg: 100_000 });
        expect(res.status).toBe(201);
    });
});

describe('PATCH /api/listings/:id (edit quantity or price)', () => {
    it('updates only an ACTIVE listing the caller owns, in one statement', async () => {
        mockQuery.mockResolvedValueOnce({ rows: [{ id: LISTING }] }).mockResolvedValueOnce({ rows: [ROW] });
        const res = await request(app).patch(`/api/listings/${LISTING}`).set(asAlice).send({ price_per_kg: 31 });
        expect(res.status).toBe(200);
        const [sql, params] = calls()[0];
        expect(sql).toMatch(/WHERE id = \$1 AND farmer_id = \$2 AND status = ANY\(\$5::listing_status\[\]\)/);
        expect(params).toEqual([LISTING, ALICE, null, 31, ['ACTIVE']]);
    });

    it("answers 404 for someone else's listing, identical to a missing one (no IDOR, no probing)", async () => {
        mockQuery.mockResolvedValue({ rows: [] }); // UPDATE matches nothing; owner lookup finds nothing
        const theirs = await request(app).patch(`/api/listings/${LISTING}`).set(asBob).send({ price_per_kg: 1 });
        const missing = await request(app).patch('/api/listings/99999999-9999-4999-8999-999999999999').set(asBob).send({ price_per_kg: 1 });
        expect(theirs.status).toBe(404);
        expect(theirs.body).toEqual(missing.body);
        for (const [sql, params] of calls()) {
            expect(sql).toMatch(/farmer_id = \$2/);
            expect(params[1]).toBe(BOB);
        }
    });

    it('answers 409 when the caller owns it but it is no longer ACTIVE', async () => {
        mockQuery.mockResolvedValueOnce({ rows: [] }).mockResolvedValueOnce({ rows: [{ status: 'SOLD' }] });
        const res = await request(app).patch(`/api/listings/${LISTING}`).set(asAlice).send({ quantity_kg: 5 });
        expect(res.status).toBe(409);
        expect(res.body.status).toBe('SOLD');
    });

    it('answers 404 for an id that is not a UUID, without querying', async () => {
        const res = await request(app).patch('/api/listings/1%20OR%201=1').set(asAlice).send({ price_per_kg: 1 });
        expect(res.status).toBe(404);
        expect(mockQuery).not.toHaveBeenCalled();
    });

    it.each([[{}], [{ crop_type: 'Ragi' }], [{ status: 'SOLD' }], [{ price_per_kg: -1 }]])('rejects %j with 400', async (b) => {
        const res = await request(app).patch(`/api/listings/${LISTING}`).set(asAlice).send(b);
        expect(res.status).toBe(400);
        expect(mockQuery).not.toHaveBeenCalled();
    });

    it('needs a token', async () => {
        expect((await request(app).patch(`/api/listings/${LISTING}`).send({ price_per_kg: 1 })).status).toBe(401);
    });
});

describe('POST /api/listings/:id/status (lifecycle)', () => {
    it.each([
        ['PENDING_SALE', ['ACTIVE']],
        ['SOLD', ['PENDING_SALE']],
        ['CANCELLED', ['ACTIVE', 'PENDING_SALE']],
    ])('moves to %s only from %j, guarded in SQL', async (to, from) => {
        mockQuery.mockResolvedValueOnce({ rows: [{ id: LISTING }] }).mockResolvedValueOnce({ rows: [{ ...ROW, listing_status: to }] });
        const res = await request(app).post(`/api/listings/${LISTING}/status`).set(asAlice).send({ status: to });
        expect(res.status).toBe(200);
        expect(res.body.listing.listing_status).toBe(to);
        const [sql, params] = calls()[0];
        expect(sql).toMatch(/UPDATE listings SET status = \$3/);
        expect(sql).toMatch(/WHERE id = \$1 AND farmer_id = \$2 AND status = ANY\(\$4::listing_status\[\]\)/);
        expect(params).toEqual([LISTING, ALICE, to, from]);
    });

    it('answers 409 to the loser of two concurrent "sold" requests', async () => {
        // The first request's UPDATE moved the row; the second's matches nothing and sees SOLD.
        mockQuery.mockResolvedValueOnce({ rows: [] }).mockResolvedValueOnce({ rows: [{ status: 'SOLD' }] });
        const res = await request(app).post(`/api/listings/${LISTING}/status`).set(asAlice).send({ status: 'SOLD' });
        expect(res.status).toBe(409);
        expect(res.body.error).toMatch(/SOLD can't become SOLD/);
    });

    it("answers 404 when Bob tries to cancel Alice's listing", async () => {
        mockQuery.mockResolvedValue({ rows: [] });
        const res = await request(app).post(`/api/listings/${LISTING}/status`).set(asBob).send({ status: 'CANCELLED' });
        expect(res.status).toBe(404);
        expect(calls().every(([, p]) => p[1] === BOB)).toBe(true);
    });

    it.each(['ACTIVE', 'DELETED', 'sold', ''])('refuses target status %p with 400', async (status) => {
        const res = await request(app).post(`/api/listings/${LISTING}/status`).set(asAlice).send({ status });
        expect(res.status).toBe(400);
        expect(mockQuery).not.toHaveBeenCalled();
    });

    it('answers 404 for a non-UUID id', async () => {
        expect((await request(app).post('/api/listings/abc/status').set(asAlice).send({ status: 'SOLD' })).status).toBe(404);
    });
});

describe('/api/inputs (sample catalogue, draft orders)', () => {
    it('labels the catalogue as sample data', async () => {
        const res = await request(app).get('/api/inputs');
        expect(res.status).toBe(200);
        expect(res.body.sample).toBe(true);
        expect(res.body.note).toMatch(/no supplier is connected/);
        expect(res.body.inputs).toHaveLength(6);
    });

    it('stores a DRAFT order with the total computed on the server', async () => {
        mockQuery.mockResolvedValueOnce({ rows: [{ id: ORDER, status: 'DRAFT' }] });
        const res = await request(app).post('/api/inputs/order').set(asAlice).send({ input_id: 'i5', quantity: 2 });
        expect(res.status).toBe(201);
        expect(res.body.message).toMatch(/nothing is sent, shipped or charged/);
        expect(res.body.invoice).toEqual({ item: 'Urea 46% N', qty: 2, total: 533 });
        const [sql, params] = calls()[0];
        expect(sql).toMatch(/INSERT INTO orders \(farmer_id, item_type, item_name, quantity, unit, total_cost, status\)/);
        expect(sql).toMatch(/'DRAFT'/);
        expect(params).toEqual([ALICE, 'FERTILISER', 'Urea 46% N', 2, '45kg bag', 533]);
    });

    it('rejects a client-sent total or price instead of trusting it', async () => {
        for (const extra of [{ total: 1 }, { price: 0.01 }, { farmer_id: BOB }]) {
            const res = await request(app).post('/api/inputs/order').set(asAlice).send({ input_id: 'i5', quantity: 2, ...extra });
            expect(res.status).toBe(400);
        }
        expect(mockQuery).not.toHaveBeenCalled();
    });

    it.each([0, 1.5, 1001, -1, 'ten', null])('rejects quantity %p', async (quantity) => {
        const res = await request(app).post('/api/inputs/order').set(asAlice).send({ input_id: 'i1', quantity });
        expect(res.status).toBe(400);
    });

    it('answers 404 for an unknown item', async () => {
        expect((await request(app).post('/api/inputs/order').set(asAlice).send({ input_id: 'i99', quantity: 1 })).status).toBe(404);
    });

    it('needs a token to order', async () => {
        expect((await request(app).post('/api/inputs/order').send({ input_id: 'i1', quantity: 1 })).status).toBe(401);
    });

    it('reports a failed insert as a failure, without internals', async () => {
        mockQuery.mockRejectedValueOnce(new Error('relation "orders" does not exist'));
        const err = jest.spyOn(console, 'error').mockImplementation(() => undefined);
        const res = await request(app).post('/api/inputs/order').set(asAlice).send({ input_id: 'i1', quantity: 1 });
        err.mockRestore();
        expect(res.status).toBe(500);
        expect(res.body).not.toHaveProperty('success');
        expect(JSON.stringify(res.body)).not.toMatch(/relation/);
    });

    it("lists only the caller's orders", async () => {
        mockQuery.mockResolvedValueOnce({ rows: [] });
        const res = await request(app).get('/api/inputs/orders/mine').set(asBob);
        expect(res.status).toBe(200);
        expect(calls()[0][0]).toMatch(/WHERE farmer_id = \$1/);
        expect(calls()[0][1]).toEqual([BOB]);
    });

    it('cancels the caller\'s own DRAFT order in one guarded statement', async () => {
        mockQuery.mockResolvedValueOnce({ rows: [{ id: ORDER, status: 'CANCELLED' }] });
        const res = await request(app).post(`/api/inputs/orders/${ORDER}/cancel`).set(asAlice);
        expect(res.status).toBe(200);
        const [sql, params] = calls()[0];
        expect(sql).toMatch(/WHERE id = \$1 AND farmer_id = \$2 AND status = 'DRAFT'/);
        expect(params).toEqual([ORDER, ALICE]);
    });

    it("answers 404 when Bob cancels Alice's order", async () => {
        mockQuery.mockResolvedValue({ rows: [] });
        const res = await request(app).post(`/api/inputs/orders/${ORDER}/cancel`).set(asBob);
        expect(res.status).toBe(404);
        expect(calls().every(([, p]) => p[1] === BOB)).toBe(true);
    });

    it('answers 409 for an order that is no longer a draft', async () => {
        mockQuery.mockResolvedValueOnce({ rows: [] }).mockResolvedValueOnce({ rows: [{ status: 'CANCELLED' }] });
        expect((await request(app).post(`/api/inputs/orders/${ORDER}/cancel`).set(asAlice)).status).toBe(409);
    });

    it('answers 404 for a non-UUID order id without querying', async () => {
        expect((await request(app).post('/api/inputs/orders/1/cancel').set(asAlice)).status).toBe(404);
        expect(mockQuery).not.toHaveBeenCalled();
    });
});
