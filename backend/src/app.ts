/** The Express app, built from its dependencies so tests can swap the OTP store and SMS provider. */
import express from 'express';
import cors from 'cors';
import { CORS_ORIGINS } from './config';
import { pool, query } from './db';
import { createAuthRouter } from './auth';
import { createListingsRouter } from './listings';
import { createInputsRouter } from './inputs';
import { createMeRouter } from './me';
import { OtpService } from './otp';
import { PgSessionStore, SessionStore } from './sessions';
import { AuditLog, PgAuditLog } from './audit';
import { createAuthenticate } from './middleware/authMiddleware';
import { requestLogger } from './middleware/loggerMiddleware';
import { createRateLimiter } from './middleware/rateLimiter';
import { errorHandler } from './middleware/errorMiddleware';
import { requestId, securityHeaders } from './middleware/http';
import { Metrics } from './metrics';

export type AppOptions = {
    corsOrigins?: string[];
    /** Per-IP limits; tests raise them. */
    apiLimitMax?: number;
    authLimitMax?: number;
    /** Express "trust proxy" (hops), so rate limits see the client IP behind a proxy. */
    trustProxy?: number | false;
    /** Session and audit stores; Postgres unless a test passes in-memory ones (ADR-0011). */
    sessions?: SessionStore;
    audit?: AuditLog;
};

export function createApp(otp: OtpService, opts: AppOptions = {}) {
    const app = express();
    app.disable('x-powered-by');
    if (opts.trustProxy) app.set('trust proxy', opts.trustProxy);

    const origins = opts.corsOrigins ?? CORS_ORIGINS;
    const metrics = new Metrics(pool);
    app.use(requestId);
    app.use(metrics.middleware());
    app.use(securityHeaders);
    // Bearer tokens, not cookies: no credentials mode, and only listed origins.
    app.use(cors({
        origin: (origin, cb) => (!origin || origins.includes(origin) ? cb(null, true) : cb(new Error('cors_origin_refused'))),
        exposedHeaders: ['X-Request-Id', 'Retry-After'],
    }));
    app.use(express.json({ limit: '32kb' }));
    app.use(requestLogger);
    // Before the rate limit: a probe every 10 s from one address must never be told to slow down.
    app.get('/health', async (req, res) => {
        let db = false;
        try { await query('SELECT 1'); db = true; } catch { db = false; }
        res.status(db ? 200 : 503).json({ status: db ? 'OK' : 'DEGRADED', db, sms: otp.providerName, demo: otp.demo });
    });
    app.get('/metrics', metrics.handler());
    app.use(createRateLimiter(opts.apiLimitMax ?? 300, 15 * 60 * 1000));

    const sessions = opts.sessions ?? new PgSessionStore();
    const audit = opts.audit ?? new PgAuditLog();
    const authenticate = createAuthenticate(sessions);
    app.use('/auth', createAuthRouter({ otp, sessions, audit, authenticate }, { authLimitMax: opts.authLimitMax }));
    app.use('/api/me', createMeRouter({ sessions, audit, authenticate,
        smsProcessor: otp.provider && !otp.demo ? otp.provider.name : null }));
    app.use('/api/listings', createListingsRouter(authenticate));
    app.use('/api/inputs', createInputsRouter(authenticate));

    app.use((req, res) => res.status(404).json({ error: 'Not found' }));
    app.use(errorHandler);
    return app;
}
