'use client';

import { Suspense, useEffect, useState } from 'react';
import Link from 'next/link';
import { useRouter, useSearchParams } from 'next/navigation';
import { API_URL } from '@/lib/api';
import { fetchWithTimeout, noAnswerText } from '@/lib/net';
import { useAuth, User } from '@/lib/auth';
import { cleanCode, maskPhone, normalizeIndianMobile, safeNext, waitText } from '@/lib/session';
import { consentFields, PRIVACY_NOTICE_VERSION } from '@/lib/privacy';

// GET /auth/config (backend/src/auth.ts)
type AuthConfig = {
    provider: string | null;
    demo: boolean;
    smsConfigured: boolean;
    demoNumbers?: string[];
    demoCode?: string;
    privacy?: { noticeVersion: string };
};

type ApiError = { error?: string; retryAfterSeconds?: number };

async function readError(res: Response): Promise<ApiError> {
    try {
        return (await res.json()) as ApiError;
    } catch {
        return {};
    }
}

function SignInForm() {
    const router = useRouter();
    const params = useSearchParams();
    const next = safeNext(params.get('next'));
    const { user, signIn, notice } = useAuth();

    const [config, setConfig] = useState<AuthConfig | null>(null);
    const [configError, setConfigError] = useState<string | null>(null);
    const [step, setStep] = useState<'phone' | 'code'>('phone');
    const [phoneInput, setPhoneInput] = useState('');
    const [phone, setPhone] = useState<string | null>(null);
    const [code, setCode] = useState('');
    // Unticked on every visit: consent is a clear action, never a default (DPDP Act s.6(1)).
    const [agreed, setAgreed] = useState(false);
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState<string | null>(null);
    // A "wait N seconds" refusal is stale once the countdown ends; hide it then.
    const [errorIsWait, setErrorIsWait] = useState(false);
    const [info, setInfo] = useState<string | null>(null);
    const [resendAt, setResendAt] = useState(0);
    const [now, setNow] = useState(() => Date.now());

    useEffect(() => {
        fetchWithTimeout(`${API_URL}/auth/config`)
            .then((r) => (r.ok ? r.json() : Promise.reject(new Error(`HTTP ${r.status}`))))
            .then(setConfig)
            .catch((e) => setConfigError(noAnswerText(e)));
    }, []);

    useEffect(() => {
        if (resendAt <= Date.now()) return;
        const id = window.setInterval(() => setNow(Date.now()), 1000);
        return () => window.clearInterval(id);
    }, [resendAt]);

    const waitLeft = Math.max(0, Math.ceil((resendAt - now) / 1000));
    const versionMismatch = !!config?.privacy && config.privacy.noticeVersion !== PRIVACY_NOTICE_VERSION;
    const shownError = errorIsWait && waitLeft === 0 ? null : error;

    const sendCode = async (target: string) => {
        setBusy(true);
        setError(null);
        setErrorIsWait(false);
        setInfo(null);
        try {
            const res = await fetchWithTimeout(`${API_URL}/auth/send-otp`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ ...consentFields(agreed), phoneNumber: target }),
            });
            if (!res.ok) {
                const body = await readError(res);
                const wait = body.retryAfterSeconds ?? Number(res.headers.get('Retry-After') || 0);
                if (wait) { setResendAt(Date.now() + wait * 1000); setNow(Date.now()); }
                setErrorIsWait(Boolean(wait));
                setError(body.error ?? `Could not send a code (HTTP ${res.status}).`);
                return false;
            }
            const body = await res.json();
            setPhone(target);
            setStep('code');
            setCode('');
            setResendAt(Date.now() + (body.resendAfterSeconds ?? 30) * 1000);
            setNow(Date.now());
            setInfo(body.message ?? `Code sent to ${maskPhone(target)}.`);
            return true;
        } catch (e2) {
            setError(noAnswerText(e2));
            return false;
        } finally {
            setBusy(false);
        }
    };

    const onPhoneSubmit = async (e: React.FormEvent) => {
        e.preventDefault();
        if (!agreed) {
            setError('Tick the box to agree to the privacy notice first.');
            return;
        }
        const p = normalizeIndianMobile(phoneInput);
        if (!p) {
            setError('Enter a 10-digit Indian mobile number (it starts with 6, 7, 8 or 9).');
            return;
        }
        await sendCode(p);
    };

    const onCodeSubmit = async (e: React.FormEvent) => {
        e.preventDefault();
        const c = cleanCode(code);
        if (!phone || !c) {
            setError('The code is 6 digits.');
            return;
        }
        setBusy(true);
        setError(null);
        try {
            const res = await fetchWithTimeout(`${API_URL}/auth/verify-otp`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ ...consentFields(agreed), phoneNumber: phone, otp: c }),
            });
            if (!res.ok) {
                const body = await readError(res);
                setError(body.error ?? `Sign-in failed (HTTP ${res.status}).`);
                return;
            }
            const body = (await res.json()) as { token: string; user: User };
            signIn(body.token, body.user);
            router.replace(next);
        } catch (e2) {
            setError(noAnswerText(e2));
        } finally {
            setBusy(false);
        }
    };

    if (user) {
        return (
            <div className="bg-white shadow rounded-lg p-6 text-sm">
                <p>Signed in as <strong>{maskPhone(user.phone_number)}</strong>.</p>
                <button onClick={() => router.replace(next)} className="mt-4 w-full rounded-md bg-green-700 hover:bg-green-800 text-white py-2 font-medium">
                    Continue
                </button>
            </div>
        );
    }

    const inputCls = 'mt-1 block w-full border border-gray-300 rounded-md shadow-sm py-2 px-3 text-lg focus:outline-none focus:ring-green-500 focus:border-green-500';

    return (
        <div className="bg-white shadow rounded-lg p-6">
            {notice && (
                <div role="status" className="mb-4 p-3 bg-blue-50 text-blue-900 border border-blue-200 rounded text-sm">{notice}</div>
            )}
            {configError && (
                <div role="alert" className="mb-4 p-3 bg-red-50 text-red-800 border border-red-200 rounded text-sm">{configError}</div>
            )}
            {config && !config.smsConfigured && (
                <div role="alert" className="mb-4 p-3 bg-red-50 text-red-800 border border-red-200 rounded text-sm">
                    Sign-in is not set up on this server: no SMS provider is configured.
                </div>
            )}
            {config?.demo && (
                <div data-testid="demo-banner" className="mb-4 p-3 bg-yellow-50 text-yellow-900 border border-yellow-300 rounded text-sm">
                    <strong>Demo sign-in.</strong> No SMS is sent.
                    {config.demoNumbers?.length ? (
                        <> Use {config.demoNumbers.map((n, i) => (
                            <button key={n} type="button" onClick={() => setPhoneInput(n)} className="underline font-mono mx-0.5">
                                {n}{i < config.demoNumbers!.length - 1 ? ',' : ''}
                            </button>
                        ))} with code <span className="font-mono">{config.demoCode}</span>.</>
                    ) : null}
                </div>
            )}

            {step === 'phone' ? (
                <form onSubmit={onPhoneSubmit} noValidate>
                    <label htmlFor="phone" className="block text-sm font-medium text-gray-700">Mobile number</label>
                    <div className="flex items-center gap-2">
                        <span className="mt-1 text-lg text-gray-500">+91</span>
                        <input id="phone" type="tel" inputMode="numeric" autoComplete="tel-national" required
                            value={phoneInput} onChange={(e) => setPhoneInput(e.target.value)}
                            className={inputCls} placeholder="98765 43210" />
                    </div>
                    <label className="mt-4 flex items-start gap-2 text-sm text-gray-700">
                        <input type="checkbox" checked={agreed} onChange={(e) => setAgreed(e.target.checked)}
                            className="mt-1 h-4 w-4" aria-describedby="consent-help" />
                        <span>
                            I have read the <Link href="/privacy" target="_blank" rel="noopener" className="text-green-700 underline">privacy notice</Link> and
                            agree to my phone number and the details I enter being used as it says. I am 18 or older.
                        </span>
                    </label>
                    <p id="consent-help" className="mt-1 ml-6 text-xs text-gray-500">
                        You can download or delete everything from your Account page at any time.
                    </p>
                    {versionMismatch && (
                        <p role="alert" className="mt-3 text-sm text-red-700">The privacy notice changed. Reload this page to read the new one.</p>
                    )}
                    {shownError && <p role="alert" className="mt-3 text-sm text-red-700">{shownError}</p>}
                    <button type="submit" disabled={busy || !agreed || versionMismatch || waitLeft > 0 || (config !== null && !config.smsConfigured)}
                        className="mt-5 w-full rounded-md bg-green-700 hover:bg-green-800 disabled:bg-green-300 text-white py-2 font-medium">
                        {busy ? 'Sending…' : waitLeft > 0 ? `Wait ${waitText(waitLeft)}` : 'Send code'}
                    </button>
                </form>
            ) : (
                <form onSubmit={onCodeSubmit} noValidate>
                    {info && <p role="status" className="mb-3 text-sm text-gray-600">{info}</p>}
                    <label htmlFor="code" className="block text-sm font-medium text-gray-700">6-digit code sent to {phone ? maskPhone(phone) : ''}</label>
                    <input id="code" type="text" inputMode="numeric" autoComplete="one-time-code" maxLength={7} required
                        value={code} onChange={(e) => setCode(e.target.value)} className={`${inputCls} tracking-widest font-mono`} />
                    {shownError && <p role="alert" className="mt-3 text-sm text-red-700">{shownError}</p>}
                    <button type="submit" disabled={busy}
                        className="mt-5 w-full rounded-md bg-green-700 hover:bg-green-800 disabled:bg-green-300 text-white py-2 font-medium">
                        {busy ? 'Checking…' : 'Sign in'}
                    </button>
                    <div className="mt-4 flex justify-between text-sm">
                        <button type="button" onClick={() => { setStep('phone'); setError(null); }} className="text-gray-600 underline">
                            Change number
                        </button>
                        <button type="button" disabled={busy || waitLeft > 0} onClick={() => phone && sendCode(phone)}
                            className="text-green-700 underline disabled:text-gray-400 disabled:no-underline">
                            {waitLeft > 0 ? `Resend in ${waitText(waitLeft)}` : 'Resend code'}
                        </button>
                    </div>
                </form>
            )}
        </div>
    );
}

export default function SignInPage() {
    return (
        <div className="mx-auto w-full max-w-md px-4">
            <h1 className="text-2xl font-bold text-gray-900 mb-1">Sign in</h1>
            <p className="text-sm text-gray-600 mb-6">With your mobile number. We send a one-time code; there is no password.</p>
            <Suspense fallback={null}>
                <SignInForm />
            </Suspense>
        </div>
    );
}
