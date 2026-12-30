/**
 * Numbered SQL migrations (ADR-0010).
 *
 * Applies backend/migrations/NNNN_name.sql in order, each inside its own
 * transaction, and records it in schema_migrations. A database created by hand
 * from the old schema.sql (it has a users table but no schema_migrations) gets
 * 0001 recorded as applied instead of re-run.
 *
 *   npm run migrate            # apply pending migrations
 */
import fs from 'fs';
import path from 'path';
import { Pool, PoolClient } from 'pg';

export const MIGRATIONS_DIR = path.resolve(__dirname, '..', 'migrations');
// Waiting for another replica or building an index may take minutes; the pool's 15 s limit is for requests.
const SLOW = { query_timeout: 10 * 60 * 1000 };
const LOCK_KEY = 4242_0010; // pg_advisory_lock key: two API replicas can't migrate at once

export function listMigrations(dir = MIGRATIONS_DIR): { id: string; file: string }[] {
    return fs.readdirSync(dir)
        .filter((f) => /^\d{4}_[a-z0-9_]+\.sql$/.test(f))
        .sort()
        .map((f) => ({ id: f.slice(0, 4), file: path.join(dir, f) }));
}

async function tableExists(client: PoolClient, name: string): Promise<boolean> {
    const r = await client.query('SELECT to_regclass($1) AS t', [`public.${name}`]);
    return r.rows[0].t !== null;
}

export async function migrate(pool: Pool, log: (m: string) => void = console.log, dir = MIGRATIONS_DIR): Promise<string[]> {
    const client = await pool.connect();
    const applied: string[] = [];
    try {
        await client.query({ text: 'SELECT pg_advisory_lock($1)', values: [LOCK_KEY], ...SLOW });
        const fresh = !(await tableExists(client, 'schema_migrations'));
        if (fresh) {
            await client.query(`CREATE TABLE schema_migrations (
                id CHAR(4) PRIMARY KEY,
                applied_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP)`);
            if (await tableExists(client, 'users')) {
                await client.query(`INSERT INTO schema_migrations (id) VALUES ('0001')`);
                log('migrate: existing schema.sql database found, recorded 0001 as applied');
            }
        }
        const done = new Set((await client.query('SELECT id FROM schema_migrations')).rows.map((r) => r.id.trim()));
        for (const m of listMigrations(dir)) {
            if (done.has(m.id)) continue;
            const sql = fs.readFileSync(m.file, 'utf8');
            await client.query('BEGIN');
            try {
                await client.query({ text: sql, ...SLOW });
                await client.query('INSERT INTO schema_migrations (id) VALUES ($1)', [m.id]);
                await client.query('COMMIT');
            } catch (e) {
                await client.query('ROLLBACK');
                throw new Error(`migration ${path.basename(m.file)} failed: ${(e as Error).message}`);
            }
            applied.push(m.id);
            log(`migrate: applied ${path.basename(m.file)}`);
        }
        return applied;
    } finally {
        await client.query('SELECT pg_advisory_unlock($1)', [LOCK_KEY]).catch(() => undefined);
        client.release();
    }
}

if (require.main === module) {
    // eslint-disable-next-line @typescript-eslint/no-require-imports
    const { pool } = require('./db');
    migrate(pool)
        .then((ids) => { console.log(ids.length ? `migrate: ${ids.length} applied` : 'migrate: up to date'); return pool.end(); })
        .catch(async (e) => { console.error(e.message); await pool.end(); process.exit(1); });
}
