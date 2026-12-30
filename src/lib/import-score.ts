import type { ScoreDocument, ScorePage } from '../types';

// Vite emits these assets locally; score bytes never leave the browser.
const localPdfAssets = () => import.meta.glob<string>([
  '/node_modules/pdfjs-dist/cmaps/*.bcmap',
  '/node_modules/pdfjs-dist/standard_fonts/*.{pfb,ttf}',
  '/node_modules/pdfjs-dist/wasm/*.{wasm,js}',
], { query: '?url', import: 'default', eager: true });

const assetFolders: Record<string, string> = {
  cMapUrl: 'cmaps', standardFontDataUrl: 'standard_fonts', wasmUrl: 'wasm',
};

class LocalPdfAssets {
  async fetch({ kind, filename }: { kind: string; filename: string }): Promise<Uint8Array> {
    const url = localPdfAssets()[`/node_modules/pdfjs-dist/${assetFolders[kind]}/${filename}`];
    if (!url) throw new Error('PDF 字体资源无法读取。');
    const response = await fetch(url);
    if (!response.ok) throw new Error('PDF 字体资源无法读取。');
    return new Uint8Array(await response.arrayBuffer());
  }
}

const MAX_BYTES = 30 * 1024 * 1024;
const MAX_PAGES = 20;
const PREVIEW = { pixels: 2_400_000, edge: 2200, pdfScale: 2 };
const RECOGNITION = { pixels: 8_500_000, edge: 3600, pdfScale: 300 / 72 };
// Allow for base64 expansion of the server's 45 MiB aggregate limit.
const REQUEST_BUDGET = 60 * 1024 * 1024 - 4096;
type RenderOptions = { preview?: ScorePage[]; signal?: AbortSignal };

class ScoreImportError extends Error {}

function fail(message: string): never { throw new ScoreImportError(message); }

function pageSize(width: number, height: number, limits: typeof PREVIEW) {
  if (!Number.isFinite(width) || !Number.isFinite(height) || width <= 0 || height <= 0) {
    fail('谱面尺寸无法读取，请换一个文件。');
  }
  const scale = Math.min(1, limits.edge / Math.max(width, height), Math.sqrt(limits.pixels / (width * height)));
  const round = limits === RECOGNITION ? Math.floor : Math.round;
  return { width: Math.max(1, round(width * scale)), height: Math.max(1, round(height * scale)) };
}

function makeCanvas(width: number, height: number) {
  const canvas = document.createElement('canvas');
  canvas.width = width;
  canvas.height = height;
  const context = canvas.getContext('2d', { alpha: false });
  if (!context) fail('浏览器无法绘制谱面，请换一个浏览器。');
  context.fillStyle = '#ffffff';
  context.fillRect(0, 0, width, height);
  return { canvas, context };
}

function capturePage(canvas: HTMLCanvasElement, index: number, preview?: ScorePage[]): ScorePage {
  let src: string;
  if (preview) {
    const budget = Math.min(MAX_BYTES * 4 / 3, REQUEST_BUDGET / preview.length);
    src = canvas.toDataURL('image/jpeg', 0.96);
    if (src.length > budget) src = canvas.toDataURL('image/jpeg', 0.85);
    if (src.length > budget) {
      if (preview[index].src.length <= budget) return preview[index];
      fail('识谱图像过大，请拆分后重新上传。');
    }
  } else {
    src = canvas.toDataURL('image/webp', 0.94);
  }
  if (src === 'data:,') fail('谱面尺寸过大，无法绘制。');
  return { id: `page-${index + 1}`, src, width: canvas.width, height: canvas.height };
}

function title(file: File) { return file.name.replace(/\.[^.]+$/, '') || '我的谱子'; }

async function importPdf(file: File, { preview, signal }: RenderOptions): Promise<ScoreDocument> {
  const limits = preview ? RECOGNITION : PREVIEW;
  const [{ getDocument, GlobalWorkerOptions }, worker, data] = await Promise.all([
    import('pdfjs-dist'), import('pdfjs-dist/build/pdf.worker.min.mjs?url'), file.arrayBuffer(),
  ]);
  signal?.throwIfAborted();
  GlobalWorkerOptions.workerSrc = worker.default;
  const loading = getDocument({
    data: new Uint8Array(data),
    BinaryDataFactory: LocalPdfAssets,
    useWorkerFetch: false,
    cMapPacked: true,
    useSystemFonts: true,
    stopAtErrors: true,
    canvasMaxAreaInBytes: limits.pixels * 4,
    enableXfa: false,
  });
  // Reject encrypted files immediately instead of leaving a pending password prompt.
  loading.onPassword = (updatePassword: (password: string | Error) => void) => updatePassword(new Error('PasswordException'));
  try {
    const pdf = await loading.promise;
    if (pdf.numPages > MAX_PAGES) fail('谱子最多支持 20 页，请拆分后上传。');
    if (pdf.numPages < 1) fail('这份 PDF 没有可显示的谱面。');
    if (preview && pdf.numPages !== preview.length) fail('PDF 与原谱页数不一致，请重新导入。');
    const pages: ScorePage[] = [];
    for (let index = 0; index < pdf.numPages; index += 1) {
      signal?.throwIfAborted();
      const page = await pdf.getPage(index + 1);
      let canvas: HTMLCanvasElement | undefined;
      try {
        signal?.throwIfAborted();
        const original = page.getViewport({ scale: limits.pdfScale });
        const size = pageSize(original.width, original.height, limits);
        const viewport = page.getViewport({ scale: limits.pdfScale * Math.min(size.width / original.width, size.height / original.height) });
        const output = makeCanvas(size.width, size.height);
        canvas = output.canvas;
        const task = page.render({ canvas, canvasContext: output.context, viewport, background: '#ffffff' });
        const cancel = () => task.cancel();
        signal?.addEventListener('abort', cancel, { once: true });
        try { await task.promise; }
        finally { signal?.removeEventListener('abort', cancel); }
        signal?.throwIfAborted();
        pages.push(capturePage(canvas, index, preview));
      } finally {
        page.cleanup();
        if (canvas) { canvas.width = 0; canvas.height = 0; }
      }
    }
    return { name: title(file), kind: 'pdf', pages };
  } catch (error) {
    signal?.throwIfAborted();
    if (error instanceof ScoreImportError) throw error;
    const message = error instanceof Error ? `${error.name} ${error.message}` : String(error);
    if (/password|encrypt/i.test(message)) fail('请先移除 PDF 密码，再上传。');
    fail('这份 PDF 无法读取，请检查文件是否完整。');
  } finally {
    await loading.destroy();
  }
}

// Bitmap resizeWidth / resizeHeight apply after EXIF orientation. Read only the
// primary TIFF directory inside this APP1 segment, never a thumbnail's metadata.
function swapsJpegAxes(segment: DataView) {
  if (segment.byteLength < 16 || segment.getUint32(0) !== 0x45786966 || segment.getUint16(4) !== 0) return false;
  const little = segment.getUint16(6) === 0x4949;
  if ((!little && segment.getUint16(6) !== 0x4d4d) || segment.getUint16(8, little) !== 42) return false;
  const offset = 6 + segment.getUint32(10, little);
  if (offset < 14 || offset + 2 > segment.byteLength) return false;
  const count = segment.getUint16(offset, little);
  for (let i = 0; i < count; i++) {
    const entry = offset + 2 + i * 12;
    if (entry + 12 > segment.byteLength) break;
    if (segment.getUint16(entry, little) === 0x0112 && segment.getUint16(entry + 2, little) === 3
        && segment.getUint32(entry + 4, little) === 1) {
      const orientation = segment.getUint16(entry + 8, little);
      return orientation >= 5 && orientation <= 8;
    }
  }
  return false;
}

// Read dimensions before decoding, so an unusually large compressed image is rejected early.
function imageDimensions(bytes: Uint8Array): { width: number; height: number; jpeg?: boolean } {
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const textAt = (at: number, length: number) => String.fromCharCode(...bytes.subarray(at, at + length));
  if (bytes.length >= 24 && bytes[0] === 0x89 && textAt(1, 3) === 'PNG' && textAt(12, 4) === 'IHDR') {
    return { width: view.getUint32(16), height: view.getUint32(20) };
  }
  if (bytes.length >= 4 && bytes[0] === 0xff && bytes[1] === 0xd8) {
    let offset = 2;
    let swap = false;
    while (offset + 4 <= bytes.length) {
      if (bytes[offset++] !== 0xff) break;
      while (bytes[offset] === 0xff) offset += 1;
      const marker = bytes[offset++];
      if (marker === 0xda || marker === 0xd9) break;
      if (marker === 0x01 || (marker >= 0xd0 && marker <= 0xd7)) continue;
      if (offset + 2 > bytes.length) break;
      const length = view.getUint16(offset);
      if (length < 2 || offset + length > bytes.length) break;
      if (marker === 0xe1) swap ||= swapsJpegAxes(new DataView(bytes.buffer, bytes.byteOffset + offset + 2, length - 2));
      if (marker >= 0xc0 && marker <= 0xcf && ![0xc4, 0xc8, 0xcc].includes(marker) && length >= 7) {
        const width = view.getUint16(offset + 5), height = view.getUint16(offset + 3);
        return swap ? { width: height, height: width, jpeg: true } : { width, height, jpeg: true };
      }
      offset += length;
    }
  }
  if (bytes.length >= 30 && textAt(0, 4) === 'RIFF' && textAt(8, 4) === 'WEBP') {
    const kind = textAt(12, 4);
    if (kind === 'VP8X') {
      if (bytes[20] & 0x02) fail('请上传静态图片，暂不支持动画 WebP。');
      return { width: 1 + bytes[24] + (bytes[25] << 8) + (bytes[26] << 16), height: 1 + bytes[27] + (bytes[28] << 8) + (bytes[29] << 16) };
    }
    if (kind === 'VP8 ' && bytes[23] === 0x9d && bytes[24] === 0x01 && bytes[25] === 0x2a) {
      return { width: view.getUint16(26, true) & 0x3fff, height: view.getUint16(28, true) & 0x3fff };
    }
    if (kind === 'VP8L' && bytes[20] === 0x2f) {
      const bits = view.getUint32(21, true);
      return { width: 1 + (bits & 0x3fff), height: 1 + ((bits >>> 14) & 0x3fff) };
    }
  }
  fail('图片无法读取，请使用完整的 JPG、PNG 或 WebP 文件。');
}

async function importImage(file: File, index: number, { preview, signal }: RenderOptions): Promise<ScorePage> {
  signal?.throwIfAborted();
  const { width, height, jpeg } = imageDimensions(new Uint8Array(await file.arrayBuffer()));
  signal?.throwIfAborted();
  if (Math.max(width, height) > 30_000 || width * height > (jpeg ? 50_000_000 : 40_000_000)) {
    fail('图片尺寸过大，请先缩小图片。');
  }
  const limits = preview ? RECOGNITION : PREVIEW;
  const size = pageSize(width, height, limits);
  let image: HTMLImageElement | undefined;
  let bitmap: ImageBitmap | undefined;
  let url: string | undefined;
  let canvas: HTMLCanvasElement | undefined;
  try {
    if (jpeg && typeof createImageBitmap === 'function' && (size.width < width || size.height < height)) {
      bitmap = await createImageBitmap(file, {
        imageOrientation: 'from-image', resizeQuality: 'high', resizeWidth: size.width, resizeHeight: size.height,
      });
    } else {
      if (width * height > 40_000_000) fail('浏览器无法缩放大图，请先缩小图片。');
      image = new Image();
      image.src = url = URL.createObjectURL(file);
      await image.decode();
    }
    signal?.throwIfAborted();
    const actual = image ? pageSize(image.naturalWidth, image.naturalHeight, limits) : size;
    const output = makeCanvas(actual.width, actual.height);
    canvas = output.canvas;
    output.context.drawImage(bitmap ?? image!, 0, 0, canvas.width, canvas.height);
    return capturePage(canvas, index, preview);
  } catch (error) {
    signal?.throwIfAborted();
    if (error instanceof ScoreImportError) throw error;
    throw new ScoreImportError(`“${file.name}”无法读取，请换一张图片。`);
  } finally {
    bitmap?.close();
    image?.removeAttribute('src');
    if (url) URL.revokeObjectURL(url);
    if (canvas) { canvas.width = 0; canvas.height = 0; }
  }
}

async function renderScore(files: File[], options: RenderOptions): Promise<ScoreDocument> {
  options.signal?.throwIfAborted();
  if (!files.length) fail('请选择一份谱子。');
  if (files.some((file) => file.size === 0)) fail('文件为空，请重新选择。');
  if (files.reduce((total, file) => total + file.size, 0) > MAX_BYTES) fail('文件总大小不能超过 30 MB。');
  const xmls = files.filter(file => /\.(musicxml|xml)$/i.test(file.name) || ['application/vnd.recordare.musicxml+xml','application/xml','text/xml'].includes(file.type));
  if (xmls.length) {
    if (options.preview) fail('仅图片和 PDF 支持重新识别。');
    if (files.length !== 1) fail('一次上传一份 MusicXML。');
    const { importMusicXml } = await import('./score-import/musicxml');
    return importMusicXml(await xmls[0].text(), xmls[0].name);
  }
  const pdfs = files.filter((file) => file.type === 'application/pdf' || /\.pdf$/i.test(file.name));
  if (pdfs.length) {
    if (files.length !== 1) fail('一次上传一份 PDF，或按页选择多张图片。');
    return importPdf(pdfs[0], options);
  }
  if (files.length > MAX_PAGES) fail('谱子最多支持 20 页，请减少图片数量。');
  if (options.preview && files.length !== options.preview.length) fail('图片与原谱页数不一致，请重新导入。');
  if (files.some((file) => !['image/jpeg', 'image/png', 'image/webp'].includes(file.type) && !/\.(jpe?g|png|webp)$/i.test(file.name))) {
    fail('支持 PDF、图片和 MusicXML 文件。');
  }
  const pages: ScorePage[] = [];
  for (let index = 0; index < files.length; index += 1) pages.push(await importImage(files[index], index, options));
  return { name: title(files[0]), kind: 'image', pages };
}

export async function importScore(files: File[], signal?: AbortSignal): Promise<ScoreDocument> {
  return renderScore(files, { signal });
}

/** Re-render only for OMR. Older records without original blobs keep their stored pages. */
export async function recognitionPages(files: File[], preview: ScorePage[], signal?: AbortSignal): Promise<ScorePage[]> {
  signal?.throwIfAborted();
  if (!preview.length || preview.length > MAX_PAGES) fail('识谱须提供 1–20 页谱面。');
  const pages = files.length ? (await renderScore(files, { preview, signal })).pages : preview;
  signal?.throwIfAborted();
  if (pages.some(page => page.src.length > MAX_BYTES * 4 / 3)
      || pages.reduce((total, page) => total + page.src.length, 0) > REQUEST_BUDGET) {
    fail('识谱图像过大，请拆分后重新上传。');
  }
  return pages;
}
