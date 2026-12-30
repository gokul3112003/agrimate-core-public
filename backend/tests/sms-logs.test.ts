/**
 * End to end through the real router with the real Msg91Provider talking to a fake MSG91:
 * whatever the gateway does, the OTP code, the full phone number and the auth key must not appear in any
 * log line (console.log/info/warn/error, which is what Cloud Run keeps) or in any answer to the farmer.
 */
import http from 'http';
import { AddressInfo } from 'net';
import request from 'supertest';
import { Msg91Provider } from '../src/sms';
import { CONSENT, makeApp } from './helpers';

const PHONE = '+919876543210';
const KEY = 'SECRET-AUTHKEY-abc123XYZ';
let server: http.Server;
let base: string;
let lastOtp = '';
let mode: 'ok' | '500' | 'hang' | 'garbage' | 'error200' | 'refuse401' = 'ok';
const lines: string[] = [];
const spies: jest.SpyInstance[] = [];
const prevEnv = process.env.NODE_ENV;

beforeAll(async () => {
    server = http.createServer((req, res) => {
        lastOtp = new URL(req.url ?? '', 'http://x').searchParams.get('otp') ?? '';
        const mob = new URL(req.url ?? '', 'http://x').searchParams.get('mobile') ?? '';
        req.resume();
        if (mode === 'hang') return;
        if (mode === '500') { res.writeHead(500); return res.end(`boom for ${mob} code ${lastOtp} ${KEY}`); }
        if (mode === 'garbage') return res.end(`<html>${mob} ${lastOtp}</html>`);
        if (mode === 'error200') return res.end(JSON.stringify({ type: 'error', message: `Invalid mobile ${mob}, otp ${lastOtp}, key ${KEY}` }));
        if (mode === 'refuse401') { res.writeHead(401); return res.end(JSON.stringify({ type: 'error', message: `Invalid authkey ${KEY}` })); }
        res.end(JSON.stringify({ type: 'success', request_id: 'abcdef123456' }));
    });
    await new Promise<void>((r) => server.listen(0, '127.0.0.1', r));
    base = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
});
afterAll(() => new Promise<void>((r) => { server.closeAllConnections?.(); server.close(() => r()); }));
beforeEach(() => {
    lines.length = 0;
    process.env.NODE_ENV = 'development'; // lets the request logger print, as it does in production
    for (const m of ['log', 'info', 'warn', 'error', 'debug'] as const) {
        spies.push(jest.spyOn(console, m).mockImplementation((...a: unknown[]) => { lines.push(a.map(String).join(' ')); }));
    }
});
afterEach(() => { spies.splice(0).forEach((s) => s.mockRestore()); process.env.NODE_ENV = prevEnv; });

const fresh = () => makeApp(new Msg91Provider(KEY, 'TPL1', { baseUrl: base, timeoutMs: 400, retryDelayMs: 1 }));
const send = (app: ReturnType<typeof fresh>['app']) => request(app).post('/auth/send-otp').send({ ...CONSENT, phoneNumber: '98765 43210' });

function expectNoSecrets(texts: string[]) {
    const all = texts.join('\n');
    for (const bad of [KEY, '9876543210', '919876543210', '+919876543210']) expect(all).not.toContain(bad);
    if (lastOtp) expect(all).not.toContain(lastOtp);
}

describe('no secret reaches a log or an answer', () => {
    it('on a good send', async () => {
        const { app, store } = fresh();
        const res = await send(app);
        expect(res.status).toBe(200);
        await new Promise((r) => setTimeout(r, 20)); // the request logger writes on 'finish'
        expect(res.body).toMatchObject({ delivered: true, demo: false });
        expect(lastOtp).toMatch(/^\d{6}$/);
        expectNoSecrets([...lines, JSON.stringify(res.body), JSON.stringify(res.headers)]);
        expect(JSON.stringify(store.rows)).not.toContain(lastOtp); // only the hash is stored
        expect(lines.some((l) => /method=POST path=\/auth\/send-otp status=200/.test(l))).toBe(true); // the request log did run
    });

    it.each(['500', 'garbage', 'error200', 'refuse401', 'hang'] as const)('when MSG91 misbehaves (%s)', async (m) => {
        mode = m;
        try {
            const { app } = fresh();
            const res = await send(app);
            expect(res.status).toBe(502);
            expect(res.body.code).toMatch(/^sms_(failed|unconfirmed)$/);
            expectNoSecrets([...lines, JSON.stringify(res.body), JSON.stringify(res.headers)]);
            // the operator still gets something to act on
            expect(lines.some((l) => /\[SMS\] send failed provider=msg91 kind=/.test(l))).toBe(true);
        } finally { mode = 'ok'; }
    });
});

describe('what the farmer is told, and what happens to the code', () => {
    it('a refused send (not_sent): the code is void, nothing counts against the number, a retry works at once', async () => {
        mode = 'error200';
        const { app, store } = fresh();
        const res = await send(app);
        expect(res.status).toBe(502);
        expect(res.body).toMatchObject({ code: 'sms_failed', error: 'The SMS could not be sent. Try again in a minute.' });
        expect(store.rows).toHaveLength(0);
        mode = 'ok';
        expect((await send(app)).status).toBe(200); // no 30-second wait: the failed one never counted
    });

    it('an unconfirmed send (timeout or 5xx): the code stays valid and counted, and the farmer is told to wait 30 s', async () => {
        for (const m of ['hang', '500'] as const) {
            mode = m;
            const { app, store } = fresh();
            const res = await send(app);
            expect(res.status).toBe(502);
            expect(res.body.code).toBe('sms_unconfirmed');
            expect(res.headers['retry-after']).toBe('30');
            expect(store.rows).toHaveLength(1);        // the SMS may arrive, so its code must still work
            expect(store.rows[0].consumedAt).toBeNull();
            expect((await send(app)).status).toBe(429); // and it counts against the resend gap
        }
        mode = 'ok';
    });

    it('a misconfigured gateway (401) looks like any other failed send to the farmer: no key, no vendor text', async () => {
        mode = 'refuse401';
        const { app } = fresh();
        const res = await send(app);
        expect(res.status).toBe(502);
        expect(JSON.stringify(res.body)).not.toMatch(/authkey|msg91|template/i);
        mode = 'ok';
    });
});
