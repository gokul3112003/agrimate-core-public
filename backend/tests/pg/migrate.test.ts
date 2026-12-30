import fs from 'fs';
import os from 'os';
import path from 'path';
import { Pool } from 'pg';
import { listMigrations, migrate, MIGRATIONS_DIR } from '../../src/migrate';
import { pool, SCHEMA_SQL, wipe } from './db';

const quiet = () => undefined;
const ALL = listMigrations().map((m) => m.id); // every shipped migration, so adding one never edits this file
const applied = async () => (await pool.query('SELECT id FROM schema_migrations ORDER BY id')).rows.map((r) => r.id.trim());

beforeEach(wipe);
afterAll(() => pool.end());

describe('migrate (real Postgres)', () => {
    it('applies every migration in order on an empty database, then is a no-op', async () => {
        expect(await migrate(pool, quiet)).toEqual(listMigrations().map((m) => m.id));
        expect(await applied()).toEqual(ALL);
        expect(await migrate(pool, quiet)).toEqual([]);
        const t = await pool.query("SELECT to_regclass('public.otp_challenges') AS t");
        expect(t.rows[0].t).toBe('otp_challenges');
    });

    it('adopts a database made by hand from the old schema.sql: records 0001, applies only the later ones', async () => {
        await pool.query(SCHEMA_SQL);
        await pool.query(`INSERT INTO users (phone_number) VALUES ('+919000000001')`);
        const log: string[] = [];
        expect(await migrate(pool, (m) => log.push(m))).toEqual(ALL.slice(1));
        expect(log.join('\n')).toMatch(/existing schema\.sql database found/);
        expect((await pool.query('SELECT count(*)::int AS n FROM users')).rows[0].n).toBe(1); // data kept
    });

    it('serialises two API replicas migrating at once (advisory lock)', async () => {
        const other = new Pool({ connectionString: process.env.PG_TEST_URL });
        const [a, b] = await Promise.all([migrate(pool, quiet), migrate(other, quiet)]);
        await other.end();
        expect([...a, ...b].sort()).toEqual(ALL); // each applied exactly once
        expect(await applied()).toEqual(ALL);
    });

    it('rolls a failing migration back completely and names the file', async () => {
        const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'mig-'));
        fs.copyFileSync(path.join(MIGRATIONS_DIR, '0001_init.sql'), path.join(dir, '0001_init.sql'));
        fs.writeFileSync(path.join(dir, '0002_broken.sql'), 'CREATE TABLE half_done (id int); SELECT * FROM no_such_table;');
        await expect(migrate(pool, quiet, dir)).rejects.toThrow(/migration 0002_broken\.sql failed: .*no_such_table/);
        expect(await applied()).toEqual(['0001']);
        const t = await pool.query("SELECT to_regclass('public.half_done') AS t");
        expect(t.rows[0].t).toBeNull();
    });

    it('ignores files that are not NNNN_name.sql', () => {
        const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'mig-'));
        for (const f of ['0001_a.sql', 'README.md', '2_b.sql', '0003_C.sql', '0002_b.sql']) fs.writeFileSync(path.join(dir, f), '');
        expect(listMigrations(dir).map((m) => path.basename(m.file))).toEqual(['0001_a.sql', '0002_b.sql']);
    });
});
