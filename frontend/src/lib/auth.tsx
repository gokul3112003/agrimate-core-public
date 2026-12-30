'use client';

import { createContext, useCallback, useContext, useEffect, useState } from 'react';
import { API_URL, SIGNED_OUT_EVENT, clearSession, getToken, isCurrentToken, storeSession } from './api';
import { fetchWithTimeout } from './net';
import { USER_KEY, tokenExpired } from './session';

export type User = {
    id: string;
    phone_number: string;
    role: string;
    full_name: string | null;
    preferred_language: string | null;
};

type AuthState = {
    user: User | null;
    /** false until the stored session has been read after mount. */
    ready: boolean;
    /** Why the last session ended, when it ended on its own (expiry, deleted account). */
    notice: string | null;
    signIn: (token: string, user: User) => void;
    signOut: () => void;
};

const AuthContext = createContext<AuthState | undefined>(undefined);

function storedUser(): User | null {
    try {
        const raw = window.localStorage.getItem(USER_KEY);
        return raw ? (JSON.parse(raw) as User) : null;
    } catch {
        return null;
    }
}

export function AuthProvider({ children }: { children: React.ReactNode }) {
    const [user, setUser] = useState<User | null>(null);
    const [ready, setReady] = useState(false);
    const [notice, setNotice] = useState<string | null>(null);

    const signOut = useCallback(() => {
        // End the session on the server too, so a copied token stops working (ASVS 5.0 7.4.1).
        const token = getToken();
        if (token) {
            fetch(`${API_URL}/auth/sign-out`, { method: 'POST', headers: { Authorization: `Bearer ${token}` }, keepalive: true })
                .catch(() => { /* offline: the server session still ends after 3 idle days */ });
        }
        clearSession();
        setUser(null);
    }, []);

    const signIn = useCallback((token: string, u: User) => {
        storeSession(token, u);
        setUser(u);
        setNotice(null);
    }, []);

    useEffect(() => {
        const token = getToken();
        if (token && tokenExpired(token, Date.now() / 1000)) {
            clearSession();
            // eslint-disable-next-line react-hooks/set-state-in-effect -- reading localStorage is only possible after mount
            setNotice('Your sign-in expired. Sign in again.');
        } else if (token) {
            setUser(storedUser());
            // Confirm with the backend: a deleted account or a rotated secret ends the session.
            fetchWithTimeout(`${API_URL}/auth/me`, { headers: { Authorization: `Bearer ${token}` } })
                .then(async (res) => {
                    const body = res.ok ? await res.json() : null;
                    // On a slow connection the farmer may have signed out, or in as someone else, by now.
                    if (!isCurrentToken(token)) return;
                    if (res.status === 401) {
                        clearSession();
                        setUser(null);
                        setNotice('Your sign-in is no longer valid. Sign in again.');
                    } else if (body?.user) {
                        setUser(body.user);
                        storeSession(token, body.user);
                    }
                })
                .catch(() => { /* offline: keep the stored session, writes will say if it fails */ });
        }
        setReady(true);

        const onSignedOut = (e: Event) => {
            setUser(null);
            setNotice((e as CustomEvent<string>).detail ?? 'Signed out.');
        };
        window.addEventListener(SIGNED_OUT_EVENT, onSignedOut);
        return () => window.removeEventListener(SIGNED_OUT_EVENT, onSignedOut);
    }, []);

    return (
        <AuthContext.Provider value={{ user, ready, notice, signIn, signOut }}>
            {children}
        </AuthContext.Provider>
    );
}

export function useAuth(): AuthState {
    const ctx = useContext(AuthContext);
    if (!ctx) throw new Error('useAuth must be used inside AuthProvider');
    return ctx;
}
