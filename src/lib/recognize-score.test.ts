import test from 'node:test';
import assert from 'node:assert/strict';
import { DOMParser, XMLSerializer } from '@xmldom/xmldom';
import { recognizeScore } from './recognize-score.ts';
import { formatTabFret, formatTabRhythm, needsScoreReview } from '../types.ts';

Object.assign(globalThis, { DOMParser, XMLSerializer });

const page = { id: 'preview-1', src: 'data:image/png;base64,YQ==', width: 2600, height: 1900 };
const event = { beat: 0, durationBeats: 1, position: 0, midi: [40, 64] };
const reference = { events: [event] };

test('recognition sends only page images and keeps engine, review and TAB evidence', async t => {
  const frets = [[1, 0], [6, 0]];
  const reply = { reference: { events: [{ ...event, frets }] }, engine: 'TAB', reviewRequired: true, reviewReason: '请核对弦品。' };
  const fetch = t.mock.method(globalThis, 'fetch', async () => Response.json(reply));
  const input = { ...page, audio: 'local only' };
  const result = await recognizeScore([input]);
  const [url, request] = fetch.mock.calls[0].arguments;
  assert.equal(url, '/api/recognize');
  assert.deepEqual(JSON.parse(request.body), { pages: [{ src: page.src, width: page.width, height: page.height }] });
  assert.equal(result.engine, reply.engine);
  assert.equal(result.reviewRequired, true);
  assert.equal(result.reviewReason, reply.reviewReason);
  assert.deepEqual(result.reference?.events[0].frets, frets);
});

test('trusted results clear outdated review state and preserve direct alignment', async t => {
  const reply = { reference, engine: 'Audiveris' };
  t.mock.method(globalThis, 'fetch', async () => Response.json(reply));
  const score = { kind: 'pdf' as const, name: 'print', pages: [page], reviewRequired: true, reviewReason: 'stale' };
  const refreshed = { ...score, ...await recognizeScore([page]) };
  assert.equal(needsScoreReview(refreshed), false);
  assert.equal(refreshed.reviewReason, undefined);
});

test('untagged archived OMR needs review, confirmed, structured imports and demo remain usable', () => {
  const score = { name: 'old', pages: [page], reference };
  for (const kind of ['pdf', 'image'] as const) {
    assert.ok(needsScoreReview({ ...score, kind }));
    assert.ok(needsScoreReview({ ...score, kind, engine: 'Audiveris' }));
    assert.ok(!needsScoreReview({ ...score, kind, reviewRequired: false }));
    assert.ok(!needsScoreReview({ ...score, kind, reference: undefined }));
  }
  for (const kind of ['musicxml', 'demo'] as const) assert.ok(!needsScoreReview({ ...score, kind }));
});

test('invalid fret columns or review flags cannot unlock following', async t => {
  const replies = [[], null, [[0, 0]], [[7, 0]], [[1, 25]], [[1, -1]], [[1, 0.1]], [[1, 0, 3]], [[1, 0], [1, 0]], [[1, 0]], [[6, 0], [1, 1]]]
    .map(frets => ({ reference: { events: [{ ...event, frets }] } }));
  let response: unknown;
  t.mock.method(globalThis, 'fetch', async () => Response.json(response));
  for (response of [...replies, { reference, reviewRequired: 'false' }]) await assert.rejects(recognizeScore([page]), /弦品|核对/);
});

test('review flag survives invalid notation and cancelled recognition skips fetch', async t => {
  const fetch = t.mock.method(globalThis, 'fetch', async () => Response.json({
    reference, engine: 'AI', reviewRequired: true, notationSources: [{}],
  }));
  const result = await recognizeScore([page]);
  assert.ok(result.reviewRequired);
  assert.equal(result.notation, undefined);
  assert.ok(result.notationError);
  await assert.rejects(recognizeScore([page], AbortSignal.abort()), { name: 'AbortError' });
  assert.equal(fetch.mock.callCount(), 1);
});

test('complete AI notation remains reviewable without enabling following', async t => {
  const xml = '<score-partwise><part id="P1"><measure number="1"><note><pitch><step>E</step><octave>4</octave></pitch><duration>1</duration></note></measure></part></score-partwise>';
  t.mock.method(globalThis, 'fetch', async () => Response.json({
    reference: { events: [{ ...event, midi: [64] }] }, engine: 'AI', reviewRequired: true,
    notationSources: [{ id: 'source-1', originalPage: 0, startBeat: 0, durationBeats: 4, xml }],
  }));
  const result = await recognizeScore([page]);
  assert.equal(result.notation?.notes[0].midi, 64);
  assert.ok(needsScoreReview({ kind: 'pdf', name: 'print', pages: [page], ...result }));
});

test('trusted TAB retains open strings, two-digit frets and unisons without requiring reflow', async t => {
  const frets = [[1, 0], [2, 5], [6, 24]];
  const reply = { engine: 'TAB', reference: { events: [{ ...event, midi: [64], frets }] }, notationUnavailable: '未提取节奏与小节。' };
  t.mock.method(globalThis, 'fetch', async () => Response.json(reply));
  const result = await recognizeScore([page]);
  assert.deepEqual(result.reference?.events[0].frets, frets);
  assert.equal(result.notationError, reply.notationUnavailable);
  assert.equal(result.notation, undefined);
  assert.equal(result.reviewRequired, false);
});

test('a rejected page or missing page cannot become a partial reference', async t => {
  const fetch = t.mock.method(globalThis, 'fetch', async () => Response.json({ reference }));
  await assert.rejects(recognizeScore([page, page]), /部分谱页/);
  fetch.mock.mockImplementation(async () => Response.json({ error: '小节时序不完整。' }, { status: 422 }));
  await assert.rejects(recognizeScore([page]), /小节时序不完整/);
});

const preview = {
  engine: 'TAB', reviewRequired: true, reviewReason: '音高不确定。', notationUnavailable: '仅供查看。',
  tabPreview: [{ position: 0, frets: [[2, 12], [6, -1]], techniques: [{ string: 2, kind: 'harmonic' }, { string: 6, kind: 'mute' }] }],
};

test('unpitched TAB previews cannot reuse an old reference or review approval', async t => {
  const fetch = t.mock.method(globalThis, 'fetch', async () => Response.json(preview));
  const old = { kind: 'image' as const, name: 'tab', pages: [page], engine: 'old', reference, notation: {}, reviewRequired: false };
  const score = { ...old, ...await recognizeScore([page]) };
  assert.equal(score.reference, undefined);
  assert.equal(score.notation, undefined);
  assert.equal(score.engine, 'TAB');
  assert.equal(score.notationError, preview.notationUnavailable);
  assert.deepEqual(score.tabPreview, preview.tabPreview);
  assert.ok(needsScoreReview({ ...score, reviewRequired: false }));
  const column = score.tabPreview![0];
  assert.equal(formatTabFret(2, 12, column.techniques), '2弦12品（泛音）');
  assert.equal(formatTabFret(6, -1, column.techniques), '6弦×（哑音）');
  fetch.mock.mockImplementation(async () => Response.json({ reference }));
  const retry = { ...score, ...await recognizeScore([page]) };
  assert.equal(retry.tabPreview, undefined);
  assert.equal(retry.engine, undefined);
  assert.equal(retry.reviewReason, undefined);
  assert.equal(needsScoreReview(retry), false);
});

test('pitched techniques force manual review, including inferred hammer-ons and pull-offs', async t => {
  const techniques = [{ string: 1, kind: 'hammer' }, { string: 6, kind: 'pull' }];
  const column = { ...event, frets: [[1, 0], [6, 0]], techniques };
  t.mock.method(globalThis, 'fetch', async () => Response.json({ reviewRequired: false, reference: { events: [column] } }));
  const result = await recognizeScore([page]);
  assert.ok(result.reviewRequired);
  const evidence = result.reference!.events[0].techniques;
  assert.deepEqual(evidence, techniques);
  assert.equal(formatTabFret(1, 0, evidence), '1弦0品（疑似击弦）');
  assert.equal(formatTabFret(6, 0, evidence), '6弦0品（疑似勾弦）');
});

test('invalid, misplaced or unpitched techniques cannot become sounding notes', async t => {
  let response: unknown;
  t.mock.method(globalThis, 'fetch', async () => Response.json(response));
  for (const techniques of [null, {}, [null], [{string: 2, kind: 'tie'}], [{string: '1', kind: 'tie'}],
    ...['harmonic', 'bend', 'mute', 'unknown', 'toString'].map(kind => [{string: 1, kind}])]) {
    response = { reference: { events: [{ ...event, frets: [[1, 0], [6, 0]], techniques }] } };
    await assert.rejects(recognizeScore([page]), /技法|弦品/);
  }
});

test('a preview cannot contain a reference, non-muted negative frets or missing pages', async t => {
  let response: unknown;
  t.mock.method(globalThis, 'fetch', async () => Response.json(response));
  for (response of [
    { ...preview, reference }, { ...preview, reviewRequired: false }, { ...preview, tabPreview: [] }, { ...preview, tabPreview: [3] },
    { ...preview, tabPreview: [{ ...preview.tabPreview[0], position: .8 }, preview.tabPreview[0]] },
    { ...preview, tabPreview: [{ ...preview.tabPreview[0], position: 1 }] },
    { ...preview, tabPreview: [{ ...preview.tabPreview[0], techniques: [{ string: 2, kind: 'mute' }] }] },
    { ...preview, tabPreview: [{ ...preview.tabPreview[0], frets: [[1, -2]] }] },
    { ...preview, tabPreview: [{ ...preview.tabPreview[0], midi: [71] }] },
  ]) await assert.rejects(recognizeScore([page]), /预览|弦品|技法/);
  response = preview;
  await assert.rejects(recognizeScore([page, page]), /预览|部分谱页/);
});

test('preview supports a bend on a fretted string and keeps every page in order', async t => {
  const second = { frets: [[3, 7]], position: 1.2, techniques: [{ string: 3, kind: 'bend' }] };
  t.mock.method(globalThis, 'fetch', async () => Response.json({ ...preview, tabPreview: [...preview.tabPreview, second] }));
  const result = await recognizeScore([page, page]);
  assert.equal(result.tabPreview?.length, 2);
  assert.equal(formatTabFret(3, 7, result.tabPreview?.[1].techniques), '3弦7品（推弦）');
  assert.equal(result.reference, undefined);
});

test('multi-string evidence preserves slide, tie and picking marks on their own strings', async t => {
  const techniques = [{string: 1, kind: 'slideUp'}, {string: 1, kind: 'pickDown'}, {string: 6, kind: 'tie'}];
  const column = { ...event, frets: [[1, 0], [6, 0]], techniques };
  const fetch = t.mock.method(globalThis, 'fetch', async () => Response.json({ reference: { events: [column] } }));
  const evidence = (await recognizeScore([page])).reference?.events[0].techniques;
  assert.equal(formatTabFret(1, 0, evidence), '1弦0品（上滑、下拨）');
  assert.equal(formatTabFret(6, 0, evidence), '6弦0品（连线）');
  fetch.mock.mockImplementation(async () => Response.json({ reference: { events: [column, { ...event, position: .5, beat: 1 }] } }));
  await assert.rejects(recognizeScore([page]), /技法/);
});

const tabEvent = { ...event, frets: [[1, 0], [6, 0]] };

test('TAB intervals force review and preserve actual onset and sounding duration separately', async t => {
  const events = [
    { ...tabEvent, rhythm: { step: 1.5, rest: .5 } },
    { ...tabEvent, position: .5, beat: 1.5, durationBeats: .25, rhythm: { step: .25 } },
  ];
  t.mock.method(globalThis, 'fetch', async () => Response.json({ reviewRequired: false, reference: { events } }));
  const result = await recognizeScore([page]);
  const score = { kind: 'image' as const, name: 'tab', pages: [page], ...result };
  assert.equal(result.reviewRequired, true);
  assert.ok(needsScoreReview(score));
  assert.ok(!needsScoreReview({ ...score, reviewRequired: false }));
  assert.deepEqual(result.reference?.events, events.map((item, index) => ({ ...item, id: `event-${index}` })));
  assert.equal(formatTabRhythm(events[0].rhythm), '间隔 1.5 拍（含休止 0.5 拍）');
  assert.equal(formatTabRhythm(events[1].rhythm), '间隔 0.25 拍');
});

test('partial TAB intervals never fill unknown rhythm from placeholder beats', async t => {
  const events = [
    { ...tabEvent, rhythm: { step: 1 / 16 } },
    { ...tabEvent, beat: 1, position: .5 },
    { ...tabEvent, beat: 2, position: .8, rhythm: { step: 16, rest: 15 + 15 / 16 } },
  ];
  t.mock.method(globalThis, 'fetch', async () => Response.json({ reference: { events } }));
  const result = await recognizeScore([page]);
  assert.ok(result.reviewRequired);
  assert.deepEqual(result.reference?.events.map(item => item.rhythm), events.map(item => item.rhythm));
  assert.deepEqual(result.reference?.events.map(item => item.beat), [0, 1, 2]);
  assert.equal(formatTabRhythm(result.reference?.events[1].rhythm), '');
});

test('triplet intervals are retained and printed as fractions', async t => {
  const tabPreview = [{ ...preview.tabPreview[0], rhythm: { step: 1 / 3 } }];
  t.mock.method(globalThis, 'fetch', async () => Response.json({ ...preview, tabPreview }));
  const result = await recognizeScore([page]);
  assert.equal(formatTabRhythm(result.tabPreview?.[0].rhythm), '间隔 1/3 拍');
  assert.equal(formatTabRhythm({ step: 1 / 6 }), '间隔 1/6 拍');
  tabPreview[0].rhythm.step = 2 / 3;
  const mixed = await recognizeScore([page]);
  assert.equal(formatTabRhythm(mixed.tabPreview?.[0].rhythm), '间隔 2/3 拍');
});

test('a rhythm on a muted TAB preview cannot unlock following', async t => {
  const tabPreview = [{ ...preview.tabPreview[0], rhythm: { step: .75, rest: .25 } }];
  t.mock.method(globalThis, 'fetch', async () => Response.json({ ...preview, tabPreview }));
  const result = await recognizeScore([page]);
  assert.deepEqual(result.tabPreview, tabPreview);
  assert.equal(result.reference, undefined);
  assert.ok(needsScoreReview({ kind: 'pdf', name: 'preview', pages: [page], ...result, reviewRequired: false }));
});

test('reject malformed or misplaced TAB rhythm in both preview and playable results', async t => {
  let response: unknown;
  t.mock.method(globalThis, 'fetch', async () => Response.json(response));
  for (const rhythm of [null, 1, [], {}, { rest: .5 }, { step: '1' }, { step: 0 }, { step: 1 / 32 }, { step: 16.0625 },
    { step: 1, rest: null }, { step: 1, rest: '0.5' }, { step: 1, rest: 0 }, { step: 1, rest: 1 / 32 },
    { step: 1, rest: 1 }, { step: 1, rest: 1.5 }, { step: 1, duration: .5 }]) {
    response = { reference: { events: [{ ...tabEvent, rhythm }] } };
    await assert.rejects(recognizeScore([page]), /节奏/);
    response = { ...preview, tabPreview: [{ ...preview.tabPreview[0], rhythm }] };
    await assert.rejects(recognizeScore([page]), /节奏/);
  }
  for (const events of [[{ ...event, rhythm: { step: 1 } }], [{ ...tabEvent, rhythm: { step: 1 } }, { ...event, beat: 1 }]]) {
    response = { reference: { events } };
    await assert.rejects(recognizeScore([page]), /节奏|弦品/);
  }
});
