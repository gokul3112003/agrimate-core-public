import { DemoProvider, DevLogProvider, Msg91Provider, resolveProvider, SmsNotConfigured } from '../src/sms';
import { redact } from '../src/sms';

describe('Msg91Provider basics (the HTTP contract is in sms.contract.test.ts)', () => {
    it('generates codes itself (no fixed code) and accepts any Indian number', () => {
        const p = new Msg91Provider('K', 'T');
        expect(p.fixedCode()).toBeNull();
        expect(p.accepts()).toBe(true);
        expect(p.demo).toBe(false);
    });

    it('talks to the v5 SendOTP endpoint, not the retired sendotp.php', () => {
        expect(Msg91Provider.URL + Msg91Provider.PATH).toBe('https://control.msg91.com/api/v5/otp');
    });
});

describe('redact', () => {
    it('removes the number in every spelling, the code, the key, and any other long digit run', () => {
        const out = redact('bad mobile 919876543210 / +919876543210 / 9876543210 otp 493027 key SECRET-KEY-XYZ ref 1234567', ['+919876543210', '919876543210', '493027', 'SECRET-KEY-XYZ']);
        expect(out).not.toMatch(/9876543210|493027|SECRET-KEY|1234567/);
    });
});

describe('DemoProvider', () => {
    const p = new DemoProvider(new Set(['+919999900001']), '246810');

    it('signs in only the listed numbers, with the fixed code, and sends nothing', async () => {
        expect(p.accepts('+919999900001')).toBe(true);
        expect(p.accepts('+919999900002')).toBe(false);
        expect(p.fixedCode()).toBe('246810');
        const r = await p.send('+919999900001');
        expect(r.delivered).toBe(false);
        expect(r.demo).toBe(true);
        expect(r.note).toMatch(/no SMS sent/);
    });

    it('refuses a code that is not 6 digits', () => {
        expect(() => new DemoProvider(new Set(['+919999900001']), '1234')).toThrow(SmsNotConfigured);
    });

    it('refuses an empty number list', () => {
        expect(() => new DemoProvider(new Set(), '246810')).toThrow(/OTP_DEMO_NUMBERS/);
    });
});

describe('DevLogProvider', () => {
    it('logs a masked number and the code, marked [DEV], and says no SMS was sent', async () => {
        const log = jest.spyOn(console, 'log').mockImplementation(() => undefined);
        const r = await new DevLogProvider().send('+919876543210', '123456');
        expect(log).toHaveBeenCalledWith(expect.stringMatching(/^\[DEV\].*\+91 \*{6}3210.*123456/));
        expect(log.mock.calls[0][0]).not.toContain('9876543210');
        expect(r).toMatchObject({ delivered: false, demo: true });
        log.mockRestore();
    });
});

describe('resolveProvider', () => {
    const env = (e: Record<string, string>) => e as unknown as NodeJS.ProcessEnv;

    const REAL = { SMS_PROVIDER: 'msg91', MSG91_AUTH_KEY: 'a1B2c3D4e5F6g7H8i9J0k1L2', MSG91_TEMPLATE_ID: '64f0c0ffee1234567890abcd' };

    it('builds MSG91 when both keys are set', () => {
        expect(resolveProvider(env(REAL))?.name).toBe('msg91');
    });

    it.each([
        [{ SMS_PROVIDER: 'msg91' }],
        [{ SMS_PROVIDER: 'msg91', MSG91_AUTH_KEY: 'a1B2c3D4e5F6g7H8i9J0k1L2' }],
        [{ SMS_PROVIDER: 'msg91', MSG91_TEMPLATE_ID: '64f0c0ffee1234567890abcd' }],
    ])('refuses to start MSG91 without both keys: %j', (e) => {
        expect(() => resolveProvider(env(e))).toThrow(/MSG91_AUTH_KEY and MSG91_TEMPLATE_ID/);
    });

    it('builds demo mode from the listed numbers, normalising them and dropping bad ones', () => {
        const p = resolveProvider(env({ SMS_PROVIDER: 'demo', OTP_DEMO_NUMBERS: '99999 00001, junk, +919999900002', OTP_DEMO_CODE: '246810' }));
        expect(p).toBeInstanceOf(DemoProvider);
        expect((p as DemoProvider).describeNumbers()).toEqual(['+919999900001', '+919999900002']);
    });

    it('refuses demo mode in production without ALLOW_DEMO_OTP=1', () => {
        expect(() => resolveProvider(env({ NODE_ENV: 'production', SMS_PROVIDER: 'demo', OTP_DEMO_NUMBERS: '9999900001', OTP_DEMO_CODE: '246810' })))
            .toThrow(/refused in production unless ALLOW_DEMO_OTP=1/);
    });

    it('allows demo mode in production with ALLOW_DEMO_OTP=1', () => {
        const p = resolveProvider(env({ NODE_ENV: 'production', ALLOW_DEMO_OTP: '1', SMS_PROVIDER: 'demo', OTP_DEMO_NUMBERS: '9999900001', OTP_DEMO_CODE: '246810' }));
        expect(p?.demo).toBe(true);
    });

    it('treats ALLOW_DEMO_OTP=true (not 1) as not allowed', () => {
        expect(() => resolveProvider(env({ NODE_ENV: 'production', ALLOW_DEMO_OTP: 'true', SMS_PROVIDER: 'demo', OTP_DEMO_NUMBERS: '9999900001', OTP_DEMO_CODE: '246810' })))
            .toThrow(SmsNotConfigured);
    });

    it('refuses an unknown provider name', () => {
        expect(() => resolveProvider(env({ SMS_PROVIDER: 'firebase' }))).toThrow(/unknown SMS_PROVIDER/);
    });

    it('has no provider in production when none is set (send-otp then answers 503)', () => {
        expect(resolveProvider(env({ NODE_ENV: 'production' }))).toBeNull();
    });

    it('logs codes in development when none is set', () => {
        expect(resolveProvider(env({ NODE_ENV: 'development' }))).toBeInstanceOf(DevLogProvider);
    });
});
