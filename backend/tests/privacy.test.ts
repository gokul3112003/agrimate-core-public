import { envInt, privacyConfigProblems, privacyContact } from '../src/privacy';

const contact = { PRIVACY_CONTACT_EMAIL: 'privacy@example.org', GRIEVANCE_OFFICER_NAME: 'A. Officer' };

describe('privacy settings checked at start-up (ADR-0011)', () => {
    test('demo builds need no contact, but bad numbers still stop the server', () => {
        expect(privacyConfigProblems(false, {})).toEqual([]);
        expect(privacyConfigProblems(false, { SESSION_IDLE_HOURS: 'abc' })).toEqual([
            'SESSION_IDLE_HOURS must be a whole number from 1 to 168',
        ]);
        expect(privacyConfigProblems(false, { SESSION_IDLE_HOURS: '0' })).toHaveLength(1);
        expect(privacyConfigProblems(false, { SESSION_IDLE_HOURS: '169' })).toHaveLength(1);
        expect(privacyConfigProblems(false, { REAUTH_WINDOW_MINUTES: '0' })).toEqual([
            'REAUTH_WINDOW_MINUTES must be a whole number from 1 to 60',
        ]);
        expect(privacyConfigProblems(false, { REAUTH_WINDOW_MINUTES: '61' })).toHaveLength(1);
        expect(privacyConfigProblems(false, { REAUTH_WINDOW_MINUTES: '1' })).toEqual([]);
        expect(privacyConfigProblems(false, { RETENTION_DAYS: '-5' })).toEqual([
            'RETENTION_DAYS must be a whole number of days',
        ]);
    });

    test('real sign-in needs a privacy email and a grievance officer', () => {
        expect(privacyConfigProblems(true, {})).toEqual([
            'PRIVACY_CONTACT_EMAIL must be a working email address when real SMS sign-in is on',
            'GRIEVANCE_OFFICER_NAME must name the person who answers grievances',
        ]);
        expect(privacyConfigProblems(true, { ...contact, PRIVACY_CONTACT_EMAIL: 'not-an-email' })).toHaveLength(1);
        expect(privacyConfigProblems(true, contact)).toEqual([]);
    });

    test('real sign-in cannot keep logs for less than the one year rule 8(3) sets', () => {
        expect(privacyConfigProblems(true, { ...contact, RETENTION_DAYS: '30' })).toEqual([
            'RETENTION_DAYS must be at least 365 when real SMS sign-in is on (DPDP Rules 2025 r.8(3))',
        ]);
        expect(privacyConfigProblems(true, { ...contact, RETENTION_DAYS: '400' })).toEqual([]);
        expect(privacyConfigProblems(false, { RETENTION_DAYS: '30' })).toEqual([]);
    });

    test('envInt: default when unset or blank, NaN for anything but digits', () => {
        expect(envInt('X', 7, {})).toBe(7);
        expect(envInt('X', 7, { X: '  ' })).toBe(7);
        expect(envInt('X', 7, { X: ' 12 ' })).toBe(12);
        expect(envInt('X', 7, { X: '1.5' })).toBeNaN();
        expect(envInt('X', 7, { X: '1e3' })).toBeNaN();
    });

    test('contact fields are trimmed and capped', () => {
        const c = privacyContact({ PRIVACY_CONTACT_EMAIL: '  a@b.in ', GRIEVANCE_OFFICER_NAME: 'x'.repeat(500) });
        expect(c.email).toBe('a@b.in');
        expect(c.officer).toHaveLength(200);
        expect(c.address).toBeNull();
    });
});
