/** Which account a log line names. The database side is proved on real Postgres by scripts/db/restore_drill.sh. */
jest.mock('../src/db', () => ({ query: jest.fn(), pool: {} }));
import { parseErasure } from '../src/afterRestore';
import { format } from '../src/log';

const USER = '0f8fad5b-d9cb-469f-a165-70867728950e';
const OTHER = '7c9e6679-7425-40de-944b-e07fc1f90ae7';
const at = new Date('2026-12-01T10:00:00.000Z');
const fields = { requestId: OTHER, user: USER, session: OTHER, detail: '{"listings":2}' };

describe('parseErasure', () => {
    afterEach(() => { delete process.env.LOG_FORMAT; });

    it.each(['json', 'text'])('reads the account and time from the API\'s own %s log line, not the session or request id', (kind) => {
        process.env.LOG_FORMAT = kind;
        expect(parseErasure(format('INFO', '[SECURITY] account_erased', fields, at))).toEqual({ userId: USER, erasedAt: at });
    });
    it('reads a bare id, with or without a time', () => {
        expect(parseErasure(USER.toUpperCase())).toEqual({ userId: USER, erasedAt: null });
        expect(parseErasure(`${USER} 2026-12-01T10:00:00Z`)).toEqual({ userId: USER, erasedAt: at });
    });
    it('skips blank lines but refuses a line that names no account', () => {
        expect(parseErasure('  ')).toBeNull();
        expect(() => parseErasure('[SECURITY] account_erased user=-')).toThrow(/no account id/);
        expect(() => parseErasure(`[SECURITY] account_erased user=- session=${OTHER}`)).toThrow(/no account id/);
    });
});
