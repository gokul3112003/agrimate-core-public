'use strict';
/**
 * Shared helpers for the chaos scripts (scripts/chaos/*.cjs): plain HTTP that never throws, the demo sign-in,
 * a multipart body for the card upload, percentiles, and resident memory of a process tree.
 * Node 22 only (global fetch, FormData, Blob). No dependencies.
 */
const fs = require('fs');
const path = require('path');
const cp = require('child_process');

const ROOT = path.resolve(__dirname, '../..');
const SAMPLES = path.join(ROOT, 'ml', 'samples');
const NOTICE_VERSION_FALLBACK = '2026-12';

const env = {
    api: process.env.API_URL || 'http://localhost:4400',
    ml: process.env.ML_URL || 'http://localhost:4401',
    web: process.env.BASE_URL || 'http://localhost:4402',
    out: process.env.CHAOS_OUT || path.join(ROOT, 'out', 'chaos'),
};

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

/** One HTTP call. Never throws: a network failure is { status: 0, error }. */
async function call(method, url, { headers = {}, json, body, timeoutMs = 15000 } = {}) {
    const t0 = performance.now();
    const init = { method, headers: { ...headers }, signal: AbortSignal.timeout(timeoutMs) };
    if (json !== undefined) { init.body = JSON.stringify(json); init.headers['content-type'] = 'application/json'; }
    else if (body !== undefined) init.body = body;
    try {
        const res = await fetch(url, init);
        const text = await res.text();
        let parsed;
        try { parsed = JSON.parse(text); } catch { parsed = undefined; }
        return { status: res.status, ms: performance.now() - t0, text, json: parsed, headers: Object.fromEntries(res.headers) };
    } catch (e) {
        const code = (e && e.cause && (e.cause.code || e.cause.message)) || e.name || String(e);
        return { status: 0, ms: performance.now() - t0, error: String(code), text: '' };
    }
}

let noticeVersion = null;
async function noticeVersionOf(api) {
    if (noticeVersion) return noticeVersion;
    const r = await call('GET', `${api}/auth/config`);
    noticeVersion = (r.json && r.json.privacy && r.json.privacy.noticeVersion) || NOTICE_VERSION_FALLBACK;
    return noticeVersion;
}

/** Demo sign-in over HTTP (what the page does). `xff` makes the request look like it came from another client IP. */
async function signIn(api, digits, { xff, code = process.env.OTP_DEMO_CODE || '246810', timeoutMs = 15000 } = {}) {
    const headers = xff ? { 'x-forwarded-for': xff } : {};
    const consent = { noticeVersion: await noticeVersionOf(api), adult: true };
    const phoneNumber = `+91${digits}`;
    const sent = await call('POST', `${api}/auth/send-otp`, { headers, json: { phoneNumber, ...consent }, timeoutMs });
    if (sent.status !== 200) return { ok: false, step: 'send-otp', res: sent };
    const v = await call('POST', `${api}/auth/verify-otp`, { headers, json: { phoneNumber, otp: code, ...consent }, timeoutMs });
    if (v.status !== 200 || !v.json || !v.json.token) return { ok: false, step: 'verify-otp', res: v };
    return { ok: true, token: v.json.token, user: v.json.user, headers, res: v, sendMs: sent.ms, verifyMs: v.ms };
}

const bearer = (token, extra = {}) => ({ authorization: `Bearer ${token}`, ...extra });

/** POST /api/soil-plan on the ml service with a card file (or Buffer) as multipart form data. */
async function soilPlan(ml, { file, filename, type, profileId, timeoutMs = 120000, extra = {} } = {}) {
    const fd = new FormData();
    fd.set('profile_id', profileId);
    for (const [k, v] of Object.entries(extra)) fd.set(k, v);
    if (file) fd.set('file', new Blob([file], { type }), filename);
    return call('POST', `${ml}/api/soil-plan`, { body: fd, timeoutMs });
}

async function firstProfile(ml) {
    const r = await call('GET', `${ml}/api/soil-plan/profiles`);
    if (r.status !== 200 || !Array.isArray(r.json) || !r.json.length) throw new Error(`no soil profiles from ${ml}: ${r.status} ${r.error || r.text.slice(0, 80)}`);
    return r.json[0].id;
}

const card = (name) => fs.readFileSync(path.join(SAMPLES, name));

function percentile(sorted, p) {
    if (!sorted.length) return null;
    const i = Math.min(sorted.length - 1, Math.max(0, Math.ceil((p / 100) * sorted.length) - 1));
    return sorted[i];
}
function stats(values) {
    const s = [...values].sort((a, b) => a - b);
    const r = (x) => (x === null ? null : Math.round(x));
    return { n: s.length, p50: r(percentile(s, 50)), p95: r(percentile(s, 95)), max: r(s[s.length - 1] ?? null) };
}

/** Resident memory (MB) of a pid and all its descendants, from `ps`. */
function rssMb(pid) {
    if (!pid) return null;
    try {
        const all = cp.execFileSync('ps', ['-eo', 'pid=,ppid=,rss='], { encoding: 'utf8' }).trim().split('\n')
            .map((l) => l.trim().split(/\s+/).map(Number));
        const pids = new Set([Number(pid)]);
        let grew = true;
        while (grew) { grew = false; for (const [p, pp] of all) if (pids.has(pp) && !pids.has(p)) { pids.add(p); grew = true; } }
        return Math.round(all.filter(([p]) => pids.has(p)).reduce((a, [, , rss]) => a + rss, 0) / 1024);
    } catch { return null; }
}

/** pids listed by stack_native.sh (PID_name=... in stack.env, or env vars PID_API / PID_ML / PID_WEB). */
function pidOf(name) {
    const v = process.env[`PID_${name.toUpperCase()}`];
    return v ? Number(v) : null;
}

/** Established TCP connections to a local port (the server side), from `ss`. */
function establishedTo(port) {
    try {
        const out = cp.execFileSync('ss', ['-Htn', 'state', 'established', `( sport = :${port} )`], { encoding: 'utf8' });
        return out.split('\n').filter(Boolean).length;
    } catch { return null; }
}

const results = [];
/** Record one checked fact: name, pass/fail, and the measured detail. Prints a line. */
function record(scenario, name, ok, detail = '') {
    results.push({ scenario, name, ok: !!ok, detail: String(detail) });
    console.log(`${ok ? 'ok  ' : 'FAIL'} [${scenario}] ${name}${detail ? `  (${detail})` : ''}`);
    return !!ok;
}

function writeResult(scenario, extra = {}) {
    fs.mkdirSync(env.out, { recursive: true });
    const mine = results.filter((r) => r.scenario === scenario);
    fs.writeFileSync(path.join(env.out, `${scenario}.json`), JSON.stringify({ scenario, checks: mine, ...extra }, null, 2) + '\n');
    return mine.every((r) => r.ok);
}

module.exports = {
    ROOT, SAMPLES, env, sleep, call, signIn, bearer, soilPlan, firstProfile, card, percentile, stats, rssMb, pidOf,
    establishedTo, record, writeResult, results,
};
