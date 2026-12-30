"""Conservative fallback for aligned, printed standard notation above a TAB."""
from collections import Counter

import cv2
import numpy as np


def _whole_ending(clean, xs, gap, top):
    """A stemless chord alone between barlines, with multiple open noteheads."""
    mid = round(xs[-1])
    body = clean[top:top+round(4*gap)]
    bars = np.flatnonzero(body.mean(axis=0) > .86)
    before = bars[(bars > xs[-2]+1.2*gap) & (bars < mid-1.5*gap)]
    after = bars[bars > mid+1.5*gap]
    if not len(before) or not len(after):
        return False
    r = round(1.3*gap)
    left = mid-r
    block = clean[max(0, top-round(gap)):top+round(6.25*gap), left:mid+r]
    block = cv2.morphologyEx(block, cv2.MORPH_CLOSE, np.ones((1, int(.45*gap)|1), np.uint8))
    # A ledger line may split the last hole. Require two unbroken bowls.
    holes = []
    for x, y, w, h, area in cv2.connectedComponentsWithStats(1-block)[2][1:]:
        if (min(x, y) and x+w < block.shape[1] and y+h < len(block)
                and .48*gap <= w <= 1.22*gap and .51*gap <= h <= gap
                and abs(x+w/2-r) <= .48*gap and area > .27*gap*gap):
            holes.append((x+w/2, y+h/2))
    if len(holes) < 2 or np.ptp([x for x,y in holes]) > .23*gap:
        return False
    # Chords in close position can have touching heads. A sustained stem
    # detached from their shared envelope rules out the whole-note reading.
    vertical = cv2.morphologyEx(block, cv2.MORPH_OPEN, np.ones((int(2.2*gap)|1,1),np.uint8),
                                borderType=cv2.BORDER_CONSTANT, borderValue=0)
    if np.any(vertical.any(1) & (block.sum(1) < .35*gap)):
        return False
    return not np.any(body[:, mid+r:after[0]-round(.15*gap)].sum(0) > .13*gap)


def _beams(clean, a, b, gap):
    """Count the ink bands running between two stem tips, allowing for tilt."""
    x, y = a[:2]
    end, stop = b[:2]
    if end-x < 1.2*gap or abs(stop-y) > .55*(end-x):
        return None
    pad = round(.25*gap)
    xs = np.arange(x+pad, end-pad+1)
    ys = np.rint(y + (xs-x)*(stop-y)/(end-x)).astype(int)
    offsets = np.arange(-pad, round(2*gap))
    if ys.min() < pad or ys.max()+offsets[-1] >= len(clean):
        return None
    slopes = clean[ys + offsets[:, None], xs]
    profile = slopes.mean(axis=1)
    edges = np.flatnonzero(np.diff(np.r_[False, profile >= .78, False]))
    bands = edges.reshape(-1, 2)
    if not 1 <= len(bands) <= 2 or abs(bands[0, 0]-pad) > .22*gap:
        return None
    for start, stop in bands:
        if not .22*gap <= stop-start <= .72*gap or not slopes[start:stop].any(axis=0).all():
            return None
    if len(bands) == 2 and not .58*gap <= bands[1, 0]-bands[0, 0] <= 1.08*gap:
        return None
    # A partial extra beam (hook) cannot be assigned to both neighbours.
    after = bands[-1, 1] + round(.12*gap)
    if np.count_nonzero(profile[after:] > .16) >= .20*gap:
        return None
    return len(bands)


def _read(clean, xs, gap, top):
    """Read a continuous voice whose noteheads sit to the left of its stems."""
    _, labels, components, _ = cv2.connectedComponentsWithStats(clean)
    vertical = cv2.morphologyEx(clean, cv2.MORPH_OPEN, np.ones((int(2.23*gap)|1, 1), np.uint8),
                                borderType=cv2.BORDER_CONSTANT, borderValue=0)
    boxes = cv2.connectedComponentsWithStats(vertical)[2]
    stems = [None] * len(xs)
    shafts = []
    for x, y, w, h, _ in boxes[1:]:
        x, y, w, h = map(int, (x, y, w, h))
        mid = x + w//2
        label = int(labels[y+h//2, mid])
        shafts.append((mid, y, label))
        if w > .30*gap or y == 0 or y+h >= len(clean) or h > 9.6*gap:
            continue
        i = int(np.searchsorted(xs, mid-.27*gap))-1
        if i < 0 or not .30*gap <= mid-xs[i] <= 1.08*gap:
            continue
        # Require a real notehead at the TAB abscissa. A bare line, clef,
        # barline or a graphic running in the adjacent staff is insufficient.
        end = y+h
        if not top-3.3*gap < end < top+8*gap:
            continue
        head = clean[max(0, end-round(.6*gap)):end+round(.6*gap),
                     round(xs[i]-.42*gap):round(xs[i]+.42*gap)]
        if not head.size or head.mean() < .32:
            continue
        if stems[i] is not None:
            return None
        stems[i] = (mid, y, end, label, head.mean())
    if any(s is None for s in stems):
        return None

    used = Counter(s[3] for s in stems)
    if 0 in used:
        return None
    group_sizes = set(used.values())
    regular = len(used) >= 2 and group_sizes in ({2}, {4})
    # Count all stems belonging to each beam group, including those between
    # two correctly aligned notes. A missed TAB digit must invalidate the row.
    assigned = {(s[0], s[1]) for s in stems}
    for mid, y, label in shafts:
        if label not in used or (mid, y) in assigned:
            continue
        j = int(np.searchsorted(xs, mid-.26*gap))
        if j < len(xs) and abs(xs[j]-mid) < gap*.26:
            continue  # thick vertical stroke through stacked filled heads
        i = int(np.searchsorted(xs, mid))
        if (i == len(xs) or not .27*gap < xs[i]-mid < .95*gap
                or stems[i][3] != label or y < stems[i][2]-.75*gap):
            return None
    for index, (x, y, w, h, area) in enumerate(components[1:], 1):
        if index in used or x+w < xs[0]-.65*gap or x > xs[-1]+2*gap:
            continue
        if w < .8*gap and y < top+.35*gap and y+h > top+3.5*gap and area > w*h*.30:
            continue  # barline
        if w <= .14*gap and h > 2*w:
            continue  # broken hairline bar
        if h <= 1.4*gap and w <= gap and (y+h < top or y > top+4.55*gap):
            continue  # measure numbers or fingerings outside the staff
        j = int(np.searchsorted(xs, x+.5*w))
        distance = min(abs(xs[k]-x-w/2) for k in (j-1,j) if 0 <= k < len(xs))
        if distance < .35*gap and 1.25*gap < w < 2.3*gap and h < .22*gap and (y < top or y > top+4*gap):
            continue  # ledger line
        if regular and distance < .4*gap and gap < w < 2*gap and h > 2.6*gap:
            continue  # parallel voice with a separate stem on the same onset
        if (regular and group_sizes == {4} and y > top+gap
                and (distance < .62*gap and w > .7*gap and h > 1.15*gap
                     or area < .05*gap*gap and area < .45*w*h
                     or .65*gap < w < .95*gap and 2.5*gap < h < 3.5*gap)):
            # Separate upper staff voice with coincident attacks and accidentals.
            # A rest in that voice is not a gap in the continuous beamed voice.
            continue
        if j < len(xs) and .78*gap < xs[j]-x-.5*w < 1.7*gap and w < .95*gap and .85*gap < h < 2.35*gap:
            continue  # small fingering numeral immediately left of the note
        # Unattached rests, dots, extra onsets or unrecognised signs.
        if area >= .029*gap*gap and y+h > top-.85*gap and y < top+4.85*gap:
            return None
        i = int(np.searchsorted(xs, x + .5*w))-1
        if i >= 0 and x-xs[i] <= 2*gap and abs(y+h/2-stems[i][2]) <= gap and area > .028*gap*gap:
            return None

    beams = [0] * len(stems)
    for i, (a, b) in enumerate(zip(stems, stems[1:])):
        if a[3] != b[3]:
            continue
        count = _beams(clean, a, b, gap)
        if not count:
            return None
        beams[i] = max(beams[i], count)
        beams[i+1] = count
    # An isolated figure of three beamed notes may be a triplet. Do not
    # interpret it as straight eighths even if the bracket is too faint.
    if 3 in group_sizes:
        return None
    for i, (x, y, end, label, fill) in enumerate(stems):
        if beams[i]:
            continue
        # A quarter must have a filled head, an isolated stem and no flag.
        left, first, width, height, _ = components[label]
        if (fill < .60 or width > 2.25*gap or left+width > x+.32*gap
                or first+height > end+.85*gap or end-y > 5.3*gap):
            return None
        tip = clean[y:y+round(1.7*gap), x-round(.65*gap):x+round(.65*gap)]
        if tip.sum(axis=1).max() > .31*gap:
            return None
    return [2.**-n for n in beams]


def staff_steps(ink, staff_bands, staff_gap, columns):
    """Return quarter-note intervals only when a voice covers every TAB column.

    A second stem sharing a beamed onset is harmless. Independent intervening
    attacks, rests, dots, flags and ambiguous beams invalidate the entire row.
    """
    gap = float(staff_gap)
    if len(staff_bands) != 5 or not 7 <= gap <= 150 or len(columns) < 2:
        return None
    xs = np.array([c["x"]*ink.shape[1] for c in columns])
    if (not np.all(np.isfinite(xs)) or xs[0] < gap or xs[-1]+gap >= ink.shape[1]
            or np.min(np.diff(xs)) < gap*1.25):
        return None
    first, last = staff_bands[0][0], staff_bands[-1][1]
    if first < 1 or last >= len(ink) or abs(last-first-4*gap) > .45*gap:
        return None
    start = max(0, first-round(5*gap))
    clean = ink[start:last+round(4.6*gap)].copy()
    for a, b in staff_bands:
        clean[a-start:b-start] = ink[a-1] & ink[b]
    ending = _whole_ending(clean, xs, gap, first-start)
    if ending:
        xs = xs[:-1]
    steps = _read(clean, xs, gap, first-start)
    if steps:
        return steps + ([4.] if ending else [])
    # Turn a down-stem system upside down and require the same full alignment.
    # Long down stems can extend farther into the lower margin. Restrict that
    # extra band to the down-stem pass to avoid pulling in the next TAB row.
    clean = np.vstack((clean, ink[start+len(clean):last+round(6.5*gap)]))
    turned = _read(cv2.rotate(clean, cv2.ROTATE_180), ink.shape[1]-xs[::-1], gap, len(clean)-last+start)
    return turned[::-1] + ([4.] if ending else []) if turned else None
