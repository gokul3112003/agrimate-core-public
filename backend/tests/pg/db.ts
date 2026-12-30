import fs from 'fs';
import path from 'path';
import { pool } from '../../src/db';

/** Empty the public schema. Only ever runs against PG_TEST_URL (see env.ts). */
export async function wipe() {
    await pool.query('DROP SCHEMA public CASCADE; CREATE SCHEMA public;');
}

export const SCHEMA_SQL = fs.readFileSync(path.resolve(__dirname, '../../migrations/0001_init.sql'), 'utf8');
export { pool };
