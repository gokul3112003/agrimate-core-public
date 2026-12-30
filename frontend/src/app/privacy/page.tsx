'use client';

/**
 * Privacy notice (DPDP Act 2023 s.5; DPDP Rules 2025 r.3). It has to make sense
 * on its own, list each item of personal data, say what each is for, and say
 * how to withdraw consent, use your rights and complain to the Board.
 * Changing what it says? Bump PRIVACY_NOTICE_VERSION here and NOTICE_VERSION in
 * backend/src/privacy.ts, so everyone accepts the new text at their next sign-in.
 */
import { useEffect, useState } from 'react';
import Link from 'next/link';
import { API_URL } from '@/lib/api';
import { PRIVACY_NOTICE_VERSION } from '@/lib/privacy';
import { fetchWithTimeout } from '@/lib/net';

type Contact = { email: string | null; officer: string | null; address: string | null };
type Config = { privacy?: { contact?: Contact }; session?: { maxDays: number; idleHours: number }; demo?: boolean };

const DATA: [string, string, string][] = [
    ['Mobile number', 'To send you a one-time sign-in code and to know it is you.', 'Until you delete your account.'],
    ['Name, preferred language, village, district, state (only if you enter them)', 'To show your name on your listings and the app in your language.', 'Until you change or delete them.'],
    ['Produce listings: crop, quantity, price, status', 'To show your produce to buyers. Active listings are public, with your name.', 'Until you delete your account.'],
    ['Draft input orders: product, quantity, total', 'To keep your requests. No supplier is connected: nothing is sent or charged.', 'Until you delete your account.'],
    ['Sign-in records: when codes were sent and used, which devices are signed in', 'To keep your account safe and to detect and investigate misuse.', 'One year, then deleted.'],
    ['Your acceptance of this notice (version and time)', 'To show that you agreed to it.', 'Until you delete your account.'],
];

export default function PrivacyPage() {
    const [config, setConfig] = useState<Config | null>(null);
    useEffect(() => {
        fetchWithTimeout(`${API_URL}/auth/config`).then((r) => (r.ok ? r.json() : null)).then(setConfig).catch(() => setConfig(null));
    }, []);
    const contact = config?.privacy?.contact;

    return (
        <article className="mx-auto w-full max-w-3xl px-4 text-gray-800 text-sm leading-relaxed">
            <h1 className="text-2xl font-bold text-gray-900">Privacy notice</h1>
            <p className="mt-1 text-xs text-gray-500" data-testid="notice-version">Version {PRIVACY_NOTICE_VERSION}</p>

            <p className="mt-4">
                Agrimate is a farming app: you sign in with your mobile number, post produce for sale, request farm inputs
                and turn a Soil Health Card photo into a fertilizer plan. This notice says what we keep about you, why, for
                how long, and how to download, correct or delete it. You agree to it by ticking the box on the sign-in page.
                You must be 18 or older to use Agrimate.
            </p>

            <h2 className="mt-6 text-lg font-semibold text-gray-900">What we keep and why</h2>
            <div className="mt-2 overflow-x-auto">
                <table className="w-full text-left text-xs sm:text-sm border border-gray-200">
                    <thead className="bg-gray-100">
                        <tr><th className="p-2">Personal data</th><th className="p-2">What it is for</th><th className="p-2">How long</th></tr>
                    </thead>
                    <tbody>
                        {DATA.map(([what, why, howLong]) => (
                            <tr key={what} className="border-t border-gray-200 align-top">
                                <td className="p-2 font-medium">{what}</td><td className="p-2">{why}</td><td className="p-2">{howLong}</td>
                            </tr>
                        ))}
                    </tbody>
                </table>
            </div>

            <h2 className="mt-6 text-lg font-semibold text-gray-900">What we don&apos;t keep</h2>
            <ul className="mt-2 list-disc pl-5 space-y-1">
                <li>Soil Health Card photos. The photo is read on our own server, in memory, to make your plan, and then
                    thrown away; it is not sent to any other company. Whatever else the card shows, such as your name,
                    address or ID numbers, is not kept.</li>
                <li>Passwords (there are none) or your sign-in code (only a one-way hash, for 5 minutes of use).</li>
                <li>Your location. We don&apos;t ask for it.</li>
            </ul>

            <h2 className="mt-6 text-lg font-semibold text-gray-900">Who else receives it</h2>
            <p className="mt-2">
                {config?.demo
                    ? 'This is a demo build: no SMS is sent, so no SMS company receives your number.'
                    : 'The SMS company that delivers your sign-in code receives your mobile number, only to send that code.'}
                {' '}The company that hosts our servers stores the data for us. We don&apos;t sell or share your data with
                anyone else, and we show no ads.
            </p>

            <h2 className="mt-6 text-lg font-semibold text-gray-900">Your rights, and how to use them</h2>
            <ul className="mt-2 list-disc pl-5 space-y-1">
                <li><strong>See and download everything we hold:</strong> Account page, &ldquo;Download my data&rdquo;.</li>
                <li><strong>Correct or complete it:</strong> Account page, &ldquo;Your details&rdquo;.</li>
                <li><strong>Withdraw consent and delete your account:</strong> Account page, &ldquo;Delete my account&rdquo;. It
                    takes one step, like agreeing did. The app can&apos;t work without your number, so withdrawing consent
                    deletes the account.</li>
                <li><strong>Sign out other phones:</strong> Account page, &ldquo;Signed-in devices&rdquo;.</li>
                <li><strong>Name someone</strong> to use these rights for you if you die or can&apos;t act: write to the contact below.</li>
            </ul>
            <p className="mt-2">
                To keep someone who picks up your phone from doing it, downloading your data, deleting your account and
                signing out other phones ask for a new code sent to your number, unless you signed in a few minutes ago.
            </p>
            <p className="mt-2">
                When you delete your account, your farms, crops and sensors are deleted at once. Indian law makes us keep a
                sealed copy of your registration details, consents, sign-in records, listings and orders for one year (DPDP
                Rules 2025, rules 6(1)(e) and 8(3); IT Rules 2021, rule 3(1)(h)). Nobody uses it for anything else, and it
                is then deleted.
            </p>
            <p className="mt-2">
                {config?.session
                    ? `You stay signed in for up to ${config.session.maxDays} days, and are signed out after ${config.session.idleHours} hours without use.`
                    : 'You stay signed in for up to 7 days, and are signed out after 3 days without use.'}
            </p>

            <h2 className="mt-6 text-lg font-semibold text-gray-900">Questions and complaints</h2>
            {contact?.email ? (
                <p className="mt-2" data-testid="grievance-contact">
                    Write to {contact.officer ? <strong>{contact.officer}</strong> : 'our grievance officer'} at{' '}
                    <a className="text-green-700 underline" href={`mailto:${contact.email}`}>{contact.email}</a>
                    {contact.address ? `, ${contact.address}` : ''}. We acknowledge a complaint within 24 hours and resolve it
                    within 7 days.
                </p>
            ) : (
                <p className="mt-2" data-testid="grievance-contact">
                    This build has no grievance contact set. A real deployment must name one (see DEPLOYMENT.md).
                </p>
            )}
            <p className="mt-2">
                If you are not satisfied with our answer, you can complain to the Data Protection Board of India through its
                portal, dpbi.gov.in (it takes complaints from 13 May 2027).
            </p>

            <p className="mt-8"><Link href="/account" className="text-green-700 underline">Go to your Account page</Link></p>
        </article>
    );
}
