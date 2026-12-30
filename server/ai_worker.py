"""Isolated offline reader process. The HTTP service owns its lifetime."""
import json
from pathlib import Path
import sys

import cv2
import numpy as np

from ai_score import convert
from musicxml_reference import RecognitionError
from tab_photo import rectify_tab
from tab_staff import staff_steps
from tab_voices import common_rhythm, dotted_pairs, intervals, merge_tied_columns, shared_bars, tied_strings
from tab_layout import clear_fingerings
from tab_vision import read_tab, runs, systems, spaced_tab, check_fret_counters


HOME = Path(__file__).resolve().parents[1] / ".tools" / "score-ai"


def tab_count(layout):
    return sum(len(b) == 6 for b, _ in layout)


def restore_cursors(rows, shape, original, inverse):
    """Use the fret column's local staff height in the unwarped photograph."""
    h, w = shape
    oh, ow = original
    for row in rows:
        for col in row:
            x, top, span = col["x"] * w, col["y"] * h, col["height"] * h
            points = np.float64([[[x, top], [x, top+span/2], [x, top+span]]])
            start, middle, end = cv2.perspectiveTransform(points, inverse)[0]
            y0, y1 = max(0., start[1] / oh), min(1., end[1] / oh)
            if not (y0 < y1 and 0 <= middle[0] < ow and 0 <= middle[1] < oh):
                raise RecognitionError("照片定位失败，请正对谱页重拍或裁切。")
            col.update(order=col["x"], x=float(middle[0] / ow), y=float(y0), height=float(y1-y0))


def _paired_layout(image, groups):
    """Very pale printing and narrow last lines need two corroborating staves."""
    if not tab_count(groups):
        ink = np.uint8(image < 216)
        try:
            pale = systems(ink)
            if len(pale) >= 3 and [len(b) for b, _ in pale] == [5, 6] * (len(pale) // 2) + [5]:
                # The last TAB may be shorter or much paler than its staff.
                start = pale[-1][0][-1][1] + 1
                part = systems(ink[start:, : round(0.5 * ink.shape[1])])
                if len(part) == 1 and len(part[0][0]) == 6 and abs(part[0][1] / pale[-2][1] - 1) < 0.1:
                    bands, gap = part[0]
                    pale.append(([(a + start, b + start) for a, b in bands], gap))
        except RecognitionError:
            return groups
        if (
            pale
            and [len(b) for b, _ in pale] == [5, 6] * (len(pale) // 2)
            and all(shared_bars(ink, staff, tab) is not None for staff, tab in zip(pale[::2], pale[1::2]))
        ):
            return pale
    elif len(groups) == 1 and len(groups[0][0]) == 6 and 11 <= groups[0][1] < 16:
        # Thin staff lines can vanish while darker TAB strings survive.
        ink = np.uint8(image < 210)
        try:
            paired = systems(ink)
        except RecognitionError:
            return groups
        if (
            [len(b) for b, _ in paired] == [5, 6]
            and shared_bars(ink, *paired)
            and all(abs(a - u) < 2 for (a, _), (u, _) in zip(groups[0][0], paired[1][0]))
        ):
            return paired
    if not groups or [len(b) for b, _ in groups] != [5, 6] * (len(groups) // 2):
        return groups
    start = groups[-1][0][-1][1] + round(groups[-1][1] * 1.5)
    if len(image) - start < 10 * groups[-1][1]:
        return groups
    ink = np.uint8(image < 160)
    # A short last system has the same staff spaces and a common left margin.
    try:
        tail = systems(ink[start:, : round(0.49 * ink.shape[1])])
        if [len(b) for b, _ in tail] != [5, 6]:
            ink = np.uint8(image < 196)
            tail = systems(ink[start:, : round(0.49 * ink.shape[1])])
    except RecognitionError:
        return groups
    if [len(b) for b, _ in tail] != [5, 6] or any(
        abs(g / h - 1) > 0.10 for (_, g), (_, h) in zip(tail, groups[-2:])
    ):
        return groups
    tail = [([(y + start, z + start) for y, z in bands], g) for bands, g in tail]
    if shared_bars(ink, *tail) is None:
        return groups
    return groups + tail


def _polyphonic(image, staff, tab, row):
    # Use multiple contrasts to isolate fine hairlines. Contradictions
    # invalidate that entire measure, not just the conflicting value.
    levels = (145, 160, 126)
    if staff[1] < 16:
        levels += (175, 196)
    readings = [intervals(np.uint8(image < level), staff, tab, row) for level in levels]
    for bounds in set().union(*readings):
        choices = [s[bounds] for s in readings if bounds in s]
        if any(
            max(bounds[0], a) < min(bounds[1], b) and bounds != (a, b)
            for reading in readings
            for a, b in reading
        ):
            continue
        if any(c != choices[0] for c in choices[1:]):
            continue
        left, right = bounds
        for col, rhythm in zip(row[left:right], choices[0], strict=True):
            col["rhythm"] = rhythm


def _check_written_steps(image, staff, tab, row):
    # A narrow digit may disappear under a long rhythm stem. A second
    # contrast must retain every original digit and confirm every duration
    # in both staves before any tie is collapsed.
    if (
        len(row) <= 512
        and all(len(c["frets"]) == 1 for c in row)
        and any(any(m["kind"] == "tie" for m in c.get("techniques", [])) for c in row)
    ):
        for level in (150, 120):
            ink = np.uint8(image < level)
            try:
                candidate = read_tab(ink, [staff, tab])[0]
            except RecognitionError:
                continue
            if any(
                not any(
                    c["frets"] == other["frets"] and abs(c["x"] - other["x"]) * image.shape[1] < 2
                    for other in candidate
                )
                for c in row
            ):
                continue
            merged = merge_tied_columns(ink, staff, tab, candidate)
            if merged:
                row[:] = merged
                return
    if (
        len(row) <= 512
        and all(
            c.get("rhythm", {}).get("step") in (0.25, 0.5, 0.75) and "rest" not in c["rhythm"] for c in row
        )
        and any(len(c["frets"]) > 1 for c in row)
    ):
        a, b = (dotted_pairs(np.uint8(image < t), staff, tab, row) for t in (145, 175))
        if len(a & b) >= 2:
            for j in a & b:
                row[j]["rhythm"] = {"step": 0.25}
                row[j + 1]["rhythm"] = {"step": 0.75}
            return
    # Correct a missed dotted eighth only if its preceding sixteenth
    # rest, the dotted note and the independent bass clock all agree.
    if not all("rhythm" in c for c in row) or not any(c["rhythm"]["step"] == 0.25 for c in row):
        return
    for (left, right), steps in intervals(np.uint8(image < 145), staff, tab, row).items():
        old = [c["rhythm"] for c in row[left:right]]
        changes = [i for i, (a, b) in enumerate(zip(old, steps)) if a != b]
        if (
            len(changes) == 1
            and changes[0] > 0
            and old[changes[0] - 1] == {"step": 0.25}
            and old[changes[0]] == {"step": 0.5}
            and steps[changes[0]] == {"step": 0.75}
        ):
            row[left + changes[0]]["rhythm"] = steps[changes[0]]


def complete_intervals(image, groups, rows, corrected):
    """Recover broken shafts only if the same frets are found in the same places."""
    if corrected and image.size < 4_000_000:
        for level in (150, 165, 115, 180):
            coverage = ["rhythm" in c for row in rows for c in row]
            if not any(coverage) or all(coverage):
                break
            try:
                other = read_tab((image < level).astype(np.uint8), groups)
            except RecognitionError:
                continue
            if len(other) != len(rows):
                continue
            for row, proposed in zip(rows, other):
                if len(row) != len(proposed) or any(
                    a["frets"] != b["frets"] or abs(a["x"]-b["x"])*image.shape[1] > 2
                    or "rhythm" in a and "rhythm" in b and a["rhythm"] != b["rhythm"]
                    for a,b in zip(row, proposed)
                ):
                    continue
                for a,b in zip(row, proposed):
                    if "rhythm" in b:
                        a.setdefault("rhythm", b["rhythm"])
    if [len(b) for b,_ in groups] == [5, 6]*len(rows):
        for (bands, gap), tab, row in zip(groups[::2], groups[1::2], rows):
            if any("rhythm" in col for col in row):
                if not corrected and gap>=6 and bands[0][0]>=1:
                    _check_written_steps(image,(bands,gap),tab,row)
                continue
            steps = staff_steps((image < 150).astype(np.uint8), bands, gap, row)
            if not steps and gap < 14:
                for level in (185, 196):
                    steps = staff_steps((image < level).astype(np.uint8), bands, gap, row)
                    if steps:
                        break
            if steps:
                for col, step in zip(row, steps):
                    col["rhythm"] = {"step": step}
            else:
                _polyphonic(image, (bands,gap), tab, row)


def fold_continuations(image, groups, rows):
    """Keep the printed chord for timing. Then remove only its tied string."""
    if [len(b) for b, _ in groups] != [5, 6] * len(rows):
        return
    for staff, tab, row in zip(groups[::2], groups[1::2], rows):
        if not any(len(c["frets"]) > 1 for c in row):
            continue
        first, second = (tied_strings(np.uint8(image < level), staff, tab, row) for level in (145, 175))
        for i, string in first & second:
            c = row[i]
            c["frets"] = [p for p in c["frets"] if p[0] != string]
            if "techniques" in c:
                other = [m for m in c["techniques"] if m["string"] != string]
                if other:
                    c["techniques"] = other
                else:
                    del c["techniques"]


def _small_print(image, groups):
    """Retry a failed thumbnail at double scale without changing cursor coordinates."""
    if (
        image.size > 1_000_000
        or len(groups) > 2
        or not groups
        or len(groups[-1][0]) != 6
        or groups[-1][1] > 13
    ):
        return None
    large = cv2.resize(image, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
    try:
        layout = systems(np.uint8(large < 196))
        if [len(b) for b, _ in layout] not in ([6], [5, 6]) or len(layout) < len(groups):
            return None
        if any(abs(u - 2 * x) > 3 for (x, _), (u, _) in zip(groups[-1][0], layout[-1][0])):
            return None
        options = []
        for level in (165, 175, 185, 195, 190):
            try:
                row = read_tab(np.uint8(large < level), layout)[0]
            except RecognitionError:
                continue
            if len(row) < 4 or not any(len(c["frets"]) > 1 for c in row) and len(layout) == 1:
                continue
            if any(
                len(row) == len(other)
                and all(
                    a["frets"] == b["frets"] and abs(a["x"] - b["x"]) * large.shape[1] < 3
                    for a, b in zip(row, other)
                )
                for other in options
            ):
                if len(layout) == 1:
                    paired = systems(np.uint8(large < 168))
                    if [len(b) for b, _ in paired] == [5, 6] and all(
                        abs(u - x) <= 2 for (x, _), (u, _) in zip(layout[-1][0], paired[-1][0])
                    ):
                        shared = common_rhythm(large, *paired, row)
                        if shared and not any("rhythm" in c for c in row):
                            for c, step in zip(row, shared, strict=True):
                                c["rhythm"] = step
                            layout = paired
                return large, layout, [row]
            options.append(row)
    except RecognitionError:
        return None
    return None


def _check_faint_bars(image, groups, rows):
    """Remove a possible extra digit only if two reads agree on a complete bar."""
    for staff, tab, row in zip(groups[::2], groups[1::2], rows):
        if len(row) < 4 or tab[1] >= 16:
            continue
        lines = []
        for bands, _ in (staff, tab):
            region = image[bands[0][0] : bands[-1][1]]
            lines.append((region < 195).mean(0) > 0.94)
        bars = np.flatnonzero(lines[0] & lines[1])
        suspect = [
            c
            for c in row
            if len(c["frets"]) == 1 and np.any(abs(bars - c["x"] * image.shape[1]) < tab[1] * 0.17)
        ]
        if not suspect:
            continue
        other = [c for c in row if c not in suspect]
        for level in (130, 150):
            try:
                trial = read_tab(np.uint8(image < level), [staff, tab])[0]
            except RecognitionError:
                break
            if len(trial) != len(other) or any(
                a["frets"] != b["frets"] or abs(a["x"] - b["x"]) * image.shape[1] > 2
                for a, b in zip(other, trial)
            ):
                break
        else:
            row[:] = trial


def inspect_page(path):
    image = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
    if image is None:
        raise RecognitionError("谱页图像解码失败。")
    original = image.shape
    corrected = rectify_tab(image)
    if corrected is not None:
        image, inverse = corrected
    ink = (image < 150).astype(np.uint8)
    # If a pale string disappeared, a stronger pass can still prove
    # the complete paired layout. A real seventh line is still rejected.
    faint = systems((image < 196).astype(np.uint8))
    try:
        groups = systems(ink)
    except RecognitionError:
        if not faint or [len(b) for b, _ in faint] != [5, 6] * (len(faint) // 2):
            raise
        groups = faint
    # A long ledger line must not turn a five-line staff into a second TAB.
    if tab_count(faint) and (
        not tab_count(groups)
        or not (
            len(groups) == len(faint)
            and any(
                len(a) == 5 and len(b) == 6 and abs(g - h) < 0.12 * g for (a, g), (b, h) in zip(groups, faint)
            )
        )
        and (tab_count(faint), len(faint)) >= (tab_count(groups), len(groups))
    ):
        groups = faint
    groups = _paired_layout(image, groups)
    six = tab_count(groups)
    if six:
        # Use the same line geometry across thresholds. A shadow can obscure
        # a barline at one threshold while preserving the glyphs at another.
        small = min(gap for bands, gap in groups if len(bands) == 6) < 16
        thresholds = (150, 120)
        if corrected is None and [len(b) for b, _ in groups] == [5, 6] * six:
            thresholds += (130, 180, 196)
            # Heavy repeat brackets often meet the outer digits and the
            # thin oblique stem of a 1 is lost at the normal contrast.
            for bands, gap in groups[1::2]:
                solid = (image[bands[0][0] : bands[-1][1]] < 175).mean(0) > 0.91
                if sum(b - a > 0.32 * gap for a, b in runs(solid)) >= 2:
                    thresholds = (145, 180) + thresholds
                    break
                # A thick bracket near the opening and large, touching digits
                # are both sensitive to erosion of their narrowest strokes.
                if six == 1 and gap >= 24 and any(b - a > 0.32 * gap and a < 3 * gap for a, b in runs(solid)):
                    thresholds = (145, 175) + thresholds
            color = cv2.imread(str(path), cv2.IMREAD_COLOR)
            if color is not None and color.shape[:2] == image.shape:
                for tab in groups[1::2]:
                    clear_fingerings(image, color, tab)
            del color
        if small:
            thresholds = (150, 130, 160) if six > 1 else (130, 160, 180)
        if small and six > 1 and len(groups) == 2 * six:
            thresholds = (160, 165, 150, 130)
        if corrected is not None:
            thresholds = (140, 150, 115, 165, 185, 200)
        try:
            rows = spaced_tab(image, groups, corrected is not None)
        except RecognitionError:
            # Grey lines also occur on conventional prints. A bad spacing
            # hypothesis still has to pass the independent full-row reader.
            rows = None
        if rows:
            if corrected is None and len(groups) == 1 and groups[0][1] < 11 and len(rows) == 1:
                candidate = _small_print(image, groups)
                if candidate:
                    new = candidate[2][0]
                    if (
                        len(new) == len(rows[0])
                        and not any("rhythm" in c for c in rows[0])
                        and all(
                            abs(c["x"] - p["x"]) * image.shape[1] < 2
                            and [s for s, _ in c["frets"]] == [s for s, _ in p["frets"]]
                            for c, p in zip(rows[0], new)
                        )
                    ):
                        image, groups, rows = candidate
            thresholds = ()
        for threshold in thresholds:
            try:
                rows = read_tab((image < threshold).astype(np.uint8), groups)
                # Arrow shafts crossing several strings can look like an extra
                # fret. Check whether a higher contrast pass isolates the bend.
                if len(rows) == 1 and len(rows[0]) == 2:
                    for level in (180, 200):
                        try:
                            candidate = read_tab((image < level).astype(np.uint8), groups)
                        except RecognitionError:
                            continue
                        first = candidate[0][0]
                        if (
                            len(candidate[0]) == 1
                            and first["frets"] == rows[0][0]["frets"]
                            and any(m["kind"] == "bend" for m in first.get("techniques", []))
                        ):
                            rows = candidate
                            break
                break
            except RecognitionError as exc:
                if threshold == thresholds[-1]:
                    if corrected is not None:
                        raise RecognitionError("照片弦品不清晰，请正对谱行拍近一些。") from exc
                    enlarged = _small_print(image, groups)
                    if enlarged is None:
                        raise
                    image, groups, rows = enlarged
        if corrected is None and small and [len(b) for b, _ in groups] == [5, 6] * len(rows):
            _check_faint_bars(image, groups, rows)
        if corrected is None and [len(b) for b, _ in groups] == [5, 6] * len(rows):
            for tab, row in zip(groups[1::2], rows):
                check_fret_counters(image, tab, row)
        complete_intervals(image, groups, rows, corrected is not None)
        if corrected is None:
            fold_continuations(image, groups, rows)
        if corrected is not None:
            restore_cursors(rows, image.shape, original, inverse)
        return {"kind": "tab", "rows": rows, "mixed": len(groups) != six, "corrected": corrected is not None}
    if corrected is not None:
        raise RecognitionError("照片谱线不完整，请正对谱页重拍或裁切。")
    # Connected staves are outside the single-part model's vocabulary.
    for (first, _), (second, _) in zip(groups, groups[1:]):
        bridge = ink[first[0][0]:second[-1][1]]
        # A dark tabletop can fill both margins of a phone photo. Count
        # separate thin barlines, never the continuous dark background.
        bars = runs(bridge.mean(axis=0) > .82)
        if sum(x > 0 and z < image.shape[1] and z - x < image.shape[1] * .012
               for x, z in bars) >= 2:
            return {"kind": "staff"}
    if min(image.shape) < 80:
        raise RecognitionError("谱面过小，请上传清晰的完整谱行。")
    import torch
    sys.path.insert(0, str(HOME / "src"))
    from sheet_model.hub import load

    torch.set_num_threads(3)
    page = load(HOME, device="cpu").read(image)
    if not page.lines:
        return {"kind": "staff"}
    if len(page.lines) < len(groups):
        raise RecognitionError("AI 未完整识别所有谱行，请核对原件。")
    lines = [dict(pitches=line.pitches, tokens=line.tokens, written=line.written, sure=line.sure)
             for line in page.lines]
    # A meter repair can move triplets onto otherwise correct notes. Preserve
    # its provenance for review, even if every resulting bar adds up.
    return {"kind": "ai", "xml": convert(lines), "repaired": bool(page.mended)}


if __name__ == "__main__":
    cv2.setNumThreads(1)
    try:
        reply = inspect_page(sys.argv[1])
    except RecognitionError as error:
        reply = {"kind": "reject", "reason": str(error)}
    print(json.dumps(reply, ensure_ascii=False, allow_nan=False))
