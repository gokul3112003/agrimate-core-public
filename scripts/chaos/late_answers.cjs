'use strict';
/**
 * A slow answer that belongs to an earlier sign-in must not touch the current one. Browser-level, against a running
 * native stack with at least 10 demo numbers and TRUST_PROXY=1 (README.md in this folder, step 1):
 *
 *   node late_answers.cjs
 *
 * In each case the server answers at once, but the page's code gets that one answer only after the farmer has signed
 * out, or someone else has signed in on the same phone. Takes about 5 s. A demo number can ask for a code once in
 * 30 s, so wait that long before running it again on the same stack.
 */
const { chromium } = require('playwright');
const L = require('./lib.cjs');

const { env, call, bearer } = L;
const S = 'late-answers';
const digits = (i) => String(9999900001 + i);
const stored = (page, key) => page.evaluate((k) => localStorage.getItem(k), key);
const token = (page) => stored(page, 'agrimate_token');
const signOutButton = (page) => page.getByRole('banner').getByRole('button', { name: 'Sign out' });
const endOnServer = (t) => call('POST', `${env.api}/auth/sign-out`, { headers: bearer(t) });

async function session(i) {
    const s = await L.signIn(env.api, digits(i), { xff: `10.0.1.${i + 1}` });
    if (!s.ok) throw new Error(`sign-in of demo number ${i} failed at ${s.step}: ${s.res.status} ${s.res.text || ''}`);
    return s;
}

/** A page that already holds this session before anything is loaded. */
async function pageWith(browser, s, { withUser = true } = {}) {
    const localStorage = [{ name: 'agrimate_token', value: s.token }];
    if (withUser) localStorage.push({ name: 'agrimate_user', value: JSON.stringify(s.user) });
    const ctx = await browser.newContext({ storageState: { cookies: [], origins: [{ origin: new URL(env.web).origin, localStorage }] } });
    const page = await ctx.newPage();
    page.setDefaultTimeout(7000);
    return page;
}

/** Hold back the first answer whose URL contains `part`; call before page.goto(). */
async function hold(page, part, method) {
    await page.addInitScript(([urlPart, m]) => {
        const real = window.fetch;
        window.fetch = async (...args) => {
            const res = await real(...args);
            if (!window.__heldStatus && String(args[0]).includes(urlPart) && (!m || args[1]?.method === m)) {
                window.__heldStatus = res.status;
                await new Promise((r) => { window.__release = r; });
            }
            return res;
        };
    }, [part, method]);
    return {
        status: async () => (await page.waitForFunction(() => window.__heldStatus)).jsonValue(),
        release: async () => {
            await page.evaluate(() => window.__release()); // fails if the page was reloaded: then nothing is held
            await page.waitForTimeout(300);
        },
    };
}

/** Sign out in the header, then sign in as demo number i without a page load (a load would drop the held answer). */
async function changeTo(page, i, { signOutFirst = true } = {}) {
    if (signOutFirst) {
        await signOutButton(page).click();
        await page.getByRole('link', { name: 'Sign in', exact: true }).first().click();
    }
    const banner = page.getByTestId('demo-banner');
    await banner.waitFor();
    const code = (await banner.innerText()).match(/code\s+(\d{6})/)[1];
    await banner.getByRole('button').nth(i).click();
    await page.getByRole('checkbox', { name: /privacy notice/ }).check();
    await page.getByRole('button', { name: 'Send code' }).click();
    await page.getByLabel(/6-digit code/).fill(code);
    await page.getByRole('button', { name: 'Sign in', exact: true }).click();
    await signOutButton(page).waitFor();
    return token(page);
}

const cases = {
    'signed out while /auth/me (200) runs: stays signed out': async (b) => {
        const page = await pageWith(b, await session(0));
        const late = await hold(page, '/auth/me');
        await page.goto(`${env.web}/`);
        const status = await late.status();
        await signOutButton(page).click();
        await late.release();
        return [status === 200 && await token(page) === null && await signOutButton(page).count() === 0, `answer ${status}`];
    },
    'another farmer signs in while the first one\'s /auth/me (200) runs: the new session stays': async (b) => {
        const first = await session(1);
        const page = await pageWith(b, first);
        const late = await hold(page, '/auth/me');
        await page.goto(`${env.web}/`);
        const status = await late.status();
        const mine = await changeTo(page, 2);
        await late.release();
        const now = await token(page);
        return [status === 200 && mine !== first.token && now === mine, now === first.token ? 'the first farmer\'s session came back' : `answer ${status}`];
    },
    'new sign-in while an ended session\'s /auth/me (401) runs: the new session stays': async (b) => {
        const old = await session(3);
        await endOnServer(old.token);
        const page = await pageWith(b, old, { withUser: false });
        const late = await hold(page, '/auth/me');
        await page.goto(`${env.web}/sign-in`);
        const status = await late.status();
        const mine = await changeTo(page, 4, { signOutFirst: false });
        await late.release();
        return [status === 401 && await token(page) === mine && await signOutButton(page).count() === 1, `answer ${status}`];
    },
    'new sign-in while an ended session\'s listings request (401) runs: the new session stays': async (b) => {
        const old = await session(5);
        await endOnServer(old.token);
        const page = await pageWith(b, old);
        await page.route('**/auth/me', (r) => r.abort(), { times: 1 }); // or that 401 signs the farmer out first
        const late = await hold(page, '/api/listings/mine');
        await page.goto(`${env.web}/marketplace`);
        const status = await late.status();
        const mine = await changeTo(page, 6);
        await late.release();
        return [status === 401 && await token(page) === mine && await signOutButton(page).count() === 1, `answer ${status}`];
    },
    'another farmer signs in while a profile save (200) runs: not shown under the first one\'s name': async (b) => {
        const page = await pageWith(b, await session(7));
        const late = await hold(page, '/api/me', 'PATCH');
        await page.goto(`${env.web}/account`, { waitUntil: 'networkidle' }); // the form is filled in once the profile has loaded
        await page.getByLabel('Name', { exact: true }).fill(`First Farmer ${Date.now()}`);
        await page.getByRole('button', { name: 'Save details' }).click();
        const status = await late.status();
        await changeTo(page, 8);
        const mine = await stored(page, 'agrimate_user');
        await late.release();
        return [status === 200 && await stored(page, 'agrimate_user') === mine && !mine.includes('First Farmer'), `answer ${status}`];
    },
    'an ended session is still signed out when a page loads': async (b) => {
        const old = await session(9);
        await endOnServer(old.token);
        const page = await pageWith(b, old);
        await page.goto(`${env.web}/`);
        await page.waitForFunction(() => localStorage.getItem('agrimate_token') === null).catch(() => {});
        return [await token(page) === null && await signOutButton(page).count() === 0, ''];
    },
};

(async () => {
    const browser = await chromium.launch({
        ...(process.env.E2E_CHROME ? { executablePath: process.env.E2E_CHROME } : {}),
        ...(process.getuid && process.getuid() === 0 ? { args: ['--no-sandbox'] } : {}),
    });
    await Promise.all(Object.entries(cases).map(async ([name, run]) => {
        try { L.record(S, name, ...await run(browser)); } catch (e) { L.record(S, name, false, String(e).split('\n')[0].slice(0, 200)); }
    }));
    await browser.close();
    process.exit(L.writeResult(S) ? 0 : 1);
})();
