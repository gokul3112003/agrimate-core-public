import http from 'http';
import { AddressInfo } from 'net';
import request from 'supertest';
import { query } from '../src/db';
import { isDatabaseUnavailable } from '../src/dbErrors';
import { format } from '../src/log';
import { Metrics } from '../src/metrics';
import { ALICE, LISTING, bearer, makeApp } from './helpers';

jest.mock('../src/db', () => ({ query: jest.fn(), pool: { query: jest.fn(), end: jest.fn(async () => undefined), totalCount: 3, idleCount: 1, waitingCount: 2 } }));
const mockQuery = query as jest.Mock;
const TOKEN = 'metrics-token-0123456789';
beforeEach(() => { mockQuery.mockReset(); delete process.env.METRICS_TOKEN; });
afterAll(() => { delete process.env.METRICS_TOKEN; });

describe('database outages', () => {
    it.each([
        [{ code: 'ECONNREFUSED' }, true], [{ code: '57P01' }, true], [{ code: '57P03' }, true], [{ code: '08006' }, true], [{ code: '53300' }, true],
        [{ message: 'Connection terminated unexpectedly' }, true], [{ message: 'timeout exceeded when trying to connect' }, true],
        [{ message: 'Query read timeout' }, true],
        [{ code: '23505', message: 'duplicate key' }, false], [{ code: '42P01' }, false], [new Error('bug'), false], [null, false],
    ])('%o -> unavailable: %s', (e, expected) => expect(isDatabaseUnavailable(e)).toBe(expected));

    it('answers 503 with Retry-After and a code, and says nothing about the server', async () => {
        const err = jest.spyOn(console, 'error').mockImplementation(() => undefined);
        mockQuery.mockRejectedValue(Object.assign(new Error('connect ECONNREFUSED 10.0.0.5:5432'), { code: 'ECONNREFUSED' }));
        const res = await request(makeApp().app).get('/api/listings/mine').set(bearer(ALICE));
        expect(res.status).toBe(503);
        expect(res.headers['retry-after']).toBe('5');
        expect(res.body.code).toBe('database_unavailable');
        expect(JSON.stringify(res.body)).not.toMatch(/ECONN|10\.0|5432/);
        err.mockRestore();
    });

    it('a bug is still a 500, not an outage', async () => {
        const err = jest.spyOn(console, 'error').mockImplementation(() => undefined);
        mockQuery.mockRejectedValue(Object.assign(new Error('relation does not exist'), { code: '42P01' }));
        expect((await request(makeApp().app).get('/api/listings/mine').set(bearer(ALICE))).status).toBe(500);
        err.mockRestore();
    });
});

describe('/metrics', () => {
    it('does not exist without a token, with a short one, or with the wrong one', async () => {
        expect((await request(makeApp().app).get('/metrics')).status).toBe(404);
        process.env.METRICS_TOKEN = 'short';
        expect((await request(makeApp().app).get('/metrics').set('Authorization', 'Bearer short')).status).toBe(404);
        process.env.METRICS_TOKEN = TOKEN;
        expect((await request(makeApp().app).get('/metrics')).status).toBe(404);
        expect((await request(makeApp().app).get('/metrics').set('Authorization', 'Bearer nope')).status).toBe(404);
    });

    it('counts by route pattern, never by the real path, and shows the pool', async () => {
        process.env.METRICS_TOKEN = TOKEN;
        const { app } = makeApp();
        mockQuery.mockResolvedValue({ rows: [], rowCount: 0 });
        await request(app).get('/api/listings');
        await request(app).patch(`/api/listings/${LISTING}`).set(bearer(ALICE)).send({ price_per_kg: 3 });
        await request(app).get('/wp-admin/9999900001');
        const res = await request(app).get('/metrics').set('Authorization', `Bearer ${TOKEN}`);
        expect(res.status).toBe(200);
        expect(res.headers['content-type']).toMatch(/text\/plain/);
        expect(res.text).toContain('agrimate_http_requests_total{method="GET",route="/api/listings",status="200"} 1');
        expect(res.text).toContain('route="/api/listings/:id"');
        expect(res.text).toContain('route="unmatched",status="404"');
        expect(res.text).not.toContain(LISTING);
        expect(res.text).not.toContain('9999900001');
        expect(res.text).toContain('agrimate_db_connections{state="waiting"} 2');
    });

    it('histogram buckets are cumulative and end at the count', () => {
        const m = new Metrics();
        [0.004, 0.03, 0.03, 20].forEach((s) => m.observe('GET', '/x', 200, s));
        const t = m.render();
        expect(t).toContain('le="0.01"} 1');
        expect(t).toContain('le="0.05"} 3');
        expect(t).toContain('le="10"} 3');
        expect(t).toContain('le="+Inf"} 4');
    });

    it('health and metrics are not rate limited, other routes are', async () => {
        const { app } = makeApp(undefined, { apiLimitMax: 1 });
        mockQuery.mockResolvedValue({ rows: [] });
        for (let i = 0; i < 4; i += 1) expect((await request(app).get('/health')).status).toBe(200);
        expect((await request(app).get('/api/inputs')).status).toBe(200);
        expect((await request(app).get('/api/inputs')).status).toBe(429);
    });
});

describe('log lines', () => {
    const at = new Date('2026-12-22T10:00:00Z');
    afterEach(() => { delete process.env.LOG_FORMAT; });
    it('json has the fields a log service reads; a quote or newline cannot break the line', () => {
        process.env.LOG_FORMAT = 'json';
        const line = format('ERROR', 'request failed', { path: '/a"b\n{"severity":"INFO"}', status: 500 }, at);
        expect(line).not.toContain('\n');
        expect(JSON.parse(line)).toEqual({ time: '2026-12-22T10:00:00.000Z', severity: 'ERROR', message: 'request failed', path: '/a"b\n{"severity":"INFO"}', status: 500 });
    });
    it('text is for people', () => {
        process.env.LOG_FORMAT = 'text';
        expect(format('INFO', 'request', { status: 200, code: undefined }, at)).toBe('[2026-12-22T10:00:00.000Z] INFO request status=200');
    });
});

describe('shutdown', () => {
    it('SIGTERM lets the request in flight finish, refuses new ones, then exits 0', async () => {
        const quiet = jest.spyOn(console, 'log').mockImplementation(() => undefined);
        // eslint-disable-next-line @typescript-eslint/no-require-imports
        const { stopOnSignal } = require('../src/index');
        const server = http.createServer((_req, res) => { setTimeout(() => res.end('done'), 300); });
        await new Promise<void>((r) => server.listen(0, '127.0.0.1', () => r()));
        const url = `http://127.0.0.1:${(server.address() as AddressInfo).port}/`;
        const exited = new Promise<number>((r) => stopOnSignal(server, r));
        const inFlight = fetch(url).then((r) => r.text());
        await new Promise((r) => setTimeout(r, 100));
        process.emit('SIGTERM', 'SIGTERM');
        await expect(fetch(url)).rejects.toThrow();
        await expect(inFlight).resolves.toBe('done');
        await expect(exited).resolves.toBe(0);
        process.removeAllListeners('SIGINT');
        quiet.mockRestore();
    });
});
