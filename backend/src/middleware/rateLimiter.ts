import net from 'net';
import { Request, Response, NextFunction } from 'express';

/**
 * The address a per-IP limit counts. `req.ip` already honours TRUST_PROXY (hop count), so a client's own
 * X-Forwarded-For entries never choose it. An IPv6 client is counted by its /64, because one subscriber
 * controls all 2^64 addresses in it and could otherwise use a new one for every request.
 */
export function limitSubject(ip: string | undefined): string {
    if (!ip) return 'unknown';
    let a = ip.replace(/%.*$/, '').toLowerCase();
    const mapped = /^::ffff:(\d+\.\d+\.\d+\.\d+)$/.exec(a);
    if (mapped) a = mapped[1];
    if (!net.isIPv6(a)) return a;
    const [head, tail = ''] = a.split('::');
    const h = head ? head.split(':') : [];
    const t = tail ? tail.split(':') : [];
    const groups = a.includes('::') ? [...h, ...Array(Math.max(0, 8 - h.length - t.length)).fill('0'), ...t] : h;
    return `${groups.slice(0, 4).map((g) => g.replace(/^0+(?=.)/, '')).join(':')}::/64`;
}

/**
 * Fixed-window, in-memory, per-IP limiter. One process only: behind several
 * replicas each keeps its own count (documented in SECURITY.md).
 */
export function createRateLimiter(maxRequests: number, windowMs: number) {
    const store = new Map<string, { count: number; resetTime: number }>();
    const timer = setInterval(() => {
        const now = Date.now();
        for (const [ip, data] of store.entries()) if (now > data.resetTime) store.delete(ip);
    }, windowMs);
    timer.unref(); // don't keep Node (or jest) alive for the cleanup timer

    const limiter = (req: Request, res: Response, next: NextFunction) => {
        const ip = limitSubject(req.ip || req.socket.remoteAddress);
        const now = Date.now();
        const record = store.get(ip);
        if (!record || now > record.resetTime) {
            store.set(ip, { count: 1, resetTime: now + windowMs });
            return next();
        }
        record.count += 1;
        if (record.count > maxRequests) {
            res.setHeader('Retry-After', String(Math.ceil((record.resetTime - now) / 1000)));
            return res.status(429).json({ error: 'Too many requests, please try again later.' });
        }
        next();
    };
    limiter.reset = () => store.clear();
    return limiter;
}

// Whole API: 300 requests per 15 minutes per IP. Auth routes get a stricter one in auth.ts.
export const rateLimiter = createRateLimiter(300, 15 * 60 * 1000);
