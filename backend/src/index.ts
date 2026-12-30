/**
 * Server entry: pick the SMS provider (refuses bad config), apply migrations,
 * then listen. `npm start` runs this; tests build the app with createApp().
 */
import { Server } from 'http';
import { pool } from './db';
import { log } from './log';
import { createApp } from './app';
import { OTP_PEPPER } from './config';
import { migrate } from './migrate';
import { OtpService, PgOtpStore } from './otp';
import { DemoProvider, resolveProvider } from './sms';
import { privacyConfigProblems } from './privacy';

const DRAIN_MS = 8000; // Cloud Run and `docker stop` kill the process 10 s after SIGTERM

/** On SIGTERM/SIGINT: take no new connections, let requests in flight finish, close the database, exit. */
export function stopOnSignal(server: Server, exit: (code: number) => void = process.exit) {
    let stopping = false;
    const stop = (signal: string) => {
        if (stopping) return;
        stopping = true;
        log.info('stopping', { signal });
        const late = setTimeout(() => { log.warn('stopping: requests still open, closing them'); server.closeAllConnections(); }, DRAIN_MS);
        server.close(() => {
            clearTimeout(late);
            pool.end().catch(() => undefined).finally(() => exit(0));
        });
        server.closeIdleConnections(); // keep-alive connections would hold close() open
    };
    process.once('SIGTERM', () => stop('SIGTERM'));
    process.once('SIGINT', () => stop('SIGINT'));
}

export async function main() {
    const provider = resolveProvider();
    const problems = privacyConfigProblems(!!provider && !provider.demo);
    if (problems.length) throw new Error(`privacy settings: ${problems.join('; ')} (see DEPLOYMENT.md)`);
    if (process.env.MIGRATE_ON_START !== '0') await migrate(pool);
    const otp = new OtpService(new PgOtpStore(), provider, OTP_PEPPER);
    const trustProxy = process.env.TRUST_PROXY ? parseInt(process.env.TRUST_PROXY, 10) : false;
    const app = createApp(otp, { trustProxy });
    const port = Number(process.env.PORT || 3000);
    const server = app.listen(port, () => {
        log.info(`AgriMate API on :${port}; sign-in: ${provider?.name ?? 'not configured (503)'}`);
        if (provider instanceof DemoProvider) {
            log.info(`DEMO SIGN-IN, no SMS is sent. Numbers: ${provider.describeNumbers().join(', ')}; code: ${provider.fixedCode()}`);
        }
    });
    stopOnSignal(server);
}

if (require.main === module) {
    main().catch(async (e) => {
        log.error(`AgriMate API failed to start: ${(e as Error).message}`);
        await pool.end().catch(() => undefined);
        process.exit(1);
    });
}
