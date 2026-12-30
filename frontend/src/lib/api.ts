import { fetchWithTimeout } from './net';
import { TOKEN_KEY, USER_KEY } from './session';

// Where the two backends live. Set these in .env.local or the host's settings.
export const API_URL = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:3000';
export const ML_URL = process.env.NEXT_PUBLIC_ML_URL || 'http://localhost:8000';

/** Fired on window when a request comes back 401, so the header can sign out. */
export const SIGNED_OUT_EVENT = 'agrimate:signed-out';

// The JWT from POST /auth/verify-otp lives in localStorage (accepted risk, SECURITY.md).
export function getToken(): string | null {
    try {
        return typeof window === 'undefined' ? null : window.localStorage.getItem(TOKEN_KEY);
    } catch {
        return null;
    }
}

/**
 * True while `token` is still the session in use. An answer can arrive after the farmer has signed out or
 * someone else has signed in on the same phone; it is about the old session and must not touch the new one.
 */
export function isCurrentToken(token: string): boolean {
    return getToken() === token;
}

export function storeSession(token: string, user: unknown) {
    try {
        window.localStorage.setItem(TOKEN_KEY, token);
        window.localStorage.setItem(USER_KEY, JSON.stringify(user));
    } catch {
        // Private mode or storage full: the session lasts until the tab closes.
    }
}

export function clearSession() {
    try {
        window.localStorage.removeItem(TOKEN_KEY);
        window.localStorage.removeItem(USER_KEY);
    } catch {
        // nothing stored
    }
}

export class SignInNeeded extends Error {
    constructor(message = 'Sign in to do this.') {
        super(message);
    }
}

/**
 * fetch() against the backend with the signed-in user's token. A 401 clears the
 * session and announces it, then throws SignInNeeded so the page can say so. A 401
 * for a session that is no longer the current one ends nothing.
 */
export async function authFetch(path: string, init: RequestInit = {}): Promise<Response> {
    const token = getToken();
    if (!token) throw new SignInNeeded();
    const headers = new Headers(init.headers);
    headers.set('Authorization', `Bearer ${token}`);
    if (init.body && !headers.has('Content-Type')) headers.set('Content-Type', 'application/json');
    const res = await fetchWithTimeout(`${API_URL}${path}`, { ...init, headers });
    if (res.status === 401) {
        let msg = 'Your sign-in has expired. Sign in again.';
        try {
            const body = await res.clone().json();
            if (typeof body?.error === 'string') msg = body.error;
        } catch {
            // not JSON
        }
        if (!isCurrentToken(token)) throw new SignInNeeded('Your sign-in changed while this was loading. Try again.');
        clearSession();
        window.dispatchEvent(new CustomEvent(SIGNED_OUT_EVENT, { detail: msg }));
        throw new SignInNeeded(msg);
    }
    return res;
}

// Best-effort error text from an Express ({error}) or FastAPI ({detail}) response.
export async function errorText(res: Response): Promise<string> {
    try {
        const body = await res.json();
        const msg = body?.error ?? body?.detail;
        if (typeof msg === 'string' && msg) return `${msg} (HTTP ${res.status})`;
    } catch {
        // not JSON
    }
    return `Request failed (HTTP ${res.status})`;
}
