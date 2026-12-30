"""Read rhythmic evidence on six-string prints, independent of fret OCR."""
from dataclasses import dataclass

import cv2
import numpy as np


def spans(mask):
    return np.flatnonzero(np.diff(np.r_[False, mask, False].astype(np.int8))).reshape(-1, 2)


def eighth_rest(shape, gap):
    """A bulb on the left meets a thin descending diagonal, across a string."""
    h, w = shape.shape
    if not (.96*gap < h < 1.51*gap and .45*gap < w < .91*gap):
        return False
    top = shape[:round(.39*h)]
    middle = shape[round(.41*h):round(.65*h)]
    foot = shape[round(.8*h):]
    if not (top[:, :w//2].mean() > .44 and top[:, -max(2,w//4):].any(1).mean() > .45
            and middle.mean() < .43 and foot.mean() < .42):
        return False
    mx = np.nonzero(middle)[1].mean()
    fx = np.nonzero(foot)[1].mean()
    return mx > .51*w and .12*w < fx < mx-.08*w


def curved_flag(shape, gap):
    """A stem with a curved side branch. Ignore independent adjacent numbers."""
    h, w = shape.shape
    if not (1.65*gap <= h < 4*gap and .37*gap < w < 1.05*gap):
        return False
    shaft = shape[:, :max(2, round(.18*gap))]
    if shaft.any(1).mean() < .94 or shaft.mean(0).max() < .70:
        return False
    side = shape[:, round(.28*gap):]
    occupied = np.flatnonzero(side.any(axis=1))
    if not len(occupied):
        return False
    arc = occupied[-1] - occupied[0] + 1
    return (.67*gap < arc < 2.65*gap and occupied[0] < gap and
            shape[round(.66*gap):, -max(1, w//4):].any(1).sum() > .25*gap)


@dataclass
class Marks:
    top: int
    ink: np.ndarray
    masked: np.ndarray
    rests: list
    flags: list
    dots: list
    blocks: list


def wavy(shape, gap):
    """The arpeggio sign zigzags vertically, with two or more changes of side."""
    h, w = shape.shape
    if not (1.45*gap < h < 6.6*gap and .37*gap < w < 1.05*gap):
        return False
    if shape.mean(0).max() > .88 or shape.mean() < .18:
        return False
    centers = shape @ np.arange(w) / np.maximum(shape.sum(1), 1)
    sides = centers[(centers < .34*w) | (centers > .61*w)] > .5*w
    return np.count_nonzero(np.diff(sides)) >= 2


def separate(ink, bands, gap):
    """Bridge strokes across each string before classifying the entire component."""
    top = max(0, bands[0][0] - round(3.6*gap))
    strip = ink[top:bands[-1][1]+round(3.6*gap)].copy()
    for a, b in bands:
        lo, hi = a-top, b-top
        strip[lo:hi] = strip[lo-1] & strip[hi] if lo and hi < len(strip) else 0
    marks = Marks(top, strip, np.zeros_like(strip), [], [], [], [])
    signatures = []
    _, labels, boxes, _ = cv2.connectedComponentsWithStats(strip)
    for label, (x, y, w, h, area) in enumerate(boxes[1:], 1):
        x, y, w, h = map(int, (x, y, w, h))
        mid = (y+top+h/2-bands[0][0])/gap
        if .67*gap < w < 1.5*gap and 1.05*gap < h < 1.77*gap and .8 < mid < 4.2:
            signatures.append((x,y,w,h,mid))
        if .45*gap < w < 1.05*gap and .12*gap < h < .43*gap and area > .85*w*h:
            marks.blocks.append((x+w/2, y+top+h/2))
        if .35*gap < w < 1.05*gap and 1.45*gap < h < 6.6*gap:
            glyph = labels[y:y+h, x:x+w] == label
            if wavy(glyph, gap) and strip[y:y+h, x+w:x+w+round(gap)].any(1).mean() > .39:
                marks.masked[y:y+h,x:x+w] |= glyph.astype(np.uint8)
                continue
        if .13*gap < h < .4*gap and .13*gap < w < .4*gap and area > .46*w*h and .64 < w/h < 1.56:
            marks.dots.append((x+w/2, y+top+h/2))
        if w > 1.05*gap or w < .36*gap or h < .96*gap or h >= 4*gap:
            continue
        glyph = labels[y:y+h, x:x+w] == label
        if eighth_rest(glyph, gap):
            marks.rests.append((x+w/2, y+top+h/2))
        elif curved_flag(glyph, gap):
            marks.flags.append((x, y+top, -1))
        elif curved_flag(glyph[::-1], gap):
            marks.flags.append((x, y+top+h-1, 1))
        else:
            continue
        marks.masked[y:y+h, x:x+w] |= glyph.astype(np.uint8)
    # A printed time signature has two oversized, vertically aligned
    # figures centred between the middle strings, next to a bar or clef.
    for x,y,w,h,mid in signatures:
        if abs(mid-1.8) > .31:
            continue
        for a,b,c,d,bottom in signatures:
            if abs(bottom-3.18) > .31 or abs(a+c/2-x-w/2) > gap*.22:
                continue
            bars = ink[bands[0][0]:bands[-1][1],max(0,x-round(9*gap)):x]
            if bars.size and bars.mean(0).max() > .85:
                marks.masked[y:y+h,x:x+w] = 1
                marks.masked[b:b+d,a:a+c] = 1
    return marks

def beams(ink, x, end, gap, direction):
    """Probe on both sides of the end of a stem, allowing a sloping beam."""
    counts = [0]
    for side in (-1, 1):
        # A beam must actually reach the shaft. Nearby lettering can be
        # dark on several probe lines while separated by blank paper.
        ax = x + side*round(.17*gap)
        if (ax < 0 or ax >= ink.shape[1] or
                not ink[max(0,end-round(.32*gap)):end+round(.32*gap)+1, ax].any()):
            continue
        samples = []
        for delta in (.31, .43, .55):
            px = x + round(delta*side*gap)
            if px < 0 or px >= ink.shape[1]:
                continue
            lo = max(0, end-round(1.45*gap))
            hi = end+round(1.45*gap)+1
            depths = []
            for a,b in spans(ink[lo:hi, px]):
                depth = -direction * (lo+(a+b-1)/2-end)
                if .10*gap <= b-a < .70*gap and -.76*gap < depth < 1.38*gap:
                    depths.append(depth)
            depths.sort()
            if not depths or depths[0] > .92*gap:
                continue
            count = 1
            for a,b in zip(depths, depths[1:]):
                if not .32*gap < b-a < .93*gap:
                    break
                count += 1
            samples.append(count)
        if len(samples) >= 2:
            counts.append(sorted(samples)[-2])
    return max(counts)


def stem_value(marks, x, y, direction, gap):
    """Follow the shaft from a digit towards the flag or beam."""
    ink = marks.ink
    at = y - marks.top
    lo = max(0, round(x-.28*gap))
    hi = min(ink.shape[1], round(x+.28*gap)+1)
    candidates = []
    start = max(0, round(at-8*gap)) if direction < 0 else round(at)
    stop = round(at)+1 if direction < 0 else round(at+8*gap)
    mask = ink[start:stop,lo:hi].copy()
    # Do not close a two-pixel gap between a digit and its own stem.
    mask[np.abs(np.arange(start, start+len(mask))-at) < gap*.44] = 0
    if mask.size == 0:
        return None
    # One-pixel gaps at erased string crossings and after perspective correction.
    shafts = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((3,1),np.uint8),
                               borderType=cv2.BORDER_CONSTANT, borderValue=0)
    for i in np.flatnonzero(shafts.sum(0) > 1.08*gap):
        for a, b in spans(shafts[:,i]):
            near, far = (b-1, a) if direction < 0 else (a, b-1)
            distance = direction*(start+near-at)
            if .21*gap < distance < 1.04*gap and b-a > 1.08*gap:
                candidates.append((lo+int(i), start+int(far)))
    if not candidates:
        return None
    pxs, ends = zip(*candidates)
    if max(ends)-min(ends) > .78*gap:
        return None
    px = round(np.median(pxs))
    end = round(np.median(ends))
    if max(pxs)-min(pxs) > .28*gap and px not in pxs:
        return 2.
    if any(d == direction and abs(ax-px)<.24*gap and abs(ay-marks.top-end)<.4*gap
           for ax,ay,d in marks.flags):
        return .5
    count = beams(ink, px, end, gap, direction)
    if count > 3:
        return None
    return 1. / 2**count


def voice_values(marks, bands, gap, box):
    values = {}
    for sign, string in ((-1,min(box)), (1,max(box))):
        x0,x1,_ = box[string]
        x = (x0+x1-1)/2
        y = (sum(bands[string-1])-1)/2
        duration = stem_value(marks, x, y, sign, gap)
        if not duration:
            edge = bands[0] if sign == -1 else bands[-1]
            border = (sum(edge)-1)/2
            if abs(y-border) > .5*gap:
                duration = stem_value(marks, x, border, sign, gap)
        if duration:
            if any(.13*gap < dx-x1 < .78*gap and abs(dy-y) < .62*gap
                   for dx,dy in marks.dots):
                duration *= 1.5
            values[sign] = duration
    return values


def align_voices(values):
    """Merge the two printed clocks, preserving syncopation and sustained notes.

    A missing stem in one voice is allowed only while its previous note sounds.
    The two voices must coincide at the bar. No spacing or assumed meter.
    """
    voices = {key for column in values for key in column}
    if not voices or any(not column for column in values):
        return None
    clock = dict.fromkeys(voices, 0.)
    steps = []
    for column in values:
        instant = min(clock.values())
        if set(column) != {k for k,v in clock.items() if v == instant}:
            return None
        for voice, duration in column.items():
            clock[voice] += duration
        steps.append(min(clock.values())-instant)
    return steps if len(set(clock.values())) == 1 else None


def beamed_voice(ink, xs, edge, gap):
    """Read an uninterrupted row of detached stems joined by horizontal beams."""
    if edge < 2.7*gap or len(xs) < 2:
        return None
    y = edge-round(2.7*gap)
    band = ink[y:edge-round(.27*gap)]
    tips = []
    for x in xs:
        lo = max(0,round(x-.18*gap))
        lengths = band[:,lo:round(x+.18*gap)+1].sum(0)
        if not len(lengths) or lengths.max() < gap*1.28:
            return None
        px = lo + int(lengths.argmax())
        strokes = [a for a,b in spans(band[:,px]) if b-a > gap*1.2]
        if not strokes:
            return None
        tips.append((px, int(strokes[0])))
    links = []
    for (x,a),(z,b) in zip(tips,tips[1:]):
        if abs(a-b) > gap*.18 or z-x < .8*gap:
            links.append(False)
            continue
        area = band[min(a,b):max(a,b)+round(1.22*gap), x:z+1]
        rows = spans(area.mean(1) > .9)
        if len(rows) > 1:
            return None
        links.append(bool(len(rows) and .18*gap < rows[0][1]-rows[0][0] < .51*gap))
    lengths = np.diff([0]+[i+1 for i,linked in enumerate(links) if not linked]+[len(xs)])
    return [.5]*len(xs) if all(n in (2,4,8) for n in lengths) else None


def annotate_rhythm(ink, bands, gap, columns, boxes, marks, detached=()):
    if gap < 9 or not columns:
        return
    first, last = bands[0][0], bands[-1][1]
    xs = [col['x']*ink.shape[1] for col in columns]
    bars = [(a+b)/2 for a,b in spans(ink[first:last].mean(axis=0) > .92) if b-a < .60*gap]
    # A sufficiently long upstem may cross the entire staff on a bass note.
    bars = [x for x in bars if all(abs(x-u) > .50*gap for u in xs)]
    marks.dots = [(dx,dy) for dx,dy in marks.dots
                  if not any(abs(dx-bar) < .67*gap for bar in bars)]
    values = [voice_values(marks, bands, gap, box) for box in boxes]
    if not any(values) and not detached:
        return
    indices = sorted({0, len(xs), *(int(np.searchsorted(xs,b)) for b in bars)})
    aligned = set()
    full_rests = {}
    measures = []
    for left,right in zip(indices,indices[1:]):
        if right-left < 2:
            continue
        times = [v.copy() for v in values[left:right]]
        rests = []
        bar_start = max((x for x in bars if x < xs[left]), default=0)
        bar_end = min((x for x in bars if x > xs[right-1]), default=ink.shape[1])
        for rx,ry in marks.rests:
            if not (first-.85*gap < ry < last+.85*gap and bar_start < rx < bar_end):
                continue
            pos = int(np.searchsorted(xs[left:right],rx))
            nearest = min(range(len(times)), key=lambda j:abs(xs[left+j]-rx))
            if abs(xs[left+nearest]-rx) < .45*gap:
                voice = -1 if ry < (first+last)/2 else 1
                if voice in times[nearest]:
                    times[nearest].clear()
                    break
                times[nearest][voice] = .5
            else:
                rests.append(pos)
        steps = align_voices(times)
        if steps and any(len(v)==2 for v in times):
            aligned.update(range(left,right))
        if not rests and all(-1 in v for v in times):
            # In a complete beamed voice, the lower voice can add no other
            # onset. Avoid interpreting nearby italic finger labels as beams.
            if marks.blocks:
                steps = beamed_voice(ink, xs[left:right], first, gap) or steps
        if not steps and not rests and all(1 in v or -1 in v for v in times):
            # A chord tied across a bass beat has a new attack only below.
            # Read the bass clock through the end if no treble stem follows.
            last_up = max((j for j,v in enumerate(times) if -1 in v), default=-1)
            if (last_up > 0 and last_up+1 < len(times) and 1 in times[last_up]
                    and all(set(v)=={1} for v in times[last_up+1:])
                    and any(t["kind"] == "tie" for t in columns[left+last_up].get("techniques", []))):
                times[last_up][-1] = sum(v[1] for v in times[last_up:])
                steps = align_voices(times)
        if not steps:
            continue
        # Solo intervening rests extend the previous interval, never add pitches.
        if rests and (not all(len(v)==1 for v in times) or min(rests)==0):
            continue
        if (not any(t != 1 for t in steps) and not rests and len(times[0]) < 2
                and not (len(bars) >= 3 and all(set(v)=={1} for v in times)
                         and any(len(box) > 1 for box in boxes[left:right]))):
            # A row of bare verticals can also be a fingering diagram.
            continue
        for j,step in enumerate(steps):
            silent = .5 * rests.count(j+1)
            if step+silent <= 16:
                rhythm = {'step':step+silent}
                if silent:
                    rhythm['rest'] = silent
                columns[left+j]['rhythm'] = rhythm
        measures.append((left, right, sum(steps)+.5*len(rests)))
    # A whole-measure rest hangs from a line and is alone between two
    # barlines. Its length must be corroborated by both surrounding bars.
    for x,y in marks.blocks:
        if not first+1.7*gap < y < first+3.3*gap:
            continue
        i = int(np.searchsorted(xs, x))
        if not 0 < i < len(xs) or not (any(xs[i-1] < b < x for b in bars)
                                      and any(x < b < xs[i] for b in bars)):
            continue
        previous = next((v for l,r,v in measures if r == i), None)
        following = next((v for l,r,v in measures if l == i), None)
        rhythm = columns[i-1].get("rhythm")
        if not rhythm or not previous or previous != following or i-1 in full_rests or rhythm["step"]+previous > 16:
            columns[i-1].pop("rhythm", None)
            continue
        full_rests[i-1] = previous
    for i, duration in full_rests.items():
        rhythm = columns[i].get("rhythm")
        if rhythm and "rest" not in rhythm:
            rhythm.update(step=rhythm["step"]+duration, rest=duration)
    apply_detached(columns, detached, ink.shape[1], gap, aligned)


def detached_groups(ink, bands, gap, classify):
    """Read detached beam groups by their stems. A numeral 3 changes the ratio."""
    from musicxml_reference import RecognitionError
    groups = []
    for direction in (-1, 1):
        border = bands[0][0] if direction == -1 else bands[-1][1]
        strip = (ink[max(0,border-round(3.7*gap)):border][::-1] if direction < 0
                 else ink[border:border+round(3.7*gap)])
        if not strip.size:
            continue
        _, labels, boxes, _ = cv2.connectedComponentsWithStats(strip)
        for label, (x,y,w,h,_) in enumerate(boxes[1:],1):
            x,y,w,h = map(int,(x,y,w,h))
            if not (.07*gap < y < .62*gap and .78*gap < h < 2.38*gap and 1.5*gap < w < gap*30):
                continue
            body = labels[y:y+h,x:x+w] == label
            if body[-max(2,round(.15*gap)):].mean() < .86:
                continue
            stems = spans(body.mean(0) >= .91)
            if not 2 <= len(stems) <= 8 or stems[0,0] > gap*.2 or w-stems[-1,1] > gap*.2:
                continue
            if np.max(stems[:,1]-stems[:,0]) > .27*gap:
                continue
            counts = [0]*len(stems)
            for j, ((_,start),(end,_)) in enumerate(zip(stems,stems[1:])):
                if end-start < .39*gap:
                    break
                bars = spans(body[:,start:end].mean(1) > .86)
                if not 1 <= len(bars) <= 3 or np.min(bars[:,1]-bars[:,0]) < .14*gap:
                    break
                counts[j] = max(counts[j],len(bars))
                counts[j+1] = len(bars)
            if not all(counts):
                continue
            steps = [2.**-n for n in counts]
            center = x+w/2
            triplet = False
            for u,v,c,d,_ in boxes[1:]:
                if (abs(u+c/2-center) < .59*gap and y+h < v < y+h+.55*gap
                        and .33*gap < c < .98*gap and .55*gap < d < 1.15*gap):
                    digit = strip[v:v+d,u:u+c]
                    try:
                        triplet = classify(digit[::-1] if direction < 0 else digit) == 3
                    except RecognitionError:
                        pass
                    if triplet:
                        break
            if triplet and sum(steps) == 1.5:
                steps = [t*2/3 for t in steps]
            elif triplet or len(stems)==3 and len(set(steps))==1:
                steps = None
            groups.append(([x+(a+b)/2 for a,b in stems],steps))
    return groups


def apply_detached(columns, groups, width, gap, aligned=()):
    if not groups:
        return
    xs = np.array([c['x']*width for c in columns])
    for stems,steps in groups:
        radius = min(.64*gap, .51*min(np.diff(stems)))
        indices = np.flatnonzero((xs>stems[0]-radius) & (xs<stems[-1]+radius))
        if len(indices) != len(stems) or np.max(abs(xs[indices]-stems)) > radius:
            continue
        # A dotted or resting second voice can prove the duration of a
        # group of three ordinary eighths. Retain that independent evidence.
        if steps is None and all(i in aligned for i in indices):
            continue
        for k,i in enumerate(indices):
            if steps is None:
                columns[i].pop('rhythm', None)
            elif not columns[i].get('rhythm', {}).get('rest'):
                columns[i]['rhythm'] = {'step':steps[k]}
