/**
 * Postgres restarts and failovers (22 Dec 2026: `docker stop db` killed the API, because a lost
 * connection with no `error` listener is an uncaught exception in Node). pg_terminate_backend sends the
 * same 57P01 a restart does. An uncaught exception here fails the run.
 */
import { query } from '../../src/db';
import { isDatabaseUnavailable } from '../../src/dbErrors';
import { pool } from './db';

const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));
let warn: jest.SpyInstance;
beforeEach(() => { warn = jest.spyOn(console, 'warn').mockImplementation(() => undefined); });
afterEach(() => warn.mockRestore());
afterAll(() => pool.end());

const killOthers = async () => {
    const c = await pool.connect();
    try { await c.query('SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = current_database() AND pid <> pg_backend_pid()'); } finally { c.release(); }
};

it('idle connections cut by the server are logged and replaced, not a crash', async () => {
    await Promise.all([1, 2, 3].map(() => query('SELECT pg_sleep(0.1)')));
    expect(pool.idleCount).toBeGreaterThanOrEqual(3);
    await killOthers();
    await wait(200);
    expect(warn.mock.calls.join()).toMatch(/database connection lost.*57P01/);
    expect((await query('SELECT 1 AS ok')).rows[0].ok).toBe(1);
});

it('a connection cut in the middle of a transaction rejects that query as an outage, not a crash', async () => {
    const client = await pool.connect();
    await client.query('BEGIN');
    const pending = client.query('SELECT pg_sleep(5)').then(() => null, (e) => e);
    await wait(100);
    await killOthers();
    const err = await pending;
    expect(isDatabaseUnavailable(err)).toBe(true);
    client.release();
    await wait(100);
    expect((await query('SELECT 1 AS ok')).rows[0].ok).toBe(1);
});

it('a checked-out connection that is idle in a transaction can be cut too', async () => {
    const client = await pool.connect();
    await client.query('BEGIN');
    await killOthers();
    await wait(200);
    const err = await client.query('SELECT 1').then(() => null, (e) => e);
    expect(err).not.toBeNull();
    client.release();
    expect((await query('SELECT 1 AS ok')).rows[0].ok).toBe(1);
});
