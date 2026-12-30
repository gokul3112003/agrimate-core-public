'use strict';
/**
 * Browser-level failure scenarios against a running native stack (see README.md in this folder for starting one):
 *
 *   node ui_chaos.cjs ml-kill      (a) the reader process is killed in the middle of a card upload
 *   node ui_chaos.cjs ml-slow      (b) the reader answers 30 s late, then never
 *   node ui_chaos.cjs api-restart  (d) the backend restarts while a farmer is signed in
 *   node ui_chaos.cjs db-outage    (c) Postgres is down while a farmer browses (PG_CLUSTER names the scratch cluster)
 *
 * Needs STACK_ENV (the stack.env of the stack) and the usual BASE_URL / API_URL / ML_URL. Writes <CHAOS_OUT>/<scenario>.json.
 * Exits non-zero when a check fails.
 */
const path = require('path');
const cp = require('child_process');
const { chromium } = require('playwright');
const L = require('./lib.cjs');

const { env, sleep, record, call } = L;
const SVC = path.join(__dirname, 'svc.sh');
const CARD = path.join(L.SAMPLES, 'synthetic-card-3-p2o5.jpg');
const svc = (...args) => cp.execFileSync('bash', [SVC, ...args], { env: process.env, encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'] });
const launch = () => chromium.launch({
    ...(process.env.E2E_CHROME ? { executablePath: process.env.E2E_CHROME } : {}),
    ...(process.getuid && process.getuid() === 0 ? { args: ['--no-sandbox'] } : {}),
});

async function newPage(browser, viewport = { width: 412, height: 860 }) {
    const ctx = await browser.newContext({ viewport });
    const page = await ctx.newPage();
    const errors = [];
    page.on('pageerror', (e) => errors.push(e.message));
    return { ctx, page, errors };
}

async function openSoilPage(page) {
    await page.goto(`${env.web}/soil-report`);
    await page.locator('#profile option').first().waitFor({ state: 'attached', timeout: 20000 });
    await page.setInputFiles('#file', CARD);
}
// Next.js keeps an empty role=alert element of its own on every page (its route announcer).
const alerts = (page) => page.locator('[role=alert]:not(#__next-route-announcer__)');
const planButton = (page) => page.locator('button[type=submit]').first();

async function mlKill(browser) {
    const S = 'ml-kill';
    const { ctx, page, errors } = await newPage(browser);
    await openSoilPage(page);
    const t0 = Date.now();
    const posted = page.waitForRequest((r) => r.url().endsWith('/api/soil-plan') && r.method() === 'POST');
    await planButton(page).click();
    await posted;
    await sleep(500); // the reader is in the middle of the card
    const pidBefore = svc('pid', 'ml').trim();
    svc('kill', 'ml');
    record(S, 'reader process killed with the upload in flight', !!pidBefore, `pid ${pidBefore}`);

    const alert = alerts(page);
    let text = '';
    try { await alert.waitFor({ timeout: 30000 }); text = (await alert.innerText()).trim(); } catch { /* none */ }
    record(S, 'the page shows an error (not a blank page or an endless spinner)', !!text, `${Date.now() - t0} ms after click: "${text}"`);
    record(S, 'the error says what to do next (try again / later)', /try again|later|retry|again in a/i.test(text), `"${text}"`);
    record(S, 'the error is in words a farmer can use (no URL or "ML service")', text && !/https?:\/\/|localhost|ML service/i.test(text), `"${text}"`);
    const btn = planButton(page);
    record(S, 'the button is usable again (retry without reloading)', (await btn.isEnabled()) && /Make my plan/.test(await btn.innerText()), await btn.innerText());

    const health = await call('GET', `${env.api}/health`);
    const listings = await call('GET', `${env.api}/api/listings`);
    record(S, 'backend and database unaffected: /health 200, db true', health.status === 200 && health.json && health.json.db === true, `${health.status} ${health.text.slice(0, 60)}`);
    record(S, 'backend still serves the marketplace feed', listings.status === 200, String(listings.status));
    const web = await call('GET', `${env.web}/marketplace`);
    record(S, 'web app still serves pages', web.status === 200, String(web.status));

    // The reader comes back: the same page, no reload.
    const tR = Date.now();
    svc('start', 'ml');
    const recoveredIn = Date.now() - tR;
    await btn.click();
    const result = page.getByTestId('plan-result');
    let status = null;
    try { await result.waitFor({ timeout: 120000 }); status = await result.getAttribute('data-status'); } catch { /* none */ }
    record(S, 'after the reader restarts, the same page gets a plan (no reload)', status === 'plan', `reader up in ${recoveredIn} ms, plan status ${status}`);
    record(S, 'no uncaught page error', errors.length === 0, errors.join('; ').slice(0, 200));
    await ctx.close();

    // Cold case: the reader is down when the page opens.
    svc('kill', 'ml');
    const cold = await newPage(browser);
    await cold.page.goto(`${env.web}/soil-report`);
    let coldText = '';
    try { await alerts(cold.page).waitFor({ timeout: 20000 }); coldText = (await alerts(cold.page).innerText()).trim(); } catch { /* none */ }
    record(S, 'page opened while the reader is down: it says so', !!coldText, `"${coldText}"`);
    svc('start', 'ml');
    await cold.page.waitForFunction(() => !document.querySelector('button[type=submit]').disabled, null, { timeout: 35000 }).catch(() => {});
    const stillDisabled = await planButton(cold.page).isDisabled();
    record(S, 'page opened while the reader was down recovers by itself once it is back (no manual reload)', !stillDisabled,
        stillDisabled ? 'button stays disabled and the profile list stays empty until the farmer reloads' : 'button enabled');
    await cold.ctx.close();
    return L.writeResult(S);
}

async function mlSlow(browser) {
    const S = 'ml-slow';
    const realPort = Number(process.env.ML_REAL_PORT || 4411);
    const control = `http://127.0.0.1:${process.env.PROXY_CONTROL_PORT || 4491}`;
    const mlPort = new URL(env.ml).port;
    // The reader moves to another port; the proxy takes its place on the port the web app was built for.
    svc('kill', 'ml');
    svc('start', 'ml', String(realPort));
    svc('start', 'proxy', mlPort, String(realPort), String(process.env.PROXY_CONTROL_PORT || 4491));
    try {
        const { ctx, page, errors } = await newPage(browser);
        await openSoilPage(page); // loaded at full speed
        await call('GET', `${control}/mode?delay=30000`);
        const t0 = Date.now();
        await planButton(page).click();
        await sleep(5000);
        const busyText = (await planButton(page).innerText()).trim();
        record(S, 'while the reader is slow the button says it is working and is disabled', /Reading the card/.test(busyText) && (await planButton(page).isDisabled()), `at 5 s: "${busyText}"`);
        const result = page.getByTestId('plan-result');
        let status = null;
        try { await result.waitFor({ timeout: 60000 }); status = await result.getAttribute('data-status'); } catch { /* none */ }
        const took = Date.now() - t0;
        record(S, 'a 30 s delay: the plan still arrives, nothing is lost', status === 'plan' && took >= 30000, `status ${status} after ${took} ms`);

        // Never answered: does the page ever give up?
        await call('GET', `${control}/mode?delay=0`);
        await page.reload();
        await page.locator('#profile option').first().waitFor({ state: 'attached', timeout: 20000 });
        await page.setInputFiles('#file', CARD);
        await call('GET', `${control}/mode?hang=1`);
        const tH = Date.now();
        await planButton(page).click();
        await sleep(5000);
        const open = JSON.parse((await call('GET', `${control}/stats`)).text);
        // The page's limit is CARD_TIMEOUT_MS = 120 s (frontend/src/lib/net.ts): it covers a slow upload and a full queue.
        await alerts(page).first().waitFor({ timeout: 130000 }).catch(() => {});
        const gaveUp = Date.now() - tH;
        const hangText = (await alerts(page).allInnerTexts()).join(' ').trim();
        record(S, 'reader that never answers: the page gives up with a message after its 120 s limit', /too long/.test(hangText) && gaveUp >= 115000,
            `after ${gaveUp} ms: "${hangText}"`);
        record(S, 'and the button can be pressed again', await planButton(page).isEnabled());
        record(S, 'the stalled request is one open connection on the reader side while the page waits', open.open >= 1, `proxy open=${open.open}`);
        await planButton(page).click(); // hangs again
        await sleep(1000);
        await ctx.close(); // the farmer closes the tab
        await sleep(2000);
        const after = JSON.parse((await call('GET', `${control}/stats`)).text);
        record(S, 'closing the page leaves no hung connection (proxy open=0, upstream aborted)', after.open === 0, JSON.stringify(after));
        record(S, 'the reader stays healthy under the slow client', (await call('GET', `http://127.0.0.1:${realPort}/health`)).status === 200);
        record(S, 'no uncaught page error', errors.length === 0, errors.join('; ').slice(0, 200));
    } finally {
        await call('GET', `${control}/mode?delay=0`);
        svc('stop', 'proxy');
        svc('kill', 'ml');
        svc('start', 'ml');
    }
    return L.writeResult(S);
}

async function signInUi(page, index = 1) {
    await page.goto(`${env.web}/sign-in`);
    const banner = page.getByTestId('demo-banner');
    await banner.waitFor();
    const code = ((await banner.innerText()).match(/code\s+(\d{6})/) || [])[1];
    await banner.getByRole('button').nth(index).click();
    await page.getByRole('checkbox', { name: /privacy notice/ }).check();
    await page.getByRole('button', { name: 'Send code' }).click();
    await page.getByLabel(/6-digit code/).fill(code);
    await page.getByRole('button', { name: 'Sign in' }).click();
    await page.getByRole('button', { name: 'Sign out' }).waitFor();
}

async function apiRestartUi(browser) {
    const S = 'api-restart-ui';
    const { ctx, page, errors } = await newPage(browser, { width: 1280, height: 900 });
    await signInUi(page, 45);
    const token = await page.evaluate(() => localStorage.getItem('agrimate_token'));
    record(S, 'signed in through the page', !!token);
    svc('kill', 'api'); // a crash, not a clean stop
    await sleep(500);
    // While it is down the page must not throw the farmer out or go blank.
    await page.goto(`${env.web}/marketplace`).catch(() => {});
    await page.waitForLoadState('domcontentloaded');
    const stillTokenWhileDown = await page.evaluate(() => localStorage.getItem('agrimate_token'));
    record(S, 'backend down: the saved sign-in is not thrown away by the page', !!stillTokenWhileDown, stillTokenWhileDown ? 'token kept' : 'token cleared');
    const tR = Date.now();
    svc('start', 'api');
    const upIn = Date.now() - tR;
    await page.reload();
    await page.getByRole('button', { name: 'Sign out' }).waitFor({ timeout: 20000 }).then(
        () => record(S, 'after the backend restarts the farmer is still signed in (same token, no new code)', true, `api back in ${upIn} ms`),
        () => record(S, 'after the backend restarts the farmer is still signed in (same token, no new code)', false, 'Sign out button missing after reload'));
    const me = await call('GET', `${env.api}/auth/me`, { headers: L.bearer(token) });
    record(S, 'the old token still answers /auth/me 200 after the restart', me.status === 200, String(me.status));
    record(S, 'no uncaught page error', errors.length === 0, errors.join('; ').slice(0, 200));
    await ctx.close();
    return L.writeResult(S);
}

async function dbOutageUi(browser) {
    const S = 'db-outage-ui';
    const cluster = process.env.PG_CLUSTER;
    const ver = process.env.PG_VERSION || '16';
    if (!cluster) throw new Error('PG_CLUSTER (the scratch cluster) is not set');
    const { ctx, page, errors } = await newPage(browser, { width: 1280, height: 900 });
    await signInUi(page, 46);
    await page.goto(`${env.web}/marketplace`);
    await page.getByRole('button', { name: 'Sell Crop' }).waitFor();
    cp.execFileSync('pg_ctlcluster', [ver, cluster, 'stop', '-m', 'fast']);
    try {
        await page.reload();
        await sleep(3000);
        const body = (await page.locator('body').innerText()).replace(/\s+/g, ' ');
        record(S, 'database down: the marketplace page still renders (not blank, not a crash page)', body.length > 200, `${body.length} characters`);
        record(S, 'database down: the page does not sign the farmer out', !!(await page.evaluate(() => localStorage.getItem('agrimate_token'))));
        await page.getByRole('button', { name: 'Sell Crop' }).click().catch(() => {});
        await page.getByLabel('Crop Name').fill('Outage crop').catch(() => {});
        await page.getByLabel('Total Quantity (kg)').fill('10').catch(() => {});
        await page.getByLabel('Price per kg (₹)').fill('10').catch(() => {});
        await page.getByRole('button', { name: 'Post Listing' }).click().catch(() => {});
        await sleep(2500);
        const shown = await alerts(page).allInnerTexts();
        record(S, 'database down: posting a listing shows an error message', shown.length > 0, JSON.stringify(shown).slice(0, 200));
    } finally {
        cp.execFileSync('pg_ctlcluster', [ver, cluster, 'start']);
    }
    const t0 = Date.now();
    for (;;) { const h = await call('GET', `${env.api}/health`, { timeoutMs: 3000 }); if (h.status === 200) break; if (Date.now() - t0 > 30000) break; await sleep(500); }
    await page.reload();
    await page.getByRole('button', { name: 'Sign out' }).waitFor({ timeout: 20000 }).then(
        () => record(S, 'database back: the same page and sign-in work again without a new code', true, `health ok ${Date.now() - t0} ms after start`),
        () => record(S, 'database back: the same page and sign-in work again without a new code', false, 'signed out'));
    record(S, 'no uncaught page error', errors.length === 0, errors.join('; ').slice(0, 200));
    await ctx.close();
    return L.writeResult(S);
}

(async () => {
    const which = process.argv[2];
    const fns = { 'ml-kill': mlKill, 'ml-slow': mlSlow, 'api-restart': apiRestartUi, 'db-outage': dbOutageUi };
    if (!fns[which]) { console.error(`usage: ui_chaos.cjs ${Object.keys(fns).join('|')}`); process.exit(2); }
    const browser = await launch();
    let ok = false;
    try { ok = await fns[which](browser); } catch (e) { record(which, 'scenario ran to the end', false, String(e && e.stack || e).split('\n').slice(0, 3).join(' | ')); L.writeResult(which); }
    await browser.close();
    process.exit(ok ? 0 : 1);
})();
