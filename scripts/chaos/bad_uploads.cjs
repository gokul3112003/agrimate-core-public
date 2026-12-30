'use strict';
/**
 * (f) Hostile or broken input to the reader and the API: every case must come back as a clean 4xx (a JSON body that
 * says what is wrong), quickly, with the service still healthy and its memory bounded afterwards.
 *
 *   node bad_uploads.cjs
 */
const zlib = require('zlib');
const crypto = require('crypto');
const http = require('http');
const L = require('./lib.cjs');

const { env, record, call, sleep } = L;
const S = 'bad-uploads';

function pngBomb(w, h) {
    const chunk = (type, data) => {
        const len = Buffer.alloc(4); len.writeUInt32BE(data.length);
        const td = Buffer.concat([Buffer.from(type), data]);
        const crc = Buffer.alloc(4); crc.writeUInt32BE(zlib.crc32(td) >>> 0);
        return Buffer.concat([len, td, crc]);
    };
    const ihdr = Buffer.alloc(13); ihdr.writeUInt32BE(w, 0); ihdr.writeUInt32BE(h, 4); ihdr[8] = 8; ihdr[9] = 0;
    const raw = Buffer.alloc((w + 1) * h); // all zero: one filter byte per row, then the pixels
    const idat = zlib.deflateSync(raw, { level: 9 });
    return Buffer.concat([Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]), chunk('IHDR', ihdr), chunk('IDAT', idat), chunk('IEND', Buffer.alloc(0))]);
}

/** Send `mb` megabytes with no declared length, and take the answer as soon as it comes. */
function flood(url, mb) {
    return new Promise((resolve) => {
        const t0 = performance.now(); const block = Buffer.alloc(1024 * 1024); let sent = 0; let done = false;
        const finish = (r) => { if (!done) { done = true; req.destroy(); resolve({ ms: performance.now() - t0, text: '', ...r }); } };
        const req = http.request(url, { method: 'POST', headers: { 'content-type': 'multipart/form-data; boundary=x' } }, (res) => {
            let text = '';
            res.on('data', (d) => { text += d; });
            res.on('end', () => { let json; try { json = JSON.parse(text); } catch { json = undefined; } finish({ status: res.statusCode, text, json }); });
        });
        req.on('error', (e) => setTimeout(() => finish({ status: 0, error: e.code }), 500)); // the answer may still be on its way
        req.write('--x\r\nContent-Disposition: form-data; name="file"; filename="a.jpg"\r\nContent-Type: image/jpeg\r\n\r\n');
        const more = () => {
            while (!done && !req.destroyed && sent < mb) { sent += 1; if (!req.write(block)) { req.once('drain', more); return; } }
            if (!done && !req.destroyed) req.end('\r\n--x--\r\n');
        };
        more();
    });
}

const refusedWithQuestion = (r) => { if (r.status !== 200) return false; let j = r.json; if (!j) { try { j = JSON.parse(r.text); } catch { return false; } } return j && j.status !== 'plan' && Array.isArray(j.questions) && j.questions.length > 0; };
const is4xx = (r) => r.status >= 400 && r.status < 500;
const clean = (r) => is4xx(r) && r.json && (typeof r.json.detail === 'string' || Array.isArray(r.json.detail) || typeof r.json.error === 'string');
const say = (r) => `${r.status || r.error} in ${Math.round(r.ms)} ms: ${(r.text || '').slice(0, 90).replace(/\s+/g, ' ')}`;

(async () => {
    const ml = env.ml, api = env.api;
    const profileId = await L.firstProfile(ml);
    const card = L.card('synthetic-card-3-p2o5.jpg');
    const mlPid = L.pidOf('ml');
    const rss0 = L.rssMb(mlPid);
    let rssPeak = rss0;
    const poll = setInterval(() => { const v = L.rssMb(mlPid); if (v && v > rssPeak) rssPeak = v; }, 100);

    const up = (file, filename, type, extra) => L.soilPlan(ml, { file, filename, type, profileId, timeoutMs: 60000, extra });
    const typed = (fields) => L.call('POST', `${ml}/api/soil-plan`, { body: (() => { const f = new FormData(); f.set('profile_id', profileId); for (const [k, v] of Object.entries(fields)) f.set(k, v); return f; })() });
    const cases = [
        ['30 MB image upload (image/jpeg)', () => up(crypto.randomBytes(30 * 1024 * 1024), 'card.jpg', 'image/jpeg'), (r) => r.status === 413],
        ['30 MB PDF upload (application/pdf, under the 32 MB PDF limit)', () => up(Buffer.concat([Buffer.from('%PDF-1.4\n'), crypto.randomBytes(30 * 1024 * 1024)]), 'big.pdf', 'application/pdf'), (r) => is4xx(r)],
        ['800 MB body with no declared length', () => flood(`${ml}/api/soil-plan`, 800), (r) => r.status === 413],
        ['wrong content type: text/plain notes.txt', () => up(Buffer.from('not a card'), 'notes.txt', 'text/plain'), (r) => r.status === 415],
        ['wrong content type: application/octet-stream virus.exe', () => up(Buffer.from('MZ\x90\x00'), 'virus.exe', 'application/octet-stream'), (r) => r.status === 415],
        ['wrong content type: HTML labelled image/jpeg', () => up(Buffer.from('<html><script>alert(1)</script></html>'), 'card.jpg', 'image/jpeg'), (r) => is4xx(r)],
        ['truncated JPEG (first 35 % of a real card)', () => up(card.subarray(0, Math.floor(card.length * 0.35)), 'cut.jpg', 'image/jpeg'), (r) => is4xx(r)],
        ['truncated JPEG (header only, 600 bytes)', () => up(card.subarray(0, 600), 'cut2.jpg', 'image/jpeg'), (r) => is4xx(r)],
        ['empty file', () => up(Buffer.alloc(0), 'empty.jpg', 'image/jpeg'), (r) => is4xx(r)],
        ['random bytes labelled image/png', () => up(crypto.randomBytes(200000), 'noise.png', 'image/png'), (r) => is4xx(r)],
        ['decompression bomb: 15000 x 15000 PNG (a few hundred KB)', () => up(pngBomb(15000, 15000), 'bomb.png', 'image/png'), (r) => is4xx(r)],
        ['no file and no typed values', () => L.call('POST', `${ml}/api/soil-plan`, { body: (() => { const f = new FormData(); f.set('profile_id', profileId); return f; })() }), (r) => is4xx(r)],
        ['unknown soil profile id', () => L.soilPlan(ml, { file: card, filename: 'c.jpg', type: 'image/jpeg', profileId: 'no-such-profile', timeoutMs: 60000 }), (r) => is4xx(r) || refusedWithQuestion(r)],
        ['typed values that are not JSON', () => L.call('POST', `${ml}/api/soil-plan`, { body: (() => { const f = new FormData(); f.set('profile_id', profileId); f.set('values', '{nope'); return f; })() }), (r) => is4xx(r)],
        ['typed values with a negative nitrogen', () => L.call('POST', `${ml}/api/soil-plan`, { body: (() => { const f = new FormData(); f.set('profile_id', profileId); f.set('values', JSON.stringify({ nitrogen: -5, phosphorus: 10, potassium: 100 })); return f; })() }), (r) => is4xx(r) || refusedWithQuestion(r)],
        ['typed values with a 5,000-digit number', () => typed({ values: `{"nitrogen":${'9'.repeat(5000)}}` }), (r) => r.status === 422],
        ['typed values nested 100,000 deep', () => typed({ values: '['.repeat(100000) }), (r) => r.status === 422],
        ['"confirmed" sent as the text "false"', () => typed({ values: '{"nitrogen":{"value":240,"confirmed":"false"}}' }), (r) => r.status === 422],
        ['an infinite field size', () => typed({ values: '{"nitrogen":240,"phosphorus":20,"potassium":200}', area: 'inf' }), (r) => r.status === 422],
        ['backend: 100 KB JSON body (limit 32 KB)', () => call('POST', `${api}/auth/send-otp`, { json: { phoneNumber: '+919999900001', pad: 'x'.repeat(100 * 1024) } }), (r) => r.status === 413],
        ['backend: malformed JSON body', () => call('POST', `${api}/auth/send-otp`, { headers: { 'content-type': 'application/json' }, body: '{"phoneNumber":' }), (r) => r.status === 400],
        ['backend: body sent as text/plain', () => call('POST', `${api}/auth/send-otp`, { headers: { 'content-type': 'text/plain' }, body: 'phoneNumber=9999900001' }), (r) => is4xx(r)],
        ['backend: a card photo posted to the API by mistake (multipart)', () => call('POST', `${api}/api/listings`, { body: (() => { const f = new FormData(); f.set('file', new Blob([card], { type: 'image/jpeg' }), 'c.jpg'); return f; })() }), (r) => is4xx(r)],
        ['backend: 20 KB Authorization header', () => call('GET', `${api}/api/listings/mine`, { headers: { authorization: `Bearer ${'a'.repeat(20000)}` } }), (r) => is4xx(r)],
        ['backend: 200 KB URL', () => call('GET', `${api}/api/listings/${'a'.repeat(200000)}`), (r) => is4xx(r)],
        ['web: unknown page', () => call('GET', `${env.web}/no-such-page`), (r) => r.status === 404],
    ];

    let count5xx = 0;
    for (const [name, run, expect] of cases) {
        const r = await run();
        if (r.status >= 500) count5xx += 1;
        const bodyClean = r.status === 404 && name.startsWith('web:') ? true : (name.includes('20 KB Authorization') || name.includes('200 KB URL')) ? true : (refusedWithQuestion(r) || clean(r));
        record(S, name, expect(r) && bodyClean && r.ms < 20000, say(r));
        await sleep(100);
    }
    await sleep(1500);
    clearInterval(poll);
    const rss1 = L.rssMb(mlPid);
    const h = await call('GET', `${ml}/health`);
    const ha = await call('GET', `${api}/health`);
    record(S, 'no 5xx for any bad input', count5xx === 0, `${count5xx} 5xx`);
    record(S, 'reader and API still healthy afterwards', h.status === 200 && ha.status === 200, `ml ${h.status}, api ${ha.status}`);
    record(S, 'reader memory stays bounded (peak growth under 600 MB, back within 300 MB after)', rssPeak - rss0 < 600 && rss1 - rss0 < 300, `ml rss ${rss0} -> peak ${rssPeak} -> ${rss1} MB`);
    const ok = L.writeResult(S, { mlRssMb: { before: rss0, peak: rssPeak, after: rss1 } });
    process.exit(ok ? 0 : 1);
})();
