/**
 * A phone on a slow connection shows a page seconds before its scripts run. Until then the browser itself would send
 * a form: with every named field in the address, so in the history, in server logs and at every proxy on the way.
 * Holds the scripts back, fills every page's form, presses its button and Enter, and reads the address.
 *   BASE_URL=http://localhost:3001 node e2e/slow-network.cjs
 */
const { chromium } = require('playwright');

const BASE = process.env.BASE_URL || 'http://localhost:3001';
const PAGES = ['/', '/sign-in', '/soil-report', '/marketplace', '/inputs', '/account'];
const TYPED = 'typedearly';

(async () => {
    const browser = await chromium.launch();
    let failed = 0;
    for (const path of PAGES) {
        const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
        let release;
        const held = new Promise((done) => { release = done; });
        await page.route('**/_next/static/**/*.js', async (route) => { await held; await route.continue().catch(() => {}); });
        const seen = [];
        page.on('request', (r) => { if (r.isNavigationRequest()) seen.push(r.url()); });
        await page.goto(BASE + path, { waitUntil: 'commit' });
        await page.locator('main, h1, h2').first().waitFor();
        const fields = page.locator('form input:is([type=text], [type=tel]):enabled');
        for (let i = 0; i < await fields.count(); i++) await fields.nth(i).fill(TYPED);
        for (const number of await page.locator('form input[type=number]:enabled').all()) await number.fill('2');
        const button = page.locator('form button[type=submit]').first();
        if (await button.count()) await button.click({ force: true, noWaitAfter: true, timeout: 2000 }).catch(() => {});
        await page.waitForTimeout(500);
        if (await fields.count()) await fields.first().press('Enter', { timeout: 2000 }).catch(() => {});
        await page.waitForTimeout(500);
        const leaked = seen.find((url) => new URL(url).search.includes(TYPED));
        // Then the scripts arrive, and the form has to work after all.
        release();
        const works = await page.waitForFunction(() => !document.querySelector('form input:disabled'), null, { timeout: 15000 })
            .then(() => true, () => false);
        const problem = leaked ? `sent what was typed in the address: ${leaked}` : !works ? 'the form stays disabled' : '';
        console.log(`${problem ? 'FAIL' : 'ok  '} ${path}${problem ? `: ${problem}` : ''}`);
        failed += problem ? 1 : 0;
        await page.close();
    }
    await browser.close();
    process.exit(failed ? 1 : 0);
})();
