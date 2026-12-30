import { Pool, PoolConfig } from 'pg';
import dotenv from 'dotenv';
import { log } from './log';
dotenv.config();

const int = (name: string, fallback: number) => {
    const n = Number(process.env[name]);
    return Number.isInteger(n) && n > 0 ? n : fallback;
};

// A database that is gone must cost a request a few seconds, not hang it. Both limits are kept on the
// client side: a `statement_timeout` startup parameter is refused by PgBouncer-style poolers (Neon).
const limits: PoolConfig = {
    max: int('DB_POOL_MAX', 10),
    connectionTimeoutMillis: int('DB_CONNECT_TIMEOUT_MS', 5000),
    query_timeout: int('DB_QUERY_TIMEOUT_MS', 15000),
};

// DATABASE_URL wins (Neon/Render give one connection string, see DEPLOYMENT.md).
// Without it, fall back to the DB_* variables used for local Postgres.
export const pool = process.env.DATABASE_URL
    ? new Pool({ connectionString: process.env.DATABASE_URL, ...limits })
    : new Pool({
        user: process.env.DB_USER || 'postgres',
        host: process.env.DB_HOST || 'localhost',
        database: process.env.DB_NAME || 'agrimate',
        password: process.env.DB_PASSWORD || 'postgres',
        port: parseInt(process.env.DB_PORT || '5432'),
        ...limits,
    });

// When Postgres restarts or fails over, every connection emits `error`: idle ones on the pool, ones in
// the middle of a transaction on the client itself. With no listener Node treats either as an uncaught
// exception and the whole API exits. The query in flight still rejects (and becomes a 503), and the pool
// drops the dead connection and opens a new one for the next query, so logging is enough here.
const lost = (e: Error & { code?: string }) => log.warn('database connection lost', { code: e.code ?? e.name });
pool.on('error', lost);
pool.on('connect', (client) => { client.on('error', lost); });

export const query = (text: string, params?: any[]) => {
    return pool.query(text, params);
};
