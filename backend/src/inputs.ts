/**
 * Farm-input catalogue and draft orders. No supplier, ERP or inventory is
 * connected: the catalogue is sample data, orders stay drafts, and every
 * response says so with `sample: true` (ADR-0010).
 */
import express, { RequestHandler } from 'express';
import { query } from './db';
import { AuthRequest } from './middleware/authMiddleware';
import { body, uuid, z } from './validate';

export const SAMPLE_INPUTS = [
    { input_id: 'i1', name: 'Premium Wheat Seeds (Sharbati)', category: 'Seeds', price: 450.00, unit: '5kg bag', supplier: 'AgriCorp', image_url: '/seeds-wheat.png' },
    { input_id: 'i2', name: 'NPK 19:19:19 Fertilizer', category: 'Fertilizers', price: 1250.00, unit: '50kg bag', supplier: 'KisanChem', image_url: '/fertilizer-npk.png' },
    { input_id: 'i3', name: 'Organic Neem Oil Pesticide', category: 'Pesticides', price: 320.00, unit: '1L bottle', supplier: 'GreenEarth', image_url: '/neem-oil.png' },
    { input_id: 'i4', name: 'Hybrid Tomato Seeds (Arka Rakshak)', category: 'Seeds', price: 150.00, unit: '10g packet', supplier: 'AgriCorp', image_url: '/seeds-tomato.png' },
    { input_id: 'i5', name: 'Urea 46% N', category: 'Fertilizers', price: 266.50, unit: '45kg bag', supplier: 'NationalFerts', image_url: '/urea.png' },
    { input_id: 'i6', name: 'Drip Irrigation Starter Kit', category: 'Equipment', price: 3500.00, unit: '1 kit (0.5 acre)', supplier: 'AquaAgri', image_url: '/drip-kit.png' },
] as const;

const ITEM_TYPE: Record<string, string> = { Seeds: 'SEED', Fertilizers: 'FERTILISER', Pesticides: 'PESTICIDE', Equipment: 'EQUIPMENT' };
export const SAMPLE_NOTE = 'Sample catalogue: no supplier is connected, prices are illustrative.';
export const ORDER_COLUMNS = 'id, item_type, item_name, quantity::float8 AS quantity, unit, total_cost::float8 AS total_cost, status, created_at';

const OrderSchema = z.object({
    input_id: z.string().max(20),
    quantity: z.number().int('must be a whole number').min(1, 'must be at least 1').max(1000, 'must be at most 1000'),
}).strict();

export function createInputsRouter(authenticate: RequestHandler) {
    const router = express.Router();

    router.get('/', (req, res) => {
        res.json({ success: true, sample: true, note: SAMPLE_NOTE, inputs: SAMPLE_INPUTS });
    });

    // Saved as a DRAFT order. Nothing is sent to a supplier, shipped or charged.
    // The total comes from the catalogue, never from the client.
    router.post('/order', authenticate, body(OrderSchema), async (req: AuthRequest, res, next) => {
        const { input_id, quantity } = req.body;
        const input = SAMPLE_INPUTS.find((i) => i.input_id === input_id);
        if (!input) return res.status(404).json({ error: 'Input not found' });
        const total = Math.round(input.price * quantity * 100) / 100;
        try {
            const r = await query(
                `INSERT INTO orders (farmer_id, item_type, item_name, quantity, unit, total_cost, status)
                 VALUES ($1, $2, $3, $4, $5, $6, 'DRAFT') RETURNING ${ORDER_COLUMNS}`,
                [req.user!.userId, ITEM_TYPE[input.category] ?? 'OTHER', input.name, quantity, input.unit, total]);
            res.status(201).json({
                success: true, sample: true,
                message: 'Order request saved as a draft. No supplier is connected: nothing is sent, shipped or charged.',
                order: r.rows[0], invoice: { item: input.name, qty: quantity, total },
            });
        } catch (e) { next(e); }
    });

    router.get('/orders/mine', authenticate, async (req: AuthRequest, res, next) => {
        try {
            const r = await query(`SELECT ${ORDER_COLUMNS} FROM orders WHERE farmer_id = $1 ORDER BY created_at DESC LIMIT 200`,
                [req.user!.userId]);
            res.json({ success: true, sample: true, orders: r.rows });
        } catch (e) { next(e); }
    });

    router.post('/orders/:id/cancel', authenticate, async (req: AuthRequest, res, next) => {
        const id = req.params.id;
        const notFound = { error: 'Order not found.' };
        if (!uuid.safeParse(id).success) return res.status(404).json(notFound);
        try {
            const r = await query(
                `UPDATE orders SET status = 'CANCELLED', updated_at = CURRENT_TIMESTAMP
                 WHERE id = $1 AND farmer_id = $2 AND status = 'DRAFT' RETURNING ${ORDER_COLUMNS}`, [id, req.user!.userId]);
            if (r.rows.length === 0) {
                const own = await query('SELECT status FROM orders WHERE id = $1 AND farmer_id = $2', [id, req.user!.userId]);
                if (own.rows.length === 0) return res.status(404).json(notFound);
                return res.status(409).json({ error: `Only draft orders can be cancelled; this one is ${own.rows[0].status}.` });
            }
            res.json({ success: true, sample: true, order: r.rows[0] });
        } catch (e) { next(e); }
    });

    return router;
}
