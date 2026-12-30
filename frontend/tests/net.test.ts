import { test } from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import type { AddressInfo } from 'node:net';
import { CARD_TIMEOUT_MS, fetchWithTimeout, noAnswerText, noAnswerWriteText, retryDelayMs } from '../src/lib/net.ts';

test('a server that never answers is given up on, and the message says to try again', async () => {
    const server = http.createServer(() => { /* never answers */ });
    await new Promise<void>((r) => server.listen(0, '127.0.0.1', () => r()));
    const url = `http://127.0.0.1:${(server.address() as AddressInfo).port}/`;
    const t0 = Date.now();
    const err = await fetchWithTimeout(url, {}, 150).then(() => null, (e) => e);
    assert.ok(err, 'must reject');
    assert.ok(Date.now() - t0 < 2000);
    assert.match(noAnswerText(err, 'the card reader'), /The card reader is taking too long.*try again/);
    server.closeAllConnections();
    server.close();
});

test('a refused connection reads as a connection problem, without an address in it', async () => {
    const err = await fetchWithTimeout('http://127.0.0.1:9/', {}, 2000).then(() => null, (e) => e);
    const text = noAnswerText(err);
    assert.match(text, /internet connection and try again/);
    assert.doesNotMatch(text, /https?:|127\.0|localhost/);
});

test("the caller's own abort still works", async () => {
    const c = new AbortController();
    c.abort();
    const err = await fetchWithTimeout('http://127.0.0.1:9/', { signal: c.signal }).then(() => null, (e) => e);
    assert.equal((err as Error).name, 'AbortError');
});

test('retries slow down and level off; the card limit leaves room for a slow upload', () => {
    assert.deepEqual([1, 2, 3, 4, 5, 9].map(retryDelayMs), [3000, 6000, 12000, 24000, 30000, 30000]);
    assert.ok(CARD_TIMEOUT_MS >= 40_000 + 25_000);
});

test('a write that got no answer is never reported as not saved', () => {
    const text = noAnswerWriteText({ name: 'TimeoutError' }, 'look under your listings first.');
    assert.match(text, /may already be saved: look under your listings/);
    assert.doesNotMatch(text, /nothing was saved|not saved/i);
});
