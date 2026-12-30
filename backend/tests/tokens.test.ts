/** Token and secret hardening: strength checks, rotation window, algorithm pinning, clock skew (ADR-0009 addendum). */
import crypto from 'crypto';
import express from 'express';
import jwt from 'jsonwebtoken';
import request from 'supertest';
import { resolveJwtConfig, weakSecretProblems, MAX_ROTATION_WINDOW_MS, JwtConfig } from '../src/config';
import { TokenService } from '../src/tokens';

const hex = () => crypto.randomBytes(32).toString('hex');
const A = hex();
const B = hex();
const NOW = new Date('2026-12-21T10:00:00Z');
const nowSec = Math.floor(NOW.getTime() / 1000);
const claims = { userId: '11111111-1111-4111-8111-111111111111', role: 'FARMER', sid: '22222222-2222-4222-8222-222222222222' };
const cfg = (o: Partial<JwtConfig> = {}): JwtConfig => ({ secret: A, previous: null, clockToleranceSec: 10, ...o });
const env = (e: Record<string, string>) => e as unknown as NodeJS.ProcessEnv;

describe('secret strength', () => {
    it('accepts what `openssl rand -hex 32` makes', () => {
        expect(weakSecretProblems('JWT_SECRET', A)).toEqual([]);
        expect(weakSecretProblems('JWT_SECRET', crypto.randomBytes(48).toString('base64'))).toEqual([]);
    });

    it.each([
        ['empty', ''],
        ['too short', 'abc123XYZ789'],
        ['31 characters', hex().slice(0, 31)],
        ['the example in the old docs', 'change-me-to-a-long-random-string'],
        ['the retired source default', 'super-secret-key-change-me-in-production'],
        ['a typed phrase', 'my-company-jwt-secret-for-agrimate-2026'],
        ['a repeated character', 'a'.repeat(40)],
        ['a repeated short pattern', 'ab12'.repeat(10)],
        ['a counting sequence', '12345678901234567890123456789012'],
        ['the test pepper', 'test-pepper-0123456789'],
    ])('refuses %s', (_n, secret) => {
        expect(weakSecretProblems('JWT_SECRET', secret).length).toBeGreaterThan(0);
    });
});

describe('resolveJwtConfig', () => {
    it('production refuses a missing, short or documented-example secret and names the problem', () => {
        for (const JWT_SECRET of [undefined, 'short', 'change-me-to-a-long-random-string']) {
            const r = resolveJwtConfig(env(JWT_SECRET === undefined ? {} : { JWT_SECRET }), true, NOW);
            expect(r.problems.join(' ')).toMatch(/JWT_SECRET/);
        }
        expect(resolveJwtConfig(env({ JWT_SECRET: A }), true, NOW).problems).toEqual([]);
    });

    it('development replaces a weak secret with a random one per process, with a warning', () => {
        const r = resolveJwtConfig(env({ JWT_SECRET: 'hunter2' }), false, NOW);
        expect(r.problems).toEqual([]);
        expect(r.config.secret).toMatch(/^[0-9a-f]{64}$/);
        expect(r.config.secret).not.toBe('hunter2');
        expect(r.warnings.join(' ')).toMatch(/not usable/);
        expect(resolveJwtConfig(env({}), false, NOW).config.secret).not.toBe(r.config.secret);
    });

    describe('rotation window', () => {
        const until = (ms: number) => new Date(NOW.getTime() + ms).toISOString();
        it('accepts a previous key that is strong, different, and expires within 8 days', () => {
            const r = resolveJwtConfig(env({ JWT_SECRET: A, JWT_SECRET_PREVIOUS: B, JWT_SECRET_PREVIOUS_UNTIL: until(7 * 86_400_000) }), true, NOW);
            expect(r.problems).toEqual([]);
            expect(r.config.previous?.secret).toBe(B);
        });
        it.each([
            ['no end date', { JWT_SECRET_PREVIOUS: B }, /JWT_SECRET_PREVIOUS_UNTIL/],
            ['an end date without a key', { JWT_SECRET_PREVIOUS_UNTIL: until(86_400_000) }, /without JWT_SECRET_PREVIOUS/],
            ['a malformed end date', { JWT_SECRET_PREVIOUS: B, JWT_SECRET_PREVIOUS_UNTIL: 'next week' }, /ISO date/],
            ['an end date beyond 8 days', { JWT_SECRET_PREVIOUS: B, JWT_SECRET_PREVIOUS_UNTIL: until(MAX_ROTATION_WINDOW_MS + 60_000) }, /more than 8 days/],
            ['the same key twice', { JWT_SECRET_PREVIOUS: A, JWT_SECRET_PREVIOUS_UNTIL: until(86_400_000) }, /equals JWT_SECRET/],
            ['a weak previous key', { JWT_SECRET_PREVIOUS: 'old-secret', JWT_SECRET_PREVIOUS_UNTIL: until(86_400_000) }, /JWT_SECRET_PREVIOUS/],
        ])('production refuses %s', (_n, extra, msg) => {
            const r = resolveJwtConfig(env({ JWT_SECRET: A, ...extra } as Record<string, string>), true, NOW);
            expect(r.problems.join(' ')).toMatch(msg);
        });
        it('ignores a previous key whose date has passed, with a reminder to remove it', () => {
            const r = resolveJwtConfig(env({ JWT_SECRET: A, JWT_SECRET_PREVIOUS: B, JWT_SECRET_PREVIOUS_UNTIL: until(-1000) }), true, NOW);
            expect(r.problems).toEqual([]);
            expect(r.config.previous).toBeNull();
            expect(r.warnings.join(' ')).toMatch(/has passed/);
        });
    });

    it('clock tolerance: default 10 s, 0 to 60 allowed, anything else refused in production', () => {
        expect(resolveJwtConfig(env({ JWT_SECRET: A }), true, NOW).config.clockToleranceSec).toBe(10);
        expect(resolveJwtConfig(env({ JWT_SECRET: A, JWT_CLOCK_TOLERANCE_SECONDS: '30' }), true, NOW).config.clockToleranceSec).toBe(30);
        for (const bad of ['61', '-1', 'ten', '1.5']) {
            expect(resolveJwtConfig(env({ JWT_SECRET: A, JWT_CLOCK_TOLERANCE_SECONDS: bad }), true, NOW).problems.join(' ')).toMatch(/JWT_CLOCK_TOLERANCE_SECONDS/);
        }
    });
});

describe('TokenService', () => {
    const svc = new TokenService(cfg());

    it('signs HS256 with exp and nbf and verifies its own tokens', () => {
        const t = svc.sign(claims, nowSec);
        const decoded = jwt.decode(t, { complete: true })!;
        expect(decoded.header.alg).toBe('HS256');
        expect(decoded.payload).toMatchObject({ ...claims, iat: nowSec, nbf: nowSec, exp: nowSec + 7 * 86400 });
        expect(svc.verify(t, NOW)).toMatchObject(claims);
    });

    describe('algorithm pinning', () => {
        it('refuses alg:none', () => {
            const h = Buffer.from('{"alg":"none","typ":"JWT"}').toString('base64url');
            const p = Buffer.from(JSON.stringify({ ...claims, iat: nowSec, exp: nowSec + 3600 })).toString('base64url');
            expect(() => svc.verify(`${h}.${p}.`, NOW)).toThrow();
            expect(() => svc.verify(`${h}.${p}.AAAA`, NOW)).toThrow();
        });
        it('refuses other HMAC algorithms signed with the right key (HS384, HS512)', () => {
            for (const algorithm of ['HS384', 'HS512'] as const) {
                const t = jwt.sign(claims, A, { algorithm, expiresIn: '1h' });
                expect(() => svc.verify(t, new Date())).toThrow(/invalid algorithm/);
            }
        });
        it('refuses a token signed with an RSA key and "verified" with our HMAC secret as if it were a public key', () => {
            const { privateKey, publicKey } = crypto.generateKeyPairSync('rsa', { modulusLength: 2048 });
            const t = jwt.sign(claims, privateKey, { algorithm: 'RS256', expiresIn: '1h' });
            expect(() => svc.verify(t, new Date())).toThrow();
            // the classic confusion: HS256 token whose "secret" is the public key text
            const confused = jwt.sign(claims, publicKey.export({ type: 'spki', format: 'pem' }) as string, { algorithm: 'HS256', expiresIn: '1h' });
            expect(() => svc.verify(confused, new Date())).toThrow(/invalid signature/);
        });
    });

    it('refuses a wrong secret, a tampered payload, and tokens missing userId or sid', () => {
        expect(() => svc.verify(jwt.sign(claims, B, { expiresIn: '1h' }), new Date())).toThrow(/invalid signature/);
        const [h, p, s] = svc.sign(claims).split('.');
        const forged = Buffer.from(JSON.stringify({ ...JSON.parse(Buffer.from(p, 'base64url').toString()), role: 'ADMIN' })).toString('base64url');
        expect(() => svc.verify(`${h}.${forged}.${s}`, new Date())).toThrow(/invalid signature/);
        expect(() => svc.verify(jwt.sign({ userId: claims.userId }, A, { expiresIn: '1h' }), new Date())).toThrow(/claims/);
        expect(() => svc.verify(jwt.sign({ userId: 7, sid: 'x' }, A, { expiresIn: '1h' }), new Date())).toThrow(/claims/);
    });

    describe('clock skew (tolerance 10 s)', () => {
        const at = (s: number) => new Date((nowSec + s) * 1000);
        it('exp: accepted up to 10 s after it passed, refused beyond', () => {
            const t = jwt.sign(claims, A, { algorithm: 'HS256', expiresIn: 3600 });
            const exp = (jwt.decode(t) as jwt.JwtPayload).exp!;
            expect(() => svc.verify(t, new Date((exp + 9) * 1000))).not.toThrow();
            expect(() => svc.verify(t, new Date((exp + 11) * 1000))).toThrow(/jwt expired/);
        });
        it('nbf: a token from a server whose clock runs 5 s ahead is accepted; one from 60 s ahead is not', () => {
            const early = (s: number) => jwt.sign({ ...claims, iat: nowSec + s }, A, { algorithm: 'HS256', expiresIn: 3600, notBefore: 0 });
            expect(() => svc.verify(early(5), NOW)).not.toThrow();
            expect(() => svc.verify(early(60), NOW)).toThrow(/jwt not active/);
        });
        it('a token with no nbf (older ones) still verifies', () => {
            expect(() => svc.verify(jwt.sign(claims, A, { algorithm: 'HS256', expiresIn: '1h' }), new Date())).not.toThrow();
        });
        it('a zero tolerance is honoured', () => {
            const strict = new TokenService(cfg({ clockToleranceSec: 0 }));
            const t = jwt.sign({ ...claims, iat: nowSec + 2 }, A, { algorithm: 'HS256', expiresIn: 3600, notBefore: 0 });
            expect(() => strict.verify(t, NOW)).toThrow(/jwt not active/);
        });
        it('unexpired but older than 7 days is impossible to mint: sign() always sets a 7-day exp', () => {
            const t = jwt.decode(svc.sign(claims, nowSec)) as jwt.JwtPayload;
            expect(t.exp! - t.iat!).toBe(7 * 86400);
        });
    });

    describe('rotation', () => {
        const until = new Date(NOW.getTime() + 7 * 86_400_000);
        const rotated = new TokenService(cfg({ secret: B, previous: { secret: A, until } }));
        const oldToken = jwt.sign({ ...claims, iat: nowSec }, A, { algorithm: 'HS256', expiresIn: '7d', notBefore: 0 });

        it('a token signed with the previous secret still works inside the window', () => {
            expect(rotated.verify(oldToken, NOW)).toMatchObject(claims);
            expect(rotated.verify(oldToken, new Date(until.getTime() - 1000))).toMatchObject(claims);
        });
        it('and stops working the moment the window closes', () => {
            expect(() => rotated.verify(oldToken, new Date(until.getTime() + 1000))).toThrow(/invalid signature/);
        });
        it('new tokens are always signed with the NEW secret, so the old key can be retired', () => {
            const fresh = rotated.sign(claims);
            expect(() => new TokenService(cfg({ secret: B })).verify(fresh)).not.toThrow(); // new key alone is enough
            expect(() => new TokenService(cfg({ secret: A })).verify(fresh)).toThrow(/invalid signature/); // old key can't read them
        });
        it('without a previous key, rotating invalidates every old token at once (the emergency lever)', () => {
            expect(() => new TokenService(cfg({ secret: B })).verify(oldToken, NOW)).toThrow(/invalid signature/);
        });
        it('the previous key buys nothing for other failures: an expired old token stays expired', () => {
            const expired = jwt.sign({ ...claims, iat: nowSec - 8 * 86400 }, A, { algorithm: 'HS256', expiresIn: '7d' });
            expect(() => rotated.verify(expired, NOW)).toThrow(/jwt expired/);
        });
        it('a token signed with neither key is refused', () => {
            expect(() => rotated.verify(jwt.sign(claims, hex(), { expiresIn: '1h' }), NOW)).toThrow(/invalid signature/);
        });
        it('the previous key is subject to the same algorithm pin', () => {
            expect(() => rotated.verify(jwt.sign(claims, A, { algorithm: 'HS512', expiresIn: '1h' }), NOW)).toThrow();
        });
    });
});

describe('the API middleware uses the token service (rotation reaches real requests)', () => {
    it('accepts a token signed with JWT_SECRET_PREVIOUS inside the window and refuses it after', async () => {
        const env0 = { ...process.env };
        const prev = hex();
        const cur = hex();
        Object.assign(process.env, {
            JWT_SECRET: cur, JWT_SECRET_PREVIOUS: prev,
            JWT_SECRET_PREVIOUS_UNTIL: new Date(Date.now() + 86_400_000).toISOString(),
        });
        try {
            let result: { status: number; status2?: number } | undefined;
            await jest.isolateModulesAsync(async () => {
                const { createAuthenticate } = await import('../src/middleware/authMiddleware');
                const { MemorySessionStore } = await import('../src/sessions');
                const sessions = new MemorySessionStore();
                const uid = claims.userId;
                const sid = sessions.add(uid);
                const app = express();
                app.get('/x', createAuthenticate(sessions), (_req, res) => res.json({ ok: 1 }));
                const old = jwt.sign({ userId: uid, role: 'FARMER', sid }, prev, { algorithm: 'HS256', expiresIn: '1h' });
                const stranger = jwt.sign({ userId: uid, role: 'FARMER', sid }, hex(), { algorithm: 'HS256', expiresIn: '1h' });
                result = {
                    status: (await request(app).get('/x').set('Authorization', `Bearer ${old}`)).status,
                    status2: (await request(app).get('/x').set('Authorization', `Bearer ${stranger}`)).status,
                };
            });
            expect(result).toEqual({ status: 200, status2: 401 });
        } finally {
            for (const k of ['JWT_SECRET', 'JWT_SECRET_PREVIOUS', 'JWT_SECRET_PREVIOUS_UNTIL']) {
                if (env0[k] === undefined) delete process.env[k]; else process.env[k] = env0[k];
            }
        }
    });
});

describe('config.ts at import time', () => {
    it('refuses to load in production with a documented-example or short JWT_SECRET, and loads with a real one', async () => {
        const env0 = { ...process.env };
        try {
            for (const bad of ['change-me-to-a-long-random-string', 'tooshort', '']) {
                Object.assign(process.env, { NODE_ENV: 'production', JWT_SECRET: bad });
                await expect(jest.isolateModulesAsync(async () => { await import('../src/config'); })).rejects.toThrow(/JWT settings refused in production/);
            }
            Object.assign(process.env, { NODE_ENV: 'production', JWT_SECRET: hex() });
            await expect(jest.isolateModulesAsync(async () => { await import('../src/config'); })).resolves.toBeUndefined();
        } finally {
            for (const k of ['NODE_ENV', 'JWT_SECRET']) {
                if (env0[k] === undefined) delete process.env[k]; else process.env[k] = env0[k];
            }
        }
    });
});
