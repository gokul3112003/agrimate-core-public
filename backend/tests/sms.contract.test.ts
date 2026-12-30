/**
 * Contract tests for Msg91Provider against a fake MSG91 on a local HTTP port: real sockets, real
 * fetch, no key, no internet. The shapes come from MSG91's own OpenAPI file for SendOTP
 * (https://docs.msg91.com/otp/sendotp.openapi.yml, read 21 Dec 2026).
 */
import http from 'http';
import { AddressInfo } from 'net';
import { Msg91Provider, SmsSendError } from '../src/sms';

type Seen = { method?: string; url: string; headers: http.IncomingHttpHeaders; body: string };
type Handler = (req: http.IncomingMessage, res: http.ServerResponse, seen: Seen) => void;

const PHONE = '+919876543210';
const CODE = '493027';
const KEY = 'SECRET-AUTHKEY-abc123XYZ';

let server: http.Server;
let base: string;
let seen: Seen[] = [];
let handler: Handler = (_q, res) => res.end('{}');

beforeAll(async () => {
    server = http.createServer((req, res) => {
        const chunks: Buffer[] = [];
        req.on('data', (c) => chunks.push(c));
        req.on('end', () => {
            const s: Seen = { method: req.method, url: req.url ?? '', headers: req.headers, body: Buffer.concat(chunks).toString() };
            seen.push(s);
            handler(req, res, s);
        });
    });
    await new Promise<void>((r) => server.listen(0, '127.0.0.1', r));
    base = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
});
afterAll(() => new Promise<void>((r) => { server.closeAllConnections?.(); server.close(() => r()); }));
beforeEach(() => { seen = []; handler = (_q, res) => res.end('{}'); });

const json = (status: number, body: unknown): Handler => (_q, res) => {
    res.writeHead(status, { 'content-type': 'application/json' });
    res.end(typeof body === 'string' ? body : JSON.stringify(body));
};
const provider = (o: ConstructorParameters<typeof Msg91Provider>[2] = {}) =>
    new Msg91Provider(KEY, 'TPL64f0c0ffee', { baseUrl: base, timeoutMs: 1500, retryDelayMs: 5, ...o });
const failure = async (p: Msg91Provider): Promise<SmsSendError> => {
    const e = await p.send(PHONE, CODE, 5).then(() => null, (x) => x);
    expect(e).toBeInstanceOf(SmsSendError);
    return e as SmsSendError;
};
/** Nothing a stranger reading a log must not see. */
function expectClean(text: string) {
    for (const bad of [KEY, CODE, '9876543210', '919876543210']) expect(text).not.toContain(bad);
}

describe('success', () => {
    it('POSTs to /api/v5/otp with the authkey header and our code, number without "+", expiry in minutes', async () => {
        handler = json(200, { type: 'success', request_id: 'req_3763646c3058' });
        const r = await provider().send(PHONE, CODE, 5);

        expect(r).toEqual({ delivered: true, demo: false, note: 'Code sent by SMS to +91 ******3210.', ref: 'req_3763646c3058' });
        expect(seen).toHaveLength(1);
        const s = seen[0];
        expect(s.method).toBe('POST');
        const u = new URL(s.url, base);
        expect(u.pathname).toBe('/api/v5/otp');
        expect(Object.fromEntries(u.searchParams)).toEqual({
            template_id: 'TPL64f0c0ffee', mobile: '919876543210', otp: CODE, otp_expiry: '5', otp_length: '6',
        });
        expect(s.headers.authkey).toBe(KEY);
        expect(s.headers['content-type']).toBe('application/json');
        expect(s.url).not.toContain(KEY); // the key travels in a header, never in the URL
        expect(JSON.parse(s.body)).toEqual({}); // template variables other than ##OTP##: none
    });

    it('accepts a request id in "message" too (older MSG91 answers) and a slow-but-in-budget answer', async () => {
        handler = (_q, res) => setTimeout(() => json(200, { type: 'success', message: '3763646c30583735' })(_q, res, seen[0]), 150);
        const r = await provider({ timeoutMs: 1500 }).send(PHONE, CODE, 5);
        expect(r.delivered).toBe(true);
        expect(r.ref).toBe('3763646c30583735');
    });
});

describe('MSG91 says no', () => {
    it('HTTP 200 with type:error (their way of reporting a bad template id) is a refusal, not a success', async () => {
        handler = json(200, { type: 'error', message: 'The provided flow ID or template ID is invalid.' });
        const e = await failure(provider());
        expect(e).toMatchObject({ kind: 'rejected', outcome: 'not_sent', status: 200 });
        expect(e.message).toMatch(/template ID is invalid/);
        expect(seen).toHaveLength(1); // a refusal is never retried
    });

    it('401 (authkey missing or wrong) is a configuration fault for the operator, not retried', async () => {
        handler = json(401, { type: 'error', message: 'Auth Key missing' });
        const e = await failure(provider());
        expect(e).toMatchObject({ kind: 'misconfigured', outcome: 'not_sent', status: 401 });
        expect(seen).toHaveLength(1);
    });

    it('other 4xx is a refusal', async () => {
        handler = json(400, { type: 'error', message: 'Mobile no. is not valid' });
        expect(await failure(provider())).toMatchObject({ kind: 'rejected', outcome: 'not_sent', status: 400 });
    });

    it('429 is rate_limited, certainly not sent, and is not hammered', async () => {
        handler = json(429, { type: 'error', message: 'slow down' });
        expect(await failure(provider())).toMatchObject({ kind: 'rate_limited', outcome: 'not_sent', status: 429 });
        expect(seen).toHaveLength(1);
    });

    it('error text from MSG91 is scrubbed of the number, the code and the key before it can reach a log', async () => {
        handler = json(200, { type: 'error', message: `Invalid mobile 919876543210 / +919876543210 for otp ${CODE} key ${KEY} id 1234567890` });
        const e = await failure(provider());
        expectClean(e.message);
        expect(e.message).not.toContain('1234567890');
    });
});

describe('MSG91 is broken or slow: the SMS may or may not have gone', () => {
    it.each([500, 502, 503, 504])('HTTP %i is "unknown" and is NOT retried (a retry could send the OTP twice)', async (status) => {
        handler = json(status, 'upstream down');
        const e = await failure(provider({ maxAttempts: 3 }));
        expect(e).toMatchObject({ kind: 'unavailable', outcome: 'unknown', status });
        expect(seen).toHaveLength(1);
    });

    it('a 200 that is not JSON (a proxy page) is "malformed", outcome unknown, not retried', async () => {
        handler = json(200, '<html>maintenance</html>');
        const e = await failure(provider({ maxAttempts: 3 }));
        expect(e).toMatchObject({ kind: 'malformed', outcome: 'unknown' });
        expect(e.message).not.toContain('maintenance');
        expect(seen).toHaveLength(1);
    });

    it('a 200 with JSON of an unknown type is malformed too, and so is a body too large to be an answer', async () => {
        handler = json(200, { type: 'pending' });
        expect(await failure(provider())).toMatchObject({ kind: 'malformed', outcome: 'unknown' });
        handler = json(200, JSON.stringify({ type: 'success', pad: 'x'.repeat(70_000) }));
        expect(await failure(provider())).toMatchObject({ kind: 'malformed', outcome: 'unknown' });
    });

    it('no answer at all: times out at the budget, outcome unknown, one request only', async () => {
        handler = () => undefined; // never answers
        const t0 = Date.now();
        const e = await failure(provider({ timeoutMs: 300, maxAttempts: 3 }));
        expect(e).toMatchObject({ kind: 'timeout', outcome: 'unknown' });
        expect(Date.now() - t0).toBeLessThan(1500);
        expect(seen).toHaveLength(1);
    });

    it('headers arrive but the body trickles past the budget: still a timeout (the budget covers the body)', async () => {
        handler = (_q, res) => { res.writeHead(200, { 'content-type': 'application/json' }); res.write('{"type":'); /* never ends */ };
        const e = await failure(provider({ timeoutMs: 300 }));
        expect(e).toMatchObject({ kind: 'timeout', outcome: 'unknown' });
    });

    it('a connection reset after the request was sent is "unknown" and not retried', async () => {
        handler = (req) => { req.socket.destroy(); };
        const e = await failure(provider({ maxAttempts: 3 }));
        expect(e).toMatchObject({ kind: 'unavailable', outcome: 'unknown' });
        expect(seen).toHaveLength(1);
    });
});

describe('MSG91 unreachable: nothing was sent, so one bounded retry is safe', () => {
    it('connection refused: not_sent, retried once then given up', async () => {
        const closed = http.createServer();
        await new Promise<void>((r) => closed.listen(0, '127.0.0.1', r));
        const port = (closed.address() as AddressInfo).port;
        await new Promise<void>((r) => closed.close(() => r()));
        let calls = 0;
        const counting = ((url: string, init?: RequestInit) => { calls++; return fetch(url, init); }) as never;
        const e = await failure(new Msg91Provider(KEY, 'T', { baseUrl: `http://127.0.0.1:${port}`, fetchImpl: counting, retryDelayMs: 5, maxAttempts: 2 }));
        expect(e).toMatchObject({ kind: 'unavailable', outcome: 'not_sent' });
        expect(e.message).toMatch(/ECONNREFUSED/);
        expect(calls).toBe(2);
        expectClean(e.message);
    });

    it('a retry that succeeds returns success (the first attempt provably never left)', async () => {
        let calls = 0;
        const flaky = (async (url: string, init?: RequestInit) => {
            if (++calls === 1) throw Object.assign(new TypeError('fetch failed'), { cause: Object.assign(new Error('x'), { code: 'ECONNREFUSED' }) });
            return fetch(url, init);
        }) as never;
        handler = json(200, { type: 'success', request_id: 'abc12345' });
        const r = await new Msg91Provider(KEY, 'T', { baseUrl: base, fetchImpl: flaky, retryDelayMs: 5, maxAttempts: 2 }).send(PHONE, CODE, 5);
        expect(r.delivered).toBe(true);
        expect(calls).toBe(2);
        expect(seen).toHaveLength(1);
    });

    it('never makes more than maxAttempts requests, and maxAttempts is capped at 3', async () => {
        let calls = 0;
        const dead = (async () => { calls++; throw Object.assign(new TypeError('fetch failed'), { cause: { code: 'ENOTFOUND' } }); }) as never;
        await failure(new Msg91Provider(KEY, 'T', { fetchImpl: dead, retryDelayMs: 1, maxAttempts: 99 }));
        expect(calls).toBe(3);
    });
});
