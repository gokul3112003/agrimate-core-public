/**
 * Privacy notice version, grievance contact and retention periods (ADR-0011).
 * The notice text itself is frontend/src/app/privacy/page.tsx; when it changes,
 * bump NOTICE_VERSION in both places so every user accepts the new one at
 * their next sign-in (DPDP Act 2023 s.5, s.6; DPDP Rules 2025 r.3).
 */

/** Must equal PRIVACY_NOTICE_VERSION in frontend/src/lib/privacy.ts. */
export const NOTICE_VERSION = '2026-12-08';

/** A whole number from the environment, or the default when unset. NaN when set to anything else. */
export function envInt(name: string, def: number, env: NodeJS.ProcessEnv = process.env): number {
    const raw = env[name];
    if (raw === undefined || raw.trim() === '') return def;
    return /^\d+$/.test(raw.trim()) ? Number(raw.trim()) : NaN;
}

/** Rule 8(3) and 6(1)(e): keep processing logs, and an erased account's data, for one year. */
export const RETENTION_DAYS = envInt('RETENTION_DAYS', 365);

export type PrivacyContact = { email: string | null; officer: string | null; address: string | null };

export function privacyContact(env: NodeJS.ProcessEnv = process.env): PrivacyContact {
    const clean = (v?: string) => (v && v.trim() ? v.trim().slice(0, 200) : null);
    return {
        email: clean(env.PRIVACY_CONTACT_EMAIL),
        officer: clean(env.GRIEVANCE_OFFICER_NAME),
        address: clean(env.GRIEVANCE_ADDRESS),
    };
}

/**
 * A build that signs real people in (any SMS provider other than the demo one)
 * must say who answers privacy questions and grievances: DPDP Act s.8(9), s.13;
 * IT (Intermediary Guidelines) Rules 2021 r.3(2). Returns the problems; empty is fine.
 */
export function privacyConfigProblems(realSignIn: boolean, env: NodeJS.ProcessEnv = process.env): string[] {
    const problems: string[] = [];
    const idle = envInt('SESSION_IDLE_HOURS', 72, env);
    if (!(idle >= 1 && idle <= 168)) problems.push('SESSION_IDLE_HOURS must be a whole number from 1 to 168');
    const days = envInt('RETENTION_DAYS', 365, env);
    if (!(days >= 1)) problems.push('RETENTION_DAYS must be a whole number of days');
    const reauth = envInt('REAUTH_WINDOW_MINUTES', 10, env);
    if (!(reauth >= 1 && reauth <= 60)) problems.push('REAUTH_WINDOW_MINUTES must be a whole number from 1 to 60');
    if (!realSignIn) return problems;
    // Rule 8(3) sets one year as the minimum for processing logs; a real deployment can't go below it.
    if (days < 365) problems.push('RETENTION_DAYS must be at least 365 when real SMS sign-in is on (DPDP Rules 2025 r.8(3))');
    const c = privacyContact(env);
    if (!c.email || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(c.email)) {
        problems.push('PRIVACY_CONTACT_EMAIL must be a working email address when real SMS sign-in is on');
    }
    if (!c.officer) problems.push('GRIEVANCE_OFFICER_NAME must name the person who answers grievances');
    return problems;
}
