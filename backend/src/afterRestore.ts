/**
 * Run once after restoring a backup, before the API takes traffic (DEPLOYMENT.md, "Backups").
 *
 * A backup is older than the database it replaces, so two things a farmer did since then come undone:
 *   - an erased account is back: it is erased again here, from the `account_erased` lines in the logs;
 *   - a session that was signed out is live again: every session is ended, so everyone signs in once more.
 *
 *   grep -h account_erased api-logs/* | node dist/afterRestore.js
 *   node dist/afterRestore.js --no-erasures      # only when the logs show none since the backup
 *
 * Input: one erasure per line, as an API log line (json or text) or as "<account id> [ISO time]".
 * Safe to run twice. Exits 1, naming the line or account, if any erasure could not be repeated.
 */
import { query } from './db';
import { collectPersonalData, eraseAccount } from './me';

export type Erasure = { userId: string; erasedAt: Date | null };
const ID = '[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}';
const TIME = String.raw`\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z`;

/** Null for a blank line; throws on a line that names no account, because skipping it would hide a missed erasure. */
export function parseErasure(line: string): Erasure | null {
    if (!line.trim()) return null;
    // A log line also holds session and request ids, so the account id is only taken from its own field.
    const id = line.match(new RegExp(`(?:"user":"|\\buser=)(${ID})`, 'i')) ?? line.match(new RegExp(`^\\s*(${ID})(?:[\\s,]|$)`, 'i'));
    if (!id) throw new Error(`no account id in: ${line.slice(0, 120)}`);
    const time = line.match(new RegExp(TIME));
    return { userId: id[1].toLowerCase(), erasedAt: time ? new Date(time[0]) : null };
}

export async function afterRestore(erasures: Erasure[]) {
    const failed: string[] = [];
    let erasedAgain = 0;
    let alreadyGone = 0;
    for (const { userId, erasedAt } of erasures) {
        try {
            const snapshot = await collectPersonalData(userId);
            if (!snapshot) { alreadyGone += 1; continue; }
            await eraseAccount(userId, snapshot, erasedAt);
            erasedAgain += 1;
        } catch (e) {
            failed.push(`${userId}: ${(e as Error).message}`);
        }
    }
    const ended = await query(`UPDATE sessions SET revoked_at = CURRENT_TIMESTAMP, revoked_reason = 'restored' WHERE revoked_at IS NULL`);
    return { erasedAgain, alreadyGone, sessionsEnded: ended.rowCount ?? 0, failed };
}

async function main() {
    let erasures: Erasure[] = [];
    if (!process.argv.includes('--no-erasures')) {
        const input = process.stdin.isTTY ? '' : await new Promise<string>((resolve, reject) => {
            let text = '';
            process.stdin.setEncoding('utf8').on('data', (d) => { text += d; }).on('end', () => resolve(text)).on('error', reject);
        });
        erasures = input.split('\n').map(parseErasure).filter((e): e is Erasure => e !== null);
        if (!erasures.length) throw new Error('no erasures on stdin. Pipe in the account_erased log lines, or pass --no-erasures if there were none.');
    }
    const { failed, ...counts } = await afterRestore(erasures);
    console.log(`after restore: ${JSON.stringify(counts)}`);
    if (failed.length) throw new Error(`${failed.length} not erased:\n${failed.join('\n')}`);
}

if (require.main === module) {
    main().then(() => process.exit(0), (e) => { console.error(`after restore failed: ${(e as Error).message}`); process.exit(1); });
}
