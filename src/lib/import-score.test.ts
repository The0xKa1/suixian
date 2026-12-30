import test from 'node:test';
import assert from 'node:assert/strict';
import { importScore, recognitionPages } from './import-score.ts';

// Only the JPEG headers reach the size gate. The mocked browser owns decoding.
function jpeg(width: number, height: number, orientation = 1) {
  return new File([new Uint8Array([
    0xff, 0xd8, 0xff, 0xe1, 0, 34, 69, 120, 105, 102, 0, 0,
    77, 77, 0, 42, 0, 0, 0, 8, 0, 1, 1, 18, 0, 3, 0, 0, 0, 1, 0, orientation, 0, 0, 0, 0, 0, 0,
    0xff, 0xc0, 0, 11, 8, height >> 8, height, width >> 8, width, 1, 1, 17, 0, 0xff, 0xd9,
  ])], 'photo.jpg', { type: 'image/jpeg' });
}

test('48 MP EXIF JPEG uses separate bounded, upright bitmaps and releases both', async t => {
  const sizes: number[][] = [];
  let closed = 0;
  Object.assign(globalThis, {
    createImageBitmap: async (_file: File, options: ImageBitmapOptions) => {
      assert.equal(options.imageOrientation, 'from-image');
      const width = options.resizeWidth!, height = options.resizeHeight!;
      sizes.push([width, height]);
      return { width, height, close() { closed++; } };
    },
    document: { createElement: () => ({
      getContext: () => ({ fillRect() {}, drawImage() {} }),
      toDataURL: (mime: string) => `data:${mime};base64,AA==`,
    }) },
  });
  t.after(() => {
    Reflect.deleteProperty(globalThis, 'createImageBitmap');
    Reflect.deleteProperty(globalThis, 'document');
  });
  const files = [jpeg(8064, 6048, 6)];
  const { pages } = await importScore(files);
  const original = structuredClone(pages);
  const [large] = await recognitionPages(files, pages);
  assert.deepEqual(pages, original);
  assert.equal(closed, 2);
  assert.deepEqual(sizes, [[pages[0].width, pages[0].height], [large.width, large.height]]);
  assert.ok(pages[0].width < pages[0].height && pages[0].height <= 2200);
  assert.ok(large.width < large.height && large.height <= 3600);
  assert.ok(large.width * large.height > 8_000_000 && large.width * large.height <= 8_500_000);
  assert.equal(large.id, pages[0].id);
});

test('enlarged input limit is for JPEG only, checked before browser decoding', async () => {
  await assert.rejects(importScore([jpeg(9000, 6000)]), /尺寸过大/);
  await assert.rejects(importScore([jpeg(30001, 100)]), /尺寸过大/);
  const png = new Uint8Array(24);
  png.set([137, 80, 78, 71]);
  png.set([73, 72, 68, 82], 12);
  new DataView(png.buffer).setUint32(16, 8064);
  new DataView(png.buffer).setUint32(20, 6048);
  await assert.rejects(importScore([new File([png], 'photo.jpg')]), /尺寸过大/);
});

test('recognition keeps legacy previews and rejects missing pages and cancelled work', async () => {
  const pages = [{ id: 'page-1', src: 'data:image/webp;base64,AA==', width: 800, height: 600 }];
  assert.deepEqual(await recognitionPages([], pages), pages);
  await assert.rejects(recognitionPages([jpeg(800, 600)], [...pages, ...pages]), /页数/);
  await assert.rejects(recognitionPages([], Array(21).fill(pages[0])), /20/);
  await assert.rejects(recognitionPages([], pages, AbortSignal.abort()), { name: 'AbortError' });
});

test('aborting during a resize releases the bitmap and stops before the next page', async t => {
  const controller = new AbortController();
  let calls = 0, closed = 0;
  Object.assign(globalThis, { createImageBitmap: async () => {
    calls++;
    controller.abort();
    return { close() { closed++; } };
  } });
  t.after(() => { Reflect.deleteProperty(globalThis, 'createImageBitmap'); });
  const files = [jpeg(8064, 6048), jpeg(8064, 6048)];
  await assert.rejects(importScore(files, controller.signal), { name: 'AbortError' });
  assert.equal(calls, 1);
  assert.equal(closed, 1);
});

test('OMR observes aggregate request budget and compressed source file limit', async () => {
  const page = { id: 'page-1', src: 'A'.repeat(4 * 1024 * 1024), width: 2000, height: 1000 };
  await assert.rejects(recognitionPages([], Array(20).fill(page)), /图像过大/);
  const large = { size: 30 * 1024 * 1024 + 1 } as File;
  await assert.rejects(recognitionPages([large], [page]), /30 MB/);
});
