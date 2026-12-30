import { Request, Response, NextFunction } from 'express';
import { log } from '../log';

/** One line per request. No bodies, no tokens, no phone numbers, no client address. */
export const requestLogger = (req: Request, res: Response, next: NextFunction) => {
    const start = Date.now();
    const path = req.path; // routers rewrite req.path while they run
    res.on('finish', () => {
        if (process.env.NODE_ENV === 'test') return;
        log.info('request', { requestId: req.id ?? '-', method: req.method, path, status: res.statusCode, ms: Date.now() - start });
    });
    next();
};
