import assert from 'node:assert/strict';
import test from 'node:test';
import { PHOTO_MAX_SIDE, photoTarget, shrinkPhoto } from '../src/lib/photo.ts';

const MB = 1024 * 1024;

test('a large photo is scaled to 3000 pixels on its long side, in both directions', () => {
    assert.deepEqual(photoTarget(4000, 3000, 2 * MB), { width: 3000, height: 2250 });
    assert.deepEqual(photoTarget(3000, 4000, 2 * MB), { width: 2250, height: 3000 });
    assert.deepEqual(photoTarget(12000, 9000, 20 * MB), { width: PHOTO_MAX_SIDE, height: 2250 });
});

test('a small photo is sent as it is, and never made larger', () => {
    assert.equal(photoTarget(1600, 1200, 0.4 * MB), null);
    assert.equal(photoTarget(3000, 2250, 1.5 * MB), null);
});

test('a photo with few pixels but many bytes keeps its size and is saved again', () => {
    assert.deepEqual(photoTarget(2000, 1500, 6 * MB), { width: 2000, height: 1500 });
});

test('a PDF, or a photo this browser cannot decode, is left alone', async () => {
    const pdf = new File(['%PDF-'], 'card.pdf', { type: 'application/pdf' });
    assert.equal(await shrinkPhoto(pdf), pdf);
    const photo = new File(['x'], 'card.jpg', { type: 'image/jpeg' });
    assert.equal(await shrinkPhoto(photo), photo); // node has no createImageBitmap
});
