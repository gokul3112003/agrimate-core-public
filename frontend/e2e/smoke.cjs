/**
 * End-to-end smoke test of the farmer app in a real browser, against a running
 * stack (docker compose up, or the three services started by hand) with the
 * backend in demo sign-in mode.
 *
 *   BASE_URL=http://localhost:3001 node e2e/smoke.cjs
 *
 * Needs the `playwright` package and its Chromium (npx playwright install chromium).
 * Exits non-zero on the first failed step and leaves a screenshot in e2e/out/.
 *
 * Environment (all optional):
 *   BASE_URL      the web app (default http://localhost:3001)
 *   API_URL       the backend, for the token checks (default http://localhost:3000)
 *   E2E_MOBILE=1  or --mobile: a 360x640 phone with touch emulation; every click becomes a tap
 *   E2E_CHROME    path to a Chrome/Chromium binary to use instead of Playwright's own
 *   E2E_NO_SANDBOX=1  pass --no-sandbox (needed as root, and in some containers; automatic when root)
 *   E2E_OUT       where failure screenshots and traces go (default frontend/e2e/out)
 *   E2E_TRACE=0   switch off the failure trace (a small DOM-snapshot trace, written only when a step fails)
 */
const { chromium } = require('playwright');
const path = require('path');
const fs = require('fs');

const BASE = process.env.BASE_URL || 'http://localhost:3001';
const CARD = path.resolve(__dirname, '../../ml/samples/synthetic-card-3-p2o5.jpg');
const PPM_CARD = path.resolve(__dirname, '../../ml/samples/synthetic-card-5-ppm-stain.jpg');
const LOWERED_CARD = path.resolve(__dirname, '../../ml/samples/synthetic-card-6-lowered.jpg');
const OUT = path.resolve(process.env.E2E_OUT || path.join(__dirname, 'out'));
fs.mkdirSync(OUT, { recursive: true });

const MOBILE = process.env.E2E_MOBILE === '1' || process.argv.includes('--mobile');
const VIEWPORT = MOBILE ? { width: 360, height: 640 } : { width: 1280, height: 900 };
// A phone: touch events, mobile viewport meta handling, a phone user agent.
const CONTEXT_OPTIONS = MOBILE
    ? {
        viewport: VIEWPORT, hasTouch: true, isMobile: true, deviceScaleFactor: 2,
        userAgent: 'Mozilla/5.0 (Linux; Android 13; Pixel 5) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Mobile Safari/537.36',
    }
    : { viewport: VIEWPORT };
const TRACE = process.env.E2E_TRACE !== '0';
const LAUNCH_OPTIONS = {};
if (process.env.E2E_CHROME) LAUNCH_OPTIONS.executablePath = process.env.E2E_CHROME;
if (process.env.E2E_NO_SANDBOX === '1' || (process.getuid && process.getuid() === 0)) LAUNCH_OPTIONS.args = ['--no-sandbox'];

const crop = `E2E Paddy ${Date.now() % 100000}`;
let page;
let context;
let traceOpen = false;
let step = 0;

async function saveTrace(name) {
    if (!traceOpen) return;
    traceOpen = false;
    await context.tracing.stop(name ? { path: path.join(OUT, name) } : undefined).catch(() => {});
}

async function check(name, fn) {
    step += 1;
    const t0 = Date.now();
    try {
        await fn();
        console.log(`ok ${step} - ${name} (${Date.now() - t0} ms)`);
    } catch (err) {
        console.log(`not ok ${step} - ${name}\n  ${String(err && err.message || err).split('\n').join('\n  ')}`);
        if (page) await page.screenshot({ path: path.join(OUT, `fail-${step}.png`), fullPage: true }).catch(() => {});
        await saveTrace(`fail-${step}-trace.zip`);
        throw err;
    }
}

function expect(cond, msg) {
    if (!cond) throw new Error(msg);
}

async function noSideScroll(p, label) {
    const { sw, iw } = await p.evaluate(() => ({ sw: document.documentElement.scrollWidth, iw: window.innerWidth }));
    expect(sw <= iw + 1, `${label}: page scrolls sideways at ${iw}px (content ${sw}px)`);
}

// When each demo number last asked for a code: the server refuses a new one within 30 s, and
// every refused request also counts against the 10-per-15-minutes sign-in limit per IP.
const lastSend = {};
async function waitForResendGap(numberIndex) {
    const left = (lastSend[numberIndex] || 0) + 31000 - Date.now();
    if (left > 0) await new Promise((r) => setTimeout(r, left));
    lastSend[numberIndex] = Date.now();
}

/**
 * Makes the next page load hold back one answer: the request runs as usual, but the page's code gets the
 * response only when release() is called. This is what a slow phone connection does.
 */
async function holdNextAnswer(p, urlPart) {
    await p.addInitScript(() => {
        const part = sessionStorage.getItem('e2e_hold');
        if (!part) return;
        sessionStorage.removeItem('e2e_hold');
        const real = window.fetch;
        window.fetch = async (...args) => {
            const res = await real(...args);
            if (!window.__heldStatus && String(args[0]).includes(part)) {
                window.__heldStatus = res.status;
                await new Promise((r) => { window.__release = r; });
            }
            return res;
        };
    });
    await p.evaluate((part) => sessionStorage.setItem('e2e_hold', part), urlPart);
    return {
        status: async () => (await p.waitForFunction(() => window.__heldStatus)).jsonValue(),
        release: async () => {
            await p.evaluate(() => window.__release()); // fails if the page was reloaded: then nothing is held
            await p.waitForTimeout(300);
        },
    };
}

const PLACE = 'GPS-13.0827N-80.2707E';

/** In the page: the card on a table, 4000 x 3000, stored turned a quarter to the left, as a phone held upright saves it. */
async function sidewaysPhoto(cardBase64) {
    const bytes = Uint8Array.from(atob(cardBase64), (c) => c.charCodeAt(0));
    const card = await createImageBitmap(new Blob([bytes], { type: 'image/jpeg' }));
    const canvas = document.createElement('canvas');
    [canvas.width, canvas.height] = [4000, 3000];
    const ctx = canvas.getContext('2d');
    ctx.translate(0, 3000);
    ctx.rotate(-Math.PI / 2); // from here on: 3000 wide, 4000 high
    ctx.fillStyle = '#5b4a3a';
    ctx.fillRect(0, 0, 3000, 4000);
    const scale = Math.min(2700 / card.width, 3600 / card.height);
    ctx.drawImage(card, (3000 - card.width * scale) / 2, (4000 - card.height * scale) / 2, card.width * scale, card.height * scale);
    const img = ctx.getImageData(0, 0, 4000, 3000); // sensor noise: it also makes the file as large as a real one
    for (let i = 0, r = 1; i < img.data.length; i += 4) {
        r = (r * 16807) % 2147483647;
        const n = (r % 25) - 12;
        img.data[i] += n; img.data[i + 1] += n; img.data[i + 2] += n;
    }
    ctx.putImageData(img, 0, 0);
    const blob = await new Promise((done) => canvas.toBlob(done, 'image/jpeg', 0.97));
    return new Promise((done) => {
        const reader = new FileReader();
        reader.onload = () => done(String(reader.result).split(',')[1]);
        reader.readAsDataURL(blob);
    });
}

/** Add what a camera adds: an Exif block that says "turn a quarter to the right to view", and a place. */
function asPhoneSaves(jpeg) {
    const tiff = Buffer.alloc(26);
    tiff.write('II*\0', 0, 'latin1');
    tiff.writeUInt32LE(8, 4); // the first directory starts at byte 8
    tiff.writeUInt16LE(1, 8); // and has one entry:
    tiff.writeUInt16LE(0x0112, 10); // orientation
    tiff.writeUInt16LE(3, 12);
    tiff.writeUInt32LE(1, 14);
    tiff.writeUInt16LE(6, 18);
    const exif = Buffer.concat([Buffer.from('Exif\0\0', 'latin1'), tiff, Buffer.from(PLACE)]);
    const head = Buffer.from([0xff, 0xe1, 0, 0]);
    head.writeUInt16BE(exif.length + 2, 2);
    return Buffer.concat([jpeg.subarray(0, 2), head, exif, jpeg.subarray(2)]);
}

async function signIn(p, next = '', numberIndex = 1) {
    await p.goto(`${BASE}/sign-in${next}`);
    const banner = p.getByTestId('demo-banner');
    await banner.waitFor();
    const text = await banner.innerText();
    const code = (text.match(/code\s+(\d{6})/) || [])[1];
    expect(code, `demo banner shows no code: ${text}`);
    // The second demo number: the first one is still inside its 30 s resend gap after the wrong-code step.
    await banner.getByRole('button').nth(numberIndex).click();
    await p.getByRole('checkbox', { name: /privacy notice/ }).check();
    await waitForResendGap(numberIndex);
    await p.getByRole('button', { name: 'Send code' }).click();
    await p.getByLabel(/6-digit code/).fill(code);
    await p.getByRole('button', { name: 'Sign in' }).click();
    await p.getByRole('button', { name: 'Sign out' }).waitFor();
}

(async () => {
    const browser = await chromium.launch(LAUNCH_OPTIONS);
    context = await browser.newContext(CONTEXT_OPTIONS);
    page = await context.newPage();
    if (MOBILE) {
        // Touch emulation: a farmer taps, so every locator click in this run is a tap.
        const Locator = page.locator('body').constructor;
        Locator.prototype.click = function tapInsteadOfClick(options) { return this.tap(options); };
        console.log('# mobile: 360x640, touch emulation, clicks are taps');
    }
    if (TRACE) {
        await context.tracing.start({ screenshots: false, snapshots: true, sources: false });
        traceOpen = true;
    }
    page.on('dialog', (d) => d.accept());
    const errors = [];
    page.on('pageerror', (e) => errors.push(e.message));
    // Anything the Content-Security-Policy blocks is a bug: either an attack or our own script without the nonce.
    const blocked = [];
    await context.exposeFunction('reportCspViolation', (v) => blocked.push(v));
    await context.addInitScript(() => {
        document.addEventListener('securitypolicyviolation', (e) => window.reportCspViolation(`${e.violatedDirective} ${e.blockedURI}`));
    });

    try {
        await check('signed out: order and sell buttons ask for sign-in', async () => {
            await page.goto(`${BASE}/inputs`);
            await page.getByRole('link', { name: 'Sign in to request' }).first().waitFor();
            await page.goto(`${BASE}/marketplace`);
            await page.getByRole('link', { name: 'Sign in to sell' }).waitFor();
        });

        await check('no code is sent until the privacy notice is accepted (unticked by default)', async () => {
            await page.goto(`${BASE}/sign-in`);
            const banner = page.getByTestId('demo-banner');
            await banner.getByRole('button').first().click();
            const box = page.getByRole('checkbox', { name: /privacy notice/ });
            expect(!(await box.isChecked()), 'consent box is pre-ticked');
            expect(await page.getByRole('button', { name: 'Send code' }).isDisabled(), 'Send code works without consent');
            // the notice opens on its own page, with its version
            await page.goto(`${BASE}/privacy`);
            await page.getByTestId('notice-version').waitFor();
            const notice = await page.locator('article').innerText();
            for (const must of ['Mobile number', 'Delete my account', 'Data Protection Board', 'One year']) {
                expect(notice.includes(must), `privacy notice does not mention "${must}"`);
            }
        });

        await check('wrong code is refused; asking again too soon shows a countdown', async () => {
            await page.goto(`${BASE}/sign-in`);
            const banner = page.getByTestId('demo-banner');
            await banner.getByRole('button').first().click();
            await page.getByRole('checkbox', { name: /privacy notice/ }).check();
            lastSend[0] = Date.now();
            await page.getByRole('button', { name: 'Send code' }).click();
            await page.getByLabel(/6-digit code/).fill('000000');
            await page.getByRole('button', { name: 'Sign in' }).click();
            await page.getByRole('alert').filter({ hasText: /wrong or has expired/ }).waitFor();
            await page.getByRole('button', { name: 'Change number' }).click();
            await page.getByRole('button', { name: /^Wait \d+ s$/ }).waitFor();
        });

        await check('demo sign-in, and an off-site ?next is ignored', async () => {
            await signIn(page, '?next=//evil.example');
            await page.waitForURL((u) => u.origin === new URL(BASE).origin);
        });

        await check('sell a crop: it shows in your listings and the public feed', async () => {
            await page.goto(`${BASE}/marketplace`);
            await page.getByRole('button', { name: 'Sell Crop' }).click();
            await page.getByLabel('Crop Name').fill(crop);
            await page.getByLabel('Total Quantity (kg)').fill('500');
            await page.getByLabel('Price per kg (₹)').fill('25.5');
            await page.getByRole('button', { name: 'Post Listing' }).click();
            const row = page.getByTestId('my-listing').filter({ hasText: crop });
            await row.getByText('Active', { exact: true }).waitFor();
            await page.locator('h3', { hasText: crop }).waitFor();
        });

        await check('edit price, then sale agreed, then sold', async () => {
            const row = page.getByTestId('my-listing').filter({ hasText: crop });
            await row.getByRole('button', { name: 'Edit' }).click();
            await row.getByLabel('Price per kg in rupees').fill('27');
            await row.getByRole('button', { name: 'Save' }).click();
            await row.getByText('₹27/kg').waitFor();
            await row.getByRole('button', { name: 'Sale agreed' }).click();
            await row.locator('span', { hasText: 'Sale agreed' }).waitFor();
            await row.getByRole('button', { name: 'Mark sold' }).click();
            await row.getByText('Sold', { exact: true }).waitFor();
            expect(await row.getByRole('button').count() === 0, 'a sold listing still offers actions');
        });

        await check('cancel a second listing', async () => {
            await page.getByRole('button', { name: 'Sell Crop' }).click();
            await page.getByLabel('Crop Name').fill(`${crop} B`);
            await page.getByLabel('Total Quantity (kg)').fill('100');
            await page.getByLabel('Price per kg (₹)').fill('20');
            await page.getByRole('button', { name: 'Post Listing' }).click();
            const row = page.getByTestId('my-listing').filter({ hasText: `${crop} B` });
            await row.getByRole('button', { name: 'Cancel' }).click();
            await row.getByText('Cancelled', { exact: true }).waitFor();
        });

        await check('request urea: server total, then cancel the draft', async () => {
            await page.goto(`${BASE}/inputs`);
            // The catalogue card, not an earlier order for the same product (re-runs on one stack).
            const card = page.locator('div.bg-white', { hasText: 'Urea 46% N', has: page.getByRole('button', { name: 'Request this' }) }).last();
            await card.getByRole('button', { name: 'Request this' }).click();
            await page.getByLabel('Order Quantity').fill('3');
            await page.getByRole('button', { name: 'Confirm Request' }).click();
            await page.getByText('₹799.50').first().waitFor();
            await page.getByRole('button', { name: 'Done' }).click();
            const row = page.getByTestId('my-order').filter({ hasText: 'Urea 46% N' }).first();
            await row.getByText('Draft', { exact: true }).waitFor();
            await row.getByRole('button', { name: 'Cancel' }).click();
            await row.getByText('Cancelled', { exact: true }).waitFor();
        });

        await check('soil card photo -> offline read -> fertilizer plan', async () => {
            await page.goto(`${BASE}/soil-report`);
            await page.locator('#profile option').first().waitFor({ state: 'attached' });
            await page.setInputFiles('#file', CARD);
            await page.getByRole('button', { name: 'Make my plan' }).click();
            const result = page.getByTestId('plan-result');
            await result.waitFor({ timeout: 120000 });
            const status = await result.getAttribute('data-status');
            expect(status === 'plan', `expected a plan, got ${status}: ${await result.innerText()}`);
            expect(await page.getByTestId('product-line').count() >= 1, 'plan has no product lines');
            await page.getByTestId('reader-panel').locator('summary').click();
            const panel = await page.getByTestId('reader-panel').innerText();
            expect(/Phosphorus \(P\)\s+Read/.test(panel), `P was not read: ${panel}`);
            await page.screenshot({ path: path.join(OUT, 'soil-plan.png'), fullPage: true });
        });

        await check('a 12-megapixel phone photo over 5 MB is made smaller, turned upright and read right', async () => {
            const printed = JSON.parse(fs.readFileSync(path.join(path.dirname(CARD), 'labels.json'), 'utf8'))[path.basename(CARD)].fields;
            await page.addInitScript(() => {
                const real = window.fetch;
                window.fetch = async (url, init) => {
                    const f = init?.body instanceof FormData ? init.body.get('file') : null;
                    if (f) window.__sent = { bytes: f.size, type: f.type, head: new TextDecoder('latin1').decode(await f.slice(0, 4096).arrayBuffer()) };
                    return real(url, init);
                };
            });
            await page.goto(`${BASE}/soil-report`);
            await page.locator('#profile option').first().waitFor({ state: 'attached' });
            const photo = asPhoneSaves(Buffer.from(await page.evaluate(sidewaysPhoto, fs.readFileSync(CARD).toString('base64')), 'base64'));
            expect(photo.length > 5 * 1024 * 1024, `the test photo is only ${photo.length} bytes`);
            await page.setInputFiles('#file', { name: 'IMG_0001.jpg', mimeType: 'image/jpeg', buffer: photo });
            const answer = page.waitForResponse((r) => r.url().endsWith('/api/soil-plan') && r.request().method() === 'POST', { timeout: 120000 });
            answer.catch(() => {}); // when the page refuses the photo there is no answer; the next lines say so
            await page.getByRole('button', { name: 'Make my plan' }).click();
            const result = page.getByTestId('plan-result').or(page.getByText(/The limit is|Choose a photo or PDF/));
            await result.waitFor({ timeout: 120000 });
            const sent = await page.evaluate(() => window.__sent);
            expect(sent, `nothing was sent: ${await result.innerText()}`);
            expect(sent.type === 'image/jpeg' && sent.bytes < 1.5 * 1024 * 1024, `sent ${sent.bytes} bytes of ${sent.type}`);
            expect(!sent.head.includes('Exif') && !sent.head.includes(PLACE), 'the camera data was sent along');
            const read = (await (await answer).json()).extraction;
            for (const f of ['ph', 'ec', 'organic_carbon', 'nitrogen', 'phosphorus', 'potassium']) {
                expect(read[f].value === printed[f].value, `${f}: the card says ${printed[f].value}, the reader says ${read[f].value}`);
            }
        });

        await check('typed values with a missing K asks instead of guessing', async () => {
            await page.goto(`${BASE}/soil-report`);
            await page.locator('#profile option').first().waitFor({ state: 'attached' });
            await page.getByRole('button', { name: 'Type the values instead' }).click();
            await page.getByLabel('N (kg/ha)').fill('240');
            await page.getByLabel('P₂O₅ (kg/ha)').fill('40');
            await page.getByRole('button', { name: 'Make my plan' }).click();
            const result = page.getByTestId('plan-result');
            await result.waitFor();
            expect(await result.getAttribute('data-status') === 'needs_input', 'missing K did not ask');
            await page.getByLabel('potassium value').fill('250');
            await page.getByRole('button', { name: 'Continue' }).click();
            await page.locator('[data-testid="plan-result"][data-status="plan"]').waitFor();
        });

        await check('a stained value on a ppm card: the answer box uses the unit on the card', async () => {
            const printed = JSON.parse(fs.readFileSync(path.join(path.dirname(CARD), 'labels.json'), 'utf8'))[path.basename(PPM_CARD)].fields;
            const open = async () => {
                await page.goto(`${BASE}/soil-report`);
                await page.locator('#profile option').first().waitFor({ state: 'attached' });
                await page.selectOption('#profile', 'tn-rice-kharif-noyyal');
            };
            const plan = async () => {
                await page.locator('[data-testid="plan-result"][data-status="plan"]').waitFor();
                return page.getByTestId('product-line').allInnerTexts();
            };
            // the right answer: the card's values typed in kg/ha
            await open();
            await page.getByRole('button', { name: 'Type the values instead' }).click();
            await page.getByLabel('The card prints P and K as oxides').uncheck();
            await page.getByLabel('N (kg/ha)').fill(String(printed.nitrogen.kg_ha));
            await page.getByLabel('P (kg/ha)', { exact: true }).fill(String(printed.phosphorus.kg_ha));
            await page.getByLabel('K (kg/ha)', { exact: true }).fill(String(printed.potassium.kg_ha));
            await page.getByRole('button', { name: 'Make my plan' }).click();
            const want = await plan();
            // the photo: phosphorus is stained, and the farmer types the number as printed (ppm)
            await open();
            await page.setInputFiles('#file', PPM_CARD);
            await page.getByRole('button', { name: 'Make my plan' }).click();
            await page.getByLabel('phosphorus value').waitFor({ timeout: 120000 });
            const unit = await page.getByLabel('phosphorus unit').inputValue();
            expect(unit === 'ppm', `the box starts at "${unit}", the card prints ppm`);
            await page.getByLabel('phosphorus value').fill(printed.phosphorus.value_text);
            await page.getByRole('button', { name: 'Continue' }).click();
            const got = await plan();
            expect(JSON.stringify(got) === JSON.stringify(want), `got ${got}, the card's values give ${want}`);
        });

        await check('P₂O₅ with its small digits lost: the farmer says which form is printed, nothing is assumed', async () => {
            const printed = JSON.parse(fs.readFileSync(path.join(path.dirname(CARD), 'labels.json'), 'utf8'))[path.basename(LOWERED_CARD)].fields;
            const open = async () => {
                await page.goto(`${BASE}/soil-report`);
                await page.locator('#profile option').first().waitFor({ state: 'attached' });
                await page.selectOption('#profile', 'tn-rice-kharif-noyyal');
            };
            const plan = async () => {
                await page.locator('[data-testid="plan-result"][data-status="plan"]').waitFor();
                return page.getByTestId('product-line').allInnerTexts();
            };
            // the right answer: the card's values typed in kg/ha of P and K
            await open();
            await page.getByRole('button', { name: 'Type the values instead' }).click();
            await page.getByLabel('The card prints P and K as oxides').uncheck();
            await page.getByLabel('N (kg/ha)').fill(String(printed.nitrogen.kg_ha));
            await page.getByLabel('P (kg/ha)', { exact: true }).fill(String(printed.phosphorus.kg_ha));
            await page.getByLabel('K (kg/ha)', { exact: true }).fill(String(printed.potassium.kg_ha));
            await page.getByRole('button', { name: 'Make my plan' }).click();
            const want = await plan();
            // the photo: "(P₂O₅)" is only half read, so the page has to ask
            await open();
            await page.setInputFiles('#file', LOWERED_CARD);
            await page.getByRole('button', { name: 'Make my plan' }).click();
            const basis = page.getByLabel('phosphorus printed as');
            await basis.waitFor({ timeout: 120000 });
            expect(await basis.inputValue() === '', `the choice starts at "${await basis.inputValue()}"`);
            await page.getByLabel('phosphorus value').fill(printed.phosphorus.value_text);
            if (await page.getByLabel('phosphorus unit').inputValue() === '') await page.selectOption('[aria-label="phosphorus unit"]', 'kg/ha');
            await page.getByRole('button', { name: 'Continue' }).click();
            await page.getByText('Choose P or P₂O₅, as printed on the card.').waitFor();
            expect(await page.getByTestId('plan-result').getAttribute('data-status') === 'needs_input', 'a plan without the choice');
            await basis.selectOption('P2O5');
            await page.getByRole('button', { name: 'Continue' }).click();
            const got = await plan();
            expect(JSON.stringify(got) === JSON.stringify(want), `got ${got}, the card's values give ${want}`);
        });

        await check('a nitrogen of 0 is not a measurement: no plan until a real value is typed', async () => {
            await page.goto(`${BASE}/soil-report`);
            await page.locator('#profile option').first().waitFor({ state: 'attached' });
            await page.selectOption('#profile', 'tn-rice-kharif-noyyal');
            await page.getByRole('button', { name: 'Type the values instead' }).click();
            await page.getByLabel('The card prints P and K as oxides').uncheck();
            await page.getByLabel('N (kg/ha)').fill('0');
            await page.getByLabel('P (kg/ha)', { exact: true }).fill('20');
            await page.getByLabel('K (kg/ha)', { exact: true }).fill('250');
            const answered = async (button) => {
                const reply = page.waitForResponse((r) => r.request().method() === 'POST' && /soil/.test(r.url()));
                await page.getByRole('button', { name: button }).click();
                const body = await (await reply).json();
                return { status: body.status, reasons: (body.questions || []).map((q) => `${q.field} ${q.reason}`).join() };
            };
            const first = await answered('Make my plan');
            expect(first.status !== 'plan' && first.reasons === 'nitrogen not_tested', `0 gave ${JSON.stringify(first)}`);
            await page.getByText('usually means the laboratory did not test it').first().waitFor();
            await page.getByLabel('nitrogen value').fill('0');          // "yes, the card says 0"
            const again = await answered('Continue');
            expect(again.status !== 'plan', 'a confirmed 0 became a plan');
            await page.getByLabel('nitrogen value').fill('212');
            await page.getByRole('button', { name: 'Continue' }).click();
            await page.locator('[data-testid="plan-result"][data-status="plan"]').waitFor();
        });

        await check('phone width: no sideways scroll on any page', async () => {
            await page.setViewportSize({ width: 360, height: 780 });
            for (const p of ['/', '/marketplace', '/inputs', '/soil-report', '/account', '/privacy', '/sign-in']) {
                await page.goto(`${BASE}${p}`);
                await page.waitForLoadState('networkidle');
                await noSideScroll(page, p);
            }
            await page.setViewportSize(VIEWPORT);
        });

        await check('account: what is typed on a slow connection is not wiped when the sign-in is confirmed', async () => {
            const late = await holdNextAnswer(page, '/auth/me');
            await page.goto(`${BASE}/account`);
            const name = page.getByLabel('Name', { exact: true });
            expect(await late.status() === 200, 'the session is not valid');
            await page.getByText('this device').first().waitFor();
            await name.fill('Typed early');
            await late.release();
            await page.waitForTimeout(700);
            expect(await name.inputValue() === 'Typed early', `the form was reset to "${await name.inputValue()}"`);
        });

        await check('account: two devices listed; the export holds the listing', async () => {
            // a second browser = a second device
            const other = await browser.newContext(CONTEXT_OPTIONS);
            const p2 = await other.newPage();
            await signIn(p2); // the same demo number as this page
            await other.close();
            await page.goto(`${BASE}/account`);
            await page.getByTestId('session-row').nth(1).waitFor();
            expect(await page.getByTestId('session-row').filter({ hasText: 'this device' }).count() === 1, 'current device not marked');
            const [download] = await Promise.all([page.waitForEvent('download'), page.getByRole('button', { name: 'Download my data' }).click()]);
            const data = JSON.parse(fs.readFileSync(await download.path(), 'utf8'));
            expect(data.listings.some((l) => l.crop_type === crop), 'export misses the listing');
            expect(data.consents.length >= 1, 'export misses the consent record');
            expect(!JSON.stringify(data).includes('code_hash'), 'export leaks the code hash');
        });

        await check('sign out ends the session on the server, and a late answer does not bring it back', async () => {
            const token = await page.evaluate(() => localStorage.getItem('agrimate_token'));
            const api = process.env.API_URL || 'http://localhost:3000';
            // On the home page: the marketplace asks for "my listings" again, gets a 401 and hides the mistake.
            const late = await holdNextAnswer(page, '/auth/me');
            await page.goto(`${BASE}/`);
            expect(await late.status() === 200, 'the session was not valid before signing out');
            await page.getByRole('button', { name: 'Sign out' }).click();
            await page.getByRole('button', { name: 'Sign out' }).waitFor({ state: 'detached' });
            await late.release();
            expect(await page.evaluate(() => localStorage.getItem('agrimate_token')) === null, 'a late /auth/me answer stored the old session again');
            expect(await page.getByRole('button', { name: 'Sign out' }).count() === 0, 'a late /auth/me answer signed the farmer back in');
            const status = await (async () => {
                for (let i = 0; i < 20; i++) {
                    const r = await fetch(`${api}/auth/me`, { headers: { Authorization: `Bearer ${token}` } });
                    if (r.status === 401) return 401;
                    await new Promise((res) => setTimeout(res, 250));
                }
                return 200;
            })();
            expect(status === 401, 'the token still works after signing out');
        });

        await check('a late refusal of an old session does not end a new sign-in', async () => {
            const part = (o) => Buffer.from(JSON.stringify(o)).toString('base64url');
            const old = `${part({ alg: 'HS256', typ: 'JWT' })}.${part({ exp: Math.floor(Date.now() / 1000) + 86400 })}.AAAA`; // not expired, and refused by the server
            const late = await holdNextAnswer(page, '/auth/me');
            await page.evaluate((t) => localStorage.setItem('agrimate_token', t), old);
            await signIn(page, '', 0);
            expect(await late.status() === 401, 'the old session was not refused');
            const token = await page.evaluate(() => localStorage.getItem('agrimate_token'));
            await late.release();
            expect(token && await page.evaluate(() => localStorage.getItem('agrimate_token')) === token, 'the new session was thrown away');
            expect(await page.getByRole('button', { name: 'Sign out' }).count() === 1, 'the farmer was signed out');
        });

        await check('delete my account: data gone, signed out, token refused', async () => {
            const token = await page.evaluate(() => localStorage.getItem('agrimate_token'));
            await page.goto(`${BASE}/account`);
            const del = page.getByRole('button', { name: 'Delete my account' });
            expect(await del.isDisabled(), 'delete works without typing DELETE');
            await page.getByLabel(/Type DELETE to confirm/).fill('DELETE');
            await del.click();
            await page.waitForURL(/deleted=1/);
            await page.getByRole('link', { name: 'Sign in' }).first().waitFor();
            const r = await fetch(`${process.env.API_URL || 'http://localhost:3000'}/auth/me`, { headers: { Authorization: `Bearer ${token}` } });
            expect(r.status === 401, `deleted account's token answers ${r.status}`);
        });

        await check('a forged token is dropped on load', async () => {
            await page.evaluate(() => {
                const enc = (o) => btoa(JSON.stringify(o)).replace(/=+$/, '');
                localStorage.setItem('agrimate_token', `${enc({ alg: 'HS256' })}.${enc({ userId: 'x', exp: 4102444800 })}.forged`);
                localStorage.setItem('agrimate_user', JSON.stringify({ id: 'x', phone_number: '+919999900001' }));
            });
            await page.goto(`${BASE}/marketplace`);
            await page.getByRole('link', { name: 'Sign in to sell' }).waitFor();
            expect(await page.evaluate(() => localStorage.getItem('agrimate_token')) === null, 'forged token was kept');
        });

        await check('no uncaught page errors and nothing blocked by the CSP', async () => {
            expect(errors.length === 0, errors.join('\n'));
            expect(blocked.length === 0, `CSP blocked: ${blocked.join('; ')}`);
        });
        console.log(`# all ${step} steps passed${MOBILE ? ' (mobile 360x640, touch)' : ''}`);
    } catch {
        process.exitCode = 1;
    } finally {
        await saveTrace(); // nothing failed: drop the trace
        await browser.close();
    }
})();
