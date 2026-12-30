'use client';

import { useEffect, useState } from 'react';
import { ML_URL, errorText } from '@/lib/api';
import { CARD_TIMEOUT_MS, fetchWithTimeout, noAnswerText, retryDelayMs } from '@/lib/net';
import { shrinkPhoto } from '@/lib/photo';
import { useLanguage } from '@/i18n/LanguageContext';
import {
    Answer, BASES, NUTRIENT_FIELDS, Question, ReaderField, TypedValues, UNITS, answeredValues, bagsText, fileProblem,
    mergeValues, planLang, readerRows, startAnswer, typedValues,
} from '@/lib/soilPlan';

// Shapes from ml/app/soil/models.py (PlanResult) and GET /api/soil-plan/profiles.
type Profile = { id: string; crop: string; variety: string; season: string; soil: string; districts: string[]; target_q_ha: number };
type ExtractedValue = { printed_label: string | null; value: number | null; unit: string | null; legible: boolean };
type Extraction = Record<string, unknown> & { issuer: string | null; is_soil_test_report: boolean };
type Plan = {
    summary: string;
    doses: { nutrient: string; kg_per_ha: number; floored: boolean }[];
    products: { product: string; name: string; kg: number; bags: number; bag_kg: number }[];
    ratings: Record<string, string>;
    warnings: string[];
    disclaimer: string;
    source: string;
    source_url: string;
    source_page: number;
    area: number;
    area_unit: string;
};
type PlanResult = {
    status: 'plan' | 'needs_input' | 'rejected';
    questions: Question[];
    plan: Plan | null;
    extraction: Extraction | null;
    demo: boolean;
    reader: { engine: string; tau: number; fields: Record<string, ReaderField>; timings_ms: Record<string, number> } | null;
};

const HINTS: Record<number, string> = {
    413: 'The file is too large.',
    415: 'Upload a JPG, PNG, WEBP or PDF.',
    422: 'That file could not be read as a photo of a card.',
    503: 'The card reader is not available right now. Try again in a few minutes.',
};

const READER = 'the card reader';

const TONE: Record<string, string> = { ok: 'text-green-800', warn: 'text-amber-800', muted: 'text-gray-500' };

export default function SoilPlanPage() {
    const { language } = useLanguage();
    // The reader translates its own sentences; the rest of this page is English. Marking them lets a screen reader switch voice.
    const planLanguage = planLang(language);
    const [profiles, setProfiles] = useState<Profile[]>([]);
    const [profileId, setProfileId] = useState('');
    const [area, setArea] = useState('1');
    const [areaUnit, setAreaUnit] = useState<'acre' | 'ha' | 'cent'>('acre');
    const [target, setTarget] = useState('');
    const [typedMode, setTypedMode] = useState(false);
    const [file, setFile] = useState<File | null>(null);
    const [preview, setPreview] = useState<string | null>(null);
    const [tn, setTn] = useState('');
    const [tp, setTp] = useState('');
    const [tk, setTk] = useState('');
    const [oxide, setOxide] = useState(true);

    const [busy, setBusy] = useState(false);
    const [error, setError] = useState<string | null>(null);
    const [readerError, setReaderError] = useState<string | null>(null);
    const [result, setResult] = useState<PlanResult | null>(null);
    const [sentValues, setSentValues] = useState<TypedValues>({});
    const [answers, setAnswers] = useState<Record<string, Answer>>({});
    const [needUnit, setNeedUnit] = useState<string[]>([]);
    const [needBasis, setNeedBasis] = useState<string[]>([]);

    useEffect(() => {
        // Keeps trying: opened while the reader restarts, the page recovers without a reload.
        let timer: number | undefined;
        let stopped = false;
        const load = (attempt: number) => {
            fetchWithTimeout(`${ML_URL}/api/soil-plan/profiles`)
                .then((r) => (r.ok ? r.json() : Promise.reject(new Error(String(r.status)))))
                .then((list: Profile[]) => {
                    if (stopped) return;
                    setProfiles(list);
                    if (list[0]) setProfileId(list[0].id);
                    setReaderError(null);
                })
                .catch((e) => {
                    if (stopped) return;
                    setReaderError(noAnswerText(e, READER));
                    timer = window.setTimeout(() => load(attempt + 1), retryDelayMs(attempt));
                });
        };
        load(1);
        return () => { stopped = true; window.clearTimeout(timer); };
    }, []);

    const profile = profiles.find((p) => p.id === profileId);

    const send = async (follow?: { previous: PlanResult; answered: TypedValues }) => {
        const fd = new FormData();
        fd.set('profile_id', profileId);
        fd.set('area', area || '1');
        fd.set('area_unit', areaUnit);
        fd.set('lang', planLanguage);
        if (target) fd.set('target_q_ha', target);
        const typed = typedMode ? typedValues(tn, tp, tk, oxide) : {};
        const values = mergeValues(follow ? sentValues : undefined, typed, follow?.answered);
        if (follow?.previous.extraction) {
            // Answer the questions without reading the photo again.
            fd.set('extraction', JSON.stringify(follow.previous.extraction));
            fd.set('demo', String(follow.previous.demo));
        }
        const card = !typedMode && !fd.has('extraction') ? file : null;
        if (Object.values(values).some((v) => v.value !== null)) fd.set('values', JSON.stringify(values));
        if (!card && !fd.has('extraction') && !fd.has('values')) {
            setError(typedMode ? 'Type at least the N, P and K values.' : 'Choose a photo or PDF of the card first.');
            return;
        }

        setBusy(true);
        setError(null);
        try {
            if (card) {
                const photo = await shrinkPhoto(card);
                const problem = fileProblem(photo.type, photo.size);
                if (problem) return setError(problem);
                fd.set('file', photo);
            }
            const res = await fetchWithTimeout(`${ML_URL}/api/soil-plan`, { method: 'POST', body: fd }, CARD_TIMEOUT_MS);
            if (!res.ok) {
                const text = await errorText(res);
                setError(HINTS[res.status] ? `${HINTS[res.status]} ${text}` : text);
                return;
            }
            const body = (await res.json()) as PlanResult;
            setSentValues(values);
            setAnswers({});
            setResult(body);
        } catch (e) {
            setError(noAnswerText(e, READER));
        } finally {
            setBusy(false);
        }
    };

    const onSubmit = (e: React.FormEvent) => {
        e.preventDefault();
        setResult(null);
        setSentValues({});
        setNeedUnit([]);
        setNeedBasis([]);
        send();
    };

    const onAnswer = () => {
        if (!result) return;
        const { values, ...open } = answeredValues(result.questions, answers);
        setNeedUnit(open.needUnit);
        setNeedBasis(open.needBasis);
        if (open.needUnit.length + open.needBasis.length === 0) send({ previous: result, answered: values });
    };

    const setAnswer = (q: Question, patch: Partial<Answer>) =>
        setAnswers((cur) => ({ ...cur, [q.field]: { ...(cur[q.field] ?? startAnswer(q)), ...patch } }));

    const pick = (f: File | undefined) => {
        if (!f) return;
        // A photo is made smaller before it is sent, so only a PDF can be judged by its size here.
        const problem = f.type.startsWith('image/') ? null : fileProblem(f.type, f.size);
        if (problem) {
            setFile(null);
            setPreview(null);
            setResult(null);
            setError(problem);
            return;
        }
        setFile(f);
        setPreview(f.type.startsWith('image/') ? URL.createObjectURL(f) : null);
        setResult(null);
        setError(null);
    };

    const input = 'mt-1 block w-full border border-gray-300 rounded-md shadow-sm py-2 px-3 focus:outline-none focus:ring-green-500 focus:border-green-500 sm:text-sm';
    const rows = readerRows(result?.reader?.fields);

    return (
        <div className="mx-auto w-full max-w-2xl px-4">
            <h1 className="text-3xl font-extrabold text-gray-900">Soil card to fertilizer bags</h1>
            <p className="mt-2 text-sm text-gray-600">
                Photograph your Soil Health Card. It is read on the server without any cloud AI, values it is not sure of are
                left out and asked for, and the dose comes from the TNAU soil-test crop-response equations.
            </p>

            <form onSubmit={onSubmit} className="mt-6 bg-white shadow rounded-lg p-6 space-y-5" noValidate>
                <div>
                    <label htmlFor="profile" className="block text-sm font-medium text-gray-700">Crop, season and soil</label>
                    <select id="profile" value={profileId} onChange={(e) => setProfileId(e.target.value)} className={input}>
                        {profiles.map((p) => (
                            <option key={p.id} value={p.id}>
                                {p.crop} {p.variety} · {p.season} · {p.soil} ({p.districts.slice(0, 3).join(', ')}{p.districts.length > 3 ? '…' : ''})
                            </option>
                        ))}
                    </select>
                </div>

                <div className="grid grid-cols-3 gap-3">
                    <div>
                        <label htmlFor="area" className="block text-sm font-medium text-gray-700">Field size</label>
                        <input id="area" type="number" min="0.01" step="any" value={area} onChange={(e) => setArea(e.target.value)} className={input} />
                    </div>
                    <div>
                        <label htmlFor="area-unit" className="block text-sm font-medium text-gray-700">Unit</label>
                        <select id="area-unit" value={areaUnit} onChange={(e) => setAreaUnit(e.target.value as 'acre' | 'ha' | 'cent')} className={input}>
                            <option value="acre">acre</option><option value="ha">hectare</option><option value="cent">cent</option>
                        </select>
                    </div>
                    <div>
                        <label htmlFor="target" className="block text-sm font-medium text-gray-700">Yield target (q/ha)</label>
                        <input id="target" type="number" min="1" max={profile?.target_q_ha} step="any" value={target}
                            placeholder={profile ? String(profile.target_q_ha) : ''} onChange={(e) => setTarget(e.target.value)} className={input} />
                    </div>
                </div>

                {!typedMode ? (
                    <div>
                        <label htmlFor="file" className="block text-sm font-medium text-gray-700">Card photo or PDF</label>
                        <input id="file" type="file" accept="image/png,image/jpeg,image/webp,application/pdf"
                            onChange={(e) => pick(e.target.files?.[0])} className="mt-1 block w-full text-sm" />
                        {preview && (
                            // eslint-disable-next-line @next/next/no-img-element -- blob: preview of the user's own file
                            <img src={preview} alt="Selected card" className="mt-3 max-h-56 rounded border object-contain" />
                        )}
                    </div>
                ) : (
                    <div className="grid grid-cols-3 gap-3">
                        <div><label htmlFor="tn" className="block text-sm font-medium text-gray-700">N (kg/ha)</label>
                            <input id="tn" type="number" min="0" step="any" value={tn} onChange={(e) => setTn(e.target.value)} className={input} /></div>
                        <div><label htmlFor="tp" className="block text-sm font-medium text-gray-700">{oxide ? 'P₂O₅' : 'P'} (kg/ha)</label>
                            <input id="tp" type="number" min="0" step="any" value={tp} onChange={(e) => setTp(e.target.value)} className={input} /></div>
                        <div><label htmlFor="tk" className="block text-sm font-medium text-gray-700">{oxide ? 'K₂O' : 'K'} (kg/ha)</label>
                            <input id="tk" type="number" min="0" step="any" value={tk} onChange={(e) => setTk(e.target.value)} className={input} /></div>
                        <label className="col-span-3 text-sm text-gray-700 flex items-center gap-2">
                            <input type="checkbox" checked={oxide} onChange={(e) => setOxide(e.target.checked)} />
                            The card prints P and K as oxides (P₂O₅, K₂O)
                        </label>
                    </div>
                )}
                <button type="button" onClick={() => { setTypedMode(!typedMode); setResult(null); setError(null); }} className="text-sm text-green-700 underline">
                    {typedMode ? 'Use a photo instead' : 'Type the values instead'}
                </button>

                <button type="submit" disabled={busy || !profileId}
                    className="w-full rounded-md bg-green-700 hover:bg-green-800 disabled:bg-green-300 text-white py-2 font-medium">
                    {busy ? 'Reading the card…' : 'Make my plan'}
                </button>
            </form>

            {(error ?? readerError) && <div role="alert" className="mt-4 p-3 bg-red-50 text-red-800 border border-red-200 rounded text-sm">{error ?? readerError}</div>}

            {result && (
                <section className="mt-6 bg-white shadow rounded-lg p-6 space-y-4" aria-live="polite" data-testid="plan-result" data-status={result.status}>
                    {result.demo && (
                        <div className="p-3 bg-yellow-50 text-yellow-900 border border-yellow-300 rounded text-sm">
                            Demo mode: fixed sample values, not read from your photo.
                        </div>
                    )}

                    {result.status === 'rejected' && (
                        <div className="p-3 bg-red-50 text-red-800 border border-red-200 rounded text-sm">
                            {result.questions.map((q) => <p key={q.field + q.reason} lang={planLanguage}>{q.message}</p>)}
                        </div>
                    )}

                    {result.status === 'needs_input' && (
                        <div>
                            <div className="p-3 bg-amber-50 text-amber-900 border border-amber-300 rounded text-sm mb-4">
                                Before giving doses we need {result.questions.length === 1 ? 'one answer' : `${result.questions.length} answers`}.
                                Nothing is guessed.
                            </div>
                            {result.questions.map((q) => {
                                const nutrient = (NUTRIENT_FIELDS as readonly string[]).includes(q.field);
                                const a = answers[q.field] ?? startAnswer(q);
                                const chooseUnit = needUnit.includes(q.field) && !a.unit;
                                const bases = BASES[q.field];
                                const chooseBasis = needBasis.includes(q.field) && !a.basis;
                                return (
                                    <div key={q.field + q.reason} className="mb-4">
                                        <p lang={planLanguage} className="text-sm text-gray-800">{q.message}</p>
                                        {nutrient && (
                                            <div className="mt-2 flex flex-wrap gap-2 items-center">
                                                <input aria-label={`${q.field} value`} type="number" min="0" step="any" value={a.value}
                                                    onChange={(e) => setAnswer(q, { value: e.target.value })} className="w-32 border border-gray-300 rounded px-2 py-1" />
                                                {bases && (
                                                    <select aria-label={`${q.field} printed as`} aria-invalid={chooseBasis} value={a.basis} onChange={(e) => setAnswer(q, { basis: e.target.value })}
                                                        className="border border-gray-300 rounded px-2 py-1">
                                                        {!a.basis && <option value="">{bases.map(([, text]) => text).join(' or ')}?</option>}
                                                        {bases.map(([basis, text]) => <option key={basis} value={basis}>{text}</option>)}
                                                    </select>
                                                )}
                                                <select aria-label={`${q.field} unit`} aria-invalid={chooseUnit} value={a.unit} onChange={(e) => setAnswer(q, { unit: e.target.value })}
                                                    className="border border-gray-300 rounded px-2 py-1">
                                                    {!a.unit && <option value="">Unit on the card</option>}
                                                    {UNITS.map(([unit, text]) => <option key={unit} value={unit}>{text}</option>)}
                                                </select>
                                                {q.reason === 'implausible' && (
                                                    <label className="text-xs text-gray-700 flex items-center gap-1">
                                                        <input type="checkbox" checked={a.confirmed} onChange={(e) => setAnswer(q, { confirmed: e.target.checked })} />
                                                        This is what the card says
                                                    </label>
                                                )}
                                                {chooseBasis && <p role="alert" className="w-full text-sm text-red-800">Choose {bases.map(([, text]) => text).join(' or ')}, as printed on the card.</p>}
                                                {chooseUnit && <p role="alert" className="w-full text-sm text-red-800">Choose the unit printed on the card.</p>}
                                            </div>
                                        )}
                                    </div>
                                );
                            })}
                            <button type="button" disabled={busy} onClick={onAnswer}
                                className="rounded-md bg-green-700 hover:bg-green-800 disabled:bg-green-300 text-white py-2 px-4 font-medium">
                                {busy ? 'Working…' : 'Continue'}
                            </button>
                        </div>
                    )}

                    {result.status === 'plan' && result.plan && (
                        <div className="space-y-4">
                            <div lang={planLanguage} className="p-3 bg-green-50 text-green-900 border border-green-200 rounded">{result.plan.summary}</div>
                            <ul className="divide-y border rounded">
                                {result.plan.products.map((p) => (
                                    <li key={p.product} className="flex justify-between items-baseline px-4 py-3" data-testid="product-line">
                                        <span lang={planLanguage} className="font-medium text-gray-900">{p.name}</span>
                                        <span className="text-right">
                                            <span className="text-lg font-bold text-gray-900">{p.kg} kg</span>
                                            <span className="block text-xs text-gray-500">{bagsText(p.bags, p.bag_kg)}</span>
                                        </span>
                                    </li>
                                ))}
                            </ul>
                            {result.plan.warnings.length > 0 && (
                                <div className="p-3 bg-amber-50 text-amber-900 border border-amber-300 rounded text-sm">
                                    <ul className="list-disc pl-5">{result.plan.warnings.map((w) => <li key={w} lang={planLanguage}>{w}</li>)}</ul>
                                </div>
                            )}
                            <table className="text-sm w-full">
                                <thead><tr className="text-left text-gray-500"><th className="py-1">Nutrient</th><th className="py-1">Dose</th></tr></thead>
                                <tbody>
                                    {result.plan.doses.map((d) => (
                                        <tr key={d.nutrient} className="border-t"><td className="py-1">{d.nutrient}</td>
                                            <td className="py-1">{d.kg_per_ha} kg/ha{d.floored ? ' (minimum dose)' : ''}</td></tr>
                                    ))}
                                </tbody>
                            </table>
                            <p className="text-xs text-gray-500">
                                <span lang={planLanguage}>{result.plan.disclaimer}</span> Source: <a className="underline" href={result.plan.source_url} target="_blank" rel="noopener noreferrer">{result.plan.source}</a>, page {result.plan.source_page}.
                            </p>
                        </div>
                    )}

                    {result.extraction && (
                        <details className="text-sm">
                            <summary className="cursor-pointer text-gray-700">Values read from the card{result.extraction.issuer ? ` · ${result.extraction.issuer}` : ''}</summary>
                            <table className="mt-2 w-full">
                                <tbody>
                                    {['nitrogen', 'phosphorus', 'potassium', 'ph', 'ec', 'organic_carbon'].map((k) => {
                                        const v = result.extraction![k] as ExtractedValue | undefined;
                                        if (!v) return null;
                                        const shown = v.value === null ? (v.legible ? 'not printed' : 'unreadable') : `${v.value} ${v.unit ?? '(no unit)'}`;
                                        return <tr key={k} className="border-t"><td className="py-1 pr-3 text-gray-600">{v.printed_label ?? k}</td><td className="py-1">{shown}</td></tr>;
                                    })}
                                </tbody>
                            </table>
                        </details>
                    )}

                    {rows.length > 0 && (
                        <details className="text-sm" data-testid="reader-panel">
                            <summary className="cursor-pointer text-gray-700">How the card was read ({result.reader!.engine}, offline)</summary>
                            <ul className="mt-2 space-y-1">
                                {rows.map((r) => (
                                    <li key={r.field} className="flex justify-between gap-4">
                                        <span className="text-gray-600">{r.label}</span><span className={TONE[r.tone]}>{r.text}</span>
                                    </li>
                                ))}
                            </ul>
                            {result.reader!.timings_ms?.total !== undefined && (
                                <p className="mt-2 text-xs text-gray-500">Read in {(result.reader!.timings_ms.total / 1000).toFixed(1)} s on the server.</p>
                            )}
                        </details>
                    )}
                </section>
            )}
        </div>
    );
}
