'use strict';
/**
 * A reverse proxy for fault injection between the browser (or backend) and a service.
 *
 *   node delay_proxy.cjs --listen 4401 --target 4411 --control 4491
 *
 * Modes, set at run time:   curl 'http://127.0.0.1:4491/mode?delay=30000'   answer each request 30 s late
 *                           curl 'http://127.0.0.1:4491/mode?hang=1'        accept requests, never answer
 *                           curl 'http://127.0.0.1:4491/mode?delay=0'       pass through again
 *                           curl  http://127.0.0.1:4491/stats               open client connections, counts
 * The delay is added to the response (the service still does its work), the way a slow upstream looks to a client.
 * CORS preflights are answered straight away so the browser sends the real request.
 */
const http = require('http');

const arg = (name, def) => { const i = process.argv.indexOf(`--${name}`); return i > 0 ? process.argv[i + 1] : def; };
const LISTEN = Number(arg('listen', 4401));
const TARGET = Number(arg('target', 4411));
const CONTROL = Number(arg('control', 4491));
const HOST = '127.0.0.1';

let mode = { delay: 0, hang: false };
const stats = { requests: 0, completed: 0, clientAborted: 0, upstreamErrors: 0, open: 0 };

const proxy = http.createServer((req, res) => {
    stats.requests += 1;
    stats.open += 1;
    let done = false;
    const finish = () => { if (!done) { done = true; stats.open -= 1; } };
    const timers = [];
    let upstream = null;
    res.on('close', () => {
        if (!res.writableEnded) stats.clientAborted += 1;
        timers.forEach(clearTimeout);
        if (upstream && !upstream.destroyed) upstream.destroy();
        finish();
    });

    if (mode.hang && req.method !== 'OPTIONS') { req.resume(); return; } // never answered; closes when the client gives up

    upstream = http.request({ host: HOST, port: TARGET, method: req.method, path: req.url, headers: req.headers }, (ures) => {
        const send = () => {
            if (res.destroyed) return;
            res.writeHead(ures.statusCode, ures.headers);
            ures.pipe(res);
            res.on('finish', () => { stats.completed += 1; });
        };
        if (mode.delay > 0 && req.method !== 'OPTIONS') { ures.pause(); timers.push(setTimeout(() => { send(); ures.resume(); }, mode.delay)); } else send();
    });
    upstream.on('error', () => { stats.upstreamErrors += 1; if (!res.destroyed) res.destroy(); });
    req.pipe(upstream);
});
proxy.keepAliveTimeout = 5000;
proxy.listen(LISTEN, HOST, () => console.log(`delay proxy :${LISTEN} -> :${TARGET}, control :${CONTROL}`));

http.createServer((req, res) => {
    const u = new URL(req.url, 'http://x');
    if (u.pathname === '/mode') {
        mode = { delay: Number(u.searchParams.get('delay') || 0), hang: u.searchParams.get('hang') === '1' };
        res.end(JSON.stringify(mode));
    } else if (u.pathname === '/stats') res.end(JSON.stringify({ ...stats, mode }));
    else { res.statusCode = 404; res.end('{}'); }
}).listen(CONTROL, HOST);

for (const sig of ['SIGTERM', 'SIGINT']) process.on(sig, () => process.exit(0));
