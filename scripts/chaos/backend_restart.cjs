'use strict';
/**
 * (d) The backend restarts (a clean stop, then a crash) while farmers are signed in: sessions, listings and orders
 * must survive because they live in Postgres and the JWT secret is configured, and the downtime must be short.
 *
 *   node backend_restart.cjs        needs STACK_ENV (for svc.sh) and the stack's URLs
 */
const path = require('path');
const cp = require('child_process');
const L = require('./lib.cjs');

const { env, sleep, record, call, bearer } = L;
const S = 'backend-restart';
const SVC = path.join(__dirname, 'svc.sh');
const svc = (...a) => cp.execFileSync('bash', [SVC, ...a], { env: process.env, encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'] });

async function waitHealthy(maxMs) {
    const t0 = Date.now();
    for (;;) {
        const h = await call('GET', `${env.api}/health`, { timeoutMs: 2000 });
        if (h.status === 200) return Date.now() - t0;
        if (Date.now() - t0 > maxMs) return -1;
        await sleep(100);
    }
}

(async () => {
    const a = await L.signIn(env.api, '9999900041', { xff: '10.8.0.1' });
    const b = await L.signIn(env.api, '9999900042', { xff: '10.8.0.2' });
    record(S, 'two farmers signed in', a.ok && b.ok);
    const ha = bearer(a.token), hb = bearer(b.token);
    await call('POST', `${env.api}/api/listings`, { headers: ha, json: { crop_type: 'Restart paddy', quantity_kg: 250, price_per_kg: 23 } });
    await call('POST', `${env.api}/api/inputs/order`, { headers: ha, json: { input_id: 'i5', quantity: 2 } });
    const sessionsBefore = await call('GET', `${env.api}/api/me/sessions`, { headers: ha });
    const countBefore = JSON.stringify(sessionsBefore.json || '').match(/"id"/g)?.length ?? 0;

    for (const mode of ['stop', 'kill']) {
        // Traffic through the restart: 40 requests per second from 8 clients; count what fails and how.
        const stopFlag = { v: false };
        const out = { ok: 0, refused: 0, reset: 0, other: 0 };
        const workers = Array.from({ length: 8 }, async () => {
            while (!stopFlag.v) {
                const r = await call('GET', `${env.api}/api/listings`, { timeoutMs: 3000 });
                if (r.status === 200) out.ok += 1;
                else if (/ECONNREFUSED/.test(r.error || '')) out.refused += 1;
                else if (r.status === 0) out.reset += 1;
                else out.other += 1;
                await sleep(100);
            }
        });
        await sleep(500);
        const t0 = Date.now();
        svc(mode, 'api');
        const stoppedIn = Date.now() - t0;
        const down = await call('GET', `${env.api}/health`, { timeoutMs: 2000 });
        record(S, `${mode === 'stop' ? 'SIGTERM' : 'kill -9'}: the API is really gone (connection refused)`, down.status === 0 && /ECONNREFUSED/.test(down.error || ''), `${down.error || down.status}, stopped in ${stoppedIn} ms`);
        const t1 = Date.now();
        svc('start', 'api');
        const healthyIn = await waitHealthy(30000);
        const downtime = Date.now() - t0;
        stopFlag.v = true; await Promise.all(workers);
        record(S, `${mode}: back and healthy`, healthyIn >= 0, `start to healthy ${Date.now() - t1} ms, total downtime ${downtime} ms`);
        record(S, `${mode}: downtime under 15 s`, downtime < 15000, `${downtime} ms`);
        console.log(`   traffic during ${mode}: ok ${out.ok}, refused while down ${out.refused}, reset in flight ${out.reset}, other ${out.other}`);
        record(S, `${mode}: no request got a 5xx or garbled answer (only clean refusals while it was down)`, out.other === 0, JSON.stringify(out));

        const meA = await call('GET', `${env.api}/auth/me`, { headers: ha });
        const meB = await call('GET', `${env.api}/auth/me`, { headers: hb });
        record(S, `${mode}: both farmers' tokens still work after the restart (sessions are in Postgres)`, meA.status === 200 && meB.status === 200, `${meA.status}, ${meB.status}`);
        const mine = await call('GET', `${env.api}/api/listings/mine`, { headers: ha });
        const orders = await call('GET', `${env.api}/api/inputs/orders/mine`, { headers: ha });
        record(S, `${mode}: listing and input request are still there`, JSON.stringify(mine.json).includes('Restart paddy') && JSON.stringify(orders.json).includes('Urea'), `${mine.status}, ${orders.status}`);
        const sessions = await call('GET', `${env.api}/api/me/sessions`, { headers: ha });
        const count = JSON.stringify(sessions.json || '').match(/"id"/g)?.length ?? 0;
        record(S, `${mode}: no session was lost or duplicated`, count === countBefore, `${countBefore} before, ${count} after`);
    }

    const out = await call('POST', `${env.api}/auth/sign-out`, { headers: hb });
    const refused = await call('GET', `${env.api}/auth/me`, { headers: hb });
    record(S, 'a sign-out done after the restarts still ends the session on the server', out.status === 200 && refused.status === 401, `${out.status}, then ${refused.status}`);
    const ok = L.writeResult(S);
    process.exit(ok ? 0 : 1);
})();
