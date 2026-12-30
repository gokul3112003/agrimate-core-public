'use strict';
/**
 * (c) Postgres goes away for a few seconds and comes back, API level. Needs PG_CLUSTER, the name of a SCRATCH cluster made
 * by you (pg_createcluster; see README.md) that holds the stack's database; the shared local cluster is never touched.
 *
 *   node db_outage.cjs
 *
 * Checks: /health says 503 while the database is down and answers fast; data routes answer (503 is what we want, the
 * status seen is recorded); public routes that need no database still work; the API process neither crashes nor restarts;
 * after the database is back the API recovers without a restart and the farmer's token still works (no session loss).
 */
const cp = require('child_process');
const fs = require('fs');
const L = require('./lib.cjs');

const { env, sleep, record, call, bearer } = L;
const S = 'db-outage';
const cluster = process.env.PG_CLUSTER;
const ver = process.env.PG_VERSION || '16';
if (!cluster) { console.error('PG_CLUSTER is not set'); process.exit(2); }
const pg = (action, ...mode) => cp.execFileSync('pg_ctlcluster', [ver, cluster, action, ...mode], { encoding: 'utf8' });

async function waitHealthy(maxMs) {
    const t0 = Date.now();
    for (;;) {
        const h = await call('GET', `${env.api}/health`, { timeoutMs: 3000 });
        if (h.status === 200) return Date.now() - t0;
        if (Date.now() - t0 > maxMs) return -1;
        await sleep(250);
    }
}

(async () => {
    const apiPid = L.pidOf('api');
    const farmer = await L.signIn(env.api, '9999900043', { xff: '10.9.0.1' });
    record(S, 'a farmer signs in with the demo code', farmer.ok);
    if (!farmer.ok) { L.writeResult(S); process.exit(1); }
    const auth = bearer(farmer.token);
    const made = await call('POST', `${env.api}/api/listings`, { headers: auth, json: { crop_type: 'Outage test paddy', quantity_kg: 100, price_per_kg: 21 } });
    record(S, 'a listing is saved before the outage', made.status === 201, String(made.status));

    pg('stop', '-m', 'fast');
    const down = Date.now();
    const probes = {};
    const timed = async (label, method, url, opt) => { const r = await call(method, url, { timeoutMs: 20000, ...opt }); probes[label] = { status: r.status, ms: Math.round(r.ms), text: (r.text || r.error || '').slice(0, 100) }; return r; };
    const h = await timed('health', 'GET', `${env.api}/health`);
    record(S, 'database down: /health answers 503 DEGRADED quickly (readiness fails)', h.status === 503 && h.ms < 5000 && h.json && h.json.db === false, `${h.status} in ${Math.round(h.ms)} ms ${h.text.slice(0, 60)}`);
    const cfg = await timed('config', 'GET', `${env.api}/auth/config`);
    record(S, 'database down: routes that need no database still answer (/auth/config 200)', cfg.status === 200, String(cfg.status));
    const feed = await timed('feed', 'GET', `${env.api}/api/listings`);
    const me = await timed('me', 'GET', `${env.api}/auth/me`, { headers: auth });
    const mine = await timed('mine', 'GET', `${env.api}/api/listings/mine`, { headers: auth });
    const post = await timed('post', 'POST', `${env.api}/api/listings`, { headers: auth, json: { crop_type: 'During outage', quantity_kg: 1, price_per_kg: 1 } });
    const otp = await timed('send-otp', 'POST', `${env.api}/auth/send-otp`, { headers: { 'x-forwarded-for': '10.9.0.2' }, json: { phoneNumber: '+919999900044', noticeVersion: farmer.res.json.noticeVersion || (await call('GET', `${env.api}/auth/config`)).json.privacy.noticeVersion, adult: true } });
    for (const [name, r] of Object.entries({ 'GET /api/listings': feed, 'GET /auth/me': me, 'GET /api/listings/mine': mine, 'POST /api/listings': post, 'POST /auth/send-otp': otp })) {
        record(S, `database down: ${name} fails cleanly as 503 (not a hang, not a crash)`, r.status === 503 && r.ms < 10000, `${r.status} in ${Math.round(r.ms)} ms ${(r.text || r.error || '').slice(0, 70)}`);
    }
    record(S, 'database down: no request hung (all answered within 10 s)', Object.values(probes).every((p) => p.ms < 10000), JSON.stringify(Object.fromEntries(Object.entries(probes).map(([k, v]) => [k, v.ms]))));
    const alive = apiPid ? (() => { try { process.kill(apiPid, 0); return true; } catch { return false; } })() : null;
    record(S, 'database down: the API process is still running (no crash)', alive === true, `pid ${apiPid}`);
    await sleep(3000); // a few seconds of outage
    const outageMs = Date.now() - down;

    pg('start');
    const recoveredIn = await waitHealthy(60000);
    record(S, 'database back: /health returns 200 without restarting the API', recoveredIn >= 0, `${recoveredIn} ms after pg start (outage ${outageMs} ms)`);
    const me2 = await call('GET', `${env.api}/auth/me`, { headers: auth });
    record(S, 'no session loss: the token from before the outage still works', me2.status === 200, String(me2.status));
    const mine2 = await call('GET', `${env.api}/api/listings/mine`, { headers: auth });
    record(S, 'no data loss: the listing saved before the outage is still there', mine2.status === 200 && JSON.stringify(mine2.json).includes('Outage test paddy'), String(mine2.status));
    const post2 = await call('POST', `${env.api}/api/listings`, { headers: auth, json: { crop_type: 'After outage paddy', quantity_kg: 50, price_per_kg: 22 } });
    record(S, 'writes work again', post2.status === 201, String(post2.status));
    const after = (() => { try { process.kill(apiPid, 0); return true; } catch { return false; } })();
    record(S, 'the same API process served before and after (pid unchanged)', after, `pid ${apiPid}`);

    // A harder one: the server is killed without shutting down (crash recovery on start).
    pg('stop', '-m', 'immediate');
    await sleep(1500);
    const h2 = await call('GET', `${env.api}/health`, { timeoutMs: 5000 });
    pg('start');
    const rec2 = await waitHealthy(60000);
    const me3 = await call('GET', `${env.api}/auth/me`, { headers: auth });
    record(S, 'postgres crash (immediate stop): /health 503 meanwhile, recovers, token still works', h2.status === 503 && rec2 >= 0 && me3.status === 200, `during ${h2.status}, back in ${rec2} ms, me ${me3.status}`);

    const log = (() => { try { return fs.readFileSync(`${process.env.CHAOS_RUN_DIR}/api.log`, 'utf8'); } catch { return ''; } })();
    const unhandled = /Unhandled|uncaught|ECONNREFUSED.*unhandled|Cannot read/i.test(log);
    record(S, 'no unhandled exception in the API log', !unhandled, `${log.split('\n').filter((l) => /error|ERROR/.test(l)).length} error lines`);
    const ok = L.writeResult(S, { probes });
    process.exit(ok ? 0 : 1);
})();
