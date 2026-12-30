/**
 * GET /metrics in the Prometheus text format, without a dependency.
 *
 * Closed unless METRICS_TOKEN is set (16+ characters): then `Authorization: Bearer <token>` is needed,
 * otherwise the path answers 404 like any unknown one. Traffic counts say how many farmers use the
 * service, so they are not public. Labels hold the route pattern (/api/listings/:id), never the real
 * path, so an id cannot end up in a metric and the number of series stays small.
 */
import crypto from 'crypto';
import { NextFunction, Request, RequestHandler, Response } from 'express';
import { Pool } from 'pg';

const BUCKETS = [0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10];
const METHODS = new Set(['GET', 'POST', 'PUT', 'PATCH', 'DELETE', 'HEAD', 'OPTIONS']);
const MIN_TOKEN = 16;

export function routeOf(req: Request): string {
    const path = req.route?.path;
    return typeof path === 'string' ? (`${req.baseUrl}${path === '/' ? '' : path}` || '/') : 'unmatched';
}

export class Metrics {
    private requests = new Map<string, number>();
    private durations = new Map<string, { buckets: number[]; sum: number; count: number }>();

    constructor(private pool?: Pick<Pool, 'totalCount' | 'idleCount' | 'waitingCount'>) {}

    observe(method: string, route: string, status: number, seconds: number) {
        const m = METHODS.has(method) ? method : 'OTHER';
        const key = `method="${m}",route="${route}",status="${status}"`;
        this.requests.set(key, (this.requests.get(key) ?? 0) + 1);
        const dkey = `method="${m}",route="${route}"`;
        const d = this.durations.get(dkey) ?? { buckets: BUCKETS.map(() => 0), sum: 0, count: 0 };
        BUCKETS.forEach((le, i) => { if (seconds <= le) d.buckets[i] += 1; });
        d.sum += seconds;
        d.count += 1;
        this.durations.set(dkey, d);
    }

    render(): string {
        const out: string[] = [];
        const head = (name: string, type: string, help: string) => out.push(`# HELP ${name} ${help}`, `# TYPE ${name} ${type}`);
        head('agrimate_http_requests_total', 'counter', 'Requests answered, by route pattern and status.');
        for (const [k, v] of this.requests) out.push(`agrimate_http_requests_total{${k}} ${v}`);
        head('agrimate_http_request_duration_seconds', 'histogram', 'Time to answer a request.');
        for (const [k, d] of this.durations) {
            BUCKETS.forEach((le, i) => out.push(`agrimate_http_request_duration_seconds_bucket{${k},le="${le}"} ${d.buckets[i]}`));
            out.push(`agrimate_http_request_duration_seconds_bucket{${k},le="+Inf"} ${d.count}`,
                `agrimate_http_request_duration_seconds_sum{${k}} ${d.sum}`,
                `agrimate_http_request_duration_seconds_count{${k}} ${d.count}`);
        }
        if (this.pool) {
            head('agrimate_db_connections', 'gauge', 'Database connections; waiting above 0 means the pool is full.');
            out.push(`agrimate_db_connections{state="open"} ${this.pool.totalCount}`,
                `agrimate_db_connections{state="idle"} ${this.pool.idleCount}`,
                `agrimate_db_connections{state="waiting"} ${this.pool.waitingCount}`);
        }
        head('process_resident_memory_bytes', 'gauge', 'Resident memory.');
        out.push(`process_resident_memory_bytes ${process.memoryUsage().rss}`);
        head('process_uptime_seconds', 'gauge', 'Seconds since the process started.');
        out.push(`process_uptime_seconds ${Math.round(process.uptime())}`);
        return `${out.join('\n')}\n`;
    }

    /** Times every request; the route is known only once the response is finished. */
    middleware(): RequestHandler {
        return (req: Request, res: Response, next: NextFunction) => {
            const start = process.hrtime.bigint();
            res.on('finish', () => this.observe(req.method, routeOf(req), res.statusCode, Number(process.hrtime.bigint() - start) / 1e9));
            next();
        };
    }

    handler(token = process.env.METRICS_TOKEN): RequestHandler {
        const digest = (s: string) => crypto.createHash('sha256').update(s).digest();
        return (req: Request, res: Response, next: NextFunction) => {
            if (!token || token.length < MIN_TOKEN) return next(); // falls through to the 404
            const given = (req.header('authorization') ?? '').replace(/^Bearer /, '');
            if (!crypto.timingSafeEqual(digest(given), digest(token))) return next();
            res.setHeader('Cache-Control', 'no-store');
            res.type('text/plain; version=0.0.4').send(this.render());
        };
    }
}
