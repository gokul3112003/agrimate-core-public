import crypto from 'crypto';
import { Request, Response, NextFunction } from 'express';

declare module 'express-serve-static-core' {
    interface Request { id?: string }
}

/** A request id on every request and response, and in every log line (ADR-0010). */
export function requestId(req: Request, res: Response, next: NextFunction) {
    const given = req.header('x-request-id');
    req.id = given && /^[\w-]{1,64}$/.test(given) ? given : crypto.randomUUID();
    res.setHeader('X-Request-Id', req.id);
    next();
}

export function securityHeaders(req: Request, res: Response, next: NextFunction) {
    res.setHeader('X-Content-Type-Options', 'nosniff');
    res.setHeader('Referrer-Policy', 'no-referrer');
    res.setHeader('X-Frame-Options', 'DENY');
    // A browser that came over HTTPS once never tries plain HTTP again. It ignores this on http://localhost (RFC 6797).
    res.setHeader('Strict-Transport-Security', 'max-age=31536000');
    res.setHeader('Cross-Origin-Resource-Policy', 'same-site');
    res.removeHeader('X-Powered-By');
    next();
}
