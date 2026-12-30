import { Request, Response, NextFunction } from 'express';
import { z, ZodTypeAny } from 'zod';

/** PostgreSQL text cannot hold U+0000, so a string with one would fail as a server error on its way to a table. */
function hasNul(v: unknown): boolean {
    if (typeof v === 'string') return v.includes('\0');
    return typeof v === 'object' && v !== null && Object.values(v).some(hasNul);
}

/** Parse req.body with a strict zod schema; 400 with the first problem otherwise (ADR-0010). */
export function body<T extends ZodTypeAny>(schema: T) {
    return (req: Request, res: Response, next: NextFunction) => {
        const r = schema.safeParse(req.body ?? {});
        if (!r.success) {
            const issue = r.error.issues[0];
            const where = issue.path.join('.') || 'body';
            return res.status(400).json({ error: `${where}: ${issue.message}` });
        }
        if (hasNul(r.data)) return res.status(400).json({ error: 'body: contains a character that cannot be stored' });
        req.body = r.data;
        next();
    };
}

export const uuid = z.string().uuid();
export { z };
