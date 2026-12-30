/**
 * Indian mobile numbers only (ADR-0009): +91 followed by 10 digits starting 6-9.
 * Accepts the ways people type them: "98765 43210", "098765-43210", "+91 98765 43210", "919876543210".
 */
export function normalizeIndianMobile(input: unknown): string | null {
    if (typeof input !== 'string' && typeof input !== 'number') return null;
    let d = String(input).replace(/[\s\-().]/g, '');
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

/** "+919876543210" -> "+91 ******3210": what logs and screens may show. */
export function maskPhone(e164: string): string {
    return e164.length > 4 ? `${e164.slice(0, 3)} ******${e164.slice(-4)}` : '****';
}
