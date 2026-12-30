"""Local evidence shared by the staff and TAB readers. Coordinates are in pixels."""

import cv2
import numpy as np


def clear_fingerings(gray, bgr, tab):
    """Mask repeated coloured annotations next to black frets, never a line of coloured digits."""
    strings, gap = tab
    lo = max(0, strings[0][0] - round(gap * 1.2))
    hi = min(len(gray), strings[-1][1] + round(gap * 1.2))
    area = gray[lo:hi]
    chroma = np.ptp(bgr[lo:hi], axis=2)
    bright = np.uint8(chroma > 64)
    if bright.mean() > 0.1 or bright.sum() < gap * gap * 0.32:
        return
    pad = max(1, round(gap * 0.14))
    mask = cv2.dilate(bright, np.ones((2 * pad + 1, 2 * pad + 1), np.uint8))
    _, labels, boxes, _ = cv2.connectedComponentsWithStats(mask)
    keep = []
    anchors = 0
    for j, (x, y, w, h, a) in enumerate(boxes[1:].tolist(), 1):
        if not (0.38 * gap < w < 2.9 * gap and 0.72 * gap < h < 4.5 * gap and a > gap * gap * 0.22):
            continue
        region = labels[y : y + h, x : x + w] == j
        if (
            chroma[y : y + h, x : x + w][region].max() < 115
            or (area[y : y + h, x : x + w][region] < 90).sum() < gap * gap * 0.05
        ):
            continue
        keep.append(j)
        # A neighbouring monochrome glyph, separated from the coloured annotation.
        side = np.s_[y : y + h, x + w : x + w + round(1.15 * gap)]
        if ((area[side] < 110) & (mask[side] == 0)).any(1).sum() > 0.62 * gap:
            anchors += 1
    if len(keep) >= 2 and (
        anchors >= 2 or (anchors and len(keep) >= 3 and any(boxes[j, 3] > 2.6 * gap for j in keep))
    ):
        # A fingering may obscure a thin barline. Restore only a line
        # with long, collinear runs on both sides of the annotation.
        remove = np.isin(labels, keep)
        sub = area[strings[0][0] - lo : strings[-1][1] - lo]
        cut = remove[strings[0][0] - lo : strings[-1][1] - lo]
        vertical = ((sub < 150) | cut).all(0) & ((sub < 150).mean(0) > 0.65)
        area[remove] = 255
        sub[:, vertical] = 0


def tab_clef(ink, tab, left, x, z):
    """A stylised TAB can have a common vertical spine as tall as a bar."""
    strings, gap = tab
    if not 0.45 * gap < x - left < 2.6 * gap or z - x > 0.34 * gap:
        return False
    y0, y1 = strings[0][1], strings[-1][0]
    pad = round(0.78 * gap)
    cap = ink[y0 : y0 + round(0.35 * gap), max(0, x - pad) : z + pad]
    bowls = ink[y1 - round(1.8 * gap) : y1, z + round(0.12 * gap) : z + pad]
    return (
        cap.size
        and bowls.size
        and cap.sum(1).max() > 0.68 * gap
        and bowls.any(1).mean() > 0.62
        and bowls.any(0).sum() > 0.33 * gap
    )


def _glyphs(ink, bands, scale):
    top = bands[0][0]
    first = max(0, top - round(2.1 * scale))
    area = ink[first : bands[-1][1] + round(scale * 3)].copy()
    for a, b in bands:
        if a > 0 and b < len(ink):
            # Preserve sloping tails interrupted by a thick line.
            rad = b - a
            area[a - first : b - first] = cv2.dilate(
                ink[a - 1 : a], np.ones((1, 2 * rad + 1), np.uint8)
            ) & cv2.dilate(ink[b : b + 1], np.ones((1, 2 * rad + 1), np.uint8))
        else:
            area[a - first : b - first] = 0
    for x, y, w, h, a in cv2.connectedComponentsWithStats(area)[2].tolist()[1:]:
        if not (0.57 * scale < w < 1.32 * scale and 0.16 < a / w / h < 0.6):
            continue
        glyph = area[y : y + h, x : x + w]
        if 2.27 * scale < h < 3.48 * scale and h > 2.05 * w and glyph.mean(0).max() < 0.91:
            value = 1.0
        elif (
            1.28 * scale < h < 2.10 * scale
            and 1.23 < h / w < 2.25
            and glyph[: h // 2].mean() > glyph[h // 2 :].mean() * 1.25
            and glyph[-h // 4 :].any(0).sum() < 0.78 * w
        ):
            value = 0.5
        else:
            continue
        yield (x, y + first, w, h), value, glyph


def staff_pauses(ink, staff):
    """Isolated rests centred on a shared staff rhythm."""
    bands, gap = staff
    return [
        (x + w / 2, value)
        for (x, y, w, h), value, _ in _glyphs(ink, bands, gap)
        if 1.35 * gap < y + h / 2 - bands[0][0] < 2.75 * gap
    ]


def _dot(ink, x, y, gap):
    # Augmentation dot to the right of the lobe, clear of the rest.
    radius = round(0.67 * gap)
    patch = ink[max(0, y - radius) : y + radius, x + 1 : x + round(1.02 * gap)]
    if not patch.size:
        return False
    return any(
        0.2 * gap <= w <= 0.53 * gap
        and 0.2 * gap <= h <= 0.53 * gap
        and a > 0.59 * w * h
        and u > 0
        and v > 0
        and v + h < len(patch)
        for u, v, w, h, a in cv2.connectedComponentsWithStats(patch)[2][1:].tolist()
    )


def paired_rests(ink, staff, tab):
    """Require the same printed rest at the same x in both notations."""
    bands, gap = staff
    strings, spacing = tab
    if gap < 6 or not 0.8 < spacing / gap < 2.5:
        return []
    upper = list(_glyphs(ink, bands, gap))
    matches = []
    for box, value, shape in _glyphs(ink, strings, gap):
        x, y, w, h = box
        pos = (y + h / 2 - strings[0][0]) / spacing
        if not -0.6 < pos < 5.6:
            continue
        for (u, v, s, t), length, ref in upper:
            if (
                length != value
                or abs(u + s / 2 - x - w / 2) > 0.35 * gap
                or abs(h - t) > 0.44 * gap
                or abs(s - w) > 0.3 * gap
            ):
                continue
            level = (v + t / 2 - bands[0][0]) / gap
            if not -1 < level < 6 or abs(level - pos) > 1.6:
                continue
            resized = cv2.resize(ref, (w, h), interpolation=cv2.INTER_NEAREST)
            if np.mean(resized != shape) > 0.30:
                continue
            central = abs(pos - 2.5) < 0.55 and abs(level - 2) < 0.75
            direction = None if central else int(level > 2.45)
            if value == 0.5 and _dot(ink, x + w, y, gap) and _dot(ink, u + s, v, gap):
                value = 0.75
            matches.append((box, direction, value))
            break
    return matches
