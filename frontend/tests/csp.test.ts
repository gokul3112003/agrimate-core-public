import { test } from 'node:test';
import assert from 'node:assert/strict';
import { contentSecurityPolicy, makeNonce, originOf } from '../src/lib/csp.ts';

const base = { apiUrl: 'https://api.example.in/x', mlUrl: 'http://localhost:8000' };

test('production policy: nonce + strict-dynamic, no unsafe-inline or unsafe-eval anywhere', () => {
    const nonce = makeNonce();
    const csp = contentSecurityPolicy({ nonce, ...base });
    assert.match(csp, new RegExp(`script-src 'self' 'nonce-${nonce.replace(/[+/=]/g, '\\$&')}' 'strict-dynamic'(;|$)`));
    assert.doesNotMatch(csp, /unsafe-inline|unsafe-eval/);
    assert.match(csp, /connect-src 'self' https:\/\/api\.example\.in http:\/\/localhost:8000(;|$)/);
    for (const d of ["object-src 'none'", "base-uri 'none'", "frame-ancestors 'none'", "form-action 'self'"]) assert.ok(csp.includes(d), d);
});

test('development adds only what React dev tooling needs', () => {
    const csp = contentSecurityPolicy({ nonce: makeNonce(), ...base, dev: true });
    assert.match(csp, /'unsafe-eval'/);
    assert.match(csp, /connect-src [^;]* ws:/);
});

test('nonces are fresh and well-formed; a bad one is refused', () => {
    const a = makeNonce(), b = makeNonce();
    assert.notEqual(a, b);
    assert.match(a, /^[A-Za-z0-9+/]{22}==$/);
    assert.throws(() => contentSecurityPolicy({ nonce: "x' 'unsafe-inline", ...base }));
});

test('originOf drops paths and refuses non-URLs', () => {
    assert.equal(originOf('https://a.b/c?d'), 'https://a.b');
    assert.equal(originOf('not a url'), '');
});
