"""Read visible TAB marks only. Do not create extra notes from ornamental lines."""
import cv2
import numpy as np


def _mark(col, string, kind):
    marks = col.setdefault("techniques", [])
    item = {"string": string, "kind": kind}
    if item not in marks:
        marks.append(item)


def _arc(mask, x1, x2, y, gap, side):
    """Test a curved connector above or below a pair of fret labels."""
    span = x2-x1
    if not 1.25*gap < span < 16*gap:
        return False
    steps = max(14, round(span))
    t = np.linspace(.04, .96, steps)
    xs = np.rint(x1 + t*span).astype(int)
    # Require points near both tips and a clear, displaced crown. An ordinary
    # staff, beam or a pair of neighbouring digits must not create a slur.
    radius = max(1, round(gap*.077))
    for depth in (.61, .84, 1.12):
        for rise in ((.26, .44, .61) if span < 6*gap else (.44, .72, .94, 1.12, 1.32)):
            ys = np.rint(y + side*gap*(depth + rise*4*t*(1-t))).astype(int)
            if ys.min() < 0 or ys.max() >= len(mask):
                continue
            hit = mask[ys, xs].copy()
            for offset in range(1, radius+1):
                hit |= mask[np.maximum(ys-offset, 0), xs] | mask[np.minimum(ys+offset, len(mask)-1), xs]
            if hit.mean() > .67 and all(part.mean() >= .43 for part in np.array_split(hit, 3)):
                return True
    # Short arcs may coincide with the centre of a neighbouring string.
    # Require two sloping tips above the same gap in the printed line.
    if gap < 16 and span <= 3*gap:
        contour = np.rint(y + side*gap*(.72 + .36*4*t*(1-t))).astype(int)
        if contour.min() > 0 and contour.max()+1 < len(mask):
            hit = mask[contour,xs] | mask[contour-side,xs] | mask[contour+side,xs]
            if hit.mean() > .61 and min(hit[:4].mean(),hit[-4:].mean()) >= .5:
                return True
    return False


def _slope(mask, x1, x2, y, gap):
    """Trace a slanted line, excluding the shaft of the string itself."""
    lo = max(0, round(y - gap*.42))
    hi = round(y + gap*.42) + 1
    if x2-x1 < gap*.63:
        return None
    yy, xx = np.nonzero(mask[lo:hi, x1:x2])
    if len(xx) < max(4, gap*.43):
        return None
    dx = int(np.ptp(xx))
    if dx < .6*gap or dx < .30*(x2-x1) or np.ptp(yy) < max(2, .16*gap):
        return None
    centered = xx - xx.mean()
    slope = np.dot(centered, yy-yy.mean()) / max(1, np.dot(centered, centered))
    # Both sides of a slide should extend beyond the original line.
    offset = y-lo
    if not (yy.min() < offset-.06*gap and yy.max() > offset+.06*gap):
        return None
    if not .035 < abs(slope) < .76:
        return None
    residual = yy-yy.mean() - centered*slope
    if np.std(residual) > max(.76, .055*gap) or np.std(residual) > np.std(yy)*.65:
        return None
    return "slideUp" if slope < 0 else "slideDown"


def _letter(block, x, gap):
    """Find an isolated H or P centred between adjacent TAB columns."""
    left = max(0, round(x - .9*gap))
    patch = block[:, left:round(x + .9*gap)]
    if not patch.size:
        return None
    _, _, stats, _ = cv2.connectedComponentsWithStats(patch)
    for a, b, w, h, _ in stats[1:]:
        if (not .52*gap < h < 1.16*gap or not .53*h < w < 1.38*h
                or abs(left + a + w/2 - x) > .37*gap or h < 6):
            continue
        glyph = patch[b:b+h, a:a+w]
        # Italic type leans to the right. Compare stems, crossbar and bowl.
        core = glyph[1:-1]
        left_stem = core[:, :w//2].any(axis=1)
        right_stem = core[:, (w+1)//2:].any(axis=1)
        if not left_stem.all():
            continue
        bridge = glyph[h//3:2*h//3+1].sum(axis=1).max()
        if right_stem.all() and bridge > .64*w and core.sum(axis=1).min() < .6*w:
            return "hammer"
        if (right_stem[:h//2-1].mean() > .65 and not right_stem[-max(1,h//4):].any()
                and bridge > .34*w and glyph[0].sum() > .28*w):
            return "pull"
    return None


def _palm_mute(ink, cols, top, gap):
    """P.M. with a dashed extension; only mark columns under its printed range."""
    start = max(0, round(top - 2.6*gap))
    patch = ink[start:max(0, round(top-.25*gap))]
    if not patch.size:
        return
    _, _, stats, _ = cv2.connectedComponentsWithStats(patch)
    letters = [(x,y,w,h) for x,y,w,h,_ in stats[1:] if .58*gap < h < 1.34*gap and .45*h < w < 1.5*h]
    dashes = [(x,y+h/2) for x,y,w,h,_ in stats[1:] if .28*gap <= w < 1.2*gap and h < .2*gap and w > 3*h]
    for x,y,w,h in letters:
        p = patch[y:y+h, x:x+w]
        if not p[:, :w//2].any(axis=1).all() or p[round(.65*h):-1, w*2//3:].any():
            continue
        for a,b,c,d in letters:
            if not x+w <= a < x+w+gap or abs(b-y) > .16*gap or c < .86*d or abs(h-d) > .2*gap:
                continue
            m = patch[b:b+d, a:a+c]
            if not m[:, :c//3].any(axis=1).all() or not m[:, -c//3:].any(axis=1).all():
                continue
            end = a+c
            for vx,vy in sorted(dashes):
                if 0 < vx-end < gap*3 and abs(vy-b-d/2) < gap*.18:
                    end = vx
            if end > a+c+gap:
                for col in cols:
                    if x-gap*.3 <= col["x"]*ink.shape[1] <= end+gap*.6:
                        for string,_ in col["frets"]:
                            _mark(col, string, "mute")


def _diamond(ink, x, top, gap):
    """A filled diamond notehead on a matching five-line staff above TAB."""
    lo = max(0, round(top-11*gap))
    hi = round(top-1.5*gap)
    if hi-lo < 3*gap or gap < 10:
        return False
    staff = ink[lo:hi]
    edges = np.flatnonzero(np.diff(np.r_[False,staff.mean(axis=1)>.4,False].astype(int)))
    rows = edges.reshape(-1,2).mean(axis=1)
    if len(rows) < 5 or not np.all((np.diff(rows[-5:]) > .48*gap) & (np.diff(rows[-5:]) < .85*gap)):
        return False
    # Diamond corners taper linearly on all four sides. Elliptical noteheads
    # have broader shoulders and do not match the outer empty corner samples.
    left = max(0, round(x - 1.1*gap))
    region = staff[max(0, round(rows[-5]-2*gap)):round(rows[-1]+1.7*gap), left:round(x+1.1*gap)]
    size = round(1.24*gap) | 1
    if min(region.shape) < size:
        return False
    u = np.arange(size) - size//2
    r = abs(u[None,:])/.43 + abs(u[:,None])/.49
    template = (r < gap).astype(np.uint8)
    return cv2.matchTemplate(region, template, cv2.TM_CCOEFF_NORMED).max() > .77


def _wide_bend(mask, edge, y, gap, first):
    """An upward arrow above TAB with a curved tail reaching the source fret."""
    if gap < 10:
        return False
    base = max(0, round(first - .18*gap))
    top = max(0, round(first-2.5*gap))
    patch = mask[top:base,edge:edge+round(5.2*gap)]
    if not patch.size:
        return False
    _, _, stats, _ = cv2.connectedComponentsWithStats(patch)
    for a,b,w,h,_ in stats[1:]:
        if not .35*gap < w < 4.8*gap or h < .53*gap:
            continue
        shape = patch[b:b+h, a:a+w]
        tip = shape[:max(4,round(.75*gap))]
        widths = tip.sum(axis=1)
        peak = int(widths.argmax())
        if not .21*gap < peak < .73*gap or not .32*gap < widths[peak] < .85*gap:
            continue
        xs = np.flatnonzero(tip[peak])
        # Reject printed counts such as 2 and 4: an arrowhead widens from
        # a centred tip, without the open counter or second peak of a digit.
        if (not len(xs) or widths[0] > widths[peak]*.6
                or abs(np.flatnonzero(tip[0]).mean() - xs.mean()) > max(1., .16*widths[peak])
                or np.min(np.diff(widths[:peak+1].astype(int))) < -1):
            continue
        end = round(edge + a + xs.mean())
        start = top+b+peak
        if end-edge < gap*.9 or y-start < gap*.7:
            continue
        # Quarter ellipse, with a steep shaft that turns onto the fret's string.
        for depth, exponent in ((.01, 1.), (.19, .6), (.19, 1.)):
            angle = np.linspace(.02,1.55,60)
            xx = np.rint(edge + (end-edge)*np.sin(angle)**exponent).astype(int)
            yy = np.rint(y-depth*gap - (y-depth*gap-start)*(1-np.cos(angle)**exponent)).astype(int)
            radius = max(1, round(gap*.12))
            if min(yy) < radius or max(yy)+radius >= len(mask) or min(xx) < radius:
                continue
            hit = np.zeros(len(xx),bool)
            for off in range(-radius,radius+1):
                hit |= mask[yy,np.minimum(xx+off, mask.shape[1]-1)] > 0
                hit |= mask[yy+off,xx] > 0
            if hit.mean() >= .70 and min(t.mean() for t in np.array_split(hit,3)) > .47:
                return True
    return False


def _bend(ink, edge, y, gap):
    """Look for a rising curve ending in a filled arrowhead above the fret."""
    if gap < 12:
        return False
    top = max(0, round(y - 2.5*gap))
    left = edge + 1
    patch = ink[top:round(y + .15*gap), left:left+round(2.5*gap)]
    if min(patch.shape) < gap:
        return False
    # A tip has a widening base, a narrower shaft, then curves left.
    count, _, stats, _ = cv2.connectedComponentsWithStats(patch)
    for x, a, w, h, _ in stats[1:count]:
        if (x > .42*gap or not .68*gap <= w <= 2.35*gap or h < gap*.92
                or top+a+h < y-.26*gap or a <= 0):
            continue
        region = patch[a:a+h, x:x+w]
        tip = region[:round(.52*gap)]
        widths = tip.sum(axis=1)
        peak = int(widths.argmax())
        if (peak < .14*gap or not .2*gap <= widths[peak] < .64*gap
                or widths[0] > .7*widths[peak]):
            continue
        y0, x0 = np.nonzero(region)
        crown = x0[y0 <= peak]
        stem = x0[(y0 > peak+.08*gap) & (y0 < .70*h)]
        foot = x0[y0 >= .86*h]
        if (len(stem) and crown.mean() > w*.61 and stem.mean() > w*.56
                and foot.min() < w*.25 and np.std(stem) < gap*.16):
            return True
    return False


def _arrows(ink, cols, first, gap):
    """A row of narrow vertical arrowheads with a stem indicates pick direction."""
    start = max(0, round(first - 2.7*gap))
    end = round(first - .45*gap)
    if end-start < gap*.7:
        return
    _, _, stats, _ = cv2.connectedComponentsWithStats(ink[start:end])
    marks = []
    for x, y, w, h, _ in stats[1:]:
        if not (.27*gap <= w <= .85*gap and .7*gap <= h <= 1.65*gap and h >= 1.4*w):
            continue
        widths = ink[start+y:start+y+h, x:x+w].sum(axis=1)
        if widths.min() <= 0 or widths.max() < w*.57:
            continue
        # The shaft has constant width. The arrowhead tapers towards the tip.
        tail = max(2, int(h*.40))
        top, bottom = np.mean(widths[:tail]), np.mean(widths[-tail:])
        if max(top,bottom) < 1.22*min(top,bottom):
            continue
        col = min(cols, key=lambda c: abs(c["x"]*ink.shape[1] - (x+w/2)))
        if abs(col["x"]*ink.shape[1] - (x+w/2)) < .38*gap:
            marks.append((col, "pickDown" if bottom > top else "pickUp"))
    if len(marks) >= 3 and len(marks) >= .5 * len(cols):
        for col, kind in marks:
            for string, _ in col["frets"]:
                _mark(col, string, kind)


def annotate(ink, bands, gap, cols, boxes):
    """All coordinates are in the rectified image until the reader returns."""
    first = bands[0][0]
    last = bands[-1][1]
    start = max(0, round(first - 2.7*gap))
    end = round(bands[-1][1] + 2*gap)
    block = ink[start:end]
    vertical = cv2.morphologyEx(block, cv2.MORPH_OPEN, np.ones((round(gap*1.45) | 1,1), np.uint8))
    mask = block & ~vertical
    for a,b in bands:
        density = block[a-start:b-start].mean(axis=1)
        # Remove the actual centre of antialiased strings, retaining slur tips.
        mask[a-start:b-start][density > .35] = 0
    _arrows(ink, cols, bands[0][0], gap)
    _palm_mute(ink, cols, first, gap)
    for i, col in enumerate(cols):
        letter = None
        if i and (col["x"] - cols[i-1]["x"])*ink.shape[1] > 1.4*gap:
            mid = (col["x"] + cols[i-1]["x"])*ink.shape[1]/2
            letter = _letter(ink[start:max(0, round(first-.1*gap))], mid, gap)
            if not letter:
                letter = _letter(ink[last:round(last+1.7*gap)], mid, gap)
        for string, fret in col["frets"]:
            x, z, harmonic = boxes[i][string]
            if harmonic or fret < 0:
                _mark(col, string, "harmonic" if harmonic else "mute")
                continue
            a,b = bands[string-1]
            y = (a+b-1)/2-start
            if ((string == 1 and _bend(block, z, y, gap))
                    or _wide_bend(block, z, y, gap, first-start)):
                _mark(col, string, "bend")
                continue
            if len(cols) == 1 and len(col["frets"]) == 1 and _diamond(ink, (x+z)/2, first, gap):
                _mark(col, string, "harmonic")
                continue
            prev = boxes[i-1].get(string) if i else None
            if prev:
                left, right, _ = prev
                before = dict(cols[i-1]["frets"])[string]
                if before >= 0 and not prev[2] and x-right < 16*gap:
                    line = _slope(mask, right+1, x-1, y, gap)
                    if line:
                        _mark(col, string, line)
                        continue
                    if any(_arc(mask, (left+right)/2, (x+z)/2, y, gap, s) for s in (-1, 1)):
                        _mark(col, string, "hammer" if fret > before else "pull" if fret < before else "tie")
                        continue
            if (i > 1 and string in boxes[i-2] and prev and before >= 0
                    and not prev[2] and not boxes[i-2][string][2]
                    and dict(cols[i-2]["frets"])[string] >= 0):
                x0, x1, _ = boxes[i-2][string]
                if any(_arc(mask, (x0+x1)/2, (x+z)/2, y, gap, s) for s in (-1, 1)):
                    before = dict(cols[i-2]["frets"])[string]
                    for j in (i-1, i):
                        now = dict(cols[j]["frets"])[string]
                        _mark(cols[j], string, "hammer" if now > before else "pull" if now < before else "tie")
                        before = now
                    continue
            # A short slide into a printed fret need not have a visible source.
            if not prev or x-prev[1] > 2.4*gap:
                line = _slope(mask, max(0, x-round(2.35*gap)), x-1, y, gap)
                if line:
                    _mark(col, string, line)
                    continue
            if i == len(cols)-1:
                line = _slope(mask, z+1, min(ink.shape[1], z+round(2.35*gap)), y, gap)
                if line:
                    _mark(col, string, line)
        # A single legato letter does not identify the moving interior voices
        # of a full chord. Only infer it on single notes and double stops.
        if letter and len(col["frets"]) <= 2:
            for string, fret in col["frets"]:
                before = dict(cols[i-1]["frets"]).get(string)
                if before is None or before < 0 or fret < 0:
                    continue
                if any(t["string"] == string for t in col.get("techniques", [])):
                    continue
                if (letter == 'hammer' and fret > before) or (letter == 'pull' and fret < before):
                    _mark(col, string, letter)
