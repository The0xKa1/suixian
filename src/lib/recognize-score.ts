import { techniqueNames, type ScorePage, type TabPreviewColumn } from '../types.ts';
import type { ScoreReference } from './score-following/types';
import { validScoreCursor } from './audio-cursor.ts';
import { createNotation } from './notation.ts';
import type { StructuredScore } from './notation';

export interface RecognizedScore {
  reference?: ScoreReference;
  tabPreview?: TabPreviewColumn[];
  notation?: StructuredScore;
  notationError?: string;
  engine?: string;
  reviewRequired: boolean;
  reviewReason?: string;
}

const tuning = [64, 59, 55, 50, 45, 40];

function validTabRhythm(value: unknown): boolean {
  if (!value || typeof value !== 'object' || Array.isArray(value) || !('step' in value)
      || Object.keys(value).some(key => key !== 'step' && key !== 'rest')) return false;
  const step = value.step;
  const rest = 'rest' in value ? value.rest : undefined;
  const valid = (n: unknown): n is number => typeof n === 'number' && n > 0 && n <= 16
    && (Number.isInteger(n * 16) || [2 / 3, 1 / 3, 1 / 6, 1 / 12].includes(n));
  return valid(step) && (rest === undefined || (valid(rest) && rest < step));
}

function validFrets(frets: unknown, techniques: unknown, midi?: number[]): boolean {
  if (!Array.isArray(frets) || !frets.length || frets.length > tuning.length) return false;
  const strings = new Set<number>();
  const pitches = new Set<number>();
  const muted = new Set<number>();
  if (techniques !== undefined && (!Array.isArray(techniques) || techniques.length > frets.length * Object.keys(techniqueNames).length)) return false;
  if (Array.isArray(techniques)) {
    const marks = new Set<string>();
    for (const mark of techniques) {
      if (!mark || !Number.isInteger(mark.string) || typeof mark.kind !== 'string'
          || !Object.hasOwn(techniqueNames, mark.kind)) return false;
      const key = `${mark.string}:${mark.kind}`;
      if (marks.has(key)) return false;
      marks.add(key);
      if (midi && ['harmonic', 'bend', 'mute'].includes(mark.kind)) return false;
      if (mark.kind === 'mute') muted.add(mark.string);
    }
  }
  for (const pair of frets) {
    if (!Array.isArray(pair) || pair.length !== 2) return false;
    const [string, fret] = pair;
    if (!Number.isInteger(string) || string < 1 || string > 6 || strings.has(string)
        || !Number.isInteger(fret) || fret < (muted.has(string) ? -1 : 0) || fret > 24) return false;
    strings.add(string);
    if (midi) pitches.add(tuning[string - 1] + fret);
  }
  if (Array.isArray(techniques) && techniques.some(mark => !strings.has(mark.string))) return false;
  return !midi || (pitches.size === new Set(midi).size && midi.every(pitch => pitches.has(pitch)));
}

function visualPreview(columns: TabPreviewColumn[], pageCount: number): TabPreviewColumn[] {
  if (!Array.isArray(columns) || !columns.length || columns.length > 20_000) throw new Error('六线谱预览不完整。');
  let previous = -1;
  const covered = new Set<number>();
  const preview = columns.map(column => {
    if (!column || typeof column !== 'object' || 'midi' in column || !Number.isFinite(column.position) || column.position < previous
        || column.position < 0 || column.position >= pageCount || !validFrets(column.frets, column.techniques)) {
      throw new Error('六线谱预览的弦品或技法无效，已保留原件。');
    }
    if (column.rhythm !== undefined && !validTabRhythm(column.rhythm)) {
      throw new Error('六线谱预览的节奏无效，已保留原件。');
    }
    previous = column.position;
    covered.add(Math.floor(previous));
    return { position: column.position, frets: column.frets, techniques: column.techniques,
      ...(column.rhythm && { rhythm: column.rhythm }) };
  });
  if (covered.size !== pageCount) throw new Error('部分谱页缺少六线谱预览。');
  return preview;
}

/** Only rendered score pages go to the loopback OMR service; audio stays in the browser. */
export async function recognizeScore(pages: ScorePage[], signal?: AbortSignal): Promise<RecognizedScore> {
  const controller = new AbortController();
  const cancel = () => controller.abort();
  signal?.throwIfAborted();
  signal?.addEventListener('abort', cancel, { once: true });
  const timeout = globalThis.setTimeout(() => controller.abort(), 600_000);
  try {
    const response = await fetch('/api/recognize', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ pages: pages.map(({ src, width, height }) => ({ src, width, height })) }),
      signal: controller.signal,
    });
    const result = await response.json().catch(() => null);
    signal?.throwIfAborted();
    if (!response.ok || (!result?.reference && result?.tabPreview === undefined)) {
      throw new Error(result?.error || '本机识谱服务不可用，请启动识谱服务后重试。');
    }
    const engine = typeof result.engine === 'string' ? result.engine.trim() : undefined;
    const reviewReason = typeof result.reviewReason === 'string' ? result.reviewReason.trim() : undefined;
    let notationError = typeof result.notationUnavailable === 'string' ? result.notationUnavailable : undefined;
    if (result.tabPreview !== undefined) {
      if (result.reviewRequired !== true || result.reference !== undefined) throw new Error('六线谱预览状态无效，已保留原件。');
      return {
        tabPreview: visualPreview(result.tabPreview, pages.length), reference: undefined, notation: undefined,
        engine, reviewRequired: true, reviewReason: reviewReason || '音高不确定，仅可查看弦品。', notationError,
      };
    }
    const reference = result.reference as ScoreReference;
    if (result.reviewRequired !== undefined && typeof result.reviewRequired !== 'boolean') {
      throw new Error('识谱结果的核对状态无效，已保留原件。');
    }
    if (!Array.isArray(reference.events) || !reference.events.length || reference.events.length > 20_000) {
      throw new Error('谱面中未识别到可用音符。');
    }
    let previousBeat = -1;
    let previousPosition = -1;
    let hasTechniques = false;
    let hasRhythm = false;
    const covered = new Set<number>();
    for (const [index, event] of reference.events.entries()) {
      if (!event || !Array.isArray(event.midi) || !event.midi.length || event.midi.some(pitch => !Number.isInteger(pitch) || pitch < 0 || pitch > 127)
        || !Number.isFinite(event.beat) || event.beat < 0 || event.beat < previousBeat
        || !Number.isFinite(event.durationBeats) || event.durationBeats <= 0
        || !Number.isFinite(event.position) || event.position < previousPosition || event.position < 0 || event.position >= pages.length) {
        throw new Error('识谱结果不完整，无法建立时间轴。');
      }
      if ((event.frets !== undefined || event.techniques !== undefined) && !validFrets(event.frets, event.techniques, event.midi)) {
        throw new Error('弦品、技法与音高不一致，已保留原件。');
      }
      if (event.techniques?.length) hasTechniques = true;
      if (event.rhythm !== undefined) {
        if (!event.frets?.length || !validTabRhythm(event.rhythm)) throw new Error('六线谱节奏无效，已保留原件。');
        hasRhythm = true;
      }
      previousBeat = event.beat;
      event.id = `event-${index}`;
      if (!validScoreCursor(event.cursor)) delete event.cursor;
      previousPosition = event.position;
      covered.add(Math.floor(event.position));
    }
    if (covered.size !== pages.length) throw new Error('部分谱页没有识别到音符，无法自动对齐。');
    if ((hasTechniques || hasRhythm) && !reference.events.every(event => event.frets?.length)) {
      throw new Error('部分弦品缺失，无法核对技法与节奏。');
    }
    let notation: StructuredScore | undefined;
    if (Array.isArray(result.notationSources) && result.notationSources.length === pages.length) {
      try { notation = createNotation(result.notationSources); }
      catch (cause) { notationError = cause instanceof Error ? cause.message : '乐谱结构无法读取，已保留原件。'; }
    } else if (!notationError) notationError = '未取得完整乐谱结构，当前显示原件。';
    const reviewRequired = hasTechniques || hasRhythm || result.reviewRequired === true;
    return { reference, tabPreview: undefined, notation, notationError, engine, reviewRequired,
      reviewReason: reviewRequired ? reviewReason || (hasRhythm ? '请对照原件核对弦品与节奏。' : undefined) : undefined };
  } catch (error) {
    signal?.throwIfAborted();
    if (controller.signal.aborted) throw new Error('识谱超时，请减少页数后重试。');
    if (error instanceof TypeError) throw new Error('无法连接本机识谱服务。');
    throw error;
  } finally {
    globalThis.clearTimeout(timeout);
    signal?.removeEventListener('abort', cancel);
  }
}
