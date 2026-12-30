/**
 * Pure helpers for the soil plan page (POST /api/soil-plan on the ML service).
 * No imports, so tests/soilPlan.test.ts runs under plain `node --test`.
 */

/** value null: an empty box of the typed form. Its label only says how the card prints that row (P2O5 or P). */
export type TypedValue = { value: number | null; unit?: string; label?: string; confirmed?: boolean };
export type TypedValues = Record<string, TypedValue>;

export const NUTRIENT_FIELDS = ['nitrogen', 'phosphorus', 'potassium'] as const;

/** The plan service speaks en, ta and hi; other app languages get English plans. */
export function planLang(language: string): 'en' | 'ta' | 'hi' {
    return language === 'ta' || language === 'hi' ? language : 'en';
}

/**
 * Values sent on a follow-up: earlier typed values, then this form's typed
 * values, then answers to the questions just asked. Later sources win.
 * An answer to a P or K question carries the basis chosen beside it. A value
 * without a label keeps the earlier one: P2O5 typed in the form must not turn
 * into elemental P.
 * An empty box never replaces a value.
 */
export function mergeValues(...sources: (TypedValues | undefined)[]): TypedValues {
    const out: TypedValues = {};
    for (const s of sources) {
        if (!s) continue;
        for (const [k, v] of Object.entries(s)) {
            if (v?.value === null) { out[k] ??= v; continue; }
            if (!Number.isFinite(v?.value)) continue;
            const label = v.label ?? out[k]?.label;
            out[k] = label === undefined ? v : { ...v, label };
        }
    }
    return out;
}

/**
 * N, P, K typed by hand. P and K printed as oxides (P2O5, K2O) are labelled so the service converts them.
 * An empty P or K box still sends its label: the service then asks for P2O5, not P, and reads the answer as P2O5.
 */
export function typedValues(n: string, p: string, k: string, oxide: boolean): TypedValues {
    const out: TypedValues = {};
    const add = (field: string, raw: string, label: string) => {
        if (raw.trim() === '') {
            if (field !== 'nitrogen') out[field] = { value: null, label };
            return;
        }
        const v = Number(raw);
        if (Number.isFinite(v) && v >= 0) out[field] = { value: v, unit: 'kg/ha', label };
    };
    add('nitrogen', n, 'N');
    add('phosphorus', p, oxide ? 'P2O5' : 'P');
    add('potassium', k, oxide ? 'K2O' : 'K');
    return out;
}

export type Question = {
    field: string; reason: string; message: string; unit?: string | null; basis?: string | null; value?: number | null;
};
export type Answer = { value: string; unit: string; basis: string; confirmed: boolean };

/** Units a card can print; the service converts all three. They differ by up to 2.47 times. */
export const UNITS = [['kg/ha', 'kg/ha'], ['ppm', 'ppm (mg/kg)'], ['kg/acre', 'kg/acre']] as const;

/** What a P or K number can count. The same number as P means 2.3 times as much phosphorus as when it means P₂O₅. */
export const BASES: Record<string, readonly (readonly [string, string])[]> = {
    phosphorus: [['P', 'P'], ['P2O5', 'P₂O₅']],
    potassium: [['K', 'K'], ['K2O', 'K₂O']],
};

/** What an answer box shows before the farmer touches it: the card's unit and basis, or none when the card does not settle them. */
export function startAnswer(q: Question): Answer {
    return {
        value: typeof q.value === 'number' ? String(q.value) : '', unit: q.unit ?? '',
        basis: q.field in BASES ? q.basis ?? '' : '', confirmed: false,
    };
}

/** The filled answer boxes as values, and the fields that have a number but no unit or no basis yet. Those are never sent. */
export function answeredValues(questions: Question[], answers: Record<string, Answer>): { values: TypedValues; needUnit: string[]; needBasis: string[] } {
    const values: TypedValues = {};
    const needUnit: string[] = [];
    const needBasis: string[] = [];
    for (const q of questions) {
        if (!(NUTRIENT_FIELDS as readonly string[]).includes(q.field)) continue;
        const a = answers[q.field] ?? startAnswer(q);
        if (a.value.trim() === '') continue;
        const v = Number(a.value);
        if (!Number.isFinite(v) || v < 0) continue;
        const noBasis = q.field in BASES && a.basis === '';
        if (a.unit === '') needUnit.push(q.field);
        if (noBasis) needBasis.push(q.field);
        if (a.unit === '' || noBasis) continue;
        values[q.field] = { value: v, unit: a.unit, confirmed: a.confirmed, ...(q.field in BASES ? { label: a.basis } : {}) };
    }
    return { values, needUnit, needBasis };
}

const MB = 1024 * 1024;

/** Same limits as the reader (upload_guard.py). Checked here so a farmer does not upload 8 MB to be told it is too much. */
export function fileProblem(type: string, size: number): string | null {
    const [what, limit] = type === 'application/pdf' ? ['PDF', 32] : ['photo', 5];
    return size > limit * MB ? `This ${what} is ${(size / MB).toFixed(1)} MB. The limit is ${limit} MB.` : null;
}

export type ReaderField = {
    state: string;
    reason?: string;
    detail?: string;
    confidence?: number;
    printed_rating?: string;
    source_text?: string;
};

export type ReaderRow = { field: string; label: string; tone: 'ok' | 'warn' | 'muted'; text: string };

const FIELD_LABEL: Record<string, string> = {
    ph: 'pH', ec: 'EC', organic_carbon: 'Organic carbon',
    nitrogen: 'Nitrogen (N)', phosphorus: 'Phosphorus (P)', potassium: 'Potassium (K)',
};

/** One line per field for the "what the reader did" panel. Unknown states are shown, not hidden. */
export function readerRows(fields: Record<string, ReaderField> | undefined | null): ReaderRow[] {
    if (!fields) return [];
    const order = ['nitrogen', 'phosphorus', 'potassium', 'ph', 'ec', 'organic_carbon'];
    const keys = [...order.filter((k) => k in fields), ...Object.keys(fields).filter((k) => !order.includes(k))];
    return keys.map((field) => {
        const f = fields[field];
        const label = FIELD_LABEL[field] ?? field;
        if (f.state === 'value') {
            const conf = typeof f.confidence === 'number' ? ` (confidence ${Math.round(f.confidence * 100)}%)` : '';
            return { field, label, tone: 'ok', text: `Read${conf}` };
        }
        if (f.state === 'flagged') {
            return { field, label, tone: 'warn', text: `Not used: ${f.detail ?? f.reason ?? 'the reader was not sure'}` };
        }
        if (f.state === 'absent') return { field, label, tone: 'muted', text: 'Not found on the card' };
        return { field, label, tone: 'warn', text: f.state };
    });
}

/** "≈ 1 bag of 45 kg", "≈ 2.5 bags of 50 kg"; nothing to buy says so. */
export function bagsText(bags: number, bagKg: number): string {
    if (bags <= 0) return 'none needed';
    return `≈ ${bags} ${bags === 1 ? 'bag' : 'bags'} of ${bagKg} kg`;
}
