import type { ScoreReference, TabRhythm, TabTechnique } from './lib/score-following/types';
import type { StructuredScore } from './lib/notation';
export interface ScorePage { id: string; src: string; width: number; height: number; }
/** Visual evidence only. A muted string may use -1, never a playable fret. */
export interface TabPreviewColumn {
  position: number;
  frets: [number, number][];
  techniques?: TabTechnique[];
  rhythm?: TabRhythm;
}

export const techniqueNames: Record<TabTechnique['kind'], string> = {
  slideUp: '上滑', slideDown: '下滑', hammer: '疑似击弦', pull: '疑似勾弦', tie: '连线',
  harmonic: '泛音', bend: '推弦', mute: '哑音', pickUp: '上拨', pickDown: '下拨',
};

export function formatTabFret(string: number, fret: number, techniques?: TabTechnique[]): string {
  const names = techniques?.filter(mark => mark.string === string).map(mark => techniqueNames[mark.kind]);
  const value = fret === -1 ? '×' : `${fret}品`;
  return `${string}弦${value}${names?.length ? `（${names.join('、')}）` : ''}`;
}

export function formatTabRhythm(rhythm?: TabRhythm): string {
  if (!rhythm) return '';
  const beats = (n: number) => {
    if (n === 2 / 3) return '2/3';
    return [3, 6, 12].includes(1 / n) ? `1/${1 / n}` : String(n);
  };
  return `间隔 ${beats(rhythm.step)} 拍${rhythm.rest ? `（含休止 ${beats(rhythm.rest)} 拍）` : ''}`;
}

export interface ScoreDocument {
  name: string;
  /** Immutable imported pages, retained independently from our reading layout. */
  pages: ScorePage[];
  kind: 'demo' | 'pdf' | 'image' | 'musicxml';
  reference?: ScoreReference;
  tabPreview?: TabPreviewColumn[];
  audio?: ScoreAudio;
  notation?: StructuredScore;
  notationError?: string;
  engine?: string;
  reviewRequired?: boolean;
  reviewReason?: string;
  originals?: Array<{ name: string; type: string; blob: Blob }>;
}

/** Older stored images predate review metadata. Keep their originals and saved audio usable. */
export function needsScoreReview(score: ScoreDocument): boolean {
  if (score.tabPreview) return true;
  if (score.reviewRequired !== undefined) return score.reviewRequired !== false;
  return !!score.reference && (score.kind === 'pdf' || score.kind === 'image');
}

export interface AudioAlignment {
  points: Array<{ time: number; position: number }>;
  /** Acoustic anchors survive pagination changes. points is the original-page projection. */
  anchors?: Array<{ eventId: string; beat: number; time: number }>;
  confidence: number;
  pageConfidence: number[];
  coverage: number;
  method: 'chroma-dtw' | 'midi-notes';
  duration: number;
  activeStart: number;
  activeEnd: number;
}
export interface ScoreAudio {
  name: string;
  /** Playable recording or locally rendered MIDI WAV. */
  blob: Blob;
  duration: number;
  alignment: AudioAlignment;
  kind?: 'midi';
  /** Preserve the uploaded MIDI alongside its playable rendering. */
  originalBlob?: Blob;
}
