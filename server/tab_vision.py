"""Local six-string reader. Fret segmentation and shape matching."""
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from tab_techniques import annotate
import tab_rhythm
from musicxml_reference import RecognitionError


def runs(mask):
    edges = np.flatnonzero(np.diff(np.r_[False, mask, False].astype(np.int8)))
    return [(int(a), int(b)) for a, b in edges.reshape(-1, 2)]


def systems(ink):
    """Group horizontal bands. Five-line systems must stay separate from TAB."""
    rows = runs(ink.mean(axis=1) > 0.40)
    centers = [(a + b - 1) / 2 for a, b in rows]
    result = []
    i = 0
    while i < len(rows):
        for n in (6, 5):
            sample = centers[i : i + n]
            if len(sample) != n:
                continue
            gap = (sample[-1] - sample[0]) / (n - 1)
            if not 6 <= gap <= 150 or np.max(abs(np.diff(sample) - gap)) > max(1.2, gap * 0.14):
                continue
            if any(b - a > gap * 0.33 for a, b in rows[i : i + n]):
                continue
            if (
                i + n < len(rows)
                and abs(centers[i + n] - sample[-1] - gap) < gap * 0.15
                and rows[i + n][1] - rows[i + n][0] <= gap * 0.33
            ):
                # Dense, separate ledger lines sometimes pass the projection
                # threshold. Require a complete TAB below five much longer
                # staff lines before treating the two extra rows as ledgers.
                if n == 6 and i + 13 <= len(rows):
                    lengths = [ink[u:v].any(0).mean() for u, v in rows[i : i + 7]]
                    # A horizontal bass beam can also exceed the row
                    # threshold between the ledger lines and the TAB.
                    lower = None
                    for j in (i + 7, i + 8):
                        trial = centers[j : j + 6]
                        if (
                            len(trial) == 6
                            and trial[0] - centers[i + 6] > gap * 2.25
                            and min(np.diff(trial)) > gap * 1.18
                            and np.ptp(np.diff(trial)) < 0.21 * gap
                            and all(ink[u:v].any(0).mean() > 0.72 for u, v in rows[j : j + 6])
                        ):
                            lower = j
                            break
                    if min(lengths[:5]) > 0.78 and max(lengths[5:]) < 0.55 and lower is not None:
                        result.append((rows[i : i + 5], gap))
                        i = lower
                        break
                # Do not mistake the bottom six strings of a seven-string
                # instrument for a standard-tuning guitar.
                raise RecognitionError("连续谱线超过六条，请检查弦数或裁切谱面。")
            result.append((rows[i : i + n], gap))
            i += n
            break
        else:
            i += 1
    return result


def normalized(mask):
    ys, xs = np.nonzero(mask)
    if not len(xs):
        raise RecognitionError("品位数字不完整。")
    digit = mask[ys.min() : ys.max() + 1, xs.min() : xs.max() + 1]
    # Compare shapes independently of point size, while retaining the aspect ratio.
    scaled = cv2.resize(digit.astype(np.float32), (16, 24), interpolation=cv2.INTER_AREA)
    return cv2.GaussianBlur(scaled, (3, 3), 0.8).reshape(-1), digit.shape[1] / digit.shape[0]


@lru_cache(maxsize=1)
def templates():
    bank = []
    labels = [(d, str(d)) for d in range(10)] + [(-1, "x"), (-1, "X")]
    for name in (
        "Georgia Bold",
        "Georgia",
        "Arial Bold",
        "Arial",
        "Arial Narrow Bold",
        "Verdana Bold",
        "Times New Roman Bold",
        "Times New Roman",
        "Courier New",
        "Verdana",
    ):
        path = Path("/System/Library/Fonts/Supplemental") / (name + ".ttf")
        if not path.exists():
            continue
        for size in (11, 13, 17, 22, 28, 36):
            font = ImageFont.truetype(str(path), size)
            for d, symbol in labels:
                im = Image.new("L", (size * 2, size * 2))
                ImageDraw.Draw(im).text((3, 2), symbol, font=font, fill=255)
                for threshold in (80, 145):
                    bank.append((d, *normalized(np.asarray(im) >= threshold)))
    # Rasterised serif TAB digits can occupy fewer than ten pixels. Account
    # for anti-aliasing before thresholding, including half-pixel offsets.
    for name in (
        "Georgia Bold",
        "Times New Roman Bold",
        "Georgia",
        "Times New Roman",
        "Arial Bold",
        "Arial",
        "Verdana",
    ):
        path = Path("/System/Library/Fonts/Supplemental") / (name + ".ttf")
        if not path.exists():
            continue
        font = ImageFont.truetype(str(path), 48)
        for d, symbol in labels:
            im = Image.new("L", (64, 64))
            ImageDraw.Draw(im).text((6, 4), symbol, font=font, fill=255)
            for size in (16, 18, 20):
                sample = cv2.resize(np.asarray(im), (size, size), interpolation=cv2.INTER_AREA)
                for threshold in (78, 111, 145):
                    bank.append((d, *normalized(sample >= threshold)))
    for font in (cv2.FONT_HERSHEY_SIMPLEX, cv2.FONT_HERSHEY_DUPLEX):
        for d, symbol in labels:
            for weight in (1, 2, 3):
                sample = cv2.putText(np.zeros((40, 32), np.uint8), symbol, (3, 30), font, 1, 1, weight)
                bank.append((d, *normalized(sample)))
    digits, shapes, ratios = zip(*bank)
    return np.array(digits), np.array(shapes), np.array(ratios)


def classify(mask):
    glyph, ratio = normalized(mask)
    digits, shapes, ratios = templates()
    distances = ((shapes - glyph) ** 2).mean(axis=1) + 0.25 * (ratios - ratio) ** 2
    best = int(distances.argmin())
    digit = int(digits[best])
    margin = distances[digits != digit].min() - distances[best]
    if distances[best] > (0.125 if len(mask) < 14 else 0.108) or margin < 0.002:
        raise RecognitionError("部分品位或技法记号不清晰，请核对原件。")
    return digit


def angle_bracket(glyph, gap, wide=False):
    """Recognize open angle brackets by the tip and both ends, not width alone."""
    h, w = glyph.shape
    y, x = np.nonzero(glyph)
    if len(y) < 4 or w > gap * (0.67 if wide else 0.43) or w < gap * 0.15:
        return 0
    t = (y - y.min()) / max(1, int(y.max() - y.min()))
    if (t < 0.2).any() and (t > 0.8).any() and (abs(t - 0.5) < 0.12).any():
        mid = x[abs(t - 0.5) < 0.12].mean()
        a, b = x[t < 0.2].mean() - mid, x[t > 0.8].mean() - mid
        if a * b > 0 and min(abs(a), abs(b)) >= 0.33 * w:
            return 1 if a > 0 else -1
    return 0


def _parentheses(strip, gap):
    """Find two mirrored curved marks around one fret. Never consume < >."""
    if gap < 10:
        return []
    spans = runs(strip.any(0))
    found = []
    for (x, z), (a, b), (u, v) in zip(spans, spans[1:], spans[2:]):
        if not (
            0.17 * gap < z - x < 0.39 * gap
            and abs(z - x - v + u) < 0.12 * gap
            and 0.22 * gap < b - a < 0.78 * gap
            and max(a - z, u - b) < 0.36 * gap
            and v - x < 1.65 * gap
        ):
            continue
        for glyph in (strip[:, x:z], strip[:, u:v][:, ::-1]):
            ys = np.flatnonzero(glyph.any(1))
            if gap < 14 and len(ys) > 0.76 * gap and glyph.shape[1] <= 0.31 * gap:
                if (
                    glyph[ys[len(ys) // 3 : 2 * len(ys) // 3], 0].mean() > 0.45
                    and glyph[ys[:2], -1].any()
                    and glyph[:, 0].sum() > 0.15 * gap
                ):
                    continue
            if len(ys) < 0.83 * gap or (
                angle_bracket(glyph, gap) and (glyph.shape[1] > 0.3 * gap or glyph[:, 0].sum() < 0.34 * gap)
            ):
                break
            mid = glyph[ys[len(ys) // 3 : 2 * len(ys) // 3]]
            ends = glyph[ys[: max(2, len(ys) // 6)]]
            # Rasterisation of a stack of parentheses can shift the
            # outside edge by one pixel. Both mirrored curves must agree.
            if (
                mid[:, : max(1, round(0.05 * gap))].any(1).mean() < 0.68
                or ends[:, 0].any()
                or not ends[:, -1].any()
            ):
                break
        else:
            found.append((x, z, a, b, u, v))
    return found


def _strum_arrow(ink, center, x, width, gap):
    """A triangular head on an uninterrupted long shaft cuts across strings."""
    if not 0.25 * gap < width < 0.7 * gap or gap < 12:
        return False
    mid = round(x + width / 2)
    y0 = max(0, round(center - 0.7 * gap))
    crop = ink[y0 : round(center + 1.76 * gap), x : x + width]
    if not crop.size:
        return False
    for a, b in runs(crop[:, mid - x - 1 : mid - x + 1].any(1)):
        if b - a < 1.62 * gap or a > 0.71 * gap:
            continue
        widths = crop[a:b].sum(1)
        tip, base, tail = (
            widths[round(l * gap) : round(h * gap)] for l, h in [(0, 0.23), (0.57, 0.85), (1.12, 1.58)]
        )
        if (
            np.median(tip) < 0.49 * width
            and np.median(base) > 0.68 * width
            and np.median(tail) < 0.38 * width
            and np.median(tail) > 0
            and crop[a:b].mean(0).max() > 0.96
        ):
            return True
    return False


def _stacked_frets(ink, bands, gap, marks):
    """Keep a pair of touching digits mistaken for a flag inside the TAB."""
    if not marks.flags or gap < 14:
        return
    for x, y, w, h, _ in cv2.connectedComponentsWithStats(marks.masked)[2].tolist()[1:]:
        if not 1.77 * gap < h < 2.14 * gap or not 0.32 * gap < w < 0.77 * gap:
            continue
        flags = [f for f in marks.flags if f[0] == x and f[1] in (y + marks.top, y + h - 1 + marks.top)]
        if len(flags) != 1 or x < 2 or x + w + 2 >= ink.shape[1]:
            continue
        strings = [(a, b) for a, b in bands if y + marks.top <= a < y + marks.top + h]
        if len(strings) != 2:
            continue
        for a, b in strings:
            center = (a + b - 1) / 2
            digit = ink[round(center - 0.47 * gap) : round(center + 0.47 * gap), x : x + w]
            if (
                not digit.size
                or digit.any(1).mean() < 0.81
                or ink[a:b, x - 2 : x].all()
                or ink[a:b, x + w : x + w + 2].all()
            ):
                break
            try:
                if classify(digit) < 0:
                    break
            except RecognitionError:
                break
        else:
            marks.flags.remove(flags[0])
            marks.masked[y : y + h, x : x + w] = 0


def read_system(ink, bands, gap, staff=None):
    height, width = ink.shape
    first, last = bands[0][0], bands[-1][1]
    active = np.flatnonzero(ink[first:last].mean(axis=0) > 0.93)
    if len(active) > width * 0.15:
        raise RecognitionError("六线谱的纵线过密。")
    # Estimate extent from the actual staff, not the paper margins.
    line = ink[first : bands[0][1]].any(axis=0)
    left, right = np.flatnonzero(ink[first:last].any(axis=0))[[0, -1]]
    # Leading solfège or string names next to dashed text tabs.
    head = np.flatnonzero(np.convolve(line, np.ones(round(gap * 2)), "valid") > gap * 1.15)
    if len(head):
        # If both staves begin at the same bar, a faint first string
        # must not move the margin past chords printed on lower strings.
        if not (
            staff
            and ink[first:last, left : left + 3].mean(0).max() > 0.86
            and ink[staff[0][0][0] : staff[0][-1][1], left : left + 3].mean(0).max() > 0.82
        ):
            left = max(left, head[0])
    # The first strip may be a boxed fingering legend separated from the
    # numeric staff by a full-height paper gutter. Only remove a short legend
    # if it contains several circled letters, with a much longer staff beyond.
    legend = False
    for x, z in runs(~ink[first:last].any(axis=0)):
        if gap < z - x < gap * 4 and 4 * gap < x - left < width * 0.29 and right - z > 0.6 * width:
            circles = cv2.HoughCircles(
                ink[first:last, :x] * 255,
                cv2.HOUGH_GRADIENT,
                1,
                gap * 0.8,
                param1=90,
                param2=13,
                minRadius=round(gap * 0.40),
                maxRadius=round(gap * 0.57),
            )
            if circles is not None and len(circles[0]) >= 3:
                left, legend = z, True
    leading = active[(active >= left) & (active < left + gap * 2.3)]
    if len(leading) and leading[0] > left + gap * 0.6:
        left = leading[0]
    clef_end = None
    if staff and not legend:
        from tab_layout import tab_clef

        for u, v in runs(ink[first:last, : round(left + 2.7 * gap)].mean(0) > 0.79):
            if tab_clef(ink, (bands, gap), left, u, v):
                clef_end = v + 0.73 * gap
                break
    marks = tab_rhythm.separate(ink, bands, gap)
    if staff:
        from tab_layout import paired_rests

        _stacked_frets(ink, bands, gap, marks)
        for (x, y, w, h), _, _ in paired_rests(ink, staff, (bands, gap)):
            marks.masked[max(0, y - marks.top) : y + h - marks.top, x : x + w] = 1
    # In annotated exercises the right-hand letters are printed over an
    # intact string. Fret labels consistently interrupt it on both sides.
    lines = [ink[a:b].any(0) for a, b in bands]
    detached = tab_rhythm.detached_groups(ink, bands, gap, classify)
    if detached and min(x for xs, _ in detached for x in xs) < left + gap * 2.65:
        # If a rhythm stem anchors the first chord, it is not a TAB clef.
        left = min(left, min(x for xs, _ in detached for x in xs) - gap * 3.9)
    spaced_labels = min(row.mean() for row in lines) > 0.67 and all(
        sum(0.06 * gap < z - x < 0.80 * gap for x, z in runs(~row)) >= 8 for row in lines
    )
    notes = []
    held = []
    arrows = []
    for string, (a, b) in enumerate(bands, 1):
        center = (a + b - 1) / 2
        lo, hi = max(0, round(center - gap * 0.48)), min(height, round(center + gap * 0.48) + 1)
        strip = ink[lo:hi] & ~marks.masked[lo - marks.top : hi - marks.top]
        clear = active
        if staff and string == 1 and gap >= 16:
            # A long TAB stem on the first string can extend through all
            # strings. Preserve its numeral unless the staff confirms a bar.
            bars = ink[staff[0][0][0] : staff[0][-1][1]]
            clear = active[bars[:, active].mean(0) > 0.35]
        strip[:, clear] = 0
        if legend:
            # In beamed exercises the rhythm stems touch the fret margins.
            v0 = max(0, lo - round(gap))
            window = ink[v0 : hi + round(gap)]
            stems = cv2.morphologyEx(
                window,
                cv2.MORPH_OPEN,
                np.ones((int(gap * 1.17) | 1, 1), np.uint8),
                borderType=cv2.BORDER_CONSTANT,
                borderValue=0,
            )
            strip &= ~stems[lo - v0 : hi - v0]
        start, end = a - lo, b - lo
        # Only erase horizontal runs. Bridge a crossing if ink reaches both sides.
        for y in range(start, end):
            for x, z in runs(strip[y]):
                if z - x >= gap * 1.15:
                    strip[y, x:z] = 0
        # Subpixel warp can leave a short string fragment one pixel outside
        # the band. Preserve any stroke supported by a neighbouring row.
        if gap >= 14 and start > 1 and end + 1 < len(strip):
            for y in (start - 1, end):
                for x, z in runs(strip[y]):
                    if (
                        len(active)
                        and np.min(abs(active - (x + z) / 2)) < gap
                        and not strip[[start - 2, end + 1], x:z].any()
                    ):
                        strip[y, x:z] = 0
        if gap >= 16 and start and end < len(strip):
            strip[start:end] |= strip[start - 1] & strip[end]
        # A staff segment touching one edge of a digit may be very short.
        if start and end < len(strip):
            strip[start:end] &= strip[start - 1] | strip[end]
        strip[:, : max(0, int(left))] = 0
        strip[:, int(right) + 1 :] = 0
        parts, brackets = [], []
        wrapped = set()
        if staff:
            pairs = _parentheses(strip, gap)
            if 10 <= gap < 14 and string > 1:
                # The bottom of the previous parenthesis can touch a
                # digit in the first two rows of an adjacent string.
                pairs += [
                    pair
                    for pair in _parentheses(strip[2:], gap)
                    if all(pair[-1] <= start or pair[0] >= end for start, *_, end in pairs)
                ]
            for left_edge, right_edge, u, v, p, q in pairs:
                strip[:, left_edge:u] = 0
                strip[:, v:q] = 0
                wrapped.add((u, v))
        # Dense right-hand annotations may be printed directly on an
        # uninterrupted string. A fret interrupts the line around its ink.
        continuous = ink[a:b].any(0)
        for x, z in runs(strip.any(axis=0)):
            glyph = strip[:, x:z]
            ys = np.flatnonzero(glyph.any(axis=1))
            # A tall stack of numbers can leak the top of the next digit
            # into this strip. Only trim a separated fragment at the edge.
            if gap >= 11 and len(ys) > gap * 0.67 and z - x > 0.33 * gap:
                clusters = runs(glyph.any(1))
                if len(clusters) > 1:
                    u, v = max(clusters, key=lambda c: c[1] - c[0])
                    if (
                        v - u > 0.61 * gap
                        and (u <= 0.25 * gap or v >= 0.75 * gap)
                        and not (
                            staff
                            and len(clusters) == 2
                            and (gap >= 16 or u == 0)
                            and clusters[1][1] - clusters[1][0] >= 0.10 * gap
                            and clusters[1][0] - clusters[0][1] < 0.16 * gap
                            and glyph[slice(*clusters[1])].any(0).sum() >= 0.75 * (z - x)
                        )
                    ):
                        glyph = glyph.copy()
                        glyph[:u] = 0
                        glyph[v:] = 0
                        ys = np.arange(u, v)
            h = int(ys[-1] - ys[0] + 1)
            cy = float((ys[0] + ys[-1]) / 2 + lo)
            w = z - x
            if staff and 0.7 * gap < w < 1.2 * gap and 0.65 * gap < h < 1.1 * gap and glyph.mean() < 0.26:
                # A diagonal slide between adjacent strings crosses an
                # unbroken TAB line. It has no vertical or curved shaft.
                yy, xx = np.nonzero(glyph)
                if (
                    continuous[x:z].mean() > 0.85
                    and np.std(xx) > 0.17 * gap
                    and np.std(yy) > 0.15 * gap
                    and abs(np.corrcoef(xx, yy)[0, 1]) > 0.94
                    and glyph.sum(0).max() < 0.36 * gap
                ):
                    continue
            if staff and continuous[x:z].all() and _strum_arrow(ink, center, x, w, gap):
                arrows.append((x, z, center))
                continue
            if any(
                u <= x
                and z <= v
                and 0 < center - y < 4 * gap
                and (w < 0.22 * gap or np.median(glyph.sum(1)) < 0.2 * gap)
                and ink[round(y) : round(center), x:z].any(1).mean() > 0.91
                for u, v, y in arrows
            ):
                continue
            if (
                staff
                and string > 1
                and continuous[x:z].all()
                and gap >= 12
                and not glyph[start:end].any()
                and w < 0.67 * gap
                and ys[0] == 0
                and glyph.sum() < 0.056 * gap * gap
                and glyph[end:].sum() < gap * 0.2
                and np.count_nonzero(glyph.sum(1) > 0) < gap * 0.64
            ):
                # The shoulder of a slur can just brush the printed string.
                continue
            if clef_end is not None and z <= clef_end and x >= left and w < 1.56 * gap:
                continue
            if spaced_labels and continuous[x:z].all() and w < 1.18 * gap and h < 1.12 * gap:
                continue
            if h < 0.50 * gap and any(
                abs(u - (x + z) / 2) < 0.36 * gap and abs(v - cy) < 0.3 * gap for u, v in marks.blocks
            ):
                continue
            if (
                not legend
                and x < left + 2 * gap
                and w < 0.26 * gap
                and h >= 0.74 * gap
                and glyph[ys].mean() > 0.94
            ):
                continue
            if (
                not legend
                and x < left + 2.5 * gap
                and string in (2, 3, 4, 5)
                and ink[first:last, x:z].any(axis=1).sum() > 2.1 * gap
            ):
                continue
            # Augmentation dots sit in the spaces, sometimes on both sides
            # of a string. They leave the centre of the strip empty.
            if h > 0.66 * gap and not glyph[round(gap * 0.31) : round(gap * 0.65)].any():
                continue
            # A repeated time signature can follow the clef and repeat
            # bar. Both staves must carry a tall mark at the same position.
            if (
                staff
                and string in (3, 4)
                and x < left + 6.4 * gap
                and 0.7 * gap < w < 1.28 * gap
                and h > 0.9 * gap
                and np.any((active > x - 1.6 * gap) & (active < x))
                and ink[first:last, x:z].any(1).sum() > 2.4 * gap
                and ink[staff[0][0][0] : staff[0][-1][1], x:z].any(1).sum() > 3.3 * staff[1]
            ):
                continue
            # The large common-time C straddles the two middle strings.
            if (
                not legend
                and string in (3, 4)
                and x < left + gap * 5.4
                and 0.59 * gap < w < 1.34 * gap
                and 0.52 * gap < h < 0.91 * gap
                and not (
                    staff
                    and ink[round(first + 0.65 * gap) : round(first + 1.35 * gap), x:z].any(1).mean() > 0.72
                    and ink[round(first + 3.65 * gap) : round(first + 4.35 * gap), x:z].any(1).mean() > 0.72
                )
                and ink[round(first + 1.95 * gap) : round(first + 3.05 * gap), x:z].any(1).mean() > 0.87
            ):
                continue
            # The intersection of a beam and stem can span an entire strip.
            if string == 1 and h >= 0.96 * gap and glyph[0].any() and glyph[-1].any():
                top = np.flatnonzero(glyph[0])
                base = np.flatnonzero(glyph[-1])
                if (
                    abs(top.mean() - base.mean()) > 0.30 * gap
                    and ink[hi : hi + round(0.32 * gap), x:z].any(1).all()
                ):
                    continue
            # Repeated sections sometimes have a hook at each end of
            # the bar. Verify the thick spine in the staff and a stroke
            # continuing outside the strings, before discarding the hook.
            if (
                staff
                and string in (1, 6)
                and len(active)
                and w < 0.99 * gap
                and h < 0.9 * gap
                and np.min(abs(active - (x + z) / 2)) < 0.9 * gap
            ):
                pad = round(gap * 1.34)
                region = slice(max(0, x - pad), z + pad)
                top, bottom = staff[0][0][0], staff[0][-1][1]
                aligned = (ink[first:last, region].mean(0) > 0.91) & (ink[top:bottom, region].mean(0) > 0.86)
                outside = (
                    ink[max(0, first - round(gap)) : lo, x:z]
                    if string == 1
                    else ink[hi : last + round(gap), x:z]
                )
                if (
                    aligned.sum() > 0.30 * gap
                    and outside.size
                    and (outside.any(1).sum() > 0.10 * gap or (outside.any() and aligned.sum() > 0.45 * gap))
                ):
                    continue
            # A pair of repeat dots sits beside a bar, not on a fret.
            if (
                h < gap * 0.45
                and w < gap * 0.57
                and len(active)
                and np.min(abs(active - (x + z) / 2)) < gap * 0.87
            ):
                continue
            # Repeat dots on the two central strings can be as large as
            # small numbers. Require a matching disc and an adjacent bar.
            if (
                staff
                and string in (3, 4)
                and len(active)
                and 0.32 * gap < h < 0.64 * gap
                and 0.31 * gap < w < 0.64 * gap
                and glyph[ys].mean() > 0.59
                and np.min(abs(active - (x + z) / 2)) < gap * 0.96
            ):
                twin = round(center + (1 if string == 3 else -1) * gap)
                pad = round(0.27 * gap)
                other = ink[twin - pad : twin + pad + 1, x:z]
                if other.size and other.mean() > 0.46:
                    continue
            if h < gap * 0.32 or w <= gap * 0.105 or abs(cy - center) > gap * 0.245:
                continue
            # Left edge of a TAB clef: vertical lettering spans several strings.
            if not legend and z <= left + gap * 2.65 and h > gap * 0.8 and w > gap * 0.76:
                continue
            if (
                not legend
                and z <= left + gap * 2.65
                and h > gap * 0.90
                and ink[first:last, x:z].any(axis=1).sum() > gap * 3
            ):
                continue
            if not legend and x < left + 2.5 * gap and w > gap and h > 0.75 * gap:
                continue
            in_clef = x < left + 2.15 * gap or (x < left + 3.8 * gap and w > 0.83 * gap)
            if (
                not legend
                and in_clef
                and w > gap * 0.46
                and h > gap * 0.64
                and ink[first:last, x:z].any(axis=1).sum() > gap * 1.5
            ):
                continue
            if (
                h > 0.65 * gap
                and w < gap * 0.24
                and (
                    ink[first:last, x:z].mean(axis=0).max() > 0.43
                    or ink[max(0, lo - round(gap)) : hi + round(gap), x:z].mean(axis=0).max() > 0.64
                )
            ):
                continue
            if w < 0.23 * gap or (legend and glyph.mean() < 0.15):
                below = ink[hi : hi + round(0.36 * gap), x:z]
                above = ink[max(0, lo - round(0.36 * gap)) : lo, x:z]
                if (len(above) and above.all(axis=0).any() and glyph[0].any()) or (
                    len(below) and below.all(axis=0).any() and glyph[-1].any()
                ):
                    continue
            # A narrow digit on a long stem remains discontinuous from
            # the shaft below it. Require white space and a genuine glyph.
            if (
                staff
                and string == 1
                and gap >= 16
                and 0.25 * gap < w < 0.44 * gap
                and h >= 0.82 * gap
                and np.any((active >= x) & (active < z))
                and not np.any((clear >= x) & (clear < z))
                and not glyph[-1].any()
                and glyph[: round(0.34 * gap)].any(0).sum() >= 0.25 * gap
                and classify(glyph) == 1
            ):
                parts.append((x, z, 1))
                continue
            # Large digits in a tight vertical chord can form a continuous
            # shaft. Only split at a string with white space on both sides.
            if (
                staff
                and (10 <= gap < 16 or gap >= 24)
                and 0.29 * gap < w < 0.83 * gap
                and h >= gap * 0.9
                and x > left + 2.65 * gap
                and x > 1
                and z < width
                and not continuous[x - 1 : x + 2].all()
                and not continuous[z - 3 : z + 1].all()
                and hi + gap * 0.40 < height
                and (
                    ink[hi : hi + round(0.40 * gap), x:z].any(1).mean() > 0.67
                    or lo > gap
                    and ink[lo - round(0.4 * gap) : lo, x:z].any(1).mean() > 0.67
                )
            ):
                top = max(0, round(center - (0.56 if gap < 16 else 0.47) * gap))
                size = round(gap if gap < 16 else gap * 0.94)
                digit = ink[top : top + size, x:z].copy()
                if len(digit) == size and digit.any(1).mean() > 0.86 and digit.mean() > 0.14:
                    try:
                        value = classify(digit)
                    except RecognitionError:
                        pass
                    else:
                        if value >= 0:
                            parts.append((x, z, value))
                            continue
            if h >= gap * 0.9 and w < gap * 0.7:
                # Look for a stem crossing out of the strip, attached to a beam.
                v = ink[max(0, lo - round(gap)) : hi + round(gap), x:z]
                if (
                    v.sum(axis=0).max() >= gap * 1.48
                    and glyph.sum() < 0.50 * w * h
                    and (
                        string == 1 or w < 0.37 * gap or v.sum(0).max() > 2.35 * gap or not np.any(~v.any(1))
                    )
                    and (w < gap * 0.43 or (glyph[0].any() and glyph[-1].any()) or string != 1 or h > gap)
                ):
                    continue
            if h >= gap * 0.9 and w < gap * 0.30:
                # Perspective can leave a narrow barline that drifts in x.
                pad = round(gap * 0.20)
                near = ink[first:last, max(0, x - pad) : z + pad]
                if near.any(axis=1).mean() > 0.83:
                    continue
            if w > gap * 1.2 and (
                w > gap * 1.9 or np.count_nonzero(glyph.sum(axis=0) >= h * 0.82) < gap * 0.25
            ):
                # Dense horizontal beams and slashes cross the entire strip.
                # Refuse broad clusters with digit-like holes instead of dropping them.
                if cv2.connectedComponents(1 - np.pad(glyph, 1))[0] > 2:
                    raise RecognitionError("数字与连梁粘连，请上传更清晰的谱面。")
                continue
            if h < gap * 0.45 and w > gap * 0.75:
                continue
            if (
                staff
                and 1 < string
                and 0.32 * gap <= h < 0.48 * gap
                and w < 0.68 * gap
                and glyph[ys].mean() < 0.38
                and glyph[ys].sum(1).max() < 0.33 * gap
                and lo > 0
                and not glyph[-1].any()
                and ys[-1] <= start
                and abs(np.argmax(glyph[ys[0]]) - np.argmax(glyph[ys[-1]])) >= 0.53 * w
                and a > 1.66 * gap
                and ink[a - round(1.66 * gap) : a - round(0.58 * gap), max(0, x - 5) : z + 5].any(1).mean()
                > 0.49
            ):
                # Thin shoulder of a tie reaching down from the adjacent string.
                continue
            if (
                staff
                and string == 1
                and 0.32 * gap <= h < 0.48 * gap
                and 0.23 * gap < w < 0.65 * gap
                and glyph[ys].mean() < 0.45
                and abs(np.argmax(glyph[ys[0]]) - np.argmax(glyph[ys[-1]])) > 0.53 * w
                and ink[hi : hi + round(0.92 * gap), max(0, x - round(0.5 * gap)) : z + round(0.5 * gap)]
                .any(1)
                .mean()
                > 0.53
            ):
                # The tip of a leading slur over the next string.
                continue
            if h < gap * .48 or w > gap * 1.35:
                raise RecognitionError("六线谱含未分离的记号。")
            if not legend and x < left + gap * 2.4 and string in (3, 4) and ink[first:last,x:z].any(axis=1).sum() > gap * 1.6:
                continue
            bracket = angle_bracket(glyph, gap)
            if bracket:
                brackets.append((x, z, bracket))
                continue
            parts.append((x, z, classify(glyph)))
        i = 0
        while i < len(parts):
            x, z, digit = parts[i]
            if i + 1 < len(parts) and parts[i+1][0] - z < gap * .295:
                _, z, units = parts[i+1]
                if units < 0 or digit not in (1, 2) or digit * 10 + units > 24:
                    raise RecognitionError("相邻品位数字无法分开。")
                digit = digit * 10 + units
                i += 1
            opening = next((m for m in brackets if m[2] == 1 and 0 <= x-m[1] < gap*.27), None)
            closing = next((m for m in brackets if m[2] == -1 and 0 <= m[0]-z < gap*.27), None)
            if opening and closing:
                brackets.remove(opening)
                brackets.remove(closing)
            if (x,z) in wrapped:
                wrapped.remove((x,z))
                held.append(((x+z)/2,string,digit))
                i += 1
                continue
            if (opening and closing and notes and notes[-1][1] == string
                    and 0 <= opening[0]-notes[-1][4] < gap*.45 and not notes[-1][-1]):
                # Artificial harmonic: the bracketed touch point follows its
                # stopped fret. It is not an additional attack.
                notes[-1] = (*notes[-1][:-1], True)
            else:
                notes.append(((x+z)/2, string, digit, x, z, bool(opening and closing)))
            i += 1

        if brackets or wrapped:
            raise RecognitionError("疑似泛音记号不完整，请核对原件。")

    columns=assemble(ink, bands, gap, notes, marks, detached)
    if held:
        from tab_voices import check_continuations
        if not check_continuations(ink,staff,(bands,gap),columns,held):
            raise RecognitionError("括号内品位与延音线不一致，请核对原件。")
    return columns


def assemble(ink, bands, gap, notes, marks=None, detached=()):
    height, width = ink.shape
    first, last = bands[0][0], bands[-1][1]
    cols, boxes = [], []
    for x, string, fret, left, right, harmonic in sorted(notes):
        if not cols or x - cols[-1][0] > gap * .42:
            cols.append((x, []))
            boxes.append({})
        if any(s == string for s, _ in cols[-1][1]):
            raise RecognitionError("同一弦的相邻品位无法区分。")
        boxes[-1][string] = (left, right, harmonic)
        cols[-1][1].append([string, fret])
    if not cols:
        raise RecognitionError("此行六线谱的可识别音符太少。")
    y0, y1 = max(0, first - gap * .7), min(height, last + gap * .7)
    columns = [{"x": float(x/width), "y": float(y0/height), "height": float((y1-y0)/height),
             "frets": sorted(pairs)} for x, pairs in cols]
    annotate(ink, bands, gap, columns, boxes)
    tab_rhythm.annotate_rhythm(ink, bands, gap, columns, boxes,
                               marks or tab_rhythm.separate(ink, bands, gap), detached)
    if len(columns) < 2 and not columns[0].get("techniques"):
        raise RecognitionError("此行六线谱的可识别音符太少。")
    return columns


def check_fret_counters(image, tab, row):
    """Inspect holes before string removal cuts the middle stroke of a 6 or 8."""
    bands, gap = tab
    if not 12 <= gap <= 42 or min(np.median(image[a:b]) for a, b in bands) < 120:
        return
    pad, half = round(0.44 * gap), round(0.35 * gap)
    for col in row:
        x = round(col["x"] * image.shape[1])
        for pair in col["frets"]:
            string, value = pair
            if value not in (0, 6):
                continue
            a, b = bands[string - 1]
            y = round((a + b) / 2)
            patch = image[y - pad : y + pad, x - half : x + half + 1]
            if patch.shape != (2 * pad, 2 * half + 1):
                continue
            votes = []
            for threshold in (142, 183):
                ink = np.uint8(patch < threshold)
                holes = [
                    (v, h)
                    for u, v, w, h, size in cv2.connectedComponentsWithStats(1 - ink, connectivity=4)[
                        2
                    ].tolist()[1:]
                    if u > 0
                    and v > 0
                    and u + w < ink.shape[1]
                    and v + h < 2 * pad
                    and size > gap * gap * 0.014
                ]
                bottom = [v for v, h in holes if pad <= v < 1.3 * pad and h >= 0.16 * gap]
                if (
                    len(bottom) == 1
                    and len(holes) == 2
                    and any(v + h <= pad and h >= 0.15 * gap for v, h in holes)
                ):
                    votes.append(8)
                elif bottom and len(holes) == 1 and ink[: pad - 1].any(0).sum() > 0.35 * gap:
                    votes.append(6)
                elif (
                    not holes
                    and value == 6
                    and ink[: pad // 2].sum(1).max() > gap * 0.32
                    and not ink[pad + 1 : pad + 3, :half].any()
                ):
                    votes.append(5)
            if len(votes) == 2 and votes[0] == votes[1]:
                pair[1] = votes[0]


def spaced_tab(image, groups, corrected=False):
    """Engraving style with fine grey strings interrupted at fret labels.
    Read the spaces left in the lines, thereby excluding stems, vertical
    text, and slurs. Light grey digits can indicate additional voices.
    """
    if [len(b) for b, _ in groups] not in ([5, 6], [6]):
        return None
    bands, gap = groups[-1]
    bars = np.flatnonzero((image[bands[0][0]:bands[-1][1]] < 190).mean(axis=0) > .91)
    if not len(bars):
        return None
    left, right = bars[0] + round(3*gap), bars[-1] - round(.65*gap)
    if left >= right:
        return None
    pad = int(corrected)
    lines = [image[max(0,a-pad):b+pad].min(axis=0).astype(float) for a, b in bands]
    shades = np.array([np.median(row[left:right]) for row in lines])
    if min(shades) < 115 or np.ptp(shades) > 18:
        return None
    notes = []
    for string, ((a,b), row) in enumerate(zip(bands, lines), 1):
        spaces = []
        for x,z in runs(row > (202 if corrected else 205)):
            if x <= left or z >= right:
                continue
            if spaces and x - spaces[-1][1] < gap*.75:
                spaces[-1] = spaces[-1][0], z
            else:
                spaces.append((x,z))
        for x,z in spaces:
            if z-x < gap*.55:
                continue
            mid = (a+b-1)/2
            crop = image[max(0,round(mid-(.62 if corrected else .61)*gap)):round(mid+.39*gap), x:z]
            level = max(154, int(crop.min()) + 65) if corrected else max(188, int(crop.min()) + 42)
            if level > 235 or z-x > 3*gap:
                return None
            mask = (crop < level).astype(np.uint8)
            digits, angles = [], []
            for lo,hi in runs(mask.any(axis=0)):
                glyph = mask[:,lo:hi]
                if np.count_nonzero(glyph.any(axis=1)) < gap*.37:
                    continue
                bracket = angle_bracket(glyph, gap, wide=True) if z-x > 1.65*gap else 0
                if bracket:
                    angles.append(bracket)
                else:
                    digits.append(classify(glyph))
            if not 1 <= len(digits) <= 2 or angles not in ([], [1,-1]):
                raise RecognitionError("弦品间隔或泛音括号不完整。")
            fret = digits[0]
            if len(digits) == 2:
                if fret not in (1, 2) or digits[1] < 0 or 10*fret+digits[1] > 24:
                    raise RecognitionError("相邻品位数字无法分开。")
                fret = 10*fret+digits[1]
            notes.append(((x+z)/2, string, fret, x, z, bool(angles)))
    if not notes:
        return None
    return [assemble((image < (155 if corrected else 175)).astype(np.uint8), bands, gap, notes)]


def read_tab(ink, groups):
    six = [g for g in groups if len(g[0]) == 6]
    if not six:
        return None
    if [len(b) for b, _ in groups] == [5, 6, 6]:
        # Some exercises repeat each TAB line below in right-hand letters.
        # Require matching barlines and aligned letter positions.
        (a, gap), (b, gap2) = six
        def bars(bands):
            return ink[bands[0][0]:bands[-1][1]].mean(axis=0) > .93
        if abs(gap-gap2) < .05*gap and (bars(a) & bars(b)).sum() >= gap:
            first = read_system(ink, a, gap)
            # Do not discard another numeric row. At least half the aligned
            # columns must show the characteristic D/M/Z strokes instead.
            letters = 0
            for col in first:
                x = round(col["x"]*ink.shape[1])
                for s, _ in col["frets"]:
                    lo, hi = b[s-1]
                    mid = (lo+hi-1)/2
                    block = ink[round(mid-.5*gap):round(mid+.5*gap),
                                max(0,x-round(.48*gap)):x+round(.48*gap)]
                    if (block.sum(0).max() > .84*gap or
                            np.count_nonzero(block.sum(1) > .65*gap) >= .18*gap):
                        letters += 1
                        break
            if letters >= .55*len(first):
                return [first]
    if len(six) > 40 or (len(groups) != len(six) and [len(b) for b, _ in groups] != [5, 6] * len(six)):
        raise RecognitionError("谱表布局不一致，请检查原件。")
    if len(groups)==2*len(six):
        return [read_system(ink,bands,gap,staff) for staff,(bands,gap) in zip(groups[::2],six)]
    return [read_system(ink, bands, gap) for bands, gap in six]
