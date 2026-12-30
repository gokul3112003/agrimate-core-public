/**
 * Produce listings (ADR-0010). Every route that touches one listing loads it
 * with `id AND farmer_id`, so someone else's listing and a missing one both
 * answer 404 and ids can't be probed.
 */
import express, { RequestHandler } from 'express';
import { query } from './db';
import { AuthRequest } from './middleware/authMiddleware';
import { body, uuid, z } from './validate';
import { allowedFrom, EDITABLE, ListingStatus } from './listingRules';

// Response field names are the ones the frontend reads; columns are 0001_init.sql's.
export const LISTING_COLUMNS = `
    l.id AS listing_id, l.farmer_id AS seller_id, u.full_name AS seller_name,
    l.crop_type AS crop_name, l.quantity_kg::float8 AS quantity_kg,
    l.desired_price_per_kg::float8 AS price_per_kg, l.status AS listing_status,
    l.created_at, l.updated_at`;

// The columns keep two decimals: less than 0.01 would be stored as 0, which the table refuses.
const quantity = z.number().finite().gt(0, 'must be more than 0').min(0.01, 'must be at least 0.01 kg').max(1_000_000, 'must be at most 1,000,000 kg');
const price = z.number().finite().gt(0, 'must be more than 0').min(0.01, 'must be at least ₹0.01 per kg').max(100_000, 'must be at most ₹100,000 per kg');

const CreateSchema = z.object({
    crop_type: z.string().trim().min(1, 'is required').max(100, 'must be at most 100 characters'),
    quantity_kg: quantity,
    price_per_kg: price,
}).strict();

const EditSchema = z.object({ quantity_kg: quantity.optional(), price_per_kg: price.optional() }).strict()
    .refine((b) => b.quantity_kg !== undefined || b.price_per_kg !== undefined, 'send quantity_kg or price_per_kg');

const StatusSchema = z.object({ status: z.enum(['PENDING_SALE', 'SOLD', 'CANCELLED']) }).strict();

const NOT_FOUND = { error: 'Listing not found.' };

async function selectOne(id: string) {
    const r = await query(`SELECT ${LISTING_COLUMNS} FROM listings l JOIN users u ON l.farmer_id = u.id WHERE l.id = $1`, [id]);
    return r.rows[0];
}

/** The caller's own listing's status, or null when it's missing or someone else's. */
async function ownStatus(id: string, farmerId: string): Promise<ListingStatus | null> {
    const r = await query('SELECT status FROM listings WHERE id = $1 AND farmer_id = $2', [id, farmerId]);
    return r.rows[0]?.status ?? null;
}

export function createListingsRouter(authenticate: RequestHandler) {
    const router = express.Router();

    // Public feed: active listings, newest first. ?limit=1..50, ?before=<ISO time> pages back.
    router.get('/', async (req, res, next) => {
        const asked = parseInt(String(req.query.limit ?? '20'), 10);
        const limit = Math.min(Math.max(Number.isNaN(asked) ? 20 : asked, 1), 50);
        const before = req.query.before ? new Date(String(req.query.before)) : null;
        // The years of a four-digit date: JavaScript reads dates that PostgreSQL has no timestamp for.
        if (before && !(before.getUTCFullYear() >= 1 && before.getUTCFullYear() <= 9999)) return res.status(400).json({ error: 'before: not a date' });
        try {
            const params: unknown[] = [limit];
            let cursor = '';
            if (before) { params.push(before); cursor = 'AND l.created_at < $2'; }
            const result = await query(`
                SELECT ${LISTING_COLUMNS}
                FROM listings l JOIN users u ON l.farmer_id = u.id
                WHERE l.status = 'ACTIVE' ${cursor}
                ORDER BY l.created_at DESC
                LIMIT $1`, params);
            res.json({ success: true, listings: result.rows });
        } catch (err) {
            next(err); // never an empty list: the caller must be able to tell an outage from an empty market
        }
    });

    // The caller's own listings, every status.
    router.get('/mine', authenticate, async (req: AuthRequest, res, next) => {
        try {
            const r = await query(`SELECT ${LISTING_COLUMNS} FROM listings l JOIN users u ON l.farmer_id = u.id
                WHERE l.farmer_id = $1 ORDER BY l.created_at DESC LIMIT 200`, [req.user!.userId]);
            res.json({ success: true, listings: r.rows });
        } catch (e) { next(e); }
    });

    router.post('/', authenticate, body(CreateSchema), async (req: AuthRequest, res, next) => {
        try {
            const { crop_type, quantity_kg, price_per_kg } = req.body;
            const inserted = await query(
                `INSERT INTO listings (farmer_id, crop_type, quantity_kg, desired_price_per_kg, available_from_date)
                 VALUES ($1, $2, $3, $4, CURRENT_DATE) RETURNING id`,
                [req.user!.userId, crop_type, quantity_kg, price_per_kg]);
            res.status(201).json({ success: true, listing: await selectOne(inserted.rows[0].id) });
        } catch (e) { next(e); }
    });

    router.patch('/:id', authenticate, body(EditSchema), async (req: AuthRequest, res, next) => {
        const id = req.params.id;
        if (!uuid.safeParse(id).success) return res.status(404).json(NOT_FOUND);
        try {
            const { quantity_kg, price_per_kg } = req.body;
            const r = await query(
                `UPDATE listings SET quantity_kg = COALESCE($3, quantity_kg),
                     desired_price_per_kg = COALESCE($4, desired_price_per_kg), updated_at = CURRENT_TIMESTAMP
                 WHERE id = $1 AND farmer_id = $2 AND status = ANY($5::listing_status[]) RETURNING id`,
                [id, req.user!.userId, quantity_kg ?? null, price_per_kg ?? null, EDITABLE]);
            if (r.rows.length === 0) {
                const status = await ownStatus(id, req.user!.userId);
                if (!status) return res.status(404).json(NOT_FOUND);
                return res.status(409).json({ error: `Only active listings can be edited; this one is ${status}.`, status });
            }
            res.json({ success: true, listing: await selectOne(id) });
        } catch (e) { next(e); }
    });

    router.post('/:id/status', authenticate, body(StatusSchema), async (req: AuthRequest, res, next) => {
        const id = req.params.id;
        if (!uuid.safeParse(id).success) return res.status(404).json(NOT_FOUND);
        const to = req.body.status as ListingStatus;
        try {
            // One statement: of two concurrent moves, only one finds the listing in an allowed state.
            const r = await query(
                `UPDATE listings SET status = $3, updated_at = CURRENT_TIMESTAMP
                 WHERE id = $1 AND farmer_id = $2 AND status = ANY($4::listing_status[]) RETURNING id`,
                [id, req.user!.userId, to, allowedFrom(to)]);
            if (r.rows.length === 0) {
                const status = await ownStatus(id, req.user!.userId);
                if (!status) return res.status(404).json(NOT_FOUND);
                return res.status(409).json({ error: `A listing that is ${status} can't become ${to}.`, status });
            }
            res.json({ success: true, listing: await selectOne(id) });
        } catch (e) { next(e); }
    });

    return router;
}
