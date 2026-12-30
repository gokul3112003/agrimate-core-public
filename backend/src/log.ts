/**
 * One log line per event, for a person (`text`) or a log service (`json`). LOG_FORMAT picks one; the
 * default is json in production. `severity` and `message` are the names Cloud Logging reads.
 * Callers pass ids, codes and counts only: never a phone number, a token, a code or a request body.
 */
type Fields = Record<string, string | number | boolean | null | undefined>;
type Severity = 'INFO' | 'WARNING' | 'ERROR';

export function format(severity: Severity, message: string, fields: Fields = {}, now = new Date()): string {
    const json = (process.env.LOG_FORMAT ?? (process.env.NODE_ENV === 'production' ? 'json' : 'text')) === 'json';
    if (json) return JSON.stringify({ time: now.toISOString(), severity, message, ...fields });
    const rest = Object.entries(fields).filter(([, v]) => v !== undefined).map(([k, v]) => `${k}=${v}`).join(' ');
    return `[${now.toISOString()}] ${severity} ${message}${rest ? ` ${rest}` : ''}`;
}

export const log = {
    info: (message: string, fields?: Fields) => console.log(format('INFO', message, fields)),
    warn: (message: string, fields?: Fields) => console.warn(format('WARNING', message, fields)),
    error: (message: string, fields?: Fields) => console.error(format('ERROR', message, fields)),
};
