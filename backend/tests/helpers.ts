import jwt from 'jsonwebtoken';
import { createApp, AppOptions } from '../src/app';
import { JWT_SECRET } from '../src/config';
import { MemoryOtpStore, OtpService } from '../src/otp';
import { DemoProvider, SmsProvider } from '../src/sms';
import { MemorySessionStore } from '../src/sessions';
import { MemoryAuditLog } from '../src/audit';
import { NOTICE_VERSION } from '../src/privacy';

export const ALICE = '11111111-1111-4111-8111-111111111111';
export const BOB = '22222222-2222-4222-8222-222222222222';
export const LISTING = '33333333-3333-4333-8333-333333333333';
export const ORDER = '44444444-4444-4444-8444-444444444444';
export const DEMO_PHONE = '+919999900001';
export const DEMO_CODE = '246810';

/** What the sign-in screen sends with the phone number: the notice accepted, 18 or older. */
export const CONSENT = { noticeVersion: NOTICE_VERSION, adult: true } as const;

/** Sessions shared by every test app, so bearer() tokens work in any of them. */
export const SESSIONS = new MemorySessionStore();

/** A token for a live session of `userId` (pass sid: null for a token without one). */
export function bearer(userId: string, opts: jwt.SignOptions = {}, secret = JWT_SECRET, sid: string | null = SESSIONS.add(userId)) {
    const claims: Record<string, unknown> = { userId, role: 'FARMER' };
    if (sid) claims.sid = sid;
    const token = jwt.sign(claims, secret, { expiresIn: '1h', ...opts });
    return { Authorization: `Bearer ${token}` };
}

export function demoProvider() {
    return new DemoProvider(new Set([DEMO_PHONE]), DEMO_CODE);
}

/** App on an in-memory OTP store; limits raised unless a test lowers them. */
export function makeApp(provider: SmsProvider | null = demoProvider(), opts: AppOptions = {},
    clock: () => Date = () => new Date()) {
    const store = new MemoryOtpStore();
    const otp = new OtpService(store, provider, 'test-pepper-0123456789', clock);
    const audit = new MemoryAuditLog();
    const app = createApp(otp, { apiLimitMax: 10_000, authLimitMax: 10_000, corsOrigins: ['http://localhost:3001'],
        sessions: SESSIONS, audit, ...opts });
    return { app, store, otp, audit };
}
