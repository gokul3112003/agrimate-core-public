// Writes public/licences.txt: the licence texts of other people's code that this website sends to a browser.
//
//   npm run notices               after a package change: write the file, then commit it
//   npm run notices -- --check    fail when the file is out of date, or when the build sends a package not listed here
//
// Why: the MIT, BSD and Apache licences allow the use on the condition that their text travels with the code. The
// build strips every licence comment from the scripts, so until 24 Dec 2026 the website sent none.
//
// The check reads the source maps of the build, which name every file that went into a script. So it needs
// BROWSER_SOURCE_MAPS=1 npm run build first, and it fails when there are none.
import { createHash } from 'node:crypto';
import { existsSync, globSync, readFileSync, writeFileSync } from 'node:fs';

const OUT = 'public/licences.txt';
const NEXT = 'node_modules/next/dist/';
// Name in the source maps: [licence, file with its text].
const SENT = {
    next: ['MIT', 'node_modules/next/license.md'],                       // with the runtime of its bundler, Turbopack
    'next/react': ['MIT', `${NEXT}compiled/react/LICENSE`],
    'next/react-dom': ['MIT', `${NEXT}compiled/react-dom/LICENSE`],
    'next/react-server-dom-turbopack': ['MIT', `${NEXT}compiled/react-server-dom-turbopack/LICENSE`],
    'next/scheduler': ['MIT', `${NEXT}compiled/scheduler/LICENSE`],
    'next/process': ['MIT', `${NEXT}compiled/process/LICENSE`],
    'next/buffer': ['MIT', `${NEXT}compiled/buffer/LICENSE`],
    '@swc/helpers': ['Apache-2.0', 'node_modules/@swc/helpers/LICENSE'],
    tailwindcss: ['MIT', 'node_modules/tailwindcss/LICENSE'],            // its base styles, in the CSS file
};
// Files that Next ships ready-made with other packages inside. Their package names appear in no source map, so what
// is in them was read by hand, once per version: the checksum makes an update ask for that again.
const EMBEDDED = [
    [`${NEXT}build/polyfills/polyfill-nomodule.js`, '0973c1d64c88adc8e3c950410cb58b288f72118d5965b78049438deb8f2f9683',
        { 'core-js': 'MIT', 'whatwg-fetch': 'MIT' }],
    [`${NEXT}compiled/buffer/index.js`, '16f540cea3ec2c29e3086391184da173d37a328c5351e2b46c1fd7b22f65df0d',
        { 'base64-js': 'MIT', ieee754: 'BSD-3-Clause' }],
];

const read = (file) => readFileSync(file, 'utf8').replaceAll('\r\n', '\n').trim();
const problems = [];

const entries = Object.entries(SENT);
for (const [file, checksum, inside] of EMBEDDED) {
    const now = createHash('sha256').update(readFileSync(file)).digest('hex');
    if (now !== checksum) problems.push(`${file} changed: read which packages are in it, then set its checksum to ${now}`);
    for (const [name, licence] of Object.entries(inside)) entries.push([name, [licence, `scripts/licences/${name}.txt`]]);
}

const rule = '='.repeat(80);
const text = [
    'Agrimate is built with the open-source software below. Each part keeps its own licence.',
    ...entries.map(([name, [licence, file]]) => `${rule}\n${name.replace('next/', '')} (${licence})\n${rule}\n\n${read(file)}`),
].join('\n\n') + '\n';

if (!process.argv.includes('--check')) {
    writeFileSync(OUT, text);
} else {
    if (!existsSync(OUT) || readFileSync(OUT, 'utf8') !== text) problems.push(`${OUT} is out of date: npm run notices`);
    const maps = globSync('.next/static/**/*.map');
    const sources = (map) => [...(map.sources ?? []), ...(map.sections ?? []).flatMap((part) => sources(part.map))];
    const sent = new Set();
    for (const file of maps) {
        for (const source of sources(JSON.parse(readFileSync(file, 'utf8')))) {
            const path = source.split('node_modules/').at(-1);
            if (path === source) continue;                               // our own code, or Turbopack's
            const compiled = path.match(/^next\/dist\/compiled\/((?:@[^/]+\/)?[^/]+)/);
            sent.add(compiled ? `next/${compiled[1]}` : path.match(/^(?:@[^/]+\/)?[^/]+/)[0]);
        }
    }
    if (!sent.has('next')) problems.push('no source maps in .next/static: run BROWSER_SOURCE_MAPS=1 npm run build first');
    for (const name of sent) {
        if (!(name in SENT)) problems.push(`the website sends ${name}, which has no entry in scripts/notices.mjs`);
    }
    if (!problems.length) console.log(`${OUT}: ${entries.length} licence texts, ${sent.size} packages found in the build`);
}
for (const problem of problems) console.error(`FAIL  ${problem}`);
process.exitCode = problems.length ? 1 : 0;
