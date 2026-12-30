/**
 * Make a phone photo smaller before it is sent. Phones save 12 to 200 megapixels and 3 to 20 MB; the reader takes at
 * most 5 MB and 40 megapixels (ml/app/api/upload_guard.py), and scales the card to 1600 pixels across anyway.
 *
 * 3000 pixels on the long side is measured, not guessed: on 48 synthetic 12-megapixel photos the reader returned the
 * same values as from the original, none wrong (docs/PRODUCTION_READINESS.md). Re-measure before making it smaller.
 *
 * No imports, so tests/photo.test.ts runs under plain `node --test`.
 */
export const PHOTO_MAX_SIDE = 3000;
export const PHOTO_SMALL_ENOUGH = 1.5 * 1024 * 1024;
const JPEG_QUALITY = 0.85;

/** The size to send a photo at, or null when it is fine as it is. */
export function photoTarget(width: number, height: number, bytes: number): { width: number; height: number } | null {
    const scale = Math.min(1, PHOTO_MAX_SIDE / Math.max(width, height));
    if (scale === 1 && bytes <= PHOTO_SMALL_ENOUGH) return null;
    return { width: Math.max(1, Math.round(width * scale)), height: Math.max(1, Math.round(height * scale)) };
}

/**
 * The photo to send. If the browser can't decode or draw it, the original goes out unchanged and the reader decides.
 * The new file holds only the picture: the camera's data block, with the place it was taken, is left behind.
 */
export async function shrinkPhoto(file: File): Promise<File> {
    if (!file.type.startsWith('image/')) return file;
    let bitmap: ImageBitmap | null = null;
    try {
        bitmap = await createImageBitmap(file, { imageOrientation: 'from-image' }); // upright, as the camera held it
        const size = photoTarget(bitmap.width, bitmap.height, file.size);
        if (!size) return file;
        const canvas = document.createElement('canvas');
        canvas.width = size.width;
        canvas.height = size.height;
        const ctx = canvas.getContext('2d');
        if (!ctx) return file;
        ctx.fillStyle = '#fff'; // JPEG has no transparency: without this a transparent PNG turns black
        ctx.fillRect(0, 0, size.width, size.height);
        ctx.imageSmoothingQuality = 'high';
        ctx.drawImage(bitmap, 0, 0, size.width, size.height);
        const blob = await new Promise<Blob | null>((done) => canvas.toBlob(done, 'image/jpeg', JPEG_QUALITY));
        canvas.width = canvas.height = 0; // iOS keeps a canvas in memory until it is empty
        if (!blob) return file;
        const resized = size.width !== bitmap.width;
        return resized || blob.size < file.size ? new File([blob], 'card.jpg', { type: 'image/jpeg' }) : file;
    } catch {
        return file;
    } finally {
        bitmap?.close();
    }
}
