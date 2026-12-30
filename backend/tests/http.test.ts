import request from 'supertest';
import { query } from '../src/db';
import { ALICE, bearer, makeApp } from './helpers';

jest.mock('../src/db', () => ({ query: jest.fn(), pool: { query: jest.fn() } }));
const mockQuery = query as jest.Mock;
beforeEach(() => mockQuery.mockReset());

describe('HTTP hygiene (ADR-0010)', () => {
    const { app } = makeApp();

    it('sets security headers and hides Express', async () => {
        const res = await request(app).get('/api/inputs');
        expect(res.headers['x-content-type-options']).toBe('nosniff');
        expect(res.headers['referrer-policy']).toBe('no-referrer');
        expect(res.headers['x-frame-options']).toBe('DENY');
        expect(res.headers['strict-transport-security']).toBe('max-age=31536000');
        expect(res.headers['x-powered-by']).toBeUndefined();
    });

    it('gives every response a request id, keeping a safe incoming one', async () => {
        const a = await request(app).get('/api/inputs');
        expect(a.headers['x-request-id']).toMatch(/^[0-9a-f-]{36}$/);
        const b = await request(app).get('/api/inputs').set('X-Request-Id', 'trace-123');
        expect(b.headers['x-request-id']).toBe('trace-123');
        const c = await request(app).get('/api/inputs').set('X-Request-Id', 'x'.repeat(65));
        expect(c.headers['x-request-id']).toMatch(/^[0-9a-f-]{36}$/);
        const d = await request(app).get('/api/inputs').set('X-Request-Id', '<script>');
        expect(d.headers['x-request-id']).toMatch(/^[0-9a-f-]{36}$/);
    });

    it('allows the app origin and refuses others (no wildcard)', async () => {
        const ok = await request(app).get('/api/inputs').set('Origin', 'http://localhost:3001');
        expect(ok.headers['access-control-allow-origin']).toBe('http://localhost:3001');
        expect(ok.headers['access-control-allow-credentials']).toBeUndefined();
        const bad = await request(app).get('/api/inputs').set('Origin', 'https://evil.example');
        expect(bad.status).toBe(403);
        expect(bad.headers['access-control-allow-origin']).toBeUndefined();
    });

    it('answers a CORS preflight from the app origin', async () => {
        const res = await request(app).options('/api/listings').set('Origin', 'http://localhost:3001')
            .set('Access-Control-Request-Method', 'POST').set('Access-Control-Request-Headers', 'authorization,content-type');
        expect(res.status).toBe(204);
        expect(res.headers['access-control-allow-origin']).toBe('http://localhost:3001');
    });

    it('caps JSON bodies at 32 KB', async () => {
        const res = await request(app).post('/api/listings').set(bearer(ALICE))
            .send({ crop_type: 'x'.repeat(33 * 1024), quantity_kg: 1, price_per_kg: 1 });
        expect(res.status).toBe(413);
        expect(mockQuery).not.toHaveBeenCalled();
    });

    it('answers 400 to malformed JSON', async () => {
        const res = await request(app).post('/auth/send-otp').set('Content-Type', 'application/json').send('{"phoneNumber":');
        expect(res.status).toBe(400);
        expect(res.body.error).toMatch(/not valid JSON/);
    });

    it.each([
        ['an unknown charset', { 'Content-Type': 'application/json; charset=latin9' }, '{}', 415],
        ['an unknown compression', { 'Content-Type': 'application/json', 'Content-Encoding': 'lzma' }, '{}', 415],
        ['a broken gzip', { 'Content-Type': 'application/json', 'Content-Encoding': 'gzip' }, '{}', 400],
    ])('refuses %s as the caller\'s mistake, not a server error', async (_what, headers, sent, status) => {
        const res = await request(app).post('/auth/send-otp').set(headers).send(sent);
        expect(res.status).toBe(status);
        expect(res.body.error).toBe('The request could not be read.');
    });

    it('refuses a path with a broken %-code', async () => {
        const res = await request(app).post('/api/listings/%E0%A4%A/status').set(bearer(ALICE)).send({ status: 'SOLD' });
        expect(res.status).toBe(400);
        expect(res.body.error).toBe('The address of this request is not valid.');
    });

    it('still answers 500 when a library error only carries a status', async () => {
        mockQuery.mockRejectedValueOnce(Object.assign(new Error('provider said no'), { status: 401 }));
        const err = jest.spyOn(console, 'error').mockImplementation(() => undefined);
        const res = await request(app).get('/api/listings');
        err.mockRestore();
        expect(res.status).toBe(500);
    });

    it('answers unknown routes with JSON 404', async () => {
        const res = await request(app).get('/api/nope');
        expect(res.status).toBe(404);
        expect(res.body).toEqual({ error: 'Not found' });
    });

    it('never sends a stack trace, even outside production', async () => {
        mockQuery.mockRejectedValueOnce(Object.assign(new Error('boom at /srv/app/src/listings.ts:42'), { stack: 'Error: boom\n    at x (/srv/app/src/listings.ts:42:1)' }));
        const err = jest.spyOn(console, 'error').mockImplementation(() => undefined);
        const res = await request(app).get('/api/listings/mine').set(bearer(ALICE));
        err.mockRestore();
        expect(res.status).toBe(500);
        expect(res.body).toEqual({ error: 'Internal server error', requestId: res.headers['x-request-id'] });
    });

    it('answers 401, not 500, when a token outlives its user (farmer_id FK refusal)', async () => {
        mockQuery.mockRejectedValueOnce(Object.assign(new Error('insert or update violates foreign key'),
            { code: '23503', constraint: 'listings_farmer_id_fkey' }));
        const res = await request(app).post('/api/listings').set(bearer(ALICE))
            .send({ crop_type: 'Ragi', quantity_kg: 1, price_per_kg: 1 });
        expect(res.status).toBe(401);
    });

    it('keeps other foreign key failures as 500', async () => {
        mockQuery.mockRejectedValueOnce(Object.assign(new Error('fk'), { code: '23503', constraint: 'transactions_listing_id_fkey' }));
        const err = jest.spyOn(console, 'error').mockImplementation(() => undefined);
        const res = await request(app).post('/api/listings').set(bearer(ALICE))
            .send({ crop_type: 'Ragi', quantity_kg: 1, price_per_kg: 1 });
        err.mockRestore();
        expect(res.status).toBe(500);
    });

    it('limits each IP across the whole API', async () => {
        const limited = makeApp(undefined, { apiLimitMax: 3 }).app;
        const codes = [];
        for (let i = 0; i < 4; i++) codes.push((await request(limited).get('/api/inputs')).status);
        expect(codes).toEqual([200, 200, 200, 429]);
    });

    it('counts an IPv6 subscriber once, whichever of their addresses they use', async () => {
        const limited = makeApp(undefined, { apiLimitMax: 3, trustProxy: 1 }).app;
        const from = async (ip: string) =>
            (await request(limited).get('/api/inputs').set('X-Forwarded-For', ip)).status;
        const codes = [];
        for (let i = 1; i <= 4; i++) codes.push(await from(`2001:db8:1:2::${i}`));
        expect(codes).toEqual([200, 200, 200, 429]);
        expect(await from('2001:db8:1:3::1')).toBe(200); // the next subscriber
        expect(await from('198.51.100.7')).toBe(200);
        expect(await from('::ffff:198.51.100.7')).toBe(200); // the same IPv4 client, written the other way
        expect(await from('198.51.100.7')).toBe(200);
        expect(await from('198.51.100.7')).toBe(429);
    });
});

describe('GET /health', () => {
    it('is 200 with the database up, and names the sign-in mode', async () => {
        mockQuery.mockResolvedValueOnce({ rows: [{ '?column?': 1 }] });
        const res = await request(makeApp().app).get('/health');
        expect(res.status).toBe(200);
        expect(res.body).toEqual({ status: 'OK', db: true, sms: 'demo', demo: true });
    });

    it('is 503 with the database down, so compose and load balancers see it', async () => {
        mockQuery.mockRejectedValueOnce(new Error('ECONNREFUSED'));
        const res = await request(makeApp().app).get('/health');
        expect(res.status).toBe(503);
        expect(res.body.db).toBe(false);
    });
});
