/**
 * Accessibility check: axe-core (WCAG 2.0, 2.1 and 2.2, levels A and AA) on every page, in each state a farmer
 * sees, at phone and desktop width. Needs the same running stack as smoke.cjs, plus the `axe-core` package.
 *
 *   BASE_URL=http://localhost:3001 node e2e/a11y.cjs        # about 30 s; exit 1 with any violation
 *
 * A clean run means no violation that a machine can find. It is not a conformance claim: nobody has used the app
 * with a screen reader yet.
 */
const { chromium } = require('playwright');
const { source: axeSource, version } = require('axe-core');
const path = require('path');

const BASE = process.env.BASE_URL || 'http://localhost:3001';
const CARD = path.resolve(__dirname, '../../ml/samples/synthetic-card-1.jpg');
const TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'];
let failures = 0;

async function audit(page, name) {
    await page.waitForLoadState('networkidle').catch(() => {});
    await page.evaluate(axeSource);
    const { violations, passes } = await page.evaluate((tags) => window.axe.run(document, { runOnly: { type: 'tag', values: tags } }), TAGS);
    console.log(`${violations.length ? 'FAIL' : 'ok  '} ${name} (${passes.length} rules passed)`);
    for (const v of violations) {
        failures += 1;
        console.log(`     ${v.impact} ${v.id}: ${v.help}`);
        for (const n of v.nodes.slice(0, 6)) {
            console.log(`       ${n.target.join(' ')}  ${n.html.replace(/\s+/g, ' ').slice(0, 140)}`);
            if (v.id === 'color-contrast') console.log(`         ${(n.any[0] || {}).message}`);
        }
        if (v.nodes.length > 6) console.log(`       and ${v.nodes.length - 6} more`);
    }
}

function expect(cond, name) {
    console.log(`${cond ? 'ok  ' : 'FAIL'} ${name}`);
    if (!cond) failures += 1;
}

async function signIn(page) {
    await page.goto(`${BASE}/sign-in`);
    const banner = page.getByTestId('demo-banner');
    await banner.waitFor();
    const code = ((await banner.innerText()).match(/code\s+(\d{6})/) || [])[1];
    await banner.getByRole('button').first().click();
    await page.getByRole('checkbox', { name: /privacy notice/ }).check();
    await page.getByRole('button', { name: 'Send code' }).click();
    await page.getByLabel(/6-digit code/).waitFor();
    await audit(page, 'sign-in, code step');
    await page.getByLabel(/6-digit code/).fill(code);
    await page.getByRole('button', { name: 'Sign in' }).click();
    await page.getByRole('button', { name: 'Sign out' }).waitFor();
}

async function run(browser, label, options, signedIn) {
    console.log(`# ${label}`);
    const context = await browser.newContext(options);
    const page = await context.newPage();
    for (const p of ['/', '/marketplace', '/inputs', '/sign-in', '/privacy', '/account', '/soil-report', '/no-such-page']) {
        await page.goto(`${BASE}${p}`);
        await audit(page, `${p}, signed out`);
    }
    await page.goto(`${BASE}/`);
    await page.getByRole('combobox').first().selectOption('ta');
    await page.waitForTimeout(200);
    // Only the translated part is Tamil: marking the whole page would make a screen reader read its English in a Tamil voice.
    const spoken = (locator) => locator.evaluate((e) => e.closest('[lang]').lang);
    expect(await spoken(page.locator('main h2').first()) === 'ta', 'text translated to Tamil is marked as Tamil');
    expect(await spoken(page.locator('header nav')) === 'en', 'the English menu stays marked as English');
    await audit(page, '/ in Tamil');

    await page.goto(`${BASE}/soil-report`);
    await page.locator('input[type=file]').setInputFiles(CARD);
    await page.getByRole('button', { name: 'Make my plan' }).click();
    await page.getByTestId('product-line').first().waitFor({ timeout: 60000 });
    expect(await spoken(page.getByTestId('product-line').first().locator('span').first()) === 'ta', 'the plan is marked as Tamil');
    await audit(page, '/soil-report with a plan');

    // One sign-in for both widths: smoke.cjs, run just before in CI, uses most of a demo number's five codes an hour.
    if (signedIn) await page.evaluate((items) => items.forEach(({ name, value }) => localStorage.setItem(name, value)), signedIn);
    else await signIn(page);
    await page.goto(`${BASE}/marketplace`);
    await page.getByRole('button', { name: 'Sell Crop' }).click();
    await page.getByLabel('Crop Name').fill('Accessibility check');
    await page.getByLabel('Total Quantity (kg)').fill('10');
    await page.getByLabel('Price per kg (₹)').fill('10');
    await audit(page, '/marketplace, sell form open');
    await page.getByRole('button', { name: 'Post Listing' }).click();
    await page.getByText('Accessibility check').first().waitFor();
    await audit(page, '/marketplace with my listing');
    await page.goto(`${BASE}/inputs`);
    await audit(page, '/inputs, signed in');
    await page.goto(`${BASE}/account`);
    await page.getByRole('heading').nth(1).waitFor();
    await audit(page, '/account, signed in');
    const { origins } = await context.storageState();
    await context.close();
    return origins[0].localStorage;
}

(async () => {
    console.log(`axe-core ${version}`);
    const browser = await chromium.launch(process.getuid && process.getuid() === 0 ? { args: ['--no-sandbox'] } : {});
    try {
        const signedIn = await run(browser, 'phone, 360 px', { viewport: { width: 360, height: 640 }, hasTouch: true, isMobile: true });
        await run(browser, 'desktop, 1280 px', { viewport: { width: 1280, height: 900 } }, signedIn);
    } finally {
        await browser.close();
    }
    console.log(failures ? `${failures} violations` : 'no violations');
    process.exit(failures ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(1); });
