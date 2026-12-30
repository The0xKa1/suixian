"""Strict, single-staff conversion of local reader output to reviewable MusicXML.

The line reader cannot represent every musical symbol or detect missing staves.
Even an internally consistent page needs review against the original.
"""
from fractions import Fraction
import math
import re
import xml.etree.ElementTree as ET

from musicxml_reference import RecognitionError, parse_reference


_BARLINES = {"barline": "regular", "barline-double": "light-light", "barline-end": "light-heavy"}
_KEY = re.compile(r"key-(0|[1-7][#b])")
_CLEFS = {"clef-G2", "clef-C3", "clef-C4", "clef-F4"}
_TYPES = {"1": "whole", "2": "half", "4": "quarter", "8": "eighth",
          "16": "16th", "32": "32nd", "64": "64th"}
# All supported lengths (through double-dotted 64ths and triplets) fit exactly.
_DIVISIONS = 192
_BAD_LINE = "AI 识别的谱行不完整，请核对原件。"
_BAD_TIME = "AI 识别的时值与拍号不一致，请核对原件。"
_BAD_TIE = "AI 识别的延音线不完整，请核对原件。"
_UNSUPPORTED = "AI 暂不支持此记谱方式，请核对原件。"


def _read_line(line):
    if not isinstance(line, dict):
        raise RecognitionError(_BAD_LINE)
    pitches, tokens, written, sure = (line.get(k) for k in ("pitches", "tokens", "written", "sure"))
    for seq in (pitches, tokens, written):
        if not isinstance(seq, list) or not 1 <= len(seq) <= 1024:
            raise RecognitionError(_BAD_LINE)
        for token in seq:
            if not isinstance(token, str) or not 1 <= len(token) <= 40:
                raise RecognitionError(_BAD_LINE)
            if token.startswith(("repeat", "ending", "segno", "coda", "D.C.", "D.S.")):
                raise RecognitionError("谱面包含反复或跳转，请上传已展开的演奏顺序。")
    if (not isinstance(sure, list) or len(sure) != len(written) or len(written) != len(tokens)
            or any(type(x) not in (int, float) or not 0 <= x <= 1 for x in sure)):
        raise RecognitionError(_BAD_LINE)
    # The reader's meter check can add or remove :3 on a note/rest. It may
    # never change a place, delete a token or rewrite any other symbol.
    it = iter(pitches)
    pending = False
    for raw, token in zip(written, tokens):
        if raw != token and not (token.startswith(("note-", "rest-"))
                                 and (token == raw + ":3" or raw == token + ":3")):
            raise RecognitionError(_BAD_LINE)
        if pending and not token.startswith(("note-", "grace-")):
            raise RecognitionError(_BAD_LINE)
        pending = token in ("acc-b", "acc-bb", "acc-n", "acc-#", "acc-##")
        if pending:
            continue
        pitch = next(it, None)
        if token != pitch:
            pos = re.fullmatch(r"(note|grace)-[LS]-?\d{1,2}_(.+)", token)
            if not pos or not pitch or not pitch.startswith(pos[1] + "-") or not pitch.endswith("_" + pos[2]):
                raise RecognitionError(_BAD_LINE)
    if pending or next(it, None) is not None:
        raise RecognitionError(_BAD_LINE)
    return pitches


def _meter(token):
    if token == "time-C":
        return 4, 4
    if token == "time-C|":
        return 2, 2
    match = re.fullmatch(r"time-([1-9]|1[0-6])/(1|2|4|8|16|32)", token)
    if not match:
        raise RecognitionError("AI 未确认拍号，请核对原件。")
    return int(match[1]), int(match[2])


def _clef(attributes, token):
    clef = ET.SubElement(attributes, "clef")
    ET.SubElement(clef, "sign").text = token[5]
    ET.SubElement(clef, "line").text = token[6]


def _attributes(measure, clef=None, key=None, meter=None):
    attrs = ET.SubElement(measure, "attributes")
    if clef:
        ET.SubElement(attrs, "divisions").text = str(_DIVISIONS)
    if key:
        fifths = 0 if key == "key-0" else int(key[4]) * (-1 if key.endswith("b") else 1)
        ET.SubElement(ET.SubElement(attrs, "key"), "fifths").text = str(fifths)
    if meter:
        time = ET.SubElement(attrs, "time")
        ET.SubElement(time, "beats").text = str(meter[0])
        ET.SubElement(time, "beat-type").text = str(meter[1])
    if clef:
        _clef(attrs, clef)


def _note(measure, token, chord, tie, held, triplet):
    """Write a note. Return spelling, sounding length and written triplet unit."""
    kind, _, text = token.partition("-")
    rest, grace = kind == "rest", kind == "grace"
    if (rest or grace) and (tie or held):
        raise RecognitionError(_BAD_TIE)
    if kind not in ("note", "rest", "grace") or (rest or grace) and chord:
        raise RecognitionError(_UNSUPPORTED)
    note = ET.SubElement(measure, "note")
    if grace:
        ET.SubElement(note, "grace")
    if chord:
        ET.SubElement(note, "chord")
    spelling = None
    if rest:
        ET.SubElement(note, "rest")
    else:
        spelling, _, text = text.partition("_")
        match = re.fullmatch(r"([A-G])(bb?|##?)?([0-9])", spelling)
        if not match:
            raise RecognitionError(_BAD_LINE)
        pitch = ET.SubElement(note, "pitch")
        ET.SubElement(pitch, "step").text = match[1]
        if match[2]:
            ET.SubElement(pitch, "alter").text = str(len(match[2]) * (-1 if "b" in match[2] else 1))
        ET.SubElement(pitch, "octave").text = match[3]
    duration = re.fullmatch(r"(\d{1,2})(\.{0,2})(:3)?", text)
    if not duration or duration[1] not in _TYPES or (duration[3] and (grace or duration[2])):
        raise RecognitionError(_UNSUPPORTED)
    unit, dots, three = duration.groups()
    beats = Fraction(4, int(unit)) * (2 - Fraction(1, 2 ** len(dots)))
    if three:
        beats *= Fraction(2, 3)
    if not grace:
        ET.SubElement(note, "duration").text = str(int(beats * _DIVISIONS))
    ties = []
    if spelling in held:
        ties.append("stop")
        held.remove(spelling)
    if tie:
        ties.append("start")
    for action in ties:
        ET.SubElement(note, "tie", type=action)
    ET.SubElement(note, "type").text = _TYPES[unit]
    for _ in dots:
        ET.SubElement(note, "dot")
    if three:
        timing = ET.SubElement(note, "time-modification")
        ET.SubElement(timing, "actual-notes").text = "3"
        ET.SubElement(timing, "normal-notes").text = "2"
    bracket = three and not chord and triplet in (0, 2)
    if ties or bracket:
        markings = ET.SubElement(note, "notations")
        for action in ties:
            ET.SubElement(markings, "tied", type=action)
        if bracket:
            ET.SubElement(markings, "tuplet", type="start" if not triplet else "stop")
    return spelling, Fraction(0) if grace else beats, unit if three else None


def _write_bar(measure, bar, length, held):
    """Only simultaneous, equal-length chord members share an onset."""
    elapsed = Fraction(0)
    triplet = 0
    group_unit = None
    i = 0
    while i < len(bar):
        members, opening = set(), set()
        chord = False
        while True:
            token = bar[i]
            tie = i + 1 < len(bar) and bar[i + 1] == "tie"
            spelling, beats, unit = _note(measure, token, chord, tie, held, triplet)
            if spelling in members or (chord and (beats != first_beats or unit != first_unit)):
                raise RecognitionError("AI 识别的和弦不完整，请核对原件。")
            if not chord:
                first_beats, first_unit = beats, unit
            members.add(spelling)
            if tie:
                opening.add(spelling)
            i += 2 if tie else 1
            if i == len(bar) or bar[i] != "chord":
                break
            if not spelling or not beats or i + 1 >= len(bar):
                raise RecognitionError(_BAD_LINE)
            chord = True
            i += 1
        if held:
            raise RecognitionError(_BAD_TIE)
        held.update(opening)
        if triplet and unit != group_unit:
            raise RecognitionError(_BAD_TIME)
        if unit:
            triplet = (triplet + 1) % 3
            group_unit = unit
        elapsed += beats
    if triplet or elapsed != length or not beats:
        raise RecognitionError(_BAD_TIME)


def _rest_count(bar):
    # An isolated whole rest is the conventional full-measure rest even in 6/8.
    if bar in (["rest-measure"], ["rest-1"]):
        return 1
    if bar[0] != "multirest":
        return 0
    if not (2 <= len(bar) <= 3 and all(re.fullmatch("count-[0-9]", t) for t in bar[1:])):
        raise RecognitionError(_BAD_TIME)
    if bar[1] == "count-0":
        raise RecognitionError(_BAD_TIME)
    return int("".join(t[-1] for t in bar[1:]))


def convert(lines: list[dict]) -> str:
    """Convert one full page. Reject ambiguity rather than synthesizing missing beats."""
    if not isinstance(lines, list) or not 1 <= len(lines) <= 64:
        raise RecognitionError(_BAD_LINE)
    root = ET.Element("score-partwise", version="4.0")
    name = ET.SubElement(ET.SubElement(root, "part-list"), "score-part", id="P1")
    ET.SubElement(name, "part-name").text = "Music"
    part = ET.SubElement(root, "part", id="P1")
    held = set()
    expected_duration = Fraction(0)
    # Check the entire page for repeats first. A pickup before a repeat may
    # itself be short and should not mask the more useful playback warning.
    decoded = [_read_line(line) for line in lines]
    courtesy_key = None
    for row, pitches in enumerate(decoded):
        clef = pitches[0]
        if clef not in _CLEFS:
            raise RecognitionError("AI 未确认谱号，请核对原件。")
        start = 1
        key = "key-0"
        if start < len(pitches) and _KEY.fullmatch(pitches[start]):
            key = pitches[start]
            start += 1
        if not row:
            meter = _meter(pitches[start] if start < len(pitches) else "")
            start += 1
            length = Fraction(meter[0] * 4, meter[1])
            current_clef, current_key = clef, key
        elif clef != current_clef or key != (courtesy_key or current_key):
            raise RecognitionError("谱号或调号变化，请核对是否为单声部五线谱。")
        # A courtesy key after the last barline must match the next line's
        # header. Write it into that line's first measure, never the last one.
        first_measure = start
        next_key = courtesy_key
        courtesy_key = None
        if row + 1 < len(decoded) and _KEY.fullmatch(pitches[-1]):
            courtesy_key = pitches[-1]
            pitches = pitches[:-1]
        if start == len(pitches) or pitches[-1] not in _BARLINES:
            raise RecognitionError(_BAD_LINE)
        for end, symbol in enumerate(pitches):
            if symbol not in _BARLINES:
                continue
            if symbol == "barline-end" and (row + 1 != len(lines) or end + 1 != len(pitches)):
                raise RecognitionError(_BAD_LINE)
            after_barline = start != first_measure
            bar = pitches[start:end]
            start = end + 1
            # Explicit changes just after a barline apply to the incoming
            # measure. Keep strict matching of repeated staff headers.
            changed_key = changed_meter = None
            if next_key:
                current_key = changed_key = next_key
                next_key = None
            elif after_barline and bar and _KEY.fullmatch(bar[0]):
                current_key = changed_key = bar.pop(0)
            if len(part) and bar and bar[0].startswith("time-"):
                changed_meter = _meter(bar.pop(0))
                length = Fraction(changed_meter[0] * 4, changed_meter[1])
            change = bar.pop() if bar and bar[-1] in _CLEFS else None
            if not bar:
                raise RecognitionError(_BAD_LINE)
            count = _rest_count(bar)
            if count and held:
                raise RecognitionError(_BAD_TIE)
            if len(part) + max(1, count) > 800:
                raise RecognitionError("AI 识别的小节过多，请分段导入。")
            for index in range(max(1, count)):
                measure = ET.SubElement(part, "measure", number=str(len(part) + 1))
                expected_duration += length
                if len(part) == 1:
                    _attributes(measure, clef, key, meter)
                elif not index and (changed_meter or changed_key):
                    _attributes(measure, key=changed_key, meter=changed_meter)
                if count:
                    note = ET.SubElement(measure, "note")
                    ET.SubElement(note, "rest", measure="yes")
                    ET.SubElement(note, "duration").text = str(int(length * _DIVISIONS))
                else:
                    _write_bar(measure, bar, length, held)
            if change:
                _clef(ET.SubElement(measure, "attributes"), change)
                current_clef = change
            if symbol != "barline":
                ET.SubElement(ET.SubElement(measure, "barline", location="right"), "bar-style").text = _BARLINES[symbol]
    if held:
        raise RecognitionError(_BAD_TIE)
    xml = ET.tostring(root, encoding="unicode")
    _, duration = parse_reference(xml.encode())
    if not math.isclose(duration, float(expected_duration), abs_tol=1e-6):
        raise RecognitionError(_BAD_TIME)
    return xml
