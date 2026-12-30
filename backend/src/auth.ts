/**
 * Phone sign-in (ADR-0009) with server-side sessions and a recorded consent
 * (ADR-0011). Codes are generated, stored (hashed) and checked by OtpService;
 * the SMS provider only delivers them. Every dependency is an argument so
 * tests can run the router on in-memory stores.
 */
import crypto from 'crypto';
import { Router, Request, Response, RequestHandler } from 'express';
import { query } from './db';
import { OTP_PEPPER } from './config';
import { signAccessToken } from './tokens';
import { OtpError, OtpService } from './otp';
import { normalizeIndianMobile } from './phone';
import { body, z } from './validate';
import { AuthRequest, requireRecentAuth } from './middleware/authMiddleware';
import { limitSubject } from './middleware/rateLimiter';
import { DemoProvider } from './sms';
import { REAUTH_WINDOW_MS, SessionStore, SESSION_IDLE_MS, SESSION_TTL_MS } from './sessions';
import { AuditLog, phoneRef } from './audit';
import { NOTICE_VERSION, privacyContact } from './privacy';

const PHONE_MSG = 'Enter a 10-digit Indian mobile number (it starts with 6, 7, 8 or 9).';
const phone = z.union([z.string(), z.number()])
    .transform((v, ctx) => {
        const p = normalizeIndianMobile(v);
        if (!p) { ctx.addIssue({ code: z.ZodIssueCode.custom, message: PHONE_MSG }); return z.NEVER; }
        return p;
    });

// Consent comes before the phone number is used at all, so both steps carry it
// (DPDP Act 2023 s.6(1): a clear affirmative action; s.9: no accounts for children).
const consent = {
    noticeVersion: z.string().max(20).refine((v) => v === NOTICE_VERSION,
        `read and accept the current privacy notice (version ${NOTICE_VERSION})`),
    adult: z.literal(true, { error: 'confirm that you are 18 or older' }),
};

const SendSchema = z.object({ phoneNumber: phone, ...consent }).strict();
const VerifySchema = z.object({
    phoneNumber: phone,
    otp: z.union([z.string(), z.number()]).transform((v) => String(v).trim())
        .refine((v) => /^\d{6}$/.test(v), 'The code is 6 digits.'),
    ...consent,
}).strict();

const ReauthVerifySchema = z.object({
    otp: z.union([z.string(), z.number()]).transform((v) => String(v).trim())
        .refine((v) => /^\d{6}$/.test(v), 'The code is 6 digits.'),
}).strict();

/** A keyed hash, so the table of counters never holds a raw IP address (DPDP data minimisation). */
function limitKey(name: string, req: Request): string {
    const subject = limitSubject(req.ip || req.socket.remoteAddress);
    return `${name}:${crypto.createHmac('sha256', OTP_PEPPER).update(subject).digest('hex').slice(0, 32)}`;
}

export const USER_COLUMNS = 'id, phone_number, role, full_name, preferred_language, is_verified, created_at';

function sendOtpError(res: Response, e: OtpError, demo: boolean) {
    if (e.retryAfterSeconds) res.setHeader('Retry-After', String(e.retryAfterSeconds));
    return res.status(e.status).json({ error: e.message, code: e.code, retryAfterSeconds: e.retryAfterSeconds, demo });
}

export type AuthDeps = {
    otp: OtpService;
    sessions: SessionStore;
    audit: AuditLog;
    authenticate: RequestHandler;
};

export function createAuthRouter({ otp, sessions, audit, authenticate }: AuthDeps, opts: { authLimitMax?: number } = {}) {
    const router = Router();
    // Per-IP caps live in the OTP store (Postgres in the app), so N API instances share one count.
    const ipLimiter = (name: string, max: number, windowMs: number): RequestHandler => async (req, res, next) => {
        try {
            const r = await otp.hitLimit(limitKey(name, req), max, windowMs);
            if (r.allowed) return next();
            res.setHeader('Retry-After', String(r.retryAfterSeconds));
            return res.status(429).json({ error: 'Too many requests, please try again later.' });
        } catch (e) { next(e); } // store down: refuse (500), never fail open
    };
    // 10 requests per 15 minutes per IP on the routes that send or check codes.
    const authLimiter = ipLimiter('auth', opts.authLimitMax ?? 10, 15 * 60 * 1000);
    // Step-up codes for signed-in people get their own budget, so confirming an action
    // never uses up the sign-in allowance of everyone behind the same IP.
    const reauthLimiter = ipLimiter('reauth', opts.authLimitMax ?? 10, 15 * 60 * 1000);

    router.use((req, res, next) => { res.setHeader('Cache-Control', 'no-store'); next(); });

    /** What the sign-in screen needs: is SMS real, which notice to accept, who answers grievances. */
    router.get('/config', (req, res) => {
        const provider = otp.provider;
        const out: Record<string, unknown> = {
            provider: provider?.name ?? null, demo: otp.demo, smsConfigured: !!provider,
            privacy: { noticeVersion: NOTICE_VERSION, contact: privacyContact() },
            session: { maxDays: SESSION_TTL_MS / 86_400_000, idleHours: SESSION_IDLE_MS / 3_600_000,
                reauthMinutes: REAUTH_WINDOW_MS / 60_000 },
        };
        if (provider instanceof DemoProvider) {
            // Demo numbers and code are shared on purpose: they only ever reach demo accounts.
            out.demoNumbers = provider.describeNumbers().map((p) => p.slice(3));
            out.demoCode = provider.fixedCode();
        }
        res.json(out);
    });

    router.post('/send-otp', authLimiter, body(SendSchema), async (req, res, next) => {
        try {
            const sent = await otp.start(req.body.phoneNumber);
            res.json({ message: sent.note, delivered: sent.delivered, demo: sent.demo,
                expiresInSeconds: sent.expiresInSeconds, resendAfterSeconds: sent.resendAfterSeconds });
        } catch (e) {
            if (e instanceof OtpError) return sendOtpError(res, e, otp.demo);
            next(e);
        }
    });

    router.post('/verify-otp', authLimiter, body(VerifySchema), async (req, res, next) => {
        try {
            const { phoneNumber, otp: code } = req.body;
            const ok = await otp.verify(phoneNumber, code);
            if (!ok) {
                await audit.record({ event: 'sign_in_failed', requestId: req.id, detail: { phoneRef: phoneRef(OTP_PEPPER, phoneNumber) } });
                return res.status(401).json({ error: 'That code is wrong or has expired. Ask for a new one.', demo: otp.demo });
            }
            const r = await query(
                `INSERT INTO users (phone_number, role, is_verified) VALUES ($1, 'FARMER', TRUE)
                 ON CONFLICT (phone_number) DO UPDATE SET is_verified = TRUE, updated_at = CURRENT_TIMESTAMP
                 RETURNING ${USER_COLUMNS}`, [phoneNumber]);
            const user = r.rows[0];
            const c = await query(
                `INSERT INTO consents (user_id, notice_version, adult_confirmed) VALUES ($1, $2, TRUE)
                 ON CONFLICT (user_id, notice_version) DO NOTHING RETURNING given_at`, [user.id, NOTICE_VERSION]);
            const session = await sessions.create(user.id);
            const token = signAccessToken({ userId: user.id, role: user.role, sid: session.id });
            if (c.rows.length) {
                await audit.record({ event: 'consent_given', userId: user.id, requestId: req.id, detail: { noticeVersion: NOTICE_VERSION } });
            }
            await audit.record({ event: 'sign_in', userId: user.id, sessionId: session.id, requestId: req.id });
            res.json({ message: 'Signed in', token, user, demo: otp.demo });
        } catch (e) { next(e); }
    });

    router.get('/me', authenticate, async (req: AuthRequest, res, next) => {
        try {
            const r = await query(`SELECT ${USER_COLUMNS} FROM users WHERE id = $1`, [req.user!.userId]);
            if (r.rows.length === 0) return res.status(401).json({ error: 'This account no longer exists. Sign in again.' });
            res.json({ user: r.rows[0] });
        } catch (e) { next(e); }
    });

    /** Sign out this device: the token stops working at once (ASVS 5.0 7.4.1). */
    router.post('/sign-out', authenticate, async (req: AuthRequest, res, next) => {
        try {
            const { userId, sessionId } = req.user!;
            await sessions.revoke(sessionId, userId, 'sign_out');
            await audit.record({ event: 'sign_out', userId, sessionId, requestId: req.id });
            res.json({ signedOut: 1 });
        } catch (e) { next(e); }
    });

    /** The account's phone number, for a step-up code. Null if the account is gone. */
    async function phoneOf(userId: string): Promise<string | null> {
        const r = await query('SELECT phone_number FROM users WHERE id = $1', [userId]);
        return r.rows[0]?.phone_number ?? null;
    }

    /**
     * Step-up (ASVS 5.0 7.5.2): send a fresh code to the account's own number. The
     * number comes from the database, never from the request, so a session can't
     * aim codes at someone else's phone.
     */
    router.post('/reauth/send-otp', authenticate, reauthLimiter, async (req: AuthRequest, res, next) => {
        try {
            const phone = await phoneOf(req.user!.userId);
            if (!phone) return res.status(401).json({ error: 'This account no longer exists. Sign in again.' });
            const sent = await otp.start(phone);
            res.json({ message: sent.note, delivered: sent.delivered, demo: sent.demo,
                expiresInSeconds: sent.expiresInSeconds, resendAfterSeconds: sent.resendAfterSeconds });
        } catch (e) {
            if (e instanceof OtpError) return sendOtpError(res, e, otp.demo);
            next(e);
        }
    });

    /** A right code restarts this session's recent-authentication clock; nothing else changes. */
    router.post('/reauth/verify-otp', authenticate, reauthLimiter, body(ReauthVerifySchema), async (req: AuthRequest, res, next) => {
        try {
            const { userId, sessionId } = req.user!;
            const phone = await phoneOf(userId);
            if (!phone) return res.status(401).json({ error: 'This account no longer exists. Sign in again.' });
            if (!(await otp.verify(phone, req.body.otp))) {
                await audit.record({ event: 'reauth_failed', userId, sessionId, requestId: req.id });
                // 403, not 401: the session itself is fine, and a 401 would sign the app out.
                return res.status(403).json({ error: 'That code is wrong or has expired. Ask for a new one.', code: 'reauth_failed', demo: otp.demo });
            }
            if (!(await sessions.reauthenticate(sessionId, userId))) {
                return res.status(401).json({ error: 'Your sign-in is no longer valid. Sign in again.', code: 'session_unknown' });
            }
            await audit.record({ event: 'reauthenticated', userId, sessionId, requestId: req.id });
            res.json({ confirmed: true, validForMinutes: REAUTH_WINDOW_MS / 60_000 });
        } catch (e) { next(e); }
    });

    /** Sign out every device, this one included (a lost or shared phone). Needs a recent code. */
    router.post('/sign-out-all', authenticate, requireRecentAuth(), async (req: AuthRequest, res, next) => {
        try {
            const { userId, sessionId } = req.user!;
            const n = await sessions.revokeAll(userId, 'sign_out_all');
            await audit.record({ event: 'sign_out_all', userId, sessionId, requestId: req.id, detail: { ended: n } });
            res.json({ signedOut: n });
        } catch (e) { next(e); }
    });

    return router;
}
