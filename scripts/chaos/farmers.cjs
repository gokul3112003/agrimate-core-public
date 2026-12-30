'use strict';
/**
 * (e) N concurrent simulated farmers (default 30). Each one, all at the same time as the others:
 *   demo sign-in (send-otp + verify-otp) -> browse the marketplace feed and the input catalogue
 *   -> create an input request (draft order) -> post a listing -> upload 2 sample cards to the reader (clean card,
 *   stained card) -> read their own listings and orders.
 * Reports the error rate, p50/p95/max latency per operation, and the resident memory of every process before,
 * peak during and after (sampled every 500 ms from PID_API / PID_ML / PID_WEB in the environment).
 *
 *   FARMERS=30 node farmers.cjs
 *
 * The API must run with TRUST_PROXY=1 and OTP_DEMO_NUMBERS listing 30+ numbers (see README.md in this folder): each farmer
 * sends its own X-Forwarded-For so the per-IP sign-in limit (10 per 15 min) is not what is being measured, and
 * the demo sign-in only accepts listed numbers.
 */
const L = require('./lib.cjs');

const { env, record, call, bearer, stats } = L;
const S = 'farmers';
const N = Number(process.env.FARMERS || 30);
const UPLOAD_TIMEOUT = Number(process.env.UPLOAD_TIMEOUT_MS || 180000);
const MAX_TRIES = Number(process.env.MAX_TRIES || 30);
let shed = 0;           // card uploads refused with 429 busy (then retried)
const visible = [];    // ms from the first tap to the final answer, retries included

const lat = {};      // operation -> [ms]
const errs = {};     // operation -> [descriptions]
const calls = {};    // operation -> count
function note(op, r, okStatuses) {
    (calls[op] = (calls[op] || 0) + 1);
    (lat[op] = lat[op] || []).push(r.ms);
    const ok = okStatuses.includes(r.status);
    if (!ok) (errs[op] = errs[op] || []).push(`${r.status || r.error} ${(r.text || '').slice(0, 60)}`);
    return ok;
}

const procs = ['api', 'ml', 'web'];
const mem = { before: {}, peak: {}, after: {} };
let sampler = null;
function sample(into) { for (const p of procs) { const v = L.rssMb(L.pidOf(p)); if (v !== null) into[p] = Math.max(into[p] || 0, v); } }

async function farmer(i, profileId) {
    const digits = `99999${String(i + 1).padStart(5, '0')}`; // 9999900001 ...
    const xff = `10.20.${Math.floor(i / 200)}.${(i % 200) + 1}`;
    const si = await L.signIn(env.api, digits, { xff, timeoutMs: 30000 });
    if (!si.ok) { note('sign-in', si.res, [200]); return; }
    note('sign-in (send-otp)', { ms: si.sendMs, status: 200, text: '' }, [200]);
    note('sign-in (verify-otp)', { ms: si.verifyMs, status: 200, text: '' }, [200]);
    const h = { ...bearer(si.token), 'x-forwarded-for': xff };
    note('GET /api/listings (feed)', await call('GET', `${env.api}/api/listings`, { headers: h, timeoutMs: 30000 }), [200]);
    note('GET /api/inputs (catalogue)', await call('GET', `${env.api}/api/inputs`, { headers: h, timeoutMs: 30000 }), [200]);
    note('POST /api/inputs/order', await call('POST', `${env.api}/api/inputs/order`, { headers: h, json: { input_id: 'i5', quantity: 1 + (i % 5) }, timeoutMs: 30000 }), [201]);
    note('POST /api/listings', await call('POST', `${env.api}/api/listings`, { headers: h, json: { crop_type: `Farmer ${i + 1} paddy`, quantity_kg: 100 + i, price_per_kg: 20 + (i % 7) }, timeoutMs: 30000 }), [201]);
    for (const [name, want] of [['synthetic-card-3-p2o5.jpg', 'plan'], ['synthetic-card-4-stain.jpg', 'needs_input']]) {
        // A 429 `busy` is the reader shedding load on purpose (ADR-0013 AdmissionQueue). The page shows it and the farmer
        // taps again, so do the same here after Retry-After, up to MAX_TRIES, and count the refusals separately.
        const t0 = performance.now();
        let r;
        for (let attempt = 1; attempt <= MAX_TRIES; attempt++) {
            r = await L.soilPlan(env.ml, { file: L.card(name), filename: name, type: 'image/jpeg', profileId, timeoutMs: UPLOAD_TIMEOUT });
            if (r.status !== 429) break;
            shed++;
            await new Promise((res) => setTimeout(res, 5000 + Math.random() * 2000));
        }
        const ok = note('POST /api/soil-plan (card upload)', r, [200]);
        visible.push(performance.now() - t0);
        if (ok && r.json && r.json.status !== want) (errs['soil-plan wrong answer'] = errs['soil-plan wrong answer'] || []).push(`${name}: ${r.json.status}, wanted ${want}`);
    }
    note('GET /api/listings/mine', await call('GET', `${env.api}/api/listings/mine`, { headers: h, timeoutMs: 30000 }), [200]);
    note('GET /api/inputs/orders/mine', await call('GET', `${env.api}/api/inputs/orders/mine`, { headers: h, timeoutMs: 30000 }), [200]);
}

(async () => {
    const profileId = await L.firstProfile(env.ml);
    // Warm the reader once so the first card is not charged for loading the OCR models (it is what a running server has done).
    await L.soilPlan(env.ml, { file: L.card('synthetic-card-3-p2o5.jpg'), filename: 'warm.jpg', type: 'image/jpeg', profileId, timeoutMs: UPLOAD_TIMEOUT });
    sample(mem.before);
    sampler = setInterval(() => sample(mem.peak), 500);
    const t0 = Date.now();
    await Promise.all(Array.from({ length: N }, (_, i) => farmer(i, profileId).catch((e) => { (errs.crash = errs.crash || []).push(String(e)); })));
    const wall = Date.now() - t0;
    clearInterval(sampler);
    await L.sleep(2000);
    sample(mem.after);

    const total = Object.values(calls).reduce((a, b) => a + b, 0);
    const failed = Object.entries(errs).filter(([k]) => k !== 'soil-plan wrong answer').reduce((a, [, v]) => a + v.length, 0) + (errs['soil-plan wrong answer'] || []).length;
    const table = Object.fromEntries(Object.entries(lat).map(([op, v]) => [op, { calls: calls[op], errors: (errs[op] || []).length, ...stats(v) }]));
    console.log(`\n${N} farmers, ${total} requests, ${wall} ms wall, ${failed} failed (${((100 * failed) / Math.max(total, 1)).toFixed(2)} %)`);
    console.table(table);
    console.log('memory MB (rss incl. children)  before / peak / after');
    for (const p of procs) console.log(`  ${p}: ${mem.before[p] ?? '-'} / ${mem.peak[p] ?? '-'} / ${mem.after[p] ?? '-'}`);
    for (const [op, list] of Object.entries(errs)) console.log(`  errors ${op}: ${list.slice(0, 3).join(' | ')}${list.length > 3 ? ` (+${list.length - 3})` : ''}`);

    record(S, `${N} farmers all complete the whole journey`, !errs.crash && !errs['sign-in'], `${N - (errs['sign-in'] || []).length}/${N} signed in`);
    record(S, 'error rate 0 % (no failed or 5xx request)', failed === 0, `${failed}/${total} failed`);
    const api5xx = Object.values(errs).flat().filter((e) => /^5\d\d/.test(e)).length;
    record(S, 'no 5xx from the API under load', api5xx === 0, `${api5xx} 5xx`);
    const gets = Object.entries(lat).filter(([k]) => /^(GET|POST \/api\/(inputs|listings))/.test(k) && !/soil-plan/.test(k)).flatMap(([, v]) => v);
    const g = stats(gets);
    record(S, 'API requests (everything but card reads): p95 under 2 s', g.p95 !== null && g.p95 < 2000, `p50 ${g.p50} ms, p95 ${g.p95} ms, max ${g.max} ms over ${g.n} requests`);
    const u = stats(lat['POST /api/soil-plan (card upload)'] || []);
    record(S, 'card reads that were admitted: answered within the client timeout', (errs['POST /api/soil-plan (card upload)'] || []).length === 0, `server time p50 ${u.p50} ms, p95 ${u.p95} ms, max ${u.max} ms over ${u.n} reads`);
    const vis = stats(visible);
    console.log(`  card reads refused with 429 busy and retried: ${shed}; time from first tap to answer, retries included: p50 ${vis.p50} ms, p95 ${vis.p95} ms, max ${vis.max} ms`);
    record(S, `every card was eventually read (at most ${MAX_TRIES} taps each)`, (errs['POST /api/soil-plan (card upload)'] || []).length === 0, `${shed} refusals with 429 busy, retried; first tap to answer p50 ${vis.p50} ms, p95 ${vis.p95} ms`);
    const peakSum = procs.reduce((a, p) => a + (mem.peak[p] || 0), 0);
    record(S, 'memory: processes stay within 3 GB together at peak', peakSum < 3072, `api ${mem.peak.api}, ml ${mem.peak.ml}, web ${mem.peak.web} MB (sum ${peakSum})`);
    const ok = L.writeResult(S, { farmers: N, requests: total, failed, wallMs: wall, shedAndRetried: shed, firstTapToAnswerMs: vis, perOperation: table, memoryMb: mem, errors: Object.fromEntries(Object.entries(errs).map(([k, v]) => [k, v.slice(0, 5)])) });
    process.exit(ok ? 0 : 1);
})();
