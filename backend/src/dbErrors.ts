/** The database cannot be reached or is going away (a restart, a failover, too many connections):
 *  the caller should try again shortly. Anything else is a bug and stays a 500. */
export function isDatabaseUnavailable(e: unknown): boolean {
    const err = e as { code?: unknown; message?: unknown } | null;
    const code = String(err?.code ?? '');
    if (/^(08\w{3}|57P0[123]|53300)$/.test(code)) return true;
    if (['ECONNREFUSED', 'ECONNRESET', 'ENOTFOUND', 'EAI_AGAIN', 'ETIMEDOUT', 'EHOSTUNREACH', 'EPIPE'].includes(code)) return true;
    return /^(Connection terminated|timeout exceeded when trying to connect|Query read timeout|Client has encountered a connection error)/
        .test(String(err?.message ?? ''));
}
