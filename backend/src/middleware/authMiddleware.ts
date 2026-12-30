import { Request, Response, NextFunction, RequestHandler } from 'express';
import jwt from 'jsonwebtoken';
import { verifyAccessToken } from '../tokens';
import { REAUTH_WINDOW_MS, SessionStore } from '../sessions';

/** authAgeMs: time since this session's holder last entered a code (sign-in or step-up). */
export type TokenUser = { userId: string; role: string; sessionId: string; authAgeMs: number };

export interface AuthRequest extends Request {
    user?: TokenUser;
}

const ENDED: Record<string, string> = {
    revoked: 'You were signed out on this device. Sign in again.',
    idle: 'You were signed out after 3 days without use. Sign in again.',
    expired: 'Your sign-in has expired. Sign in again.',
    unknown: 'Your sign-in is no longer valid. Sign in again.',
};

/**
 * Bearer JWT (HS256 only) whose session row is still live (ADR-0011). Missing,
 * invalid, expired, signed-out and idle tokens all answer 401 so the app signs out.
 * A token without a session id (issued before sessions existed) is refused too.
 */
export function createAuthenticate(sessions: SessionStore): RequestHandler {
    return async (req: AuthRequest, res: Response, next: NextFunction) => {
        const header = req.headers.authorization || '';
        const [scheme, token] = header.split(' ');
        if (scheme !== 'Bearer' || !token) {
            return res.status(401).json({ error: 'Sign in first: the access token is missing.' });
        }
        let payload: jwt.JwtPayload;
        try {
            payload = verifyAccessToken(token); // HS256 only, clock tolerance, previous key while rotating (src/tokens.ts)
        } catch {
            return res.status(401).json({ error: 'Your sign-in has expired or is invalid. Sign in again.' });
        }
        let live: Awaited<ReturnType<SessionStore['check']>>;
        try {
            live = await sessions.check(payload.sid, payload.userId);
        } catch (e) {
            return next(e); // database down: 500, not a silent sign-out
        }
        if (!live.ok) return res.status(401).json({ error: ENDED[live.reason], code: `session_${live.reason}` });
        req.user = { userId: payload.userId, role: String(payload.role), sessionId: payload.sid, authAgeMs: live.authAgeMs };
        next();
    };
}

/**
 * For actions a person holding an unlocked phone should not be able to take
 * on someone else's account: download all their data, delete the account, sign
 * their other devices out (ASVS 5.0 7.5.2). Needs a sign-in or a fresh code within
 * the window; otherwise 403 reauth_required and the app asks for a new code
 * (POST /auth/reauth/send-otp, then /auth/reauth/verify-otp). Runs after authenticate.
 */
export function requireRecentAuth(windowMs: number = REAUTH_WINDOW_MS): RequestHandler {
    return (req: AuthRequest, res: Response, next: NextFunction) => {
        if (req.user && req.user.authAgeMs < windowMs) return next();
        return res.status(403).json({
            error: 'Confirm it is you first: we will send a new code to your mobile number.',
            code: 'reauth_required',
        });
    };
}
