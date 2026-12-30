/**
 * fetch() that gives up. Without a limit a server that accepts the connection and never answers leaves
 * a spinner on the page for as long as the browser is willing to wait (minutes, or for ever).
 * No imports, so tests/net.test.ts runs under plain `node --test`.
 */
export const API_TIMEOUT_MS = 20_000;

/**
 * Sending a card photo. The limit covers the upload as well as the read: 5 MB at 1 Mbit/s is 40 s, and a
 * full reader queue adds about 25 s (docs/PRODUCTION_READINESS.md), so anything near 45 s would
 * cut off a farmer on a slow connection whose card was about to be read.
 */
export const CARD_TIMEOUT_MS = 120_000;

export function fetchWithTimeout(url: string, init: RequestInit = {}, ms = API_TIMEOUT_MS): Promise<Response> {
    const limit = AbortSignal.timeout(ms);
    return fetch(url, { ...init, signal: init.signal ? AbortSignal.any([init.signal, limit]) : limit });
}

/** What to tell a person when a request got no answer at all. No addresses or service names. */
export function noAnswerText(error: unknown, what = 'AgriMate'): string {
    if ((error as { name?: string } | null)?.name === 'TimeoutError') {
        return `${what[0].toUpperCase()}${what.slice(1)} is taking too long to answer. Please try again in a minute.`;
    }
    return `Could not connect to ${what}. Check your internet connection and try again.`;
}

/** The same for a request that changes something: it may have been saved before the connection was lost,
 *  so never say it was not. `check` tells the person where to look before trying again. */
export function noAnswerWriteText(error: unknown, check: string): string {
    return `${noAnswerText(error)} It may already be saved: ${check}`;
}

/** Wait before try number `attempt` (1, 2, 3...): 3 s, 6 s, 12 s, then every 30 s. */
export const retryDelayMs = (attempt: number) => Math.min(30_000, 3000 * 2 ** (attempt - 1));
