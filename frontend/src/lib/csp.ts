/**
 * Content-Security-Policy (ADR-0011, ASVS 5.0 V3.4). Pure, so `node --test` can
 * check it. src/proxy.ts calls it once per page request with a fresh nonce:
 * only scripts carrying that nonce (Next.js adds it to its own) or loaded by
 * them ('strict-dynamic') run, so an injected <script> or inline handler does
 * not, and 'unsafe-inline' is gone. connect-src keeps the token from being sent
 * anywhere but our two backends.
 */

/** The origin of a URL, or '' if it isn't one. */
export function originOf(url: string): string {
    try {
        return new URL(url).origin;
    } catch {
        return '';
    }
}

/** 16 random bytes, base64: unguessable and new for every response. */
export function makeNonce(): string {
    const bytes = new Uint8Array(16);
    crypto.getRandomValues(bytes);
    let s = '';
    for (const b of bytes) s += String.fromCharCode(b);
    return btoa(s);
}

export function contentSecurityPolicy(opts: { nonce: string; apiUrl: string; mlUrl: string; dev?: boolean }): string {
    const { nonce, apiUrl, mlUrl, dev = false } = opts;
    if (!/^[A-Za-z0-9+/=]{16,}$/.test(nonce)) throw new Error('nonce must be base64, at least 16 characters');
    const connect = ["'self'", originOf(apiUrl), originOf(mlUrl), dev ? 'ws:' : ''].filter(Boolean).join(' ');
    return [
        "default-src 'self'",
        // 'unsafe-eval' only for React's dev tooling; production never needs it.
        `script-src 'self' 'nonce-${nonce}' 'strict-dynamic'${dev ? " 'unsafe-eval'" : ''}`,
        `style-src 'self' ${dev ? "'unsafe-inline'" : `'nonce-${nonce}'`}`,
        "img-src 'self' data: blob:",
        "font-src 'self'",
        `connect-src ${connect}`,
        "object-src 'none'",
        "base-uri 'none'",
        "form-action 'self'",
        "frame-ancestors 'none'",
    ].join('; ');
}
