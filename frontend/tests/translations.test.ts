import { test } from 'node:test';
import assert from 'node:assert/strict';
import { translations } from '../src/i18n/translations.ts';

test('every language has every string, and none is a leftover copy of the English', () => {
    const english = translations.en as Record<string, string>;
    for (const [lang, strings] of Object.entries(translations) as [string, Record<string, string>][]) {
        assert.deepEqual(Object.keys(strings).sort(), Object.keys(english).sort(), `${lang}: keys differ from English`);
        for (const [key, text] of Object.entries(strings)) {
            assert.ok(text.trim(), `${lang}.${key} is empty`);
            if (lang !== 'en') assert.notEqual(text, english[key], `${lang}.${key} is still English`);
        }
    }
});
