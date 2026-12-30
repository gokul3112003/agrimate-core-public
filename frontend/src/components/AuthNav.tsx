'use client';

import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { useAuth } from '@/lib/auth';
import { maskPhone } from '@/lib/session';

export default function AuthNav() {
    const { user, ready, signOut } = useAuth();
    const pathname = usePathname();
    if (!ready) return <span className="w-16" aria-hidden="true" />;
    if (!user) {
        const next = pathname && pathname !== '/sign-in' ? `?next=${encodeURIComponent(pathname)}` : '';
        return (
            <Link href={`/sign-in${next}`} className="rounded bg-green-800 hover:bg-green-900 px-3 py-1 text-sm font-medium">
                Sign in
            </Link>
        );
    }
    return (
        <span className="flex items-center gap-2 text-sm">
            <Link href="/account" className="text-green-100 hover:text-white underline-offset-2 hover:underline" title="Your account">
                <span className="hidden sm:inline">{user.full_name || maskPhone(user.phone_number)}</span>
                <span className="sm:hidden">Account</span>
            </Link>
            <button onClick={signOut} className="rounded bg-green-800 hover:bg-green-900 px-3 py-1 font-medium">Sign out</button>
        </span>
    );
}
