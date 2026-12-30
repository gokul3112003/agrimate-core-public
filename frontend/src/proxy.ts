/**
 * Runs before every request. The website only hands out pages and files, it has no server function and no route
 * that takes data (that is the API's work), so anything but GET and HEAD ends here. That keeps crafted bodies away
 * from Next's decoder for server functions, which listens on every page even when an app has none. It also covers
 * files: Next answers a POST to one with an error 500.
 *
 * For pages it makes a fresh nonce, sets the strict CSP on
 * the response, and passes it on the request so Next.js puts the nonce on its
 * own scripts while rendering (https://nextjs.org/docs/app/guides/content-security-policy).
 * Pages are rendered per request for this (the root layout calls connection()).
 */
import { NextRequest, NextResponse } from 'next/server';
import { contentSecurityPolicy, makeNonce } from './lib/csp';

const API_URL = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:3000';
const ML_URL = process.env.NEXT_PUBLIC_ML_URL || 'http://localhost:8000';

// Static files, the icon and the manifest need no policy of their own.
const FILE = /^\/(?:_next\/static|favicon\.ico|manifest\.json|.*\.(?:png|jpg|svg|ico|webp)$)/;

export function proxy(request: NextRequest) {
    if (request.method !== 'GET' && request.method !== 'HEAD') {
        return new NextResponse('Only GET and HEAD', { status: 405, headers: { Allow: 'GET, HEAD' } });
    }
    if (FILE.test(request.nextUrl.pathname)) return NextResponse.next();
    const nonce = makeNonce();
    const csp = contentSecurityPolicy({ nonce, apiUrl: API_URL, mlUrl: ML_URL, dev: process.env.NODE_ENV === 'development' });
    const headers = new Headers(request.headers);
    headers.set('x-nonce', nonce);
    headers.set('Content-Security-Policy', csp);
    const response = NextResponse.next({ request: { headers } });
    response.headers.set('Content-Security-Policy', csp);
    return response;
}

export const config = { matcher: '/:path*' };
