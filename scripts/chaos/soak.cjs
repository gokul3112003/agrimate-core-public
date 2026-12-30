'use strict';
/**
 * Soak: steady, ordinary traffic for an hour, to see what only shows with time: memory, files, threads or database
 * connections that are not given back, answers that get slower, a restart nobody noticed.
 *
 * All at the same time, for SOAK_MINUTES (60):
 *   - SOAK_FARMERS (40) signed-in farmers, one request every 3 to 6 s each: feed, catalogue, own lists, profile,
 *     sessions, post / edit / close a listing, order / cancel. Each signs out and in again about every 15 minutes.
 *   - a new visitor (new address) twice a second: a page of the website, the feed or the sign-in settings
 *   - SOAK_READERS (2) phones that send one card photo after the other, from SOAK_CARDS (default ml/samples). The same
 *     photo must get the same answer every time.
 *   - trouble: an upload whose phone loses its signal half-way and never comes back, a farmer who closes the page while
 *     the card is being read, broken pictures, broken JSON, a wrong token, unknown pages
 *
 * Every 15 s it samples memory (private, so shared pages are not counted twice), open files and threads of each process
 * tree in PID_API / PID_ML / PID_WEB / PID_DB, the API's database connections (METRICS_TOKEN) and the size of the database
 * (SOAK_PSQL). The first quarter is warm-up. After it, the median of the first sixth is compared with the median of the
 * last sixth: growth above 10 % and 15 MB (files, threads: above 10 % and 10) fails.
 *
 * What an hour can and can't say: a leak below the 15 MB is not seen. The printed MB per hour is the honest number.
 * See README.md in this folder for how to run it.
 */
const fs = require('fs');
const net = require('net');
const cp = require('child_process');
const path = require('path');
const L = require('./lib.cjs');

const { env, call, bearer, record, stats, percentile, sleep } = L;
const S = 'soak';
const MIN = 60000;
const DURATION = Number(process.env.SOAK_MINUTES || 60) * MIN;
const FARMERS = Number(process.env.SOAK_FARMERS || 40);
const READERS = Number(process.env.SOAK_READERS || 2);
const SAMPLE_MS = Number(process.env.SOAK_SAMPLE_MS || 15000);
const SIGN_IN_EVERY = 15 * MIN;    // the API allows 5 codes per number and hour
const CARDS = process.env.SOAK_CARDS || L.SAMPLES;
const PROCS = ['api', 'ml', 'web', 'db'].filter((p) => L.pidOf(p));

const t0 = Date.now();
const now = () => Date.now() - t0;
const running = () => now() < DURATION;
const between = (a, b) => a + Math.random() * (b - a);
const pick = (list) => list[Math.floor(Math.random() * list.length)];

// ---------- what happened ----------
const ops = {};         // operation -> [[at, ms]]
const bad = [];         // unexpected answers
const refused = {};     // expected refusals, counted
function note(op, r, okStatuses) {
    (ops[op] = ops[op] || []).push([now(), r.ms]);
    if (okStatuses.includes(r.status)) return true;
    bad.push({ minute: +(now() / MIN).toFixed(1), op, status: r.status, what: (r.error || r.text || '').slice(0, 120) });
    return false;
}
const expect = (what, ok, r) => {
    const k = `${what}: ${r.status}`;
    refused[k] = (refused[k] || 0) + 1;
    if (!ok.includes(r.status)) bad.push({ minute: +(now() / MIN).toFixed(1), op: what, status: r.status, what: (r.error || r.text || '').slice(0, 120) });
};

// ---------- traffic ----------
async function farmer(i) {
    const digits = String(9999900001 + i);
    const xff = `10.30.${Math.floor(i / 200)}.${(i % 200) + 1}`;
    const opt = (extra) => ({ timeoutMs: 20000, ...extra });
    await sleep(between(0, Math.min(30000, DURATION / 10)));
    while (running()) {
        const si = await L.signIn(env.api, digits, { xff, timeoutMs: 20000 });
        if (!si.ok) { note(`sign-in (${si.step})`, si.res, [200]); await sleep(35000); continue; }
        note('sign-in (send-otp)', { ms: si.sendMs, status: 200 }, [200]);
        note('sign-in (verify-otp)', { ms: si.verifyMs, status: 200 }, [200]);
        const headers = { ...bearer(si.token), 'x-forwarded-for': xff };
        const get = (url) => call('GET', `${env.api}${url}`, opt({ headers }));
        const post = (url, json) => call('POST', `${env.api}${url}`, opt({ headers, json }));
        const until = Math.min(now() + SIGN_IN_EVERY * between(0.95, 1.1), DURATION);
        let listing = null, order = null;
        while (now() < until) {
            await sleep(between(3100, 6000));    // 300 requests per 15 minutes and address is the API's limit
            const x = Math.random();
            if (x < 0.32) note('GET /api/listings', await get('/api/listings'), [200]);
            else if (x < 0.44) note('GET /api/inputs', await get('/api/inputs'), [200]);
            else if (x < 0.54) note('GET /api/listings/mine', await get('/api/listings/mine'), [200]);
            else if (x < 0.62) note('GET /api/inputs/orders/mine', await get('/api/inputs/orders/mine'), [200]);
            else if (x < 0.72) note('GET /auth/me', await get('/auth/me'), [200]);
            else if (x < 0.76) note('GET /api/me/sessions', await get('/api/me/sessions'), [200]);
            else if (x < 0.90) {
                if (!listing) {
                    const r = await post('/api/listings', { crop_type: `Soak paddy ${i}`, quantity_kg: 100 + i, price_per_kg: 21.5 });
                    if (note('POST /api/listings', r, [201])) listing = r.json.listing.listing_id;
                } else if (Math.random() < 0.5) {
                    note('PATCH /api/listings/:id', await call('PATCH', `${env.api}/api/listings/${listing}`, opt({ headers, json: { price_per_kg: +between(18, 30).toFixed(2) } })), [200]);
                } else {
                    note('POST /api/listings/:id/status', await post(`/api/listings/${listing}/status`, { status: 'CANCELLED' }), [200]);
                    listing = null;
                }
            } else if (!order) {
                const r = await post('/api/inputs/order', { input_id: pick(['i1', 'i2', 'i5']), quantity: 1 + (i % 4) });
                if (note('POST /api/inputs/order', r, [201])) order = r.json.order.id;
            } else {
                note('POST /api/inputs/orders/:id/cancel', await post(`/api/inputs/orders/${order}/cancel`, {}), [200]);
                order = null;
            }
        }
        note('POST /auth/sign-out', await post('/auth/sign-out', {}), [200, 204]);
        if (running()) expect('the old token after sign-out', [401], await get('/auth/me'));
    }
}

async function visitors() {
    const pages = ['/', '/marketplace', '/inputs', '/soil-report', '/privacy', '/sign-in', '/licences.txt'];
    for (let n = 0; running(); n++) {
        const headers = { 'x-forwarded-for': `10.${40 + (n >> 16)}.${(n >> 8) & 255}.${n & 255}` };
        const page = pick(pages);
        const one = Math.random() < 0.6
            ? call('GET', `${env.web}${page}`, { headers }).then((r) => note('website page', r, [200]))
            : call('GET', `${env.api}${pick(['/api/listings', '/auth/config'])}`, { headers }).then((r) => note('visitor, API', r, [200]));
        await Promise.all([one, sleep(500)]);
    }
}

const cards = fs.readdirSync(CARDS).filter((f) => /\.jpe?g$/i.test(f)).sort().map((name) => ({ name, data: fs.readFileSync(path.join(CARDS, name)), first: null }));
const changed = [];     // photos whose answer changed
let reads = 0, busy = 0;
async function reader(k, profileId) {
    for (let n = k; running(); n++) {
        const c = cards[n % cards.length];
        const r = await L.soilPlan(env.ml, { file: c.data, filename: c.name, type: 'image/jpeg', profileId });
        if (r.status === 429) { busy++; await sleep(5000); continue; }
        if (!note('card photo', r, [200])) { await sleep(1000); continue; }
        reads++;
        const answer = JSON.stringify([r.json.status, r.json.questions, r.json.plan]);
        c.first = c.first ?? answer;
        if (c.first !== answer) changed.push(c.name);
    }
}

const lost = [];        // sockets of phones that will never send another byte
function lostPhone(profileId) {
    const u = new URL(env.ml);
    const b = 'soak';
    const head = `--${b}\r\nContent-Disposition: form-data; name="profile_id"\r\n\r\n${profileId}\r\n--${b}\r\n`
        + 'Content-Disposition: form-data; name="file"; filename="c.jpg"\r\nContent-Type: image/jpeg\r\n\r\n';
    const entry = { at: now(), closed: null };
    const s = net.connect(Number(u.port), u.hostname, () => {
        s.write(`POST /api/soil-plan HTTP/1.1\r\nHost: ${u.host}\r\nContent-Type: multipart/form-data; boundary=${b}\r\nContent-Length: 3000000\r\n\r\n${head}`);
        s.write(Buffer.alloc(1_500_000, 7));
    });
    s.on('error', () => undefined);
    s.on('data', () => undefined);
    s.on('close', () => { entry.closed = now(); });
    entry.socket = s;
    lost.push(entry);
}

async function trouble(profileId) {
    const doc = cards[0];
    const things = [
        async () => lostPhone(profileId),
        async () => { await L.soilPlan(env.ml, { file: doc.data, filename: 'gone.jpg', type: 'image/jpeg', profileId, timeoutMs: 700 }); },
        async () => expect('a picture that is not one', [415, 422], await L.soilPlan(env.ml, { file: Buffer.alloc(200000, 1), filename: 'x.jpg', type: 'image/jpeg', profileId })),
        async () => expect('a photo cut in half', [200, 422, 429], await L.soilPlan(env.ml, { file: doc.data.subarray(0, doc.data.length >> 1), filename: 'half.jpg', type: 'image/jpeg', profileId })),
        async () => expect('broken JSON', [400], await call('POST', `${env.api}/auth/send-otp`, { body: '{"phoneNumber":', headers: { 'content-type': 'application/json', 'x-forwarded-for': `10.9.${Math.floor(between(0, 255))}.${Math.floor(between(1, 255))}` } })),
        async () => expect('a wrong token', [401], await call('GET', `${env.api}/api/me`, { headers: { ...bearer('a.b.c'), 'x-forwarded-for': `10.8.${Math.floor(between(0, 255))}.${Math.floor(between(1, 255))}` } })),
        async () => expect('a page that does not exist', [404], await call('GET', `${env.web}/no-such-page-${Math.floor(between(0, 1e6))}`)),
    ];
    for (let n = 0; running(); n++) {
        await things[n % things.length]();
        await sleep(4000);
    }
}

// ---------- samples ----------
function treeOf(root) {
    const parents = cp.execFileSync('ps', ['-eo', 'pid=,ppid='], { encoding: 'utf8' }).trim().split('\n').map((l) => l.trim().split(/\s+/).map(Number));
    const pids = new Set([root]);
    for (let grew = true; grew;) { grew = false; for (const [p, pp] of parents) if (pids.has(pp) && !pids.has(p)) { pids.add(p); grew = true; } }
    return [...pids];
}
/** Private memory in MB, open files and threads of a process and its children. Files of another user need root. */
function measure(root) {
    const m = { mb: 0, files: 0, threads: 0 };
    if (!fs.existsSync(`/proc/${root}`)) return null;
    for (const p of treeOf(root)) {
        try {
            const st = fs.readFileSync(`/proc/${p}/status`, 'utf8');
            const kb = (k) => Number((new RegExp(`^${k}:\\s+(\\d+)`, 'm').exec(st) || [0, 0])[1]);
            m.mb += (kb('RssAnon') + kb('VmSwap')) / 1024;
            m.threads += kb('Threads');
            m.files += fs.readdirSync(`/proc/${p}/fd`).length;
        } catch { /* it ended between the list and the look */ }
    }
    m.mb = +m.mb.toFixed(1);
    return m;
}
async function apiGauges() {
    if (!process.env.METRICS_TOKEN) return {};
    const r = await call('GET', `${env.api}/metrics`, { headers: { ...bearer(process.env.METRICS_TOKEN), 'x-forwarded-for': '10.7.7.7' } });
    const g = (state) => Number((new RegExp(`agrimate_db_connections\\{state="${state}"\\} (\\d+)`).exec(r.text) || [0, NaN])[1]);
    return { dbOpen: g('open'), dbWaiting: g('waiting') };
}
function sql(q) {
    if (!process.env.SOAK_PSQL) return null;
    const [cmd, ...args] = process.env.SOAK_PSQL.split(' ');
    try { return cp.execFileSync(cmd, [...args, q], { encoding: 'utf8', timeout: 10000 }).trim(); } catch { return null; }
}
const DB_SIZE = "SELECT string_agg(relname || '=' || n_live_tup || '=' || pg_total_relation_size(relid), ',' ORDER BY relname) FROM pg_stat_user_tables";
const samples = [];
async function sampler() {
    while (running()) {
        const s = { at: now(), ...(await apiGauges()) };
        for (const p of PROCS) s[p] = measure(L.pidOf(p));
        samples.push(s);
        if (samples.length % 20 === 1) {
            console.log(`${(s.at / MIN).toFixed(0).padStart(3)} min  ${PROCS.map((p) => (s[p] ? `${p} ${s[p].mb} MB ${s[p].files} files ${s[p].threads} threads` : `${p} GONE`)).join('  |  ')}`
                + `  |  db connections ${s.dbOpen ?? '-'}  |  ${reads} cards, ${bad.length} unexpected`);
        }
        await sleep(SAMPLE_MS);
    }
}

// ---------- judgement ----------
const median = (v) => percentile([...v].sort((a, b) => a - b), 50);
/** Median slope of all pairs (Theil-Sen): one spike does not move it. Per hour. */
function slope(points) {
    const s = [];
    for (let i = 0; i < points.length; i += 2) for (let j = i + 1; j < points.length; j += 2) if (points[j][0] > points[i][0]) s.push((points[j][1] - points[i][1]) / (points[j][0] - points[i][0]));
    return s.length ? median(s) * 60 * MIN : 0;
}
const WARM = DURATION / 4, PART = DURATION / 6;
const inFirst = (at) => at >= WARM && at < WARM + PART;
const inLast = (at) => at >= DURATION - PART;
function judge(name, points, floor, unit) {
    const a = median(points.filter(([at]) => inFirst(at)).map(([, v]) => v));
    const b = median(points.filter(([at]) => inLast(at)).map(([, v]) => v));
    const perHour = +slope(points.filter(([at]) => at >= WARM)).toFixed(1);
    const ok = a !== null && b !== null && !(b - a > floor && b - a > a * 0.1);
    record(S, name, ok, `${a} then ${b}${unit}, ${perHour >= 0 ? '+' : ''}${perHour}${unit} per hour`);
    return { first: a, last: b, peak: Math.max(...points.map(([, v]) => v)), perHour, ok };
}

(async () => {
    const profileId = await L.firstProfile(env.ml);
    const before = sql(DB_SIZE);
    console.log(`soak: ${DURATION / MIN} min, ${FARMERS} farmers, ${READERS} card phones with ${cards.length} photos, watching ${PROCS.join(', ') || 'NO process: set PID_API ...'}`);
    await Promise.all([sampler(), visitors(), trouble(profileId),
        ...Array.from({ length: FARMERS }, (_, i) => farmer(i)), ...Array.from({ length: READERS }, (_, k) => reader(k * 7, profileId))]);
    await sleep(2000);

    const growth = {};
    for (const p of PROCS) {
        record(S, `${p}: the same process from start to end`, samples.every((s) => s[p]), `pid ${L.pidOf(p)}`);
        const of = (k) => samples.filter((s) => s[p]).map((s) => [s.at, s[p][k]]);
        growth[p] = { memory: judge(`${p}: memory does not grow`, of('mb'), 15, ' MB'), files: judge(`${p}: open files do not grow`, of('files'), 10, ''), threads: judge(`${p}: threads do not grow`, of('threads'), 10, '') };
    }
    record(S, 'at least one process was watched', PROCS.length > 0, PROCS.join(', '));
    const conns = samples.filter((s) => Number.isFinite(s.dbOpen));
    if (conns.length) {
        const top = Math.max(...conns.map((s) => s.dbOpen)), waiting = Math.max(...conns.map((s) => s.dbWaiting));
        record(S, 'the API stays within its 10 database connections and nobody waits for one', top <= 10 && waiting === 0, `most open ${top}, most waiting ${waiting}`);
    }
    const speed = {};
    const group = (name, match, floor) => {
        const all = Object.entries(ops).filter(([op]) => match(op)).flatMap(([, v]) => v);
        const p95 = (inPart) => stats(all.filter(([at]) => inPart(at)).map(([, ms]) => ms)).p95;
        const a = p95(inFirst), b = p95(inLast);
        speed[name] = { requests: all.length, ...stats(all.map(([, ms]) => ms)), p95First: a, p95Last: b };
        record(S, `${name}: does not get slower`, a !== null && b !== null && b <= a * 1.5 + floor, `p95 ${a} ms, then ${b} ms, over ${all.length} requests`);
    };
    group('API', (op) => !/website|card/.test(op), 30);
    group('website', (op) => op === 'website page', 30);
    group('card photos', (op) => op === 'card photo', 1000);

    record(S, 'no unexpected answer', bad.length === 0, `${bad.length} of ${Object.values(ops).reduce((a, v) => a + v.length, 0)}`);
    for (const b of bad.slice(0, 10)) console.log(`       minute ${b.minute} ${b.op}: ${b.status} ${b.what}`);
    record(S, 'the same photo always got the same answer', reads > cards.length && changed.length === 0, `${reads} reads of ${cards.length} photos, ${busy} told busy, ${changed.length} changed`);
    const due = lost.filter((e) => now() - e.at > 60000);
    record(S, 'phones that lost their signal are let go within a minute', due.length > 0 && due.every((e) => e.closed !== null && e.closed - e.at < 60000), `${due.filter((e) => e.closed !== null).length} of ${due.length} closed`);
    lost.forEach((e) => e.socket.destroy());

    const after = sql(DB_SIZE);
    const rows = {};
    if (before !== null && after !== null) {
        const parse = (t) => Object.fromEntries(t.split(',').map((x) => x.split('=')).map(([n, r, b]) => [n, [Number(r), Number(b)]]));
        const x = parse(before), y = parse(after);
        for (const t of Object.keys(y)) rows[t] = { rows: y[t][0] - (x[t]?.[0] ?? 0), kB: Math.round((y[t][1] - (x[t]?.[1] ?? 0)) / 1024) };
        console.log('database growth:'); console.table(rows);
    }
    console.log('expected refusals:', refused);
    const ok = L.writeResult(S, { minutes: DURATION / MIN, farmers: FARMERS, cardPhones: READERS, photos: cards.length, cardReads: reads, toldBusy: busy, growth, speed, databaseGrowth: rows, expectedRefusals: refused, unexpected: bad.slice(0, 50), samples: samples.filter((_, i) => i % 8 === 0) });
    process.exit(ok ? 0 : 1);
})();
