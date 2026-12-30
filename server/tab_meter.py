"""Local evidence for independent voices in a shared printed measure."""

import cv2
import numpy as np


def repeated_triplets(voices, rests, left, right, sizes, clean, gap, links):
    """Infer omitted figures only from two incompatible, complete clocks.

    Three isolated beamed eighths must coincide with each printed quarter
    (or quarter rest) in the other voice, across the whole measure.
    A dotted quarter denotes compound meter and never qualifies.
    """
    count = right - left
    if count not in (9, 12):
        return False
    for k, fast in enumerate(voices):
        slow = voices[1 - k]
        if not all(j in fast and fast[j].duration == 0.5 and fast[j].beams == 1 for j in range(left, right)):
            continue
        confirmed = 0
        for j in range(left, right):
            first = (j - left) % 3 == 0
            if j > left and links(clean, fast[j - 1], fast[j], gap) != int(not first):
                break
            if j in slow:
                if not first or slow[j].duration != 1 or slow[j].beams:
                    break
                if sizes[j - left] == 1 and abs(fast[j].head - slow[j].head) > 0.48 * gap:
                    break
                confirmed += 1
            elif first != (j in rests[1 - k]) or first and rests[1 - k][j] != 1:
                break
        else:
            if confirmed >= 2:
                return True
    return False


def lower_triplets(clean, gap, bass, voice, left, count, links):
    """Read a small upright 3 below an isolated group of three down-stems."""
    scaled = dict(bass)
    for i in range(count - 2):
        if any(scaled.get(j) != 0.5 for j in range(i, i + 3)):
            continue
        if any(left + j not in voice for j in range(i, i + 3)):
            continue
        group = [voice[left + j] for j in range(i, i + 3)]
        if any(s.direction != 1 or s.beams != 1 for s in group):
            continue
        a, b, c = group
        if links(clean, a, b, gap) != 1 or links(clean, b, c, gap) != 1:
            continue
        x = round((a.x + c.x) / 2)
        start = b.tip + 1
        pad = round(1.22 * gap)
        if x < pad or start >= len(clean):
            continue
        region = clean[start : start + round(2.26 * gap), x - pad : x + pad]
        for u, v, w, h, size in cv2.connectedComponentsWithStats(region)[2].tolist()[1:]:
            if not (
                0.51 * gap < w < 1.18 * gap
                and 0.94 * gap < h < 1.78 * gap
                and 0.15 < size / w / h < 0.57
                and abs(u + w / 2 - pad) < 0.55 * gap
                and v
                and v + h < len(region)
            ):
                continue
            glyph = region[v : v + h, u : u + w]
            if (
                glyph[: h // 3, w // 2 :].mean() > 0.24
                and glyph[-h // 4 :, : w // 2].mean() > 0.15
                and not glyph[h // 3 : 3 * h // 4, : w // 3].any()
                and glyph[h // 3 : 2 * h // 3, w // 3 : 2 * w // 3].any()
            ):
                scaled.update({j: 1 / 3 for j in range(i, i + 3)})
                break
    return scaled if scaled != bass else None


def sextuplet(clean, first, last, gap):
    """A centred 6 has a closed lower counter and the upper hook turns right."""
    x = round((first.x + last.x) / 2)
    y = round((first.tip + last.tip) / 2)
    pad = round(1.48 * gap)
    if x < pad or y <= 0:
        return False
    area = clean[max(0, y - round(2.65 * gap)) : y, x - pad : x + pad]
    for u, v, w, h, size in cv2.connectedComponentsWithStats(area)[2].tolist()[1:]:
        if not (
            0.49 * gap < w < 1.28 * gap
            and 0.93 * gap < h < 1.86 * gap
            and abs(u + w / 2 - pad) < gap * 0.76
            and v + h < len(area)
            and 0.26 < size / w / h < 0.68
        ):
            continue
        glyph = area[v : v + h, u : u + w]
        holes = [
            (b, d, a)
            for p, b, c, d, a in cv2.connectedComponentsWithStats(1 - glyph)[2].tolist()[1:]
            if p and b and p + c < w and b + d < h and a > 0.027 * w * h
        ]
        if len(holes) != 1:
            continue
        b, d, a = holes[0]
        if (
            b > 0.3 * h
            and b + d > 0.7 * h
            and d > 0.22 * h
            and glyph[: h // 4, w // 2 :].any()
            and glyph[h // 4 : h // 2, : 2 * w // 3].any()
        ):
            return True
    return False


def scale_tuplets(parts, voices, clean, gap, left, count, triplet):
    """Require two measured clocks. A bracket counts written units, not heads."""
    treble, bass = parts
    starts = sorted(bass)
    if not starts or starts[0] or len(starts) < 2 or not all(v > 0 for v in bass.values()):
        return None
    scaled = dict(treble)
    changed = False
    for i, j in zip(starts, starts[1:] + [count]):
        group = [p for p in range(i, j) if p in treble]
        if not group or group[0] != i:
            return None
        span = sum(abs(treble[p]) for p in group)
        if span == bass[i]:
            continue
        if span != 1.5 * bass[i] or not 2 <= len(group) <= 6:
            return None
        # One sustained bass may cover two separately bracketed triplets.
        if len(group) == 6 and all(treble[p] == 0.5 and left + p in voices[0] for p in group):
            if all(
                triplet(clean, voices[0][left + group[p]], voices[0][left + group[p + 2]], gap)
                for p in (0, 3)
            ):
                scaled.update({p: 1 / 3 for p in group})
                changed = True
                continue
        if any(left + p not in voices[0] for p in group if treble[p] > 0):
            return None
        stems = [voices[0][left + p] for p in group if treble[p] > 0]
        if len(stems) < 2 or not stems[0].direction == stems[-1].direction == -1:
            return None
        unit = min(abs(treble[p]) for p in group)
        if any(abs(treble[p]) % unit for p in group):
            return None
        units = span / unit
        if units == 3:
            if not triplet(clean, stems[0], stems[-1], gap):
                return None
        elif units == 6:
            if not sextuplet(clean, stems[0], stems[-1], gap):
                return None
        else:
            return None
        for p in group:
            scaled[p] = treble[p] * 2 / 3
        changed = True
    return [scaled, bass] if changed else None


def offset_rest(clean, top, gap, x):
    """A rest and a bass note may be offset horizontally to avoid a collision."""
    pad = round(gap * 1.65)
    start = max(0, round(x) - pad)
    y = max(0, top - round(gap * 2.15))
    region = clean[y : top + round(2.45 * gap), start : round(x) + pad]
    for u, v, w, h, a in cv2.connectedComponentsWithStats(region)[2].tolist()[1:]:
        if not (
            0 < v
            and v + h < len(region)
            and 0.55 * gap < w < 1.22 * gap
            and 2.28 * gap < h < 3.48 * gap
            and 0.2 < a / w / h < 0.60
            and abs(u + start + w / 2 - x) < 1.01 * gap
        ):
            continue
        mark = region[v : v + h, u : u + w]
        # A quarter rest has two changes of direction and no long shaft.
        if mark.mean(0).max() > 0.83:
            continue
        centers = [np.nonzero(strip)[1].mean() for strip in np.array_split(mark, 5)]
        if max(centers) - min(centers) > 0.17 * w and centers[2] < max(centers[1], centers[3]):
            return True
    return False


def continuation(clean, a, b, gap):
    """Look for curvature between noteheads, including short ties under a flag.

    Exclude thick columns (a flag, a shaft or a bar line). Sample both
    shoulders and the crown so that a straight leger line never suffices.
    """
    if a.direction != -1 or b.direction != -1 or abs(a.head - b.head) > 0.39 * gap:
        return False
    distance = (b.x - a.x) / gap
    if not 2.3 < distance < 10:
        return False
    start = round(a.x + 0.12 * gap)
    end = round(b.x - (0.98 if b.beams and a.beams else 1.55 if distance > 4.2 else 1.68) * gap)
    if end - start < max(6, 0.64 * gap):
        return False
    for d in (-1, 1):
        offsets = np.arange(round(gap * 0.23), round(gap * (2.17 if distance > 3.4 else 1.15)))
        ys = round((a.head + b.head) / 2) + d * offsets
        if min(ys) < 0 or max(ys) >= len(clean):
            continue
        area = clean[ys, start:end]
        # A tie above a dotted head can have a separate dot below it.
        valid = (area.sum(0) > 0) & (area.sum(0) < 0.54 * gap)
        if valid.mean() < 0.57:
            continue
        heights = len(area) - 1 - np.argmax(area[::-1], 0)
        sections = np.array_split(np.arange(len(heights)), 3)
        if any(valid[idx].mean() < 0.32 for idx in sections):
            continue
        left, mid, right = [np.mean(heights[idx][valid[idx]]) for idx in sections]
        if 0.055 * gap < mid - max(left, right) and mid - min(left, right) < 0.95 * gap:
            return True
    return False


def sixteenth_rest(mark, gap):
    """Two separated lobes followed by a long, slanting narrow tail."""
    h, w = mark.shape
    if not (2.2 * gap < h < 3.12 * gap and 0.87 * gap < w < 1.58 * gap):
        return False
    thick = mark.sum(1) > 0.49 * gap
    edges = np.flatnonzero(np.diff(np.r_[False, thick, False]))
    if len(edges) != 4:
        return False
    a, b, c, d = edges
    return (
        a < 0.29 * gap
        and 0.75 * gap < c - a < 1.23 * gap
        and min(b - a, d - c) > 0.25 * gap
        and h - d > 0.68 * gap
        and mark[d:].any(1).all()
        and mark[-1].argmax() < w / 2
        and mark[:b, w // 2 :].sum() > mark[:b, : w // 2].sum()
    )


def chord_curves(sample, gap):
    """Count long chord ties even when a staff line erases the crown."""
    if sample.shape[1] < 2.7 * gap:
        return 0
    ink = sample.copy()
    ink[:, ink.sum(0) > gap] = 0
    rows = np.flatnonzero(ink.mean(1) > 0.05)
    curves = 0
    for run in np.split(rows, np.flatnonzero(np.diff(rows) > 1) + 1):
        if not 0.32 * gap <= len(run) < 1.22 * gap:
            continue
        band = ink[run]
        if band.sum(0).mean() > 0.38 * gap:
            continue
        y, x = np.nonzero(band)
        width = band.shape[1]
        arms = [y[x < width * 0.25], y[x > width * 0.75]]
        middle = y[(x > width * 0.27) & (x < width * 0.73)]
        if min(len(arms[0]), len(arms[1]), len(middle)) < gap:
            continue
        a, b = [arm.mean() - middle.mean() for arm in arms]
        if a * b > 0 and min(abs(a), abs(b)) > 0.1 * gap:
            curves += 1
    return curves


def sustained_bass(clean, xs, gap, bass, start, end):
    """Same string under several melody attacks. Verify a long bowed tie."""
    width = (xs[end] - xs[start]) / gap
    if not (start in bass and 8 < width < 48 and bass[start].duration >= 2):
        return False
    head = bass[start].head
    if end in bass and abs(bass[end].head - head) > 0.4 * gap:
        return False
    a, b = round(xs[start] + 1.12 * gap), round(xs[end] - 1.12 * gap)
    band = clean[head + round(0.22 * gap) : head + round(1.98 * gap), a:b]
    if band.shape[0] < gap or band.shape[1] < gap * 4:
        return False
    valid = (band.sum(0) > 0) & (band.sum(0) < 0.48 * gap)
    if valid.mean() < 0.88:
        return False
    curve = band.argmax(0)
    groups = np.array_split(np.arange(len(valid)), 5)
    if any(valid[idx].mean() < 0.7 for idx in groups):
        return False
    heights = [np.median(curve[idx][valid[idx]]) for idx in groups]
    return (
        heights[2] - max(heights[0], heights[-1]) > 0.2 * gap
        and heights[0] < heights[1] <= heights[2]
        and heights[-1] < heights[-2] <= heights[2]
    )


def interior_rests(clean, top, gap, xs, voices):
    """Look for isolated eighth rests between TAB attacks in the treble.

    Horizontal position gives only the ordering. The independent bass clock
    must validate the rest length and every following attack.
    """
    found = {}
    for x, y, w, h, size in cv2.connectedComponentsWithStats(clean)[2].tolist()[1:]:
        if not (
            0.69 * gap < w < 1.49 * gap
            and 1.27 * gap < h < 2.08 * gap
            and 0.18 < size / w / h < 0.53
            and top - gap < y
            and y + h < top + 3.85 * gap
        ):
            continue
        u = x + w / 2
        i = int(np.searchsorted(xs, u))
        if not 0 < i < len(xs) or min(u - xs[i - 1], xs[i] - u) < 1.23 * gap:
            continue
        if i not in voices[0] or voices[0][i].duration != 0.5:
            continue
        glyph = clean[y : y + h, x : x + w]
        if (
            glyph[: h // 2].mean() > glyph[h // 2 :].mean() * 1.32
            and glyph[-h // 4 :].any(0).sum() < 0.7 * w
            and glyph.mean(0).max() < 0.86
        ):
            found[i] = None if i in found else 0.5
    return {i: rest for i, rest in found.items() if rest}
