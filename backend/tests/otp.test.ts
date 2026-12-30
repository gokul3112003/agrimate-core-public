import { hashCode, MemoryOtpStore, OTP_MAX_ATTEMPTS, OTP_MAX_PER_HOUR, OtpError, OtpService } from '../src/otp';
import { DemoProvider, SendResult, SmsProvider } from '../src/sms';

const PHONE = '+919876543210';
const PEPPER = 'pepper-0123456789abcdef';

/** A provider that records codes instead of sending them, so tests can read the random code. */
class CapturingProvider implements SmsProvider {
    readonly name = 'msg91' as const;
    readonly demo = false;
    sent: { phone: string; code: string; ttl: number }[] = [];
    failNext = false;
    fixedCode(): null { return null; }
    accepts(): boolean { return true; }
    async send(phone: string, code: string, ttl: number): Promise<SendResult> {
        if (this.failNext) { this.failNext = false; throw new Error('provider down'); }
        this.sent.push({ phone, code, ttl });
        return { delivered: true, demo: false, note: 'sent' };
    }
    get last() { return this.sent[this.sent.length - 1].code; }
}

function setup() {
    let now = new Date('2026-12-04T10:00:00Z');
    const clock = { now: () => now, advance: (ms: number) => { now = new Date(now.getTime() + ms); } };
    const store = new MemoryOtpStore();
    const sms = new CapturingProvider();
    const otp = new OtpService(store, sms, PEPPER, clock.now);
    return { store, sms, otp, clock };
}

const wrong = (code: string) => (code === '000000' ? '111111' : '000000');

describe('OtpService.start', () => {
    it('sends a 6-digit code valid for 5 minutes and stores only its hash', async () => {
        const { store, sms, otp } = setup();
        const r = await otp.start(PHONE);
        expect(r).toMatchObject({ delivered: true, expiresInSeconds: 300, resendAfterSeconds: 30 });
        expect(sms.last).toMatch(/^\d{6}$/);
        expect(sms.sent[0].ttl).toBe(5);
        expect(store.rows).toHaveLength(1);
        expect(store.rows[0].codeHash).toBe(hashCode(PEPPER, PHONE, sms.last));
        expect(JSON.stringify(store.rows)).not.toContain(sms.last);
    });

    it('needs 30 seconds between codes and says how long to wait', async () => {
        const { otp, clock } = setup();
        await otp.start(PHONE);
        clock.advance(12_000);
        const e = await otp.start(PHONE).catch((x) => x);
        expect(e).toBeInstanceOf(OtpError);
        expect(e).toMatchObject({ status: 429, code: 'resend_too_soon', retryAfterSeconds: 18 });
        clock.advance(18_000);
        await expect(otp.start(PHONE)).resolves.toMatchObject({ delivered: true });
    });

    it('allows at most 5 codes an hour per number, then reopens', async () => {
        const { otp, clock } = setup();
        for (let i = 0; i < OTP_MAX_PER_HOUR; i++) { await otp.start(PHONE); clock.advance(31_000); }
        const e = await otp.start(PHONE).catch((x) => x);
        expect(e).toMatchObject({ status: 429, code: 'hourly_limit' });
        expect(e.retryAfterSeconds).toBeGreaterThan(0);
        clock.advance(e.retryAfterSeconds * 1000);
        await expect(otp.start(PHONE)).resolves.toMatchObject({ delivered: true });
    });

    it('counts limits per number, not globally', async () => {
        const { otp } = setup();
        await otp.start(PHONE);
        await expect(otp.start('+919876543211')).resolves.toMatchObject({ delivered: true });
    });

    it('voids the previous code when a new one is sent', async () => {
        const { otp, sms, clock } = setup();
        await otp.start(PHONE);
        const first = sms.last;
        clock.advance(31_000);
        await otp.start(PHONE);
        expect(await otp.verify(PHONE, first)).toBe(first === sms.last); // equal only by 1-in-a-million chance
        expect(await otp.verify(PHONE, sms.last)).toBe(true);
    });

    it('drops a code the provider failed to send, so it does not count against the user', async () => {
        const { otp, sms, store } = setup();
        sms.failNext = true;
        const err = jest.spyOn(console, 'error').mockImplementation(() => undefined);
        await expect(otp.start(PHONE)).rejects.toMatchObject({ status: 502, code: 'sms_failed' });
        err.mockRestore();
        expect(store.rows).toHaveLength(0);
        await expect(otp.start(PHONE)).resolves.toMatchObject({ delivered: true }); // no resend wait either
    });

    it('answers 503 when no SMS provider is configured', async () => {
        const otp = new OtpService(new MemoryOtpStore(), null, PEPPER);
        await expect(otp.start(PHONE)).rejects.toMatchObject({ status: 503, code: 'sms_not_configured' });
    });

    it('refuses a number that is not on the demo list, and stores nothing', async () => {
        const store = new MemoryOtpStore();
        const otp = new OtpService(store, new DemoProvider(new Set(['+919999900001']), '246810'), PEPPER);
        await expect(otp.start(PHONE)).rejects.toMatchObject({ status: 403, code: 'not_a_demo_number' });
        expect(store.rows).toHaveLength(0);
    });

    it('uses the demo code for a demo number', async () => {
        const otp = new OtpService(new MemoryOtpStore(), new DemoProvider(new Set(['+919999900001']), '246810'), PEPPER);
        const r = await otp.start('+919999900001');
        expect(r).toMatchObject({ delivered: false, demo: true });
        expect(await otp.verify('+919999900001', '246810')).toBe(true);
    });
});

describe('OtpService.verify', () => {
    it('accepts the right code once, then the challenge is used up', async () => {
        const { otp, sms } = setup();
        await otp.start(PHONE);
        expect(await otp.verify(PHONE, sms.last)).toBe(true);
        expect(await otp.verify(PHONE, sms.last)).toBe(false);
    });

    it('rejects a code for another number', async () => {
        const { otp, sms } = setup();
        await otp.start(PHONE);
        expect(await otp.verify('+919876543211', sms.last)).toBe(false);
        expect(await otp.verify(PHONE, sms.last)).toBe(true);
    });

    it('is still valid one millisecond before 5 minutes', async () => {
        const { otp, sms, clock } = setup();
        await otp.start(PHONE);
        clock.advance(5 * 60_000 - 1);
        expect(await otp.verify(PHONE, sms.last)).toBe(true);
    });

    it('expires at 5 minutes', async () => {
        const { otp, sms, clock } = setup();
        await otp.start(PHONE);
        clock.advance(5 * 60_000);
        expect(await otp.verify(PHONE, sms.last)).toBe(false);
    });

    it('burns the challenge after 5 wrong tries: the right code then fails', async () => {
        const { otp, sms, store } = setup();
        await otp.start(PHONE);
        const right = sms.last;
        for (let i = 0; i < OTP_MAX_ATTEMPTS; i++) expect(await otp.verify(PHONE, wrong(right))).toBe(false);
        expect(store.rows[0].consumedAt).not.toBeNull();
        expect(await otp.verify(PHONE, right)).toBe(false);
    });

    it('still accepts the right code on the 5th try', async () => {
        const { otp, sms } = setup();
        await otp.start(PHONE);
        const right = sms.last;
        for (let i = 0; i < OTP_MAX_ATTEMPTS - 1; i++) await otp.verify(PHONE, wrong(right));
        expect(await otp.verify(PHONE, right)).toBe(true);
    });

    it.each(['12345', '1234567', 'abcdef', '12 456', ''])('rejects %p without spending a try', async (bad) => {
        const { otp, store } = setup();
        await otp.start(PHONE);
        expect(await otp.verify(PHONE, bad)).toBe(false);
        expect(store.rows[0].attempts).toBe(0);
    });

    it('returns false when no code was ever sent', async () => {
        const { otp } = setup();
        expect(await otp.verify(PHONE, '123456')).toBe(false);
    });

    it('survives a restart: a new service on the same store verifies the code', async () => {
        const { store, sms, otp, clock } = setup();
        await otp.start(PHONE);
        // Same fake clock: with the real clock this test expired 5 minutes after the setup() date.
        const restarted = new OtpService(store, sms, PEPPER, clock.now);
        expect(await restarted.verify(PHONE, sms.last)).toBe(true);
    });

    it('does not verify with a different pepper (hashes are keyed)', async () => {
        const { store, sms, otp, clock } = setup();
        await otp.start(PHONE);
        const other = new OtpService(store, sms, 'another-pepper-0123456', clock.now);
        expect(await other.verify(PHONE, sms.last)).toBe(false);
        expect(await otp.verify(PHONE, sms.last)).toBe(true); // the code was live, so the pepper caused the false
    });

    it('lets only one of two concurrent right answers win', async () => {
        const { otp, sms } = setup();
        await otp.start(PHONE);
        const results = await Promise.all([otp.verify(PHONE, sms.last), otp.verify(PHONE, sms.last)]);
        expect(results.filter(Boolean)).toHaveLength(1);
    });
});

describe('hashCode', () => {
    it('is sha256 hex, keyed by pepper and phone', () => {
        const h = hashCode('p', PHONE, '123456');
        expect(h).toMatch(/^[0-9a-f]{64}$/);
        expect(hashCode('q', PHONE, '123456')).not.toBe(h);
        expect(hashCode('p', '+919876543211', '123456')).not.toBe(h);
    });
});
