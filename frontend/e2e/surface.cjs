/**
 * What the website answers besides its pages. Needs no browser.
 *   BASE_URL=http://localhost:3001 node e2e/surface.cjs
 */
const BASE = process.env.BASE_URL || 'http://localhost:3001';
let failed = 0;

async function expect(status, path, options = {}, contains = '') {
    const response = await fetch(BASE + path, { redirect: 'manual', ...options });
    const text = await response.text();
    const ok = response.status === status && text.includes(contains);
    const what = `${options.method || 'GET'} ${path} ${JSON.stringify(options.headers || {})}`;
    console.log(`${ok ? 'ok  ' : 'FAIL'} ${what}: ${response.status}${ok ? '' : `, expected ${status} ${contains}`}`);
    failed += ok ? 0 : 1;
}

(async () => {
    // It takes no data. Without src/proxy.ts, Next would decode a crafted body on every one of its pages.
    for (const path of ['/', '/sign-in', '/manifest.json']) {
        for (const headers of [{ Accept: '*/*' }, { 'Next-Action': 'x' }, { 'next-router-prefetch': '1' }]) {
            await expect(405, path, { method: 'POST', headers, body: 'x=1' });
        }
    }
    // Once over HTTPS, always over HTTPS: a farmer who types the address without https:// is not sent in the clear again.
    const hsts = (await fetch(`${BASE}/`)).headers.get('strict-transport-security');
    console.log(`${hsts ? 'ok  ' : 'FAIL'} / Strict-Transport-Security: ${hsts}`);
    failed += hsts ? 0 : 1;
    // The licences of the code it sends, one click away from every page.
    await expect(200, '/', {}, 'href="/licences.txt"');
    await expect(200, '/licences.txt', {}, 'Copyright (c) Meta Platforms, Inc.');
    // Next's picture converter is off: no page uses it, and it would decode any picture for anyone who asks.
    await expect(404, '/_next/image?url=%2Ffavicon.ico&w=64&q=75');
    process.exit(failed ? 1 : 0);
})();
