// Run with: npm test   (node --test, Node 22.18+ strips the types itself)
import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
    cleanCode, listingActions, maskPhone, normalizeIndianMobile, orderCancellable,
    positiveNumber, safeNext, tokenExpired, tokenExpiry, waitText,
} from '../src/lib/session.ts';

function jwt(payload: object): string {
    const enc = (o: object) => Buffer.from(JSON.stringify(o)).toString('base64url');
    return `${enc({ alg: 'HS256', typ: 'JWT' })}.${enc(payload)}.sig`;
}

test('phone numbers normalise like the backend', () => {
    for (const typed of ['9876543210', '98765 43210', '098765-43210', '+91 98765 43210', '919876543210', '(987) 654-3210']) {
        assert.equal(normalizeIndianMobile(typed), '+919876543210', typed);
    }
    for (const bad of ['', '12345', '5876543210', '+1 9876543210', '98765432101', 'abcdefghij', '+91 58765 43210']) {
        assert.equal(normalizeIndianMobile(bad), null, bad);
    }
});

test('masked phone keeps only the last four digits', () => {
    assert.equal(maskPhone('+919876543210'), '+91 ******3210');
    assert.equal(maskPhone('123'), '****');
});

test('codes are exactly six digits', () => {
    assert.equal(cleanCode('246810'), '246810');
    assert.equal(cleanCode(' 246 810 '), '246810');
    for (const bad of ['24681', '2468100', '24681a', '']) assert.equal(cleanCode(bad), null, bad);
});

test('token expiry is read from the payload', () => {
    assert.equal(tokenExpiry(jwt({ exp: 2000 })), 2000);
    assert.equal(tokenExpiry('not.a.jwt!'), null);
    assert.equal(tokenExpiry('onlyonepart'), null);
    assert.equal(tokenExpiry(jwt({ userId: 'x' })), null);
});

test('expired, unreadable and nearly expired tokens count as expired', () => {
    assert.equal(tokenExpired(jwt({ exp: 2000 }), 1000), false);
    assert.equal(tokenExpired(jwt({ exp: 2000 }), 1980), true, 'inside the 30 s margin');
    assert.equal(tokenExpired(jwt({ exp: 2000 }), 3000), true);
    assert.equal(tokenExpired('garbage', 0), true);
});

test('post-sign-in redirect stays on this site', () => {
    assert.equal(safeNext('/marketplace'), '/marketplace');
    assert.equal(safeNext('/inputs?tab=orders'), '/inputs?tab=orders');
    for (const bad of [null, undefined, '', 'marketplace', '//evil.example', 'https://evil.example', '/\\evil.example', '/x\n']) {
        assert.equal(safeNext(bad as string), '/', String(bad));
    }
});

test('listing actions follow the backend lifecycle', () => {
    assert.deepEqual(listingActions('ACTIVE'), ['edit', 'PENDING_SALE', 'CANCELLED']);
    assert.deepEqual(listingActions('PENDING_SALE'), ['SOLD', 'CANCELLED']);
    assert.deepEqual(listingActions('SOLD'), []);
    assert.deepEqual(listingActions('CANCELLED'), []);
    assert.deepEqual(listingActions('BOGUS'), []);
});

test('only draft orders can be cancelled', () => {
    assert.equal(orderCancellable('DRAFT'), true);
    for (const s of ['CANCELLED', 'CONFIRMED', 'DELIVERED', '']) assert.equal(orderCancellable(s), false);
});

test('wait text', () => {
    assert.equal(waitText(25), '25 s');
    assert.equal(waitText(0.2), '1 s');
    assert.equal(waitText(600), '10 min');
});

test('positive numbers from form fields', () => {
    assert.equal(positiveNumber('12.5', 100), 12.5);
    for (const bad of ['', ' ', '0', '-1', 'abc', '101', 'Infinity', 'NaN']) {
        assert.equal(positiveNumber(bad, 100), null, bad);
    }
});
