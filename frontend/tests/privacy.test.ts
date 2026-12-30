import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { codeOk, consentFields, erasePhraseOk, needsStepUp, PRIVACY_NOTICE_VERSION, shortTime, STEP_UP_CODE } from '../src/lib/privacy.ts';

test('consent fields only exist once the box is ticked', () => {
    assert.equal(consentFields(false), null);
    assert.deepEqual(consentFields(true), { noticeVersion: PRIVACY_NOTICE_VERSION, adult: true });
});

test('the notice version matches the backend, so sign-in is never refused for a version mismatch', () => {
    const backend = readFileSync(new URL('../../backend/src/privacy.ts', import.meta.url), 'utf8');
    const m = backend.match(/NOTICE_VERSION = '([^']+)'/);
    assert.ok(m, 'NOTICE_VERSION not found in backend/src/privacy.ts');
    assert.equal(m[1], PRIVACY_NOTICE_VERSION);
});

test('the notice page shows the same version it was written for', () => {
    const page = readFileSync(new URL('../src/app/privacy/page.tsx', import.meta.url), 'utf8');
    assert.match(page, /PRIVACY_NOTICE_VERSION/);
});

test('erasing needs the exact word', () => {
    assert.equal(erasePhraseOk('DELETE'), true);
    assert.equal(erasePhraseOk('  DELETE '), true);
    assert.equal(erasePhraseOk('delete'), false);
    assert.equal(erasePhraseOk(''), false);
});

test('shortTime survives bad input', () => {
    assert.equal(shortTime(null), '-');
    assert.equal(shortTime('not a date'), '-');
    assert.match(shortTime('2026-12-08T08:30:00Z'), /2026/);
});

test('needsStepUp: only a 403 with code reauth_required', async () => {
    const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
    assert.equal(await needsStepUp(json(403, { code: STEP_UP_CODE, error: 'x' })), true);
    assert.equal(await needsStepUp(json(403, { code: 'reauth_failed' })), false);
    assert.equal(await needsStepUp(json(401, { code: STEP_UP_CODE })), false);
    assert.equal(await needsStepUp(new Response('not json', { status: 403 })), false);
    // the body is still readable afterwards, for errorText()
    const r = json(403, { code: STEP_UP_CODE, error: 'Confirm it is you first' });
    await needsStepUp(r);
    assert.equal((await r.json()).error, 'Confirm it is you first');
});

test('codeOk: six digits only', () => {
    assert.equal(codeOk(' 246810 '), true);
    assert.equal(codeOk('24681'), false);
    assert.equal(codeOk('24681a'), false);
});
