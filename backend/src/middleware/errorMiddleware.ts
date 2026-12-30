import { Request, Response, NextFunction } from 'express';
import { isDatabaseUnavailable } from '../dbErrors';
import { log } from '../log';

/** Last handler: maps body-parser errors to 4xx and never sends a stack trace (ADR-0010). */
// eslint-disable-next-line @typescript-eslint/no-unused-vars
export const errorHandler = (err: any, req: Request, res: Response, _next: NextFunction) => {
    if (err?.type === 'entity.too.large') return res.status(413).json({ error: 'Request body is larger than 32 KB.' });
    if (err?.type === 'entity.parse.failed') return res.status(400).json({ error: 'Request body is not valid JSON.' });
    if (err?.message === 'cors_origin_refused') return res.status(403).json({ error: 'This origin may not call the API.' });
    // Anything else Express or its body parser could not read: an unknown charset, a broken gzip, a bad %-code in the path.
    // `expose` is how http-errors marks a caller's mistake. An error of an SMS provider has a status but not that.
    if (err instanceof URIError) return res.status(400).json({ error: 'The address of this request is not valid.' });
    if (err?.expose === true && err.status >= 400 && err.status < 500) {
        return res.status(err.status).json({ error: 'The request could not be read.' });
    }
    // A valid token whose user row was deleted: the farmer_id foreign key refuses the insert.
    if (err?.code === '23503' && /_farmer_id_fkey$/.test(String(err?.constraint ?? ''))) {
        return res.status(401).json({ error: 'This account no longer exists. Sign in again.' });
    }
    if (isDatabaseUnavailable(err)) {
        log.error('database unavailable', { requestId: req.id, method: req.method, path: req.path, code: err.code ?? err.message });
        res.setHeader('Retry-After', '5');
        return res.status(503).json({ error: 'The service is not available right now. Please try again in a minute.', code: 'database_unavailable', requestId: req.id });
    }
    log.error('request failed', { requestId: req.id, method: req.method, path: req.path, code: err?.code, error: err?.message || String(err) });
    res.status(500).json({ error: 'Internal server error', requestId: req.id });
};
