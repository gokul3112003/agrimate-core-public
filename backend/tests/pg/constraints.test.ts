import fs from 'fs';
import os from 'os';
import path from 'path';
import { pool, wipe } from './db';
import { listMigrations, migrate } from '../../src/migrate';

const quiet = () => undefined;

beforeEach(async () => { await wipe(); await migrate(pool, quiet); });
afterAll(() => pool.end());

async function user(phone = '+919876543210') {
    return (await pool.query('INSERT INTO users (phone_number) VALUES ($1) RETURNING id', [phone])).rows[0].id as string;
}

describe('integrity constraints (migration 0021, real Postgres)', () => {
    it.each([['not a phone'], ['+14155550100'], ['+915876543210'], ['9876543210'], ['+91987654321'], ['+9198765432100']])(
        'refuses the phone number %s', async (bad) => {
            await expect(pool.query('INSERT INTO users (phone_number) VALUES ($1)', [bad])).rejects.toThrow(/users_phone_format/);
        });

    it('accepts the one stored form', async () => {
        await expect(user('+916000000000')).resolves.toBeTruthy();
    });

    it('refuses an unknown language but allows none', async () => {
        await expect(pool.query(`INSERT INTO users (phone_number, preferred_language) VALUES ('+919876543210', 'fr')`))
            .rejects.toThrow(/users_language_known/);
        await expect(pool.query(`INSERT INTO users (phone_number, preferred_language) VALUES ('+919876543210', NULL)`)).resolves.toBeTruthy();
    });

    it('refuses nonsense farm, crop and sensor values', async () => {
        const id = await user();
        const farm = (a: string, lat: string = 'NULL') =>
            pool.query(`INSERT INTO farms (farmer_id, name, land_size_acres, latitude) VALUES ($1, 'f', ${a}, ${lat})`, [id]);
        await expect(farm('0')).rejects.toThrow(/farms_land_size_positive/);
        await expect(farm('-2')).rejects.toThrow(/farms_land_size_positive/);
        await expect(farm('1', '91')).rejects.toThrow(/farms_latitude_range/);
        await expect(farm('1.5', '11.0')).resolves.toBeTruthy();

        const f = (await pool.query('SELECT id FROM farms LIMIT 1')).rows[0].id;
        const crop = (cols: string, vals: string) => pool.query(`INSERT INTO crops (farm_id, crop_type, ${cols}) VALUES ($1, 'Rice', ${vals})`, [f]);
        await expect(crop('area_acres', '0')).rejects.toThrow(/crops_area_positive/);
        await expect(crop('expected_yield_kg', '-1')).rejects.toThrow(/crops_yield_not_negative/);
        await expect(crop('status', `'DEAD'`)).rejects.toThrow(/crops_status_known/);
        await expect(crop('sowing_date, expected_harvest_date', `'2026-09-01', '2026-08-01'`)).rejects.toThrow(/crops_harvest_after_sowing/);
        await expect(crop('sowing_date, expected_harvest_date', `'2026-08-01', '2026-12-01'`)).resolves.toBeTruthy();

        await expect(pool.query(`INSERT INTO sensors (farm_id, device_id, sensor_type, longitude) VALUES ($1, 'd1', 'EC', 181)`, [f]))
            .rejects.toThrow(/sensors_longitude_range/);
    });

    it('refuses negative money and quantities', async () => {
        const id = await user();
        await expect(pool.query(`INSERT INTO orders (farmer_id, item_type, item_name, quantity, unit, total_cost) VALUES ($1, 'SEED', 'x', 1, 'kg', -5)`, [id]))
            .rejects.toThrow(/orders_cost_not_negative/);
        const l = (await pool.query(
            `INSERT INTO listings (farmer_id, crop_type, quantity_kg, desired_price_per_kg, available_from_date)
             VALUES ($1, 'Rice', 100, 20, CURRENT_DATE) RETURNING id`, [id])).rows[0].id;
        const tx = (price: number, total: number) => pool.query(
            `INSERT INTO transactions (listing_id, buyer_id, agreed_price_per_kg, total_amount) VALUES ($1, $2, $3, $4)`, [l, id, price, total]);
        await expect(tx(0, 10)).rejects.toThrow(/transactions_price_positive/);
        await expect(tx(20, -1)).rejects.toThrow(/transactions_total_not_negative/);
        await expect(tx(20, 2000)).resolves.toBeTruthy();
    });

    it('stops on rows that break a rule and rolls the whole migration back', async () => {
        await wipe();
        const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'mig-'));
        for (const m of listMigrations()) {
            if (!path.basename(m.file).startsWith('0021')) fs.copyFileSync(m.file, path.join(dir, path.basename(m.file)));
        }
        await migrate(pool, quiet, dir); // the schema as it stood before 0021
        await pool.query(`INSERT INTO users (phone_number) VALUES ('bad-number')`);
        await expect(migrate(pool, quiet)).rejects.toThrow(/migration 0021_integrity_constraints\.sql failed: .*users_phone_format/);
        expect((await pool.query(`SELECT 1 FROM pg_constraint WHERE conname = 'farms_land_size_positive'`)).rowCount).toBe(0);
        expect((await pool.query(`SELECT 1 FROM schema_migrations WHERE id LIKE '0021%'`)).rowCount).toBe(0);
    });
});
