/**
 * Privacy notice version and helpers (ADR-0011). Pure, like session.ts, so
 * `node --test` can run them. The backend checks the same version
 * (backend/src/privacy.ts NOTICE_VERSION): change the notice text in
 * app/privacy/page.tsx, then bump both.
 */

export const PRIVACY_NOTICE_VERSION = '2026-12-08';

/** What send-otp and verify-otp carry once the box is ticked. */
export function consentFields(ticked: boolean): { noticeVersion: string; adult: true } | null {
    return ticked ? { noticeVersion: PRIVACY_NOTICE_VERSION, adult: true } : null;
}

/** The text a person must type to erase their account. */
export const ERASE_PHRASE = 'DELETE';

export function erasePhraseOk(typed: string): boolean {
    return typed.trim() === ERASE_PHRASE;
}

/** "3 Dec 2026, 14:05" in the viewer's zone, for the device list. */
export function shortTime(iso: string | null | undefined): string {
    if (!iso) return '-';
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return '-';
    return d.toLocaleString('en-IN', { day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' });
}

/** The API's code when an action needs a fresh sign-in code first (backend requireRecentAuth). */
export const STEP_UP_CODE = 'reauth_required';

/** Does this response ask for a fresh code before the action can go ahead? */
export async function needsStepUp(res: Response): Promise<boolean> {
    if (res.status !== 403) return false;
    try {
        return (await res.clone().json())?.code === STEP_UP_CODE;
    } catch {
        return false;
    }
}

/** A sign-in code as typed: six digits, spaces allowed around it. */
export function codeOk(typed: string): boolean {
    return /^\d{6}$/.test(typed.trim());
}
