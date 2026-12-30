"""Pair beamed and independent voices on the staff with the printed TAB columns."""

from dataclasses import dataclass, replace

import cv2
import numpy as np

from tab_rhythm import spans
from tab_meter import (
    continuation,
    offset_rest,
    scale_tuplets,
    sixteenth_rest,
    interior_rests,
    lower_triplets,
    repeated_triplets,
    sustained_bass,
    chord_curves,
)
from tab_layout import paired_rests, tab_clef, staff_pauses


@dataclass
class Stem:
    x: int
    tip: int
    head: int
    direction: int
    duration: float = 1.0
    beams: int = 0


def _stems(clean, xs, gap, top, parallel=None):
    # Preserve short stems at the bottom of the staff and thin shafts interrupted
    # by anti-aliasing. A vertical edge alone must not create an event.
    solid = cv2.morphologyEx(
        clean, cv2.MORPH_CLOSE, np.ones((3, 1), np.uint8), borderType=cv2.BORDER_CONSTANT, borderValue=0
    )
    vertical = cv2.morphologyEx(
        solid,
        cv2.MORPH_OPEN,
        np.ones((round(gap * 1.94), 1), np.uint8),
        borderType=cv2.BORDER_CONSTANT,
        borderValue=0,
    )
    voices = [{}, {}]
    for x, y, w, h, _ in cv2.connectedComponentsWithStats(vertical)[2][1:]:
        x, y, w, h = map(int, (x, y, w, h))
        if w > gap * 0.37 or h > gap * 11 or not y or (y + h == len(clean) and (gap >= 9 or h < gap * 2.31)):
            continue
        mid = x + (w - 1) / 2
        i = int(np.searchsorted(xs, mid))
        i = min((max(i - 1, 0), min(len(xs) - 1, i)), key=lambda j: abs(mid - xs[j]))
        dx = (mid - xs[i]) / gap
        if not 0.24 < abs(dx) < 1.02:
            continue
        d = -1 if dx > 0 else 1
        tip, base = (y, y + h - 1) if d < 0 else (y + h - 1, y)
        if not -3.3 < (base - top) / gap < 7.85:
            continue
        # The shaft meets the left or right rim of a filled or hollow notehead.
        cx = mid + d * 0.51 * gap
        x0, x1 = round(cx - 0.4 * gap), round(cx + 0.4 * gap) + 1
        pad = round(0.48 * gap)
        head = clean[max(0, base - pad) : base + pad + 1, x0:x1]
        if not head.size or head.mean() < 0.19 or head.any(0).mean() < 0.61:
            continue
        if d > 0 and (y + h > top + 11.9 * gap or base > top + 7 * gap and h > gap * 4.25):
            continue
        if h < 2.12 * gap and not clean[y : y + h, x : x + w].any(1).all():
            continue
        voice = voices[int(d > 0)]
        if i in voice:
            if (
                parallel is not None
                and d > 0
                and abs(voice[i].head - base) > gap * 3
                and (base - voice[i].tip > gap * 0.30 or voice[i].head - tip > gap * 0.30)
            ):
                older = voice[i]
                shaft = Stem(round(mid), tip, base, d)
                parallel[i], voice[i] = sorted([older, shaft], key=lambda s: s.head)
                continue
            if abs(voice[i].tip - base) > gap and h < abs(voice[i].tip - voice[i].head):
                continue
        voice[i] = Stem(round(mid), tip, base, d)
    return voices


def _links(ink, a, b, gap):
    # Follow a sloped beam between its two tips, excluding the shafts themselves.
    if b.x - a.x < 1.1 * gap or abs(a.tip - b.tip) > (b.x - a.x) * 0.76:
        return 0
    pad = max(1, round(0.24 * gap))
    xs = np.arange(a.x + pad, b.x - pad + 1)
    line = a.tip + (xs - a.x) * (b.tip - a.tip) / (b.x - a.x)
    offsets = np.arange(-pad, round(gap * 2))
    ys = np.rint(line).astype(int) - a.direction * offsets[:, None]
    valid = (ys.min(axis=1) >= 0) & (ys.max(axis=1) < len(ink))
    if not valid.any():
        return 0
    sample = ink[ys[valid], xs]
    bands = spans(sample.mean(1) > 0.71)
    if not len(bands) or bands[0, 0] > pad + 0.35 * gap:
        return 0
    count = 0
    for lo, hi in bands:
        if not count and gap < 9 and 1.11 * gap < hi - lo < 1.53 * gap and sample[lo:hi].mean() > 0.92:
            # Two adjacent beams can touch in low-resolution scans.
            return 2
        if hi - lo < 0.18 * gap or hi - lo > 0.92 * gap or sample[lo:hi].any(0).mean() < 0.89:
            break
        count += 1
    return count


def _flag(clean, s, gap):
    x = s.x
    yy = s.tip - s.direction * np.arange(round(1.6 * gap))
    if min(yy) < 0 or max(yy) >= len(clean):
        return False
    part = clean[yy, x : x + round(gap * 1.1)]
    # A printed p/i/m/a just beside a stem is not a flag. A clear
    # channel separates it from the shaft even if it overlaps the tip.
    if s.direction > 0 and not part[: round(gap), : round(0.48 * gap)].any(0).all():
        return False
    side = part[:, round(0.29 * gap) :]
    return (
        side.size
        and side[: round(1.13 * gap)].any(1).sum() > 0.26 * gap
        and part[: max(1, round((0.62 if s.direction < 0 else 0.37) * gap)), round(0.17 * gap) :].any()
        and side.any(1).sum() > 0.64 * gap
        and side.any(0).sum() > 0.29 * gap
        and part[: round(gap), : round(0.39 * gap)].all(0).sum() < 0.34 * gap
    )


def _short_beam(clean, s, gap):
    """A second beam may end well before the adjacent dotted eighth."""
    if gap < 7 or s.beams != 1:
        return False
    ys = s.tip - s.direction * np.arange(round(gap * 1.65))
    if min(ys) < 0 or max(ys) >= len(clean):
        return False
    for d in (-1, 1):
        xs = s.x + d * np.arange(round(0.22 * gap), round(0.86 * gap))
        if min(xs) < 0 or max(xs) >= clean.shape[1]:
            continue
        bands = spans(clean[np.ix_(ys, xs)].mean(1) > 0.77)
        if len(bands) == 2:
            (u, v), (a, b) = bands
            if (
                u < gap * 0.25
                and 0.6 * gap < a - u < 1.12 * gap
                and all(0.28 * gap <= w <= 0.69 * gap for w in (v - u, b - a))
            ):
                return True
    return False


def _double_flag(clean, s, gap):
    if s.beams or gap < 7:
        return False
    ys = s.tip - s.direction * np.arange(round(2.68 * gap))
    if min(ys) < 0 or max(ys) >= len(clean):
        return False
    part = clean[ys, s.x : s.x + round(gap * 1.22)]
    if part.shape[1] < gap:
        return False
    # Two lobes rejoin the shaft and curve outwards at similar slopes.
    spans_by_x = []
    for dx in (0.32, 0.61):
        r = round(dx * gap)
        bands = spans(part[:, r : r + 2].any(1))
        if len(bands) != 2:
            return False
        (a, b), (u, v) = bands
        if not (
            0.64 * gap < u - a < 1.14 * gap
            and 0.17 * gap < b - a < 0.7 * gap
            and 0.17 * gap < v - u < 0.7 * gap
        ):
            return False
        spans_by_x.append([a, u])
    return all(0.07 * gap < b - a < 0.58 * gap for a, b in zip(*spans_by_x))


def _curled_flag(clean, s, gap):
    # An isolated down-stem eighth flag curves from the shaft to the right.
    if s.direction < 0 or s.tip < gap * 2:
        return False
    stripe = clean[s.tip - round(2 * gap) : s.tip, s.x : s.x + round(gap * 1.36)][::-1]
    if stripe.shape[1] < gap:
        return False
    side = stripe[:, round(0.26 * gap) :]
    return (
        side.any(1).sum() > gap * 0.92
        and side.any(0).sum() > 0.65 * gap
        and stripe[: round(0.62 * gap), round(0.18 * gap) : round(0.46 * gap)].any()
        and stripe[round(1.25 * gap) :, round(0.82 * gap) :].any()
        and not stripe[: round(0.57 * gap), round(0.84 * gap) :].any()
    )


def _hollow(clean, s, gap):
    x, y = round(s.x + s.direction * 0.54 * gap), s.head
    r = round(gap * 1.1)
    crop = clean[max(0, y - r) : y + r + 1, x - r : x + r + 1]
    if not crop.size:
        return False
    # Ignore holes touching the crop edge. Ledger lines can divide one hole.
    _, _, boxes, centers = cv2.connectedComponentsWithStats(1 - crop, connectivity=4)
    return (
        sum(
            a
            for (u, v, w, h, a), (cx, cy) in zip(boxes[1:], centers[1:])
            if u > 0
            and v > 0
            and u + w < crop.shape[1]
            and v + h < len(crop)
            and abs(cx - r) < 0.53 * gap
            and abs(cy - r) < 0.78 * gap
            and w >= gap * 0.28
            and h >= gap * 0.15
        )
        > 0.092 * gap * gap
    )


def _read_values(ink, clean, gap, voice, dots):
    ordered = sorted(voice.items())
    for (i, a), (j, b) in zip(ordered, ordered[1:]):
        if j - i > 4:
            continue
        link = _links(ink, a, b, gap)
        a.beams, b.beams = max(a.beams, link), max(b.beams, link)
    for s in voice.values():
        x = s.x + s.direction * 0.53 * gap
        # The central hole survives line removal even on a leger line:
        # test both halves separately, so a horizontal stroke needn't vanish.
        y = s.head
        center = clean[
            max(0, y - round(0.31 * gap)) : y + round(0.31 * gap) + 1,
            round(x - 0.31 * gap) : round(x + 0.31 * gap) + 1,
        ]
        if s.beams:
            s.duration = 2.0**-s.beams
        elif abs(s.tip - s.head) < 7.4 * gap and _flag(clean, s, gap):
            s.duration = 0.5
        elif center.size and (center.mean() < 0.42 or (center.mean() < 0.98 and _hollow(clean, s, gap))):
            s.duration = 2.0
        if any(
            0.68 * gap
            < u - x
            < (
                2.12
                if s.duration == 0.5 and not s.beams
                else 2.01
                if s.duration == 2 and s.direction == 1
                else 1.58
            )
            * gap
            and abs(v - y) < (0.97 if gap < 9 and not s.beams else 0.86) * gap
            for u, v in dots
        ):
            s.duration *= 1.5


def _marks(clean, xs, gap, top):
    dots, rests = [], [{}, {}]
    for x, y, w, h, a in cv2.connectedComponentsWithStats(clean)[2][1:]:
        u, v = x + (w - 1) / 2, y + (h - 1) / 2
        if (
            0.14 * gap <= w <= 0.63 * gap
            and 0.14 * gap <= h <= 0.58 * gap
            and a >= 0.49 * w * h
            and a >= 0.056 * gap * gap
            and 0.55 < w / h < 1.81
        ):
            dots.append((u, v))
        if not 0.48 * gap < w < 1.55 * gap or not 0.19 < a / (w * h) < 0.66:
            continue
        if sixteenth_rest(clean[y : y + h, x : x + w], gap):
            value = 0.25
        elif w > 1.38 * gap:
            continue
        elif 1.94 * gap < h < 3.42 * gap and h / w > 1.75:
            value = 1.0
        elif 1.18 * gap < h < 1.94 * gap and 1.17 < h / w < 2.22:
            value = 0.5
        else:
            continue
        i = int(np.argmin(abs(xs - u)))
        if abs(xs[i] - u) < 0.55 * gap and (value != 0.5 or v > top - gap * 1.5):
            rests[int(v > top + 2.36 * gap)][i] = value
    # Removing a staff line can split off the tail of an eighth rest.
    joined = cv2.morphologyEx(clean, cv2.MORPH_CLOSE, np.ones((3, 2), np.uint8))
    for x, y, w, h, a in cv2.connectedComponentsWithStats(joined)[2][1:]:
        if (
            0.46 * gap < w < 0.95 * gap
            and 1.1 * gap < h < 1.62 * gap
            and 0.21 < a / w / h < 0.51
            and top - 1.6 * gap < y < top + 2 * gap
        ):
            patch = joined[y : y + h, x : x + w]
            if patch[: h // 2].mean() > patch[h // 2 :].mean() * 1.23:
                i = int(np.argmin(abs(xs - x - w / 2)))
                if abs(xs[i] - x - w / 2) < 0.51 * gap:
                    rests[0].setdefault(i, 0.5)
    return dots, rests


def scan(ink, staff, tab, columns, matched=None):
    bands, gap = staff
    strings, _ = tab
    xs = np.array([c["x"] * ink.shape[1] for c in columns])
    y0 = max(0, bands[0][0] - round(gap * 6.8))
    y1 = min(strings[0][0] - round(0.27 * gap), bands[-1][1] + round(gap * 8.05))
    area = ink[y0:y1]
    clean = area.copy()
    for a, b in bands:
        clean[a - y0 : b - y0] = ink[a - 1] & ink[b]
    top = bands[0][0] - y0
    parallel = {}
    voices = _stems(clean, xs, gap, top, parallel)
    dots, rests = _marks(clean, xs, gap, top)
    # A chord diagram directly above the first bass can contain long
    # vertical strokes. Keep a complete rest on the staff below that grid.
    for i in set(voices[0]) & set(voices[1]) & set(rests[0]):
        if voices[0][i].head < top - 1.7 * gap and len(columns[i]["frets"]) == 1:
            del voices[0][i]
    for voice in voices:
        _read_values(area, clean, gap, voice, dots)
    # The outside edge of a curled down-stem flag can masquerade as
    # an opposing shaft. It starts below the head and ends at the tip.
    for i in set(voices[0]) & set(voices[1]):
        up, down = voices[0][i], voices[1][i]
        if (
            len(columns[i]["frets"]) == 1
            and down.duration == 0.5
            and not down.beams
            and up.tip > down.head - 0.48 * gap
            and up.head > down.head + gap
            and up.head <= down.tip + 0.35 * gap
            and up.head > top + 4 * gap
        ):
            del voices[0][i]

    if matched is None:
        matched = paired_rests(ink, staff, tab)
    for (x, _, w, _), direction, value in matched:
        if direction is None:
            continue
        i = int(np.argmin(abs(xs - x - w / 2)))
        if abs(xs[i] - x - w / 2) < gap * 0.56 and i not in voices[direction]:
            rests[direction][i] = value
    # Some editions print both the melody and bass stems down. Use
    # their register only when aligned treble rests confirm that layout.
    if matched and (not voices[0] or parallel) and rests[0] and voices[1]:
        bass = voices[1]
        if all(i in bass and bass[i].head >= top + 3.38 * gap for i in rests[0]):
            for i in list(bass):
                if i in parallel:
                    voices[0][i] = parallel[i]
                elif i not in voices[0] and bass[i].head < top + 3.38 * gap:
                    voices[0][i] = bass.pop(i)
            for voice in voices:
                for s in voice.values():
                    s.duration, s.beams = 1.0, 0
                _read_values(area, clean, gap, voice, dots)
                for s in voice.values():
                    if not s.beams and s.duration == 1 and _curled_flag(clean, s, gap):
                        s.duration = 0.5

    if any(value == 0.75 for _, _, value in matched) or (
        voices[0] and voices[1] and any(len(c["frets"]) >= 3 for c in columns)
    ):
        for voice in voices:
            for stem in voice.values():
                if _double_flag(clean, stem, gap) or _short_beam(clean, stem, gap):
                    stem.duration = 0.25

    # Stems can be inverted when the bass line is the up-stem voice.
    for i in set(voices[0]) & set(rests[0]):
        if i not in voices[1] and voices[0][i].head - top > gap * 4 and voices[0][i].tip > top:
            rests[1][i] = rests[0].pop(i)
    for v, r in zip(voices, rests):
        for i in v:
            r.pop(i, None)
    if all(voices):
        for i in voices[1].keys() - voices[0].keys():
            if i not in rests[0] and offset_rest(clean, top, gap, xs[i]):
                rests[0][i] = 1.0
        for i, value in rests[0].items():
            if (
                value == 0.5
                and i in voices[1]
                and any(1.13 * gap < x - xs[i] < 2.1 * gap and abs(y - top) < 1.08 * gap for x, y in dots)
            ):
                rests[0][i] = 0.75
            if (
                value == 1
                and i in voices[1]
                and any(0.65 * gap < x - xs[i] < 1.56 * gap and abs(y - top) < 1.2 * gap for x, y in dots)
            ):
                rests[0][i] = 1.5
    # Two lobes and a descending tail may touch the following bass
    # notehead. They belong to a sixteenth rest in the opposite voice.
    for i, s in voices[1].items():
        if i in voices[0] or not 4.1 * gap < s.head - top < 4.9 * gap:
            continue
        x = round(xs[i])
        crop = clean[
            top + round(gap * 0.9) : top + round(gap * 3.8),
            max(0, x - round(0.8 * gap)) : x + round(0.8 * gap) + 1,
        ]
        wide = spans(crop.sum(1) > 0.47 * gap)
        if len(wide) == 2:
            (a, b), (u, v) = wide
            if (
                all(0.26 * gap < length < 0.74 * gap for length in (b - a, v - u))
                and 0.78 * gap < u - a < 1.2 * gap
                and len(crop) - v > 0.48 * gap
                and crop[a:].any(1).all()
                and crop[v:].sum(1).max() < 0.38 * gap
            ):
                rests[0][i] = 0.25
    # A quarter rest may touch the bottom note of a chord. Require a
    # narrow, tapering tail (not a straight stem) below the lowest head.
    for i, s in voices[0].items():
        if i in voices[1] or i in rests[1]:
            continue
        x = round(xs[i])
        r = round(0.53 * gap)
        area = clean[s.head + round(0.6 * gap) : s.head + round(4 * gap), x - r : x + r + 1]
        if not area.size:
            continue
        for a, b in spans(area.any(1)):
            if a > 0.26 * gap or not 2.25 * gap < b - a < 3.37 * gap:
                continue
            stroke = area[a:b]
            if (
                0.18 < stroke.mean() < 0.55
                and np.max(stroke.mean(0)) < 0.86
                and stroke.any(0).sum() > 0.63 * gap
            ):
                rests[1][i] = 1.0
    return voices, rests, clean, xs, top


def _tied(clean, a, b, gap):
    """Only a continuation on the same staff position can consume a tied head."""
    if abs(a.head - b.head) > 0.37 * gap or b.x - a.x > gap * 9:
        return False
    start = round(a.x + (a.direction * 0.54 + 0.76) * gap)
    end = round(b.x + (b.direction * 0.54 - 0.76) * gap)
    if end - start < 0.48 * gap:
        return False
    y = round((a.head + b.head) / 2)
    for d in (-1, 1):
        yy = y + d * np.arange(round(0.26 * gap), round(1.68 * gap))
        if min(yy) < 0 or max(yy) >= len(clean):
            continue
        band = clean[yy, start:end]
        # A straight ledger line cannot connect two tied heads.
        band = band[band.mean(1) < 0.98]
        if band.size and band.any(0).mean() > 0.75 and band.sum(0).mean() < 0.45 * gap:
            return True
    return False


def merge_measure(parts, count, sizes, tied):
    """Use one clock per stem direction. Rests take time but cannot trigger TAB."""
    # 48 ticks accommodate both sixteenth subdivisions and thirds exactly.
    clocks = [0, 0]
    steps = []
    for i in range(count):
        now = min(clocks)
        attacks = 0
        for k, part in enumerate(parts):
            if (clocks[k] == now) != (i in part):
                return None
            if i in part:
                length = part[i]
                ticks = abs(length) * 48
                if not ticks or ticks != int(ticks):
                    return None
                clocks[k] += int(ticks)
                attacks += int(length > 0 and (k, i) not in tied)
        if not attacks or attacks > sizes[i]:
            return None
        steps.append((min(clocks) - now) / 48)
    return steps if clocks[0] == clocks[1] else None


def silent_intervals(voices, rests, pauses, columns, left, right):
    """Walk attack and silent columns on the two clocks, including staggered releases."""
    if not pauses or any(not any(left <= i < right for i in voice) for voice in voices):
        return None
    clocks = [0.0, 0.0]
    resting = [False, False]
    result = []
    for i in range(left, right + 1):
        for lengths in pauses.get(i, []):
            if not result:
                # No previous onset here to carry an anacrusis.
                return None
            now = min(clocks)
            for k, duration in enumerate(lengths):
                if (clocks[k] == now) != bool(duration):
                    return None
                if duration:
                    clocks[k] += duration
                    resting[k] = True
            step = min(clocks) - now
            if not all(resting):
                return None
            result[-1]["step"] += step
            result[-1]["rest"] = result[-1].get("rest", 0.0) + step
        if i == right:
            break
        now = min(clocks)
        attacks = 0
        for k, voice in enumerate(voices):
            stem = voice.get(i)
            pause = rests[k].get(i)
            if (clocks[k] == now) != bool(stem or pause):
                return None
            if stem or pause:
                resting[k] = not stem
                clocks[k] += stem.duration if stem else pause
                attacks += int(bool(stem))
        if not 0 < attacks <= len(columns[i]["frets"]):
            return None
        result.append({"step": min(clocks) - now})
    return result if clocks[0] == clocks[1] and clocks[0] in (2, 3, 4, 6) else None


def _silent_columns(matched, xs, start, end, gap):
    """An isolated centre rest covers both voices. Pair stacked rests by x."""
    events = []
    for (x, _, w, _), k, duration in sorted(matched, key=lambda m: m[0][0]):
        mid = x + w / 2
        if not start < mid < end or np.min(abs(xs - mid)) < gap * 0.76:
            continue
        if not events or mid - events[-1][0] > 0.36 * gap:
            events.append((mid, [None, None]))
        lengths = events[-1][1]
        for voice in (0, 1) if k is None else (k,):
            if lengths[voice] is not None:
                return None
            lengths[voice] = duration
    pauses = {}
    for x, lengths in events:
        pauses.setdefault(int(np.searchsorted(xs, x)), []).append(lengths)
    return pauses


def _trailing_silence(parts, count, sizes, tied):
    """Confirm the last offbeat against a continuous, independently measured bass."""
    for k, part in enumerate(parts):
        if not part or min(part) != 0 or max(part) > count - 2 or not any(t > 0 for t in part.values()):
            continue
        other = parts[1 - k]
        if not other or min(other) != 0 or max(other) != count - 1 or any(t <= 0 for t in other.values()):
            continue
        end = sum(other.values())
        if end not in (3, 4, 6) or end <= sum(map(abs, part.values())):
            continue
        # The shorter voice must finish at a known attack. Its silence
        # cannot change any timing in the other voice.
        cursor = 0.0
        for idx, length in sorted(other.items()):
            if (
                cursor == sum(map(abs, part.values()))
                and idx > max(part)
                and (idx < count - 1 or len(part) >= 2)
            ):
                proposal = parts.copy()
                proposal[k] = {**part, idx: cursor - end}
                return merge_measure(proposal, count, sizes, tied)
            cursor += length
    return None


def _round_head(clean, x, top, gap, upper):
    """A stemless whole head is wider than a half and inked on both sides."""
    radius = round(0.94 * gap)
    line = clean[:, round(x) - radius : round(x) + radius + 1]
    if line.shape[1] < 2 * radius or not radius:
        return False
    for offset in np.arange(-2 if upper else 2, 2.5 if upper else 8, 0.5):
        y = round(top + offset * gap)
        if y < gap or y + gap >= len(line):
            continue
        head = line[y - round(0.45 * gap) : y + round(0.45 * gap) + 1]
        i = round(0.26 * gap)
        middle = head[:, radius - i : radius + i + 1]
        sides = [
            head[:, radius - round(0.72 * gap) : radius - i],
            head[:, radius + i + 1 : radius + round(0.72 * gap) + 1],
        ]
        if (
            middle.mean() < 0.48
            and min(a.mean() for a in sides) > 0.41
            and min(a.any(1).mean() for a in sides) > 0.69
            and head.any(0).sum() > gap * 1.31
        ):
            return True
    return False


def _triplet(clean, first, last, gap):
    # A small 3 above the centre of the beam: two bowls open to the left.
    x = round((first.x + last.x) / 2)
    y = round((first.tip + last.tip) / 2)
    pad = round(1.45 * gap)
    start = max(0, y - round(gap * 3.05))
    sample = clean[start:y, x - pad : x + pad]
    if not sample.size:
        return False
    for u, v, w, h, a in cv2.connectedComponentsWithStats(sample)[2][1:]:
        if (
            0.47 * gap < w < 1.15 * gap
            and 0.9 * gap < h < 1.85 * gap
            and 0.2 < a / w / h < 0.65
            and abs(u + w / 2 - pad) < 0.87 * gap
            and v + h < len(sample)
        ):
            glyph = sample[v : v + h, u : u + w]
            if (
                glyph[: h // 3, -w // 2 :].mean() > 0.26
                and glyph[-h // 4 :, : w // 2].mean() > 0.18
                and glyph[h // 2 : 3 * h // 4, : w // 3].mean() < 0.21
            ):
                return True
    return False


def _shared_groups(voices, left, right, clean, gap):
    """A bass note with both up and down stems can start a beamed arpeggio."""
    high, low = voices
    starts = [i for i in range(left, right) if i in low]
    if len(starts) < 2 or starts[0] != left or not all(i in high for i in range(left, right)):
        return None
    steps = []
    for i, j in zip(starts, starts[1:] + [right]):
        if abs(high[i].head - low[i].head) > 0.48 * gap or j - i not in (2, 3, 4, 6, 8):
            return None
        group = [high[p] for p in range(i, j)]
        if not all(s.beams for s in group):
            return None
        length = sum(s.duration for s in group)
        if j - i == 3 and length == 1.5 * low[i].duration and _triplet(clean, group[0], group[-1], gap):
            steps.extend(s.duration * 2 / 3 for s in group)
        elif j - i not in (3, 6) and length == low[i].duration:
            steps.extend(s.duration for s in group)
        else:
            return None
    return steps


def _closing_rest(voices, i, clean, top, gap, x):
    if not all(i in v and v[i].duration == 2 for v in voices):
        # In a stacked half chord the stem joins the opposite ends of
        # the chord. Detect at least three closed, aligned hollow heads.
        radius = round(1.5 * gap)
        chord = clean[:, round(x) - radius : round(x) + radius + 1]
        if not chord.size or any(i in v for v in voices) or chord.sum(0).max() < 4 * gap:
            return False
        _, _, boxes, centers = cv2.connectedComponentsWithStats(1 - chord, connectivity=4)
        holes = sum(
            1
            for (u, v, w, h, a), (cx, cy) in zip(boxes[1:], centers[1:])
            if u > 0
            and u + w < chord.shape[1]
            and abs(cx - radius) < 0.55 * gap
            and 0.46 * gap < w < 1.19 * gap
            and 0.30 * gap < h < 0.9 * gap
            and a > 0.2 * gap * gap
        )
        if holes < 3:
            return False
    start = round(x + gap * 1.4)
    area = clean[top : top + round(4 * gap), start:]
    if not area.size:
        return False
    for u, v, w, h, a in cv2.connectedComponentsWithStats(area)[2][1:]:
        if (
            0.75 * gap < w < 1.52 * gap
            and 0.27 * gap < h < 0.68 * gap
            and a > 0.84 * w * h
            and abs(v + h - 2 * gap) < 0.2 * gap
        ):
            return True
    return False


def _chord_ties(clean, prev, current, gap):
    """Stacked partial arcs in a chord are shorter than a single long tie."""
    if _long_arcs(clean, prev, current, gap) >= 2:
        return True
    if abs(prev.head - current.head) > 0.48 * gap or not 2.8 * gap < current.x - prev.x < 8 * gap:
        return False
    left = round(prev.x + 0.15 * gap)
    right = round(current.x - 0.98 * gap)
    low = round(max(current.head, prev.head) + gap * 0.56)
    top = max(0, low - round(4.8 * gap))
    if left >= right or low <= top:
        return False
    crop = clean[top:low, left:right]
    arcs = []
    for x, y, w, h, a in cv2.connectedComponentsWithStats(crop)[2].tolist()[1:]:
        if not (
            gap * 0.82 < w < gap * 3 and 0.19 * gap < h < 0.74 * gap and 0.16 < a / w / h < 0.69 and y > 0
        ):
            continue
        glyph = crop[y : y + h, x : x + w]
        if (
            glyph.any(0).all()
            and glyph[: h // 2, w // 3 : 2 * w // 3].any()
            and glyph[h // 2 :, : w // 4].any()
        ):
            arcs.append((x + w / 2, y + h / 2))
    return any(abs(x - u) < 0.52 * gap and abs(y - v) > 0.68 * gap for x, y in arcs for u, v in arcs)


def _long_arcs(clean, a, b, gap):
    """Count separate thin curves crossing the same pair of chord stems."""
    if (
        a.direction != -1
        or b.direction != -1
        or abs(a.head - b.head) > 0.45 * gap
        or not 6.5 * gap < b.x - a.x < 12 * gap
    ):
        return 0
    start, end = round(a.x + 0.3 * gap), round(b.x - 1.5 * gap)
    lo = max(0, round(b.head - 4.6 * gap))
    patch = clean[lo : round(b.head + 1.6 * gap), start:end]
    heights = []
    for u, z in spans(patch.mean(1) > 0.16):
        strip = patch[u:z]
        if not (
            0.14 * gap < z - u < 0.76 * gap
            and strip.any(0).mean() >= 0.62
            and strip.sum(0).mean() < 0.36 * gap
        ):
            continue
        # Curvature must span the centre and both edges. A staff line
        # left behind by thresholding is not a tie.
        h, w = strip.shape
        ys, xs = np.nonzero(strip)
        left = ys[xs < 0.25 * w]
        right = ys[xs >= 0.75 * w]
        mid = ys[(xs >= 0.36 * w) & (xs < 0.64 * w)]
        if not len(left) or not len(right) or not len(mid):
            continue
        if (left.mean() - mid.mean()) * (right.mean() - mid.mean()) > (gap * 0.06) ** 2:
            if not heights or u - heights[-1] > gap * 0.6:
                heights.append(u)
    return len(heights)


def _tied_beam(clean, a, b, gap):
    """An intermediate tied eighth may be omitted from TAB but printed on the staff."""
    if (
        a.direction != -1
        or a.duration != 0.5
        or b.duration != 1
        or a.beams
        or b.beams
        or abs(a.tip - b.tip) > 0.35 * gap
        or abs(a.head - b.head) > 0.44 * gap
        or not 5 * gap < b.x - a.x < 15 * gap
    ):
        return False
    x0, x1 = round(a.x + 2 * gap), round(b.x - 1.9 * gap)
    top = max(0, b.tip)
    area = clean[top : round(b.head - 0.5 * gap), x0:x1]
    if len(area) < gap * 2:
        return False
    for x, z in spans(area.mean(0) > 0.88):
        if z - x > 0.32 * gap:
            continue
        shaft = Stem(round(x0 + (x + z - 1) / 2), b.tip, b.head, -1)
        if (
            _links(clean, shaft, b, gap) == 1
            and _links(clean, a, shaft, gap) == 0
            and (_chord_ties(clean, a, shaft, gap) or _tied(clean, a, shaft, gap))
        ):
            return True
    return False


def _measure(voices, rests, clean, gap, columns, left, right, xs, top, between=None):
    count = right - left
    sizes = [len(c["frets"]) for c in columns[left:right]]
    parts = []
    tied = set()
    # Some editions draw opposing stems on the same head. Count it once.
    for i in range(left, right):
        if i in voices[0] and i in voices[1] and sizes[i - left] == 1:
            up, down = (v[i] for v in voices)
            if abs(up.head - down.head) < gap * 0.44 and (
                (up.beams and (not down.beams or up.beams > down.beams))
                or (up.duration == down.duration == 1 and abs(up.tip - down.tip) > gap * 3.8)
            ):
                tied.add((1, i - left))
            elif i == left and down.duration >= 2 and columns[i]["frets"][0][0] < 4:
                # A sustained bass can cross several treble attacks before
                # appearing again at the start of the next bar.
                prev = max((j for j in voices[1] if j < i), default=None)
                if prev is not None and sustained_bass(clean, xs, gap, voices[1], prev, i):
                    tied.add((1, 0))
    for k, (voice, pauses) in enumerate(zip(voices, rests)):
        part = {}
        for i in range(left, right):
            if i in voice:
                stem = voice[i]
                part[i - left] = stem.duration
                if all(voices) and (_short_beam(clean, stem, gap) or _double_flag(clean, stem, gap)):
                    part[i - left] = 0.25
                if (
                    i > left
                    and i - 1 in voice
                    and min(sizes[i - left - 1 : i - left + 1]) >= 2
                    and _tied_beam(clean, voice[i - 1], voice[i], gap)
                ):
                    part[i - left - 1], part[i - left] = 1.0, 0.5
                if (
                    sizes[i - left] == 1
                    and i in voices[1 - k]
                    and i - 1 in voice
                    and (
                        (
                            _tied(clean, voice[i - 1], voice[i], gap)
                            and (
                                i > left
                                or (
                                    k == 0
                                    and len(columns[i - 1]["frets"]) >= 2
                                    and chord_curves(
                                        clean[
                                            :, round(voice[i - 1].x + 0.22 * gap) : round(stem.x - 1.30 * gap)
                                        ],
                                        gap,
                                    )
                                    >= 1
                                )
                            )
                        )
                        or continuation(clean, voice[i - 1], voice[i], gap)
                        or _long_arcs(clean, voice[i - 1], voice[i], gap) == 1
                        or (
                            len(columns[i - 1]["frets"]) >= 2
                            and _chord_ties(clean, voice[i - 1], voice[i], gap)
                        )
                    )
                ):
                    tied.add((k, i - left))
                    # A flag's detached tip may resemble a dot above a tied
                    # eighth. Correct only when it follows the curve of the flag.
                    if k == 0 and not stem.beams and stem.duration == 0.75 and stem.direction < 0:
                        patch = clean[
                            max(0, stem.head - round(1.52 * gap)) : stem.head,
                            stem.x + round(0.6 * gap) : stem.x + round(1.22 * gap),
                        ]
                        if (
                            patch.size
                            and patch[: len(patch) // 2].any(1).mean() > 0.6
                            and patch[len(patch) // 2 :].any(1).mean() > 0.43
                        ):
                            part[i - left] = 0.5
            elif i in pauses:
                part[i - left] = -pauses[i]
        parts.append(part)
    if count < 2 or count > 48:
        return None
    # A whole note in a separate voice does not need a stem.
    for k, part in enumerate(parts):
        if (
            not any(value > 0 for value in part.values())
            and len(parts[1 - k]) == count
            and (sizes[0] > 1 or parts[1 - k][0] < 0)
            and any(
                _round_head(clean, xs[left] + offset * gap, top, gap, k == 0) for offset in (0, -0.24, 0.24)
            )
        ):
            parts[k] = {0: 4.0}
    if not parts[0] and len(parts[1]) == count or not parts[1] and len(parts[0]) == count:
        other = 0 if not parts[0] else 1
        if (
            sizes[0] > 1
            and sum(parts[1 - other].values()) == 4.0
            and any(_round_head(clean, xs[left] + d * gap, top, gap, other == 1) for d in (0, -0.24, 0.24))
        ):
            parts[other] = {0: 4.0}
    # A continuous bass can also determine every onset when all treble
    # attacks coincide with it and never overrun the next treble entry.
    upper, bass = parts
    if repeated_triplets(voices, rests, left, right, sizes, clean, gap, _links):
        return [1 / 3] * count
    if upper and len(bass) == count:
        lower = lower_triplets(clean, gap, bass, voices[1], left, count, _links)
        if lower:
            candidate = merge_measure([upper, lower], count, sizes, tied)
            if candidate and sum(round(t * 48) for t in candidate) in (96, 144, 192, 288):
                return candidate
            return None
    if (
        len(bass) == count
        and all(t > 0 for t in bass.values())
        and sum(bass.values()) in (3, 4, 6)
        and upper
        and all(t > 0 for t in upper.values())
        and not tied
        and all((j in upper) == (size > 1) for j, size in enumerate(sizes))
        and not (
            count >= 6
            and sum(bass.values()) > sum(upper.values())
            and all(t == 0.5 for t in bass.values())
            and all(j % 3 == 0 and t == 1 for j, t in upper.items())
        )
        and all(
            upper[j] <= sum(bass[p] for p in range(j, z)) for j, z in zip(upper, list(upper)[1:] + [count])
        )
    ):
        return list(bass.values())
    shared = _shared_groups(voices, left, right, clean, gap)
    if shared:
        return shared
    result = merge_measure(parts, count, sizes, tied)
    if not result and upper and bass:
        # The white gap between two filled heads on a common bass shaft
        # can mimic a half note. Require two separate, solid vertical runs.
        for p in list(bass):
            i = left + p
            if bass[p] != 2 or sizes[p] < 2 or i in voices[0] or i not in voices[1]:
                continue
            stem = voices[1][i]
            x = round(stem.x + 0.6 * gap)
            r = round(gap * 0.32)
            area = clean[max(0, stem.head - r) : stem.head + round(2.1 * gap), x - r : x + r + 1]
            if area.size and sum(b - a > gap * 0.52 for a, b in spans(area.mean(1) > 0.69)) >= 2:
                bass[p] = 1.0
        lower = lower_triplets(clean, gap, bass, voices[1], left, count, _links)
        if lower:
            result = merge_measure([upper, lower], count, sizes, tied)
    if not result:
        # Both voices may share the shaft on a chord, then split when
        # only its upper heads are tied. Require two actual arcs.
        for p in sorted(bass):
            i = left + p
            if not (
                p
                and p - 1 not in bass
                and i in voices[0]
                and i - 1 in voices[0]
                and sizes[p - 1] >= 3
                and sizes[p] == 1
                and upper[p - 1] == 1
                and bass[p] == 1
            ):
                continue
            prev, current = voices[0][i - 1], voices[0][i]
            if not 0.68 * gap < prev.head - current.head < 1.35 * gap:
                continue
            end = replace(prev, head=current.head)
            if continuation(clean, end, current, gap) and _chord_ties(clean, end, current, gap):
                bass[p - 1] = 1.0
                tied.add((0, p))
        result = merge_measure(parts, count, sizes, tied)
    if not result and len(bass) >= 2 and len(upper) >= 3:
        # Some editions notate inner bass notes with upward stems. A note
        # printed below a still-sounding dotted melody may belong to the bass.
        proposed, low = dict(upper), dict(bass)
        for p in sorted(upper):
            i = left + p
            if (
                p
                and p not in low
                and sizes[p] == 1
                and columns[i]["frets"][0][0] >= 4
                and proposed.get(p - 1, 0) > 1
                and upper[p] == 1
                and i - 1 in voices[0]
                and voices[0][i].head - voices[0][i - 1].head > gap * 0.94
            ):
                low[p] = proposed.pop(p)
        if len(low) > len(bass):
            result = merge_measure([proposed, low], count, sizes, tied)
    if not result and between and len(bass) >= 2:
        # A lone rest printed between two attacks extends the interval on
        # the corresponding clock only when the bass spans it uninterrupted.
        adjusted = dict(upper)
        for index, rest in between.items():
            i = index - left
            if 0 < i < count and adjusted.get(i - 1, 0) > 0 and i in upper and i not in bass:
                adjusted[i - 1] += rest
        if adjusted != upper:
            result = merge_measure([adjusted, bass], count, sizes, tied)
    if not result:
        scaled = scale_tuplets(parts, voices, clean, gap, left, count, _triplet)
        if scaled:
            result = merge_measure(scaled, count, sizes, tied)
    if not result:
        result = _trailing_silence(parts, count, sizes, tied)
    if result and sum(round(step * 48) for step in result) in (96, 144, 192, 288):
        return result
    return None


def shared_bars(ink, staff, tab, first=None):
    """Require the same vertical separators in both notations."""
    bands, gap = staff
    strings, _ = tab
    staff_lines = ink[bands[0][0] : bands[-1][1]].mean(0)
    tabs = spans(ink[strings[0][0] : strings[-1][1]].mean(0) > 0.87)
    pad = max(1, round(gap * 0.22))
    bars = []
    for x, z in tabs:
        if z - x > gap * 1.25:
            return None
        if staff_lines[max(0, x - pad) : z + pad].max() < 0.84:
            if bars and first is not None and z < first and tab_clef(ink, tab, bars[0], x, z):
                continue
            # Differently spaced double bars need a common wide component.
            if z - x < 0.18 * gap and any(
                0.38 * gap < v - u < gap
                and min(abs(x - v), abs(u - z)) < 0.63 * gap
                and staff_lines[u:v].max() > 0.9
                for u, v in tabs
            ):
                continue
            return None
        bars.append((x + z - 1) / 2)
    return bars if len(bars) >= 2 else None


def dotted_pairs(ink, staff, tab, columns):
    """A short secondary beam followed by a vertical stack of augmentation dots."""
    if len(columns) < 2 or not shared_bars(ink, staff, tab, columns[0]["x"] * ink.shape[1]):
        return set()
    gap = staff[1]
    voices, _, clean, xs, top = scan(ink, staff, tab, columns)
    if voices[1] or len(voices[0]) != len(columns):
        return set()
    dots, _ = _marks(clean, xs, gap, top)
    marked = set()
    for j, s in sorted(voices[0].items()):
        if j + 1 >= len(columns) or len(columns[j + 1]["frets"]) < 2 or not _short_beam(clean, s, gap):
            continue
        end = voices[0][j + 1]
        if end.beams != 1 or _links(clean, s, end, gap) != 1:
            continue
        near = [
            (u, v) for u, v in dots if 1.45 * gap < u - end.x < 2.42 * gap and top - gap < v < top + 8 * gap
        ]
        if any(abs(x - u) < 0.2 * gap and abs(y - v) > 0.75 * gap for x, y in near for u, v in near):
            marked.add(j)
    return marked


def _closing_sequence(clean, top, gap, x, end):
    """Read an isolated quarter rest, optionally followed by a half rest."""
    start = round(x + 1.36 * gap)
    strip = clean[:, start : round(end - 0.45 * gap)]
    if strip.shape[1] < gap:
        return None
    marks = []
    for u, y, w, h, a in cv2.connectedComponentsWithStats(strip)[2].tolist()[1:]:
        if not 0.66 * gap < w < 1.53 * gap:
            continue
        if (
            2.52 * gap < h < 3.4 * gap
            and 0.22 < a / w / h < 0.56
            and 1.68 * gap < y + h / 2 - top < 2.62 * gap
            and strip[y : y + h, u : u + w].mean(0).max() < 0.90
        ):
            marks.append((u, 1.0))
        elif 0.28 * gap < h < 0.61 * gap and a > 0.82 * w * h and abs(y + h - top - 2 * gap) < gap * 0.24:
            marks.append((u, 2.0))
    return [value for _, value in sorted(marks)]


def common_rhythm(image, staff, tab, columns):
    """A single rhythm may change stem directions within one measure."""
    gap = staff[1]
    if gap < 6 or not columns or staff[0][0][0] < 1:
        return None
    ink = np.uint8(image < 165)
    xs = np.array([c["x"] * image.shape[1] for c in columns])
    bounds = shared_bars(ink, staff, tab, xs[0])
    if not bounds or bounds[0] >= xs[0] or bounds[-1] <= xs[-1]:
        return None
    pauses = staff_pauses(np.uint8(image < 135), staff)
    if len(pauses) < 2:
        return None
    voices, _, _, _, _ = scan(ink, staff, tab, columns)
    if set(voices[0]) & set(voices[1]) or sum(map(len, voices)) != len(columns):
        return None
    parts = {**voices[0], **voices[1]}
    values = [{"step": parts[i].duration} for i in range(len(columns))]
    for x, value in pauses:
        j = int(np.searchsorted(xs, x))
        if (
            not 0 < j < len(xs)
            or min(x - xs[j - 1], xs[j] - x) < gap * 1.05
            or any(xs[j - 1] < u < xs[j] for u in bounds)
        ):
            return None
        if "rest" in values[j - 1] or not parts[j - 1].beams:
            return None
        values[j - 1]["rest"] = value
        values[j - 1]["step"] += value
    bars = sorted(set(int(np.searchsorted(xs, x)) for x in bounds))
    totals = [sum(t["step"] for t in values[a:b]) for a, b in zip(bars, bars[1:])]
    if len(totals) < 2 or len(set(totals)) != 1 or totals[0] not in (3.0, 4.0):
        return None
    return values


def _beamed_row(voices, columns, bars, clean, top, gap, xs, end):
    # One repeating rhythm across the whole paired system. A final short
    # measure must have a printed rest, independently confirming the meter.
    if len(bars) < 3:
        return None
    for k, part in enumerate(voices):
        if (
            voices[1 - k]
            or len(part) != len(columns)
            or not all(s.beams == 1 and s.duration == 0.5 for s in part.values())
        ):
            continue
        meter = bars[1] * 0.5
        if meter not in (3, 4) or any((b - a) * 0.5 != meter for a, b in zip(bars, bars[1:-1])):
            continue
        # Six beamed attacks may be two explicitly marked triplets. A
        # partial marking is ambiguous without an independent clock.
        marked = []
        for a, b in zip(bars, bars[1:]):
            for i in range(a, b - 2):
                if (i > a and _links(clean, part[i - 1], part[i], gap)) or (
                    i + 3 < b and _links(clean, part[i + 2], part[i + 3], gap)
                ):
                    continue
                if not all(_links(clean, part[j], part[j + 1], gap) == 1 for j in (i, i + 1)):
                    continue
                if (
                    _triplet(clean, part[i], part[i + 2], gap)
                    if not k
                    else lower_triplets(clean, gap, dict.fromkeys(range(3), 0.5), part, i, 3, _links)
                ):
                    marked.append(i)
        if marked:
            if len(marked) * 3 != len(columns) or any(b - a != 6 for a, b in zip(bars, bars[1:])):
                return {}
            return {(a, b): [{"step": 1 / 3} for _ in range(6)] for a, b in zip(bars, bars[1:])}
        if (bars[-1] - bars[-2]) * 0.5 == meter:
            # Require a physical beam inside every bar.
            if all(
                any(_links(clean, part[j], part[j + 1], gap) == 1 for j in (i - 1, i) if a <= j < b - 1)
                for a, b in zip(bars, bars[1:])
                for i in range(a, b)
            ):
                return {
                    (a, b): [{"step": part[i].duration} for i in range(a, b)] for a, b in zip(bars, bars[1:])
                }
            continue
        if not any(len(c["frets"]) > 1 for c in columns):
            continue
        if (bars[-1] - bars[-2]) * 0.5 + 1 != meter or _closing_sequence(clean, top, gap, xs[-1], end) != [
            1.0
        ]:
            continue
        result = {(a, b): [{"step": 0.5} for _ in range(a, b)] for a, b in zip(bars, bars[1:])}
        result[bars[-2], bars[-1]][-1] = {"step": 1.5, "rest": 1.0}
        return result
    return None


def _beamed_pauses(beamed, matched, xs, separators, gap):
    """A single stem direction may encode both voices and a common pause."""
    if not matched:
        return beamed
    lengths = set()
    for (left, right), steps in beamed.items():
        start = max(x for x in separators if x < xs[left])
        end = min(x for x in separators if x > xs[right - 1])
        pauses = _silent_columns(matched, xs, start, end, gap)
        if pauses is None or left in pauses:
            return {}
        for i, group in pauses.items():
            if any(not up or up != down for up, down in group):
                return {}
            pause = sum(up for up, _ in group)
            event = steps[i - left - 1]
            if "rest" in event:
                if event["rest"] != pause:
                    return {}
            else:
                event["step"] += pause
                event["rest"] = pause
        lengths.add(sum(round(step["step"] * 48) for step in steps))
    return beamed if len(lengths) == 1 and lengths <= {96, 144, 192, 288} else {}


def _closing_bass(clean, top, gap, x, end, stem):
    """A whole rest above a played bass followed by quarter and half rests."""
    if stem.duration != 1 or stem.beams or stem.head < top + 4.5 * gap:
        return False
    strip = clean[:, round(x + 1.3 * gap) : round(end - 0.45 * gap)]
    if strip.shape[1] < 5 * gap:
        return False
    upper, quarter, half = [], [], []
    for u, y, w, h, area in cv2.connectedComponentsWithStats(strip)[2].tolist()[1:]:
        if not 0.65 * gap < w < 1.65 * gap:
            continue
        density = area / w / h
        if 0.26 * gap < h < 0.73 * gap and density > 0.81:
            if abs(y - top - gap) < 0.35 * gap:
                upper.append(u + w / 2)
            elif abs(y + h - stem.head) < 0.84 * gap:
                half.append(u + w / 2)
        elif (
            2.5 * gap < h < 3.5 * gap
            and abs(y + h / 2 - stem.head) < 0.88 * gap
            and 0.22 < density < 0.54
            and strip[y : y + h, u : u + w].mean(0).max() < 0.92
        ):
            quarter.append(u + w / 2)
    return len(upper) == len(quarter) == len(half) == 1 and quarter[0] < upper[0] < half[0]


def intervals(ink, staff, tab, columns):
    """Use aligned TAB bars only. Keep ambiguous measures blank."""
    bands, gap = staff
    strings, spacing = tab
    if (
        len(columns) < 2
        or not 6 <= gap <= 120
        or not 0.72 < spacing / gap < 2.5
        or bands[0][0] < 1
        or strings[0][0] - bands[-1][1] < 2 * gap
    ):
        return {}
    xs = np.array([c["x"] * ink.shape[1] for c in columns])
    if xs[0] < 2 * gap or xs[-1] + gap >= ink.shape[1] or min(np.diff(xs)) < 1.23 * gap:
        return {}
    separators = shared_bars(ink, staff, tab, xs[0])
    if not separators or separators[0] >= xs[0] or separators[-1] <= xs[-1]:
        return {}
    boundaries = [int(np.searchsorted(xs, x)) for x in separators]
    bars = sorted(set(boundaries))
    matched = paired_rests(ink, staff, tab)
    for a, b, start, end in zip(boundaries, boundaries[1:], separators, separators[1:]):
        if (
            a == b
            and end - start > 3 * gap
            and any(start < x + w / 2 < end for (x, _, w, _), _, _ in matched)
        ):
            # The attack-only representation has no slot for a separate
            # empty bar. Do not silently contract time across this rest.
            return {}
    voices, rests, clean, xs, top = scan(ink, staff, tab, columns, matched)
    between = interior_rests(clean, top, gap, xs, voices) if all(voices) else {}
    endbar = min(x for x in separators if x > xs[-1])
    beamed = _beamed_row(voices, columns, bars, clean, top, gap, xs, endbar)
    if beamed is not None:
        return _beamed_pauses(beamed, matched, xs, separators, gap)
    result = {}
    for left, right in zip(bars, bars[1:]):
        if (
            right == len(columns)
            and right - left == 1
            and left > 0
            and len(columns[left]["frets"]) == 1
            and left in voices[1]
            and left not in voices[0]
            and any(
                b == left and sum(round(item["step"] * 48) for item in seq) == 192
                for (_, b), seq in result.items()
            )
            and _closing_bass(clean, top, gap, xs[left], endbar, voices[1][left])
        ):
            result[left, right] = [{"step": 4.0, "rest": 3.0}]
            continue
        if (
            right == len(columns)
            and right - left == 1
            and left > 0
            and len(columns[left]["frets"]) > 1
            and sum(left in part for part in voices) == 1
            and all(part[left].duration == 1 for part in voices if left in part)
            and _closing_sequence(clean, top, gap, xs[left], endbar) == [1.0, 2.0]
        ):
            result[left, right] = [{"step": 4.0, "rest": 3.0}]
            continue
        if matched:
            start = max(x for x in separators if x < xs[left])
            end = min(x for x in separators if x > xs[right - 1])
            pauses = _silent_columns(matched, xs, start, end, gap)
            if pauses is None:
                continue
            if pauses:
                full = silent_intervals(voices, rests, pauses, columns, left, right)
                if full:
                    result[left, right] = full
                continue
        if (
            right - left == 1
            and left > 0
            and len(columns[left]["frets"]) >= 2
            and all(left in v and v[left].duration == 3.0 for v in voices)
            and any(b == left and sum(r["step"] for r in items) == 3.0 for (a, b), items in result.items())
        ):
            result[left, right] = [{"step": 3.0}]
            continue
        if (
            right == len(columns)
            and left == right - 1
            and left > 0
            and (
                (left not in voices[0] and left not in voices[1] and len(columns[left]["frets"]) == 1)
                or (
                    len(columns[left]["frets"]) >= 3
                    and all(
                        left not in voice
                        or (not voice[left].beams and abs(voice[left].head - voice[left].tip) < 3.5 * gap)
                        for voice in voices
                    )
                    and _round_head(clean, xs[left], top, gap, True)
                    and _round_head(clean, xs[left], top, gap, False)
                    and any(
                        b == left and sum(round(s["step"] * 48) for s in seq) == 192
                        for (_, b), seq in result.items()
                    )
                )
            )
            and any(
                _round_head(clean, xs[left] + d * gap, top, gap, up)
                for d in (0, -0.20, 0.20, 0.48, -0.48)
                for up in (True, False)
            )
        ):
            result[left, right] = [{"step": 4.0}]
            continue
        if (
            right == len(columns)
            and left == right - 1
            and left > 0
            and _closing_rest(voices, left, clean, top, gap, xs[left])
        ):
            result[left, right] = [{"step": 4.0, "rest": 2.0}]
            continue
        steps = _measure(voices, rests, clean, gap, columns, left, right, xs, top, between)
        if steps and all(
            0 < v <= 16 and (v * 16 == int(v * 16) or v in (2 / 3, 1 / 3, 1 / 6, 1 / 12)) for v in steps
        ):
            result[left, right] = [{"step": v} for v in steps]
    return result


def merge_tied_columns(ink, staff, tab, columns):
    """Fold a stand-alone tied note only with matching TAB and staff arcs,
    matching durations, and exactly one stem for each printed note."""
    if not columns or any(
        len(c["frets"]) != 1 or "rhythm" not in c or "rest" in c["rhythm"] for c in columns
    ):
        return None
    ties = [j for j, c in enumerate(columns) if any(m["kind"] == "tie" for m in c.get("techniques", []))]
    if not ties or 0 in ties or any(j - 1 in ties for j in ties):
        return None
    voices, _, clean, _, _ = scan(ink, staff, tab, columns)
    heads = []
    for j, col in enumerate(columns):
        notes = [v[j] for v in voices if j in v]
        if len(notes) != 1 or notes[0].duration != col["rhythm"]["step"]:
            return None
        heads.append(notes[0])
    for j in ties:
        if (
            columns[j - 1]["frets"] != columns[j]["frets"]
            or len(columns[j]["techniques"]) != 1
            or not _tied(clean, heads[j - 1], heads[j], staff[1])
        ):
            return None
    result = list(columns)
    for j in reversed(ties):
        start = result[j - 1]
        step = start["rhythm"]["step"] + result[j]["rhythm"]["step"]
        if step > 16:
            return None
        result[j - 1] = dict(start, rhythm={"step": step})
        del result[j]
    return result


def _tab_arc(ink, tab, x0, x1, string):
    """Require a curved stroke with two shoulders. Ignore bars crossing it."""
    bands, gap = tab
    lo, hi = bands[string - 1]
    y = (lo + hi - 1) / 2
    a, b = round(x0 + 0.48 * gap), round(x1 - 0.48 * gap)
    if a < 0 or b > ink.shape[1] or not 0.79 * gap < b - a < 7 * gap:
        return False
    for direction in (-1, 1):
        yr = np.rint(y + direction * np.arange(0.13 * gap, 1.33 * gap)).astype(int)
        yr = yr[(yr >= 0) & (yr < len(ink))]
        if len(yr) < 0.42 * gap:
            continue
        band = ink[yr, a:b]  # Advanced indexing leaves the input unchanged.
        band[band.mean(1) > 0.97] = 0
        mask = (band.sum(0) > 0) & (band.sum(0) <= gap * 0.28)
        if mask.mean() < 0.77:
            continue
        profile = np.argmax(band, axis=0).astype(float)
        profile[~mask] = np.nan
        p = len(mask) // 5
        if p < 2:
            continue
        ends = [profile[:p], profile[-p:]]
        if all(np.isfinite(side).mean() > 0.48 for side in ends):
            if np.nanmedian(profile[p:-p]) - max(np.nanmedian(side) for side in ends) > 0.068 * gap:
                return True
    return False


def _upper_arc(clean, prev, current, gap, boundary):
    """A curved stroke above two beamed, same-level upper notes spans the bar."""
    if (
        prev.direction != -1
        or current.direction != -1
        or not prev.beams
        or not current.beams
        or abs(prev.head - current.head) > 0.25 * gap
        or not 3.7 * gap < current.x - prev.x < 8 * gap
    ):
        return False
    start, end = round(prev.x + 0.32 * gap), round(current.x - 1.37 * gap)
    if not start + 0.65 * gap < boundary < end - 0.65 * gap:
        return False
    band = clean[max(0, round(prev.head - 2.35 * gap)) : round(prev.head - 0.69 * gap), start:end]
    if band.shape[0] < gap:
        return False
    keep = (band.sum(0) > 0) & (band.sum(0) < 0.39 * gap)
    if keep.mean() < 0.76:
        return False
    curve = np.argmax(band, axis=0).astype(float)
    curve[~keep] = np.nan
    p = len(curve) // 4
    mid = curve[p:-p]
    if not np.isfinite(mid).any():
        return False
    return all(
        np.isfinite(side).mean() > 0.48 and np.nanmedian(side) - np.nanmedian(mid) > 0.16 * gap
        for side in (curve[:p], curve[-p:])
    )


def tied_strings(ink, staff, tab, row):
    """Same-string continuations in chords with an independent new attack."""
    if len(row) < 2 or staff[1] < 6 or staff[0][0][0] < 1:
        return set()
    bars = shared_bars(ink, staff, tab, row[0]["x"] * ink.shape[1])
    if not bars:
        return set()
    arcs = []
    staff_only = {}
    for i in range(1, len(row)):
        pairs = row[i]["frets"]
        held = [(s, f) for s, f in pairs if f >= 0 and [s, f] in row[i - 1]["frets"]]
        if not held or len(pairs) < 2:
            continue
        x0, x1 = [c["x"] * ink.shape[1] for c in row[i - 1 : i + 1]]
        candidates = [s for s, _ in held if _tab_arc(ink, tab, x0, x1, s)]
        if (
            not candidates
            and len(held) == 1
            and len(pairs) == 2
            and len(row[i - 1]["frets"]) == 1
            and held[0][0] == min(s for s, _ in pairs)
            and not row[i].get("techniques")
            and not row[i - 1].get("techniques")
            and "rhythm" in row[i]
            and "rhythm" in row[i - 1]
        ):
            bounds = [x for x in bars if x0 < x < x1]
            if len(bounds) == 1:
                staff_only[i] = bounds[0]
                candidates = [held[0][0]]
        if len(candidates) != 1:
            continue
        string = candidates[0]
        strings = [s for s, _ in pairs]
        if string not in (min(strings), max(strings)):
            continue
        if any(m["string"] == string and m["kind"] != "tie" for m in row[i].get("techniques", [])):
            continue
        if not bars[0] < x0 < x1 < bars[-1]:
            continue
        if sum(x0 < x < x1 for x in bars) > 1:
            continue
        arcs.append((i, string))
    if not arcs:
        return set()
    voices, _, clean, _, _ = scan(ink, staff, tab, row)
    found = set()
    for i, string in arcs:
        if not all(i in voice for voice in voices):
            continue
        for k, voice in enumerate(voices):
            if i in staff_only:
                if (
                    k == 0
                    and i - 1 in voice
                    and i - 1 not in voices[1]
                    and voice[i].head + staff[1] < voices[1][i].head
                    and _upper_arc(clean, voice[i - 1], voice[i], staff[1], staff_only[i])
                ):
                    found.add((i, string))
                continue
            if i - 1 not in voice or not _tied(clean, voice[i - 1], voice[i], staff[1]):
                continue
            # Bass and melody may share a stem direction. Match by register.
            if (voice[i].head < voices[1 - k][i].head) == (
                string == min(s for s, _ in row[i]["frets"])
            ) and abs(voice[i].head - voices[1 - k][i].head) > 0.55 * staff[1]:
                found.add((i, string))
    return found


def _shared_stem_arc(clean, prev, current, gap):
    """A chord's top tie may lie far above the shared stem's lowest head."""
    if not (
        prev.direction == current.direction == -1
        and prev.beams == current.beams == 1
        and 5 * gap < current.x - prev.x < 13 * gap
    ):
        return False
    x0, x1 = round(prev.x + 0.44 * gap), round(current.x - 1.63 * gap)
    crop = clean[max(0, max(prev.tip, current.tip) + round(gap)) : min(prev.head, current.head), x0:x1]
    for u, z in spans(crop.mean(1) > 0.18):
        lo = max(0, u - round(0.18 * gap))
        band = crop[lo : z + round(0.55 * gap)]
        if not (
            0.1 * gap <= z - u < 0.45 * gap and band.any(0).mean() > 0.8 and band.sum(0).mean() < 0.43 * gap
        ):
            continue
        y, x = np.nonzero(band)
        w = band.shape[1]
        edges = [y[x < 0.18 * w], y[x > 0.82 * w]]
        mid = y[(x > 0.35 * w) & (x < 0.65 * w)]
        if len(mid) and all(len(edge) and np.median(edge) > np.median(mid) + 0.1 * gap for edge in edges):
            return True
    return False


def check_continuations(ink, staff, tab, columns, held):
    """A parenthesized digit can be a ghost note, not necessarily a tie."""
    bars = shared_bars(ink, staff, tab, columns[0]["x"] * ink.shape[1] if columns else None)
    if not bars or not columns or len(held) > len(columns) or staff[0][0][0] < 1 or staff[1] < 6:
        return False
    voices, _, clean, xs, _ = scan(ink, staff, tab, columns)
    used = {}
    stemless = set()
    for x, string, digit in held:
        i = int(np.argmin(abs(xs - x)))
        prev = next(
            (j for j in range(i - 1, -1, -1) if any(s == string for s, _ in columns[j]["frets"])), None
        )
        if (
            prev is not None
            and prev < i - 1
            and string >= 4
            and [string, digit] in columns[prev]["frets"]
            and abs(xs[i] - x) <= tab[1] * 0.4
            and string not in used.get(i, set())
            and all(s < string for c in columns[prev + 1 : i + 1] for s, _ in c["frets"])
            and sum(xs[prev] < u < xs[i] for u in bars) == 1
            and sustained_bass(clean, xs, staff[1], voices[1], prev, i)
        ):
            used.setdefault(i, set()).add(string)
            continue
        if (
            string in used.get(i, set())
            or not i
            or abs(xs[i] - x) > tab[1] * 0.4
            or [string, digit] not in columns[i - 1]["frets"]
            or any(pair[0] == string for pair in columns[i]["frets"])
            or not any(xs[i - 1] < u < xs[i] for u in bars)
        ):
            return False
        if not any(
            i in v
            and i - 1 in v
            and (
                _tied(clean, v[i - 1], v[i], staff[1])
                or _long_arcs(clean, v[i - 1], v[i], staff[1]) >= 2
                or (string == 1 and _shared_stem_arc(clean, v[i - 1], v[i], staff[1]))
            )
            for v in voices
        ):
            stemless.add(i)
        used.setdefault(i, set()).add(string)
    for i, strings in used.items():
        if i in stemless:
            gap = staff[1]
            a, b = round(xs[i - 1] + gap), round(xs[i] - gap)
            if len(strings) < 2 or b - a < 7 * gap or chord_curves(clean[:, a:b], gap) < len(strings):
                return False
            continue
        if len(strings) == 1:
            continue
        # A tied chord must show separate, thin arcs crossing the space
        # between the two columns. The bar line itself is not an arc.
        gap = staff[1]
        start, end = round(xs[i - 1] + gap), round(xs[i] - gap)
        if end - start < 2 * gap:
            return False
        sample = clean[:, start:end]
        traces = 0
        for low, high in spans(sample.mean(1) > 0.17):
            strip = sample[low:high]
            if high - low < gap and strip.any(0).mean() > 0.62 and strip.sum(0).mean() < 0.42 * gap:
                traces += 1
        if traces < len(strings):
            return False
    return True
