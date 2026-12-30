import { test } from 'node:test';
import assert from 'node:assert/strict';
import { BASES, UNITS, answeredValues, bagsText, fileProblem, mergeValues, planLang, readerRows, startAnswer, typedValues } from '../src/lib/soilPlan.ts';

test('plan language falls back to English', () => {
    assert.equal(planLang('ta'), 'ta');
    assert.equal(planLang('hi'), 'hi');
    for (const l of ['en', 'te', 'pa', 'mr', '']) assert.equal(planLang(l), 'en');
});

test('later value sources win; non-numbers are dropped', () => {
    const merged = mergeValues(
        { nitrogen: { value: 200, unit: 'kg/ha' }, potassium: { value: 100, unit: 'kg/ha' } },
        undefined,
        { potassium: { value: 240, unit: 'ppm', confirmed: true }, phosphorus: { value: Number.NaN, unit: 'kg/ha' } },
    );
    assert.deepEqual(merged, {
        nitrogen: { value: 200, unit: 'kg/ha' },
        potassium: { value: 240, unit: 'ppm', confirmed: true },
    });
});

test('typed oxide values are labelled so the service converts them', () => {
    assert.deepEqual(typedValues('250', '40', '', true), {
        nitrogen: { value: 250, unit: 'kg/ha', label: 'N' },
        phosphorus: { value: 40, unit: 'kg/ha', label: 'P2O5' },
        potassium: { value: null, label: 'K2O' },
    });
    assert.deepEqual(typedValues('250', '17', '200', false).potassium, { value: 200, unit: 'kg/ha', label: 'K' });
    assert.deepEqual(typedValues('-1', 'abc', ' ', false), { potassium: { value: null, label: 'K' } });
});

test('reader rows: read, flagged with reason, absent, unknown state', () => {
    const rows = readerRows({
        ph: { state: 'value', confidence: 0.97 },
        potassium: { state: 'flagged', reason: 'unit_unresolved', detail: 'no unit printed' },
        nitrogen: { state: 'value' },
        ec: { state: 'absent' },
        zinc: { state: 'weird' },
    });
    assert.deepEqual(rows.map((r) => r.field), ['nitrogen', 'potassium', 'ph', 'ec', 'zinc']);
    assert.equal(rows[0].text, 'Read');
    assert.equal(rows[1].tone, 'warn');
    assert.match(rows[1].text, /no unit printed/);
    assert.equal(rows[2].text, 'Read (confidence 97%)');
    assert.equal(rows[3].tone, 'muted');
    assert.equal(rows[4].text, 'weird');
    assert.deepEqual(readerRows(null), []);
});

test('bags text is singular for one bag', () => {
    assert.equal(bagsText(1, 45), '≈ 1 bag of 45 kg');
    assert.equal(bagsText(2.5, 50), '≈ 2.5 bags of 50 kg');
    assert.equal(bagsText(0, 50), 'none needed');
});

test('confirming a typed P2O5 value keeps it P2O5', () => {
    // Typed form: 0.9 kg/ha P2O5 looks unusual, the service asks, the farmer ticks "this is what the card says".
    // The answer box has no label of its own; losing the first one would turn P2O5 into elemental P.
    const typed = typedValues('250', '0.9', '200', true);
    const merged = mergeValues(typed, typed, { phosphorus: { value: 0.9, unit: 'kg/ha', confirmed: true } });
    assert.deepEqual(merged.phosphorus, { value: 0.9, unit: 'kg/ha', confirmed: true, label: 'P2O5' });
    assert.deepEqual(merged.potassium, { value: 200, unit: 'kg/ha', label: 'K2O' });
});

test('a label on the later value wins, and an answer without any earlier label stays without one', () => {
    const merged = mergeValues(
        { phosphorus: { value: 40, unit: 'kg/ha', label: 'P2O5' } },
        { phosphorus: { value: 17, unit: 'kg/ha', label: 'P' }, potassium: { value: 240, unit: 'kg/ha' } },
    );
    assert.equal(merged.phosphorus.label, 'P');
    assert.equal('label' in merged.potassium, false);
});

test('an answer box starts with the unit printed on the card, and with none when the card does not settle it', () => {
    const q = (extra: object) => ({ field: 'potassium', reason: 'unreadable', message: '', ...extra });
    assert.deepEqual(startAnswer(q({ unit: 'ppm' })), { value: '', unit: 'ppm', basis: '', confirmed: false });
    assert.equal(startAnswer(q({ unit: 'kg/acre' })).unit, 'kg/acre');
    assert.equal(startAnswer(q({ unit: null })).unit, '');
    assert.equal(startAnswer(q({})).unit, '');     // an older service that sends no unit: ask, never assume kg/ha
    assert.deepEqual(startAnswer(q({ reason: 'implausible', unit: 'ppm', value: 900 })), { value: '900', unit: 'ppm', basis: '', confirmed: false });
    for (const u of ['kg/ha', 'ppm', 'kg/acre']) assert.ok(UNITS.some(([value]) => value === u), u);
});

test('a number without a unit is held back, not sent as kg/ha', () => {
    const questions = [
        { field: 'nitrogen', reason: 'unreadable', message: '', unit: 'ppm' },
        { field: 'phosphorus', reason: 'unreadable', message: '', unit: null, basis: 'P' },
        { field: 'potassium', reason: 'unreadable', message: '', unit: null, basis: 'K' },
        { field: 'target', reason: 'target_too_high', message: '' },
    ];
    const typed = (value: string, unit: string, basis = 'P') => ({ value, unit, basis, confirmed: false });
    assert.deepEqual(answeredValues(questions, { nitrogen: typed('94.6', 'ppm'), phosphorus: typed('8.3', '') }), {
        values: { nitrogen: { value: 94.6, unit: 'ppm', confirmed: false } }, needUnit: ['phosphorus'], needBasis: [],
    });
    assert.deepEqual(answeredValues(questions, { nitrogen: typed('-3', 'ppm'), potassium: typed(' ', '') }), { values: {}, needUnit: [], needBasis: [] });
});

test('ticking "this is what the card says" is enough: the number asked about is sent again with its unit', () => {
    const q = { field: 'nitrogen', reason: 'implausible', message: '', unit: 'ppm', value: 900 };
    const { values } = answeredValues([q], { nitrogen: { ...startAnswer(q), confirmed: true } });
    assert.deepEqual(values, { nitrogen: { value: 900, unit: 'ppm', confirmed: true } });
});

test('an answer box starts with the basis printed on the card, and with none when the card does not settle it', () => {
    const q = (field: string, basis?: string | null) => ({ field, reason: 'unreadable', message: '', unit: 'kg/ha', basis });
    assert.equal(startAnswer(q('phosphorus', 'P2O5')).basis, 'P2O5');
    assert.equal(startAnswer(q('potassium', 'K')).basis, 'K');
    assert.equal(startAnswer(q('phosphorus', null)).basis, '');
    assert.equal(startAnswer(q('phosphorus')).basis, '');     // an older service that sends no basis: ask, never assume P
    assert.equal(startAnswer(q('nitrogen', 'N')).basis, '');  // nitrogen has only one
    assert.deepEqual(Object.entries(BASES).map(([field, b]) => [field, ...b.map(([value]) => value)]), [['phosphorus', 'P', 'P2O5'], ['potassium', 'K', 'K2O']]);
});

test('a P or K number without a basis is held back, and the chosen basis is sent as its label', () => {
    const questions = ['nitrogen', 'phosphorus', 'potassium'].map((field) => ({
        field, reason: 'no_basis', message: '', unit: 'kg/ha', basis: field === 'nitrogen' ? 'N' : null, value: 28,
    }));
    const kept = { value: 28, unit: 'kg/ha', confirmed: false };
    assert.deepEqual(answeredValues(questions, {}), { values: { nitrogen: kept }, needUnit: [], needBasis: ['phosphorus', 'potassium'] });
    const chosen = { phosphorus: { ...startAnswer(questions[1]), basis: 'P2O5' }, potassium: { ...startAnswer(questions[2]), basis: 'K', unit: '' } };
    assert.deepEqual(answeredValues(questions, chosen), {
        values: { nitrogen: kept, phosphorus: { ...kept, label: 'P2O5' } }, needUnit: ['potassium'], needBasis: [],
    });
    // the farmer typed it in the form as P and corrects the basis in the answer box
    const merged = mergeValues({ phosphorus: { value: 28, unit: 'kg/ha', label: 'P' } }, answeredValues(questions, chosen).values);
    assert.deepEqual(merged.phosphorus, { ...kept, label: 'P2O5' });
});

test('a P box left empty in the typed form keeps the P2O5 setting for its answer', () => {
    const typed = typedValues('240', '', '250', true);
    assert.deepEqual(typed.phosphorus, { value: null, label: 'P2O5' });
    const first = mergeValues(undefined, typed);
    const merged = mergeValues(first, typed, { phosphorus: { value: 47.5, unit: 'kg/ha', confirmed: false } });
    assert.deepEqual(merged.phosphorus, { value: 47.5, unit: 'kg/ha', confirmed: false, label: 'P2O5' });
    // the next follow-up sends the form again: its empty box must not wipe the answer
    assert.deepEqual(mergeValues(merged, typed).phosphorus, merged.phosphorus);
});

test('a file over the limit is refused before the upload', () => {
    assert.equal(fileProblem('image/jpeg', 5 * 1024 * 1024), null);
    assert.equal(fileProblem('image/jpeg', 8 * 1024 * 1024), 'This photo is 8.0 MB. The limit is 5 MB.');
    assert.equal(fileProblem('application/pdf', 8 * 1024 * 1024), null);
    assert.match(fileProblem('application/pdf', 33 * 1024 * 1024) ?? '', /limit is 32 MB/);
});
