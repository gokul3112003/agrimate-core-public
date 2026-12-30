import { maskPhone, normalizeIndianMobile } from '../src/phone';

describe('normalizeIndianMobile', () => {
    it.each([
        ['9876543210', '+919876543210'],
        ['98765 43210', '+919876543210'],
        ['098765-43210', '+919876543210'],
        ['+91 98765 43210', '+919876543210'],
        ['919876543210', '+919876543210'],
        ['(+91) 6000000000', '+916000000000'],
        ['6000000000', '+916000000000'],
        [9876543210, '+919876543210'],
    ])('%s -> %s', (input, out) => {
        expect(normalizeIndianMobile(input)).toBe(out);
    });

    it.each([
        '5876543210',     // Indian mobiles start 6-9
        '987654321',      // 9 digits
        '98765432101',    // 11 digits, no leading 0
        '+1 4155550100',  // other countries are out of scope (ADR-0009)
        '+9198765432100',
        '98765abcde',
        '',
        '   ',
    ])('rejects %p', (input) => {
        expect(normalizeIndianMobile(input)).toBeNull();
    });

    it('rejects non-strings', () => {
        expect(normalizeIndianMobile(undefined)).toBeNull();
        expect(normalizeIndianMobile(null)).toBeNull();
        expect(normalizeIndianMobile({ n: '9876543210' })).toBeNull();
    });
});

describe('maskPhone', () => {
    it('keeps the country code and last four digits only', () => {
        expect(maskPhone('+919876543210')).toBe('+91 ******3210');
        expect(maskPhone('+919876543210')).not.toContain('98765');
    });
    it('masks short input entirely', () => {
        expect(maskPhone('123')).toBe('****');
    });
});
