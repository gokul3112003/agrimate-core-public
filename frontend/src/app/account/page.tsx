'use client';

/**
 * Account: correct your details, download everything, see and end signed-in
 * devices, delete the account (ADR-0011; backend/src/me.ts). Deleting is one
 * step plus typing DELETE, as easy as agreeing was (DPDP Act s.6(4)).
 * Downloading, deleting and signing other devices out need a fresh code when the
 * last sign-in is older than a few minutes, so a borrowed, unlocked phone isn't
 * enough to take them (ASVS 5.0 7.5.2; the API answers 403 reauth_required).
 */
import { useCallback, useEffect, useState } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { authFetch, clearSession, errorText, getToken, isCurrentToken, SignInNeeded } from '@/lib/api';
import { useAuth } from '@/lib/auth';
import { codeOk, ERASE_PHRASE, erasePhraseOk, needsStepUp, shortTime } from '@/lib/privacy';
import { noAnswerWriteText } from '@/lib/net';

type Profile = {
    full_name: string | null; preferred_language: string | null;
    village: string | null; district: string | null; state: string | null; phone_number: string;
};
type Session = { id: string; created_at: string; last_seen_at: string; expires_at: string; current: boolean };
type StepUp = { what: string; retry: () => Promise<void>; sent: boolean; note: string | null };

const LANGS: [string, string][] = [['en', 'English'], ['hi', 'हिन्दी'], ['ta', 'தமிழ்'], ['te', 'తెలుగు'], ['pa', 'ਪੰਜਾਬੀ'], ['mr', 'मराठी']];
const FIELDS: [keyof Profile, string, number][] = [['full_name', 'Name', 100], ['village', 'Village', 100], ['district', 'District', 100], ['state', 'State', 50]];

export default function AccountPage() {
    const { user, ready, signOut, signIn } = useAuth();
    const router = useRouter();
    const [profile, setProfile] = useState<Profile | null>(null);
    const [form, setForm] = useState<Record<string, string>>({});
    const [sessions, setSessions] = useState<Session[]>([]);
    const [msg, setMsg] = useState<string | null>(null);
    const [err, setErr] = useState<string | null>(null);
    const [typed, setTyped] = useState('');
    const [busy, setBusy] = useState(false);
    const [stepUp, setStepUp] = useState<StepUp | null>(null);
    const [code, setCode] = useState('');

    const fail = (e: unknown) => setErr(e instanceof SignInNeeded ? e.message : noAnswerWriteText(e, 'reload the page to see the current state.'));

    const load = useCallback(async () => {
        try {
            const [p, s] = await Promise.all([authFetch('/api/me'), authFetch('/api/me/sessions')]);
            if (!p.ok) return setErr(await errorText(p));
            const body = (await p.json()).user as Profile;
            setProfile(body);
            setForm(Object.fromEntries(FIELDS.map(([k]) => [k, (body[k] as string | null) ?? ''])
                .concat([['preferred_language', body.preferred_language ?? 'en']])));
            if (s.ok) setSessions((await s.json()).sessions);
        } catch (e) { fail(e); }
    }, []);

    // By id: `user` is a new object each time the sign-in is confirmed, and loading again then would wipe what was typed.
    const userId = user?.id;
    useEffect(() => {
        // eslint-disable-next-line react-hooks/set-state-in-effect -- loads the signed-in person's data once auth is known
        if (ready && userId) load();
    }, [ready, userId, load]);

    if (!ready) return null;
    if (!user) {
        return (
            <div className="mx-auto max-w-md px-4 text-sm">
                <p>Sign in to see your account.</p>
                <Link href="/sign-in?next=/account" className="mt-3 inline-block rounded bg-green-700 text-white px-4 py-2">Sign in</Link>
            </div>
        );
    }

    const save = async (e: React.FormEvent) => {
        e.preventDefault();
        if (!profile) return;
        setErr(null); setMsg(null);
        const changes: Record<string, string | null> = {};
        for (const [k] of FIELDS) {
            const v = (form[k] ?? '').trim();
            if (v !== ((profile[k] as string | null) ?? '')) changes[k] = v === '' ? null : v;
        }
        if ((form.preferred_language ?? 'en') !== (profile.preferred_language ?? 'en')) changes.preferred_language = form.preferred_language;
        if (Object.keys(changes).length === 0) return setMsg('Nothing changed.');
        const token = getToken();
        setBusy(true);
        try {
            const r = await authFetch('/api/me', { method: 'PATCH', body: JSON.stringify(changes) });
            if (!r.ok) return setErr(await errorText(r));
            const updated = (await r.json()).user;
            setProfile(updated);
            if (token && isCurrentToken(token)) signIn(token, updated);
            setMsg('Saved.');
        } catch (e2) { fail(e2); } finally { setBusy(false); }
    };

    /**
     * Run an action; if the API wants a fresh code first, ask for one and run it
     * again once the code is confirmed.
     */
    const guarded = async (what: string, run: () => Promise<Response>, done: (r: Response) => Promise<void> | void) => {
        setErr(null); setMsg(null);
        try {
            const r = await run();
            if (await needsStepUp(r)) {
                setCode('');
                setStepUp({ what, retry: () => guarded(what, run, done), sent: false, note: null });
                return;
            }
            if (!r.ok) return setErr(await errorText(r));
            await done(r);
        } catch (e) { fail(e); }
    };

    const sendCode = async () => {
        if (!stepUp) return;
        setErr(null); setBusy(true);
        try {
            const r = await authFetch('/auth/reauth/send-otp', { method: 'POST', body: '{}' });
            if (!r.ok) return setErr(await errorText(r));
            const body = await r.json();
            setStepUp({ ...stepUp, sent: true, note: typeof body.message === 'string' ? body.message : null });
        } catch (e) { fail(e); } finally { setBusy(false); }
    };

    const confirmCode = async () => {
        if (!stepUp || !codeOk(code)) return;
        setErr(null); setBusy(true);
        try {
            const r = await authFetch('/auth/reauth/verify-otp', { method: 'POST', body: JSON.stringify({ otp: code.trim() }) });
            if (!r.ok) return setErr(await errorText(r));
            const { retry } = stepUp;
            setStepUp(null); setCode('');
            await retry();
        } catch (e) { fail(e); } finally { setBusy(false); }
    };

    const download = () => guarded('download your data', () => authFetch('/api/me/data'), async (r) => {
        const blob = new Blob([JSON.stringify(await r.json(), null, 2)], { type: 'application/json' });
        const a = document.createElement('a');
        a.href = URL.createObjectURL(blob);
        a.download = 'agrimate-my-data.json';
        a.click();
        URL.revokeObjectURL(a.href);
        setMsg('Downloaded agrimate-my-data.json. On a shared phone, delete the file from Downloads when you are done.');
    });

    const endSession = (s: Session) => guarded('sign that device out',
        () => authFetch(`/api/me/sessions/${s.id}`, { method: 'DELETE' }),
        () => {
            if (s.current) { clearSession(); signOut(); return; }
            setSessions((xs) => xs.filter((x) => x.id !== s.id));
        });

    const endAll = () => guarded('sign out everywhere', () => authFetch('/auth/sign-out-all', { method: 'POST' }), () => {
        clearSession();
        signOut();
    });

    const erase = async () => {
        if (!erasePhraseOk(typed)) return;
        setBusy(true);
        await guarded('delete your account',
            () => authFetch('/api/me', { method: 'DELETE', body: JSON.stringify({ confirm: ERASE_PHRASE }) }),
            () => {
                clearSession();
                signOut();
                router.replace('/?deleted=1');
            });
        setBusy(false);
    };

    const input = 'mt-1 block w-full border border-gray-300 rounded-md py-2 px-3';
    return (
        <div className="mx-auto w-full max-w-2xl px-4 space-y-6 text-sm">
            <h1 className="text-2xl font-bold text-gray-900">Your account</h1>
            {msg && <p role="status" className="p-3 bg-green-50 border border-green-200 rounded">{msg}</p>}
            {err && <p role="alert" className="p-3 bg-red-50 border border-red-200 text-red-800 rounded">{err}</p>}

            {stepUp && (
                <section data-testid="step-up" aria-live="polite" className="bg-amber-50 border border-amber-300 rounded-lg p-5">
                    <h2 className="text-lg font-semibold">Confirm it&apos;s you</h2>
                    <p className="text-gray-700">
                        To {stepUp.what}, enter a new code sent to your mobile number. This stops someone else who
                        picks up your phone from doing it.
                    </p>
                    {!stepUp.sent ? (
                        <div className="mt-3 flex gap-2">
                            <button onClick={sendCode} disabled={busy} className="rounded bg-green-700 hover:bg-green-800 text-white px-4 py-2 font-medium">Send code</button>
                            <button onClick={() => setStepUp(null)} className="rounded border border-gray-300 px-4 py-2">Cancel</button>
                        </div>
                    ) : (
                        <form onSubmit={(e) => { e.preventDefault(); confirmCode(); }} className="mt-3 space-y-2">
                            {stepUp.note && <p className="text-gray-600">{stepUp.note}</p>}
                            <label className="block">
                                <span className="text-gray-700">6-digit code</span>
                                <input className={input} inputMode="numeric" autoComplete="one-time-code" maxLength={6}
                                    value={code} onChange={(e) => setCode(e.target.value)} />
                            </label>
                            <div className="flex gap-2">
                                <button type="submit" disabled={busy || !codeOk(code)} className="rounded bg-green-700 hover:bg-green-800 disabled:bg-green-300 text-white px-4 py-2 font-medium">Confirm</button>
                                <button type="button" onClick={sendCode} disabled={busy} className="rounded border border-gray-300 px-4 py-2">Send again</button>
                                <button type="button" onClick={() => setStepUp(null)} className="rounded border border-gray-300 px-4 py-2">Cancel</button>
                            </div>
                        </form>
                    )}
                </section>
            )}

            <section className="bg-white shadow rounded-lg p-5">
                <h2 className="text-lg font-semibold">Your details</h2>
                <p className="text-gray-600">Mobile number: <span className="font-mono">{profile?.phone_number ?? user.phone_number}</span></p>
                <form onSubmit={save} className="mt-3">
                    {/* Closed until the details have loaded, or they would replace what was typed. */}
                    <fieldset disabled={!profile} className="grid gap-3 sm:grid-cols-2">
                    {FIELDS.map(([k, label, max]) => (
                        <label key={k} className="block">
                            <span className="text-gray-700">{label}</span>
                            <input className={input} maxLength={max} value={form[k] ?? ''} onChange={(e) => setForm({ ...form, [k]: e.target.value })} />
                        </label>
                    ))}
                    <label className="block">
                        <span className="text-gray-700">Language</span>
                        <select className={input} value={form.preferred_language ?? 'en'} onChange={(e) => setForm({ ...form, preferred_language: e.target.value })}>
                            {LANGS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
                        </select>
                    </label>
                    <div className="sm:col-span-2">
                        <button type="submit" disabled={busy} className="rounded bg-green-700 hover:bg-green-800 text-white px-4 py-2 font-medium">Save details</button>
                    </div>
                    </fieldset>
                </form>
            </section>

            <section className="bg-white shadow rounded-lg p-5">
                <h2 className="text-lg font-semibold">Your data</h2>
                <p className="text-gray-600">Everything Agrimate holds about you, as one file.</p>
                <button onClick={download} className="mt-3 rounded border border-green-600 text-green-700 px-4 py-2 font-medium">Download my data</button>
                <p className="mt-2 text-xs text-gray-500">See the <Link href="/privacy" className="underline">privacy notice</Link> for what each item is for.</p>
            </section>

            <section className="bg-white shadow rounded-lg p-5" data-testid="sessions">
                <h2 className="text-lg font-semibold">Signed-in devices</h2>
                <ul className="mt-2 divide-y">
                    {sessions.map((s) => (
                        <li key={s.id} data-testid="session-row" className="py-2 flex items-center justify-between gap-2">
                            <span>
                                Signed in {shortTime(s.created_at)}, last used {shortTime(s.last_seen_at)}
                                {s.current && <strong className="ml-1">(this device)</strong>}
                            </span>
                            <button onClick={() => endSession(s)} className="text-red-700 underline">Sign out</button>
                        </li>
                    ))}
                </ul>
                <button onClick={endAll} className="mt-3 rounded border border-red-600 text-red-700 px-4 py-2 font-medium">Sign out everywhere</button>
            </section>

            <section className="bg-white shadow rounded-lg p-5 border border-red-200">
                <h2 className="text-lg font-semibold text-red-800">Delete my account</h2>
                <p className="text-gray-700">
                    Deletes your account, listings, orders and farms and signs out every device. This also withdraws your
                    consent. A sealed copy of your registration, sign-in records, listings and orders is kept for one year, as
                    the law requires, then deleted (see the <Link href="/privacy" className="underline">privacy notice</Link>).
                </p>
                <label className="mt-3 block">
                    <span className="text-gray-700">Type {ERASE_PHRASE} to confirm</span>
                    <input className={input} value={typed} onChange={(e) => setTyped(e.target.value)} autoComplete="off" />
                </label>
                <button onClick={erase} disabled={busy || !erasePhraseOk(typed)}
                    className="mt-3 rounded bg-red-600 hover:bg-red-700 disabled:bg-red-300 text-white px-4 py-2 font-medium">
                    Delete my account
                </button>
            </section>
        </div>
    );
}
