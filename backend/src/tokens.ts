/**
 * Access tokens (ADR-0009, ADR-0011). A token is an HS256 JWT that names a server-side session row
 * (`sid`), so it can be revoked; this module only signs and checks the envelope.
 *
 *  - The algorithm is pinned to HS256 when signing and when verifying (`alg: none` and RS256/HS512
 *    confusion tokens are refused).
 *  - `exp` and `nbf` are checked with a small clock tolerance (JWT_CLOCK_TOLERANCE_SECONDS, default 10 s),
 *    so instances whose clocks differ by a few seconds still agree.
 *  - Rotation: tokens signed with the previous secret verify until JWT_SECRET_PREVIOUS_UNTIL; new tokens
 *    are always signed with the current secret.
 */
import jwt from 'jsonwebtoken';
import { JWT_CONFIG, JWT_TTL, JwtConfig } from './config';

export type AccessClaims = { userId: string; role: string; sid: string };

export class TokenService {
    constructor(private readonly cfg: JwtConfig = JWT_CONFIG, private readonly ttl: string = JWT_TTL) {}

    sign(claims: AccessClaims, nowSeconds?: number): string {
        const payload: Record<string, unknown> = { ...claims };
        if (nowSeconds !== undefined) payload.iat = nowSeconds;
        return jwt.sign(payload, this.cfg.secret, {
            algorithm: 'HS256', expiresIn: this.ttl as jwt.SignOptions['expiresIn'], notBefore: 0,
        });
    }

    /** Signature, algorithm, exp, nbf and claim shapes. Throws on anything wrong; never says which secret failed. */
    verify(token: string, now: Date = new Date()): jwt.JwtPayload & AccessClaims {
        const opts: jwt.VerifyOptions = {
            algorithms: ['HS256'], clockTolerance: this.cfg.clockToleranceSec,
            clockTimestamp: Math.floor(now.getTime() / 1000),
        };
        let payload: jwt.JwtPayload;
        try {
            payload = jwt.verify(token, this.cfg.secret, opts) as jwt.JwtPayload;
        } catch (e) {
            const prev = this.cfg.previous;
            // Only a signature mismatch is worth a second try, and only inside the rotation window.
            const badSignature = e instanceof jwt.JsonWebTokenError && e.message === 'invalid signature';
            if (!badSignature || !prev || prev.until.getTime() <= now.getTime()) throw e;
            payload = jwt.verify(token, prev.secret, opts) as jwt.JwtPayload;
        }
        if (typeof payload.userId !== 'string' || typeof payload.sid !== 'string') throw new jwt.JsonWebTokenError('claims');
        return payload as jwt.JwtPayload & AccessClaims;
    }
}

export const tokens = new TokenService();
export const signAccessToken = (claims: AccessClaims) => tokens.sign(claims);
export const verifyAccessToken = (token: string) => tokens.verify(token);
