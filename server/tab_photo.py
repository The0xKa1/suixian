"""Estimate the page plane from long string and bar edges, before reading digits."""
import cv2
import numpy as np


def _family(x, y, dx, dy, minimum):
    # Centred line equations y = m*x + b. Lines sharing a vanishing point
    # have m = slope + convergence*b, including the parallel case.
    take = (abs(dx) > minimum) & (abs(dy) < .40 * abs(dx))
    if take.sum() < 2:
        return None
    m = dy[take] / dx[take]
    b = y[take] - m * x[take]
    lengths = abs(dx[take])
    use = np.ones(len(b), bool)
    fit = np.column_stack([np.ones_like(b), b])
    for _ in range(3):
        if use.sum() < 2 or np.ptp(b[use]) < 15:
            return None
        weight = lengths[use, None]
        slope, convergence = np.linalg.lstsq(fit[use] * weight, m[use] * lengths[use], rcond=None)[0]
        residual = abs(m - slope - convergence * b)
        use = residual * lengths < 1.8
    if use.sum() < 2:
        return None
    return slope, convergence, np.ptp(b[use]), lengths[use].sum()


def _six_lines(image):
    """Require six isolated, parallel bands after warping, not a slice of a longer run."""
    for threshold in (150, 196):
        rows = (image < threshold).mean(axis=1) > .4
        edges = np.flatnonzero(np.diff(np.r_[False, rows, False].astype(np.int8)))
        bands = edges.reshape(-1, 2)
        centers = bands.mean(axis=1)
        gaps = np.diff(centers)
        for i in range(len(centers) - 5):
            gap = (centers[i+5] - centers[i]) / 5
            if not 6 <= gap <= 150 or np.max(abs(gaps[i:i+5] - gap)) > max(1.2, .14 * gap):
                continue
            if (i and gaps[i-1] < 1.4 * gap) or (i+5 < len(gaps) and gaps[i+5] < 1.4 * gap):
                continue
            # A faint ledger line or a shadow below a five-line staff can
            # match the pitch of the staff, but it is much thinner.
            widths = np.diff(bands[i:i+6], axis=1)
            if widths.max() <= gap * .33 and widths.min() >= .4 * np.median(widths):
                return True
    return False


def rectify_tab(image):
    """Return (rectified grey image, original_from_rectified) or None."""
    h, w = image.shape
    if w < 100 or h < 45:
        return None
    # Multiple long horizontal bands covering most of the page are stronger
    # evidence of flat paper than a fit to the diagonal beams and flags.
    if ((image < 180).mean(axis=1) > .86).sum() >= 6 and _six_lines(image):
        return None
    scale = min(1., 1800 / max(h, w))
    if min(h, w) * scale < 30:
        return None
    work = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA) if scale < 1 else image
    lines = cv2.createLineSegmentDetector(cv2.LSD_REFINE_NONE).detect(work)[0]
    if lines is None:
        return None
    x, y, x2, y2 = lines.reshape(-1, 4).astype(float).T / scale
    dx, dy = x2 - x, y2 - y
    x -= w / 2
    y -= h / 2
    horizontal = _family(x, y, dx, dy, max(30, .075 * w))
    if horizontal is None:
        return None
    m, q, span, support = horizontal
    if support < w * 1.4 or span < 20 or (abs(m) + abs(q) * span * .5) * w < 1.7:
        return None
    # A legible unskewed system wins over a fit to short sloped letters.
    # A real tilt can leave enough ink to pass the row test on thick strings.
    if abs(m) + abs(q) * span * .5 < .005 and _six_lines(image):
        return None
    vertical = _family(y, x, dy, dx, max(30, .10 * h))
    if not vertical or vertical[2] < .45 * w:
        # On a page with several systems, the barlines can all be shorter
        # than a tenth of the page. Require broad and repeated support.
        shorter = _family(y, x, dy, dx, max(30, .065 * h))
        if shorter and shorter[2] > .55*w and shorter[3] > .75*h:
            vertical = shorter
    if vertical and vertical[2] > .45 * w and abs(vertical[1]) * h < .45:
        n, s = vertical[:2]
    else:
        # If only the leading bar survives, align to its slope without
        # inferring another vanishing point from short stems or digits.
        bars = (abs(dy) > .5 * h) & (abs(dx) < .32 * abs(dy))
        n = np.median(dx[bars] / dy[bars]) if bars.any() else -m
        s = n * q
    # Map both line families to parallel axes with a common denominator 1+u*x+v*y.
    v = (s - n * q) / (1 - m * n)
    u = q - m * v
    if abs(u) * w + abs(v) * h > .65:
        return None
    factor = (1 + m * m) ** -.5
    matrix = np.array([[factor, -factor * n, 0], [-factor * m, factor, 0], [u, v, 1]])
    matrix[:, 2] -= matrix[:, :2] @ [w / 2, h / 2]
    corners = np.float64([[[0, 0], [w, 0], [w, h], [0, h]]])
    bounds = cv2.perspectiveTransform(corners, matrix)[0]
    matrix[:2] -= bounds.min(axis=0)[:, None] * matrix[2]
    size = np.ceil(np.ptp(bounds, axis=0)).astype(int)
    if np.prod(size) > 1.8 * w * h:
        return None
    window = max(25, w // 25)
    background = cv2.blur(image, (window, window))
    gray = cv2.divide(image, np.maximum(background, 1), scale=250)
    gray[background < 48] = 255
    if max(h, w) < 600:
        # Sample short, low-resolution excerpts more finely during the sole
        # warp. Keep the scale in the transform for original-image cursors.
        matrix[:2] *= 1.5
        size = np.ceil(size * 1.5).astype(int)
    straight = cv2.warpPerspective(gray, matrix, tuple(size), flags=cv2.INTER_CUBIC, borderValue=255)
    if _six_lines(straight):
        return straight, np.linalg.inv(matrix)
    # Interpolation and JPEG can leave thin strings lighter than the
    # reader's cut-off. Only boost small rasters: in high-resolution
    # photos the same operation tends to promote paper shadows to lines.
    if max(h, w) < 1200:
        levels = np.arange(256, dtype=float) / 255
        darkened = cv2.LUT(straight, np.rint(255 * levels**2).astype(np.uint8))
        if _six_lines(darkened):
            return darkened, np.linalg.inv(matrix)
    return None
