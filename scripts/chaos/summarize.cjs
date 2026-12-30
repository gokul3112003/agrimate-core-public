'use strict';
/** node summarize.cjs <dir with the <scenario>.json files>  ->  a markdown table of every check, on stdout. */
const fs = require('fs');
const path = require('path');
const dir = process.argv[2];
const order = ['bad-uploads', 'ml-kill', 'ml-slow', 'farmers', 'backend-restart', 'api-restart-ui', 'db-outage', 'db-outage-ui'];
const files = fs.readdirSync(dir).filter((f) => f.endsWith('.json')).map((f) => f.replace(/\.json$/, ''))
    .sort((a, b) => (order.indexOf(a) + 100) % 100 - (order.indexOf(b) + 100) % 100);
let pass = 0, fail = 0;
const lines = ['| scenario | check | result | measured |', '|---|---|---|---|'];
for (const f of files) {
    const j = JSON.parse(fs.readFileSync(path.join(dir, `${f}.json`), 'utf8'));
    for (const c of j.checks) {
        c.ok ? pass++ : fail++;
        lines.push(`| ${j.scenario} | ${c.name.replace(/\|/g, '/')} | ${c.ok ? 'pass' : '**FAIL**'} | ${String(c.detail).replace(/\|/g, '/').replace(/\n/g, ' ').slice(0, 220)} |`);
    }
}
console.log(lines.join('\n'));
console.log(`\n${pass} checks passed, ${fail} failed.`);
process.exit(0);
