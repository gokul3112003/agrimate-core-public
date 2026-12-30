/**
 * Pure helpers for sign-in, listings and orders. No imports and no React, so
 * `node --test` can run tests/session.test.ts directly (Node type stripping).
 * The rules mirror the backend (backend/src/phone.ts, listingRules.ts); the
 * backend stays the authority, these only decide what the UI offers.
 */

export const TOKEN_KEY = 'agrimate_token';
export const USER_KEY = 'agrimate_user';

/** Same rule as backend normalizeIndianMobile: +91 and 10 digits starting 6-9. */
export function normalizeIndianMobile(input: string): string | null {
    let d = input.replace(/[\s\-().]/g, '');
    if (d.startsWith('+')) {
        if (!d.startsWith('+91')) return null;
        d = d.slice(3);
    } else if (d.length === 12 && d.startsWith('91')) {
        d = d.slice(2);
    } else if (d.length === 11 && d.startsWith('0')) {
        d = d.slice(1);
    }
    return /^[6-9]\d{9}$/.test(d) ? `+91${d}` : null;
}

/** "+919876543210" -> "+91 ******3210". */
export function maskPhone(e164: string): string {
    return e164.length > 4 ? `${e164.slice(0, 3)} ******${e164.slice(-4)}` : '****';
}

/** A 6-digit code, ignoring spaces the user typed. */
export function cleanCode(input: string): string | null {
    const c = input.replace(/\s/g, '');
    return /^\d{6}$/.test(c) ? c : null;
}

function base64UrlDecode(part: string): string {
    const b64 = part.replace(/-/g, '+').replace(/_/g, '/');
    const padded = b64 + '='.repeat((4 - (b64.length % 4)) % 4);
    if (typeof atob === 'function') return atob(padded);
    return Buffer.from(padded, 'base64').toString('binary');
}

/**
 * Seconds since epoch when the JWT expires, or null if it can't be read.
 * Read for the UI only (to sign out early); the signature is checked by the backend.
 */
export function tokenExpiry(token: string): number | null {
    const parts = token.split('.');
    if (parts.length !== 3) return null;
    try {
        const payload = JSON.parse(base64UrlDecode(parts[1]));
        return typeof payload?.exp === 'number' ? payload.exp : null;
    } catch {
        return null;
    }
}

/** True when the token is unreadable or past its exp (with a small clock margin). */
export function tokenExpired(token: string, nowSeconds: number, marginSeconds = 30): boolean {
    const exp = tokenExpiry(token);
    return exp === null || exp - marginSeconds <= nowSeconds;
}

/**
 * Where to go after sign-in. Only same-site paths: "/marketplace" is kept,
 * "//evil.example", "https://evil.example" and "/\\evil" fall back to "/".
 */
export function safeNext(next: string | null | undefined, fallback = '/'): string {
    if (!next || !next.startsWith('/') || next.startsWith('//') || next.startsWith('/\\')) return fallback;
    if (/[\u0000-\u001f]/.test(next)) return fallback;
    return next;
}

export type ListingStatus = 'ACTIVE' | 'PENDING_SALE' | 'SOLD' | 'CANCELLED';
export type ListingAction = 'edit' | 'PENDING_SALE' | 'SOLD' | 'CANCELLED';

/** What the owner may do next (backend listingRules.ts is the authority). */
export function listingActions(status: string): ListingAction[] {
    switch (status) {
        case 'ACTIVE': return ['edit', 'PENDING_SALE', 'CANCELLED'];
        case 'PENDING_SALE': return ['SOLD', 'CANCELLED'];
        default: return [];
    }
}

export const LISTING_STATUS_LABEL: Record<string, string> = {
    ACTIVE: 'Active',
    PENDING_SALE: 'Sale agreed',
    SOLD: 'Sold',
    CANCELLED: 'Cancelled',
};

export function orderCancellable(status: string): boolean {
    return status === 'DRAFT';
}

/** "Wait 25 s" style text for a Retry-After value. */
export function waitText(seconds: number): string {
    if (seconds >= 120) return `${Math.ceil(seconds / 60)} min`;
    return `${Math.max(1, Math.ceil(seconds))} s`;
}

/** A positive number with at most `max`, from a form field; null when it isn't one. */
export function positiveNumber(raw: string, max: number): number | null {
    if (raw.trim() === '') return null;
    const n = Number(raw);
    return Number.isFinite(n) && n > 0 && n <= max ? n : null;
}
