"""Run local page analysis under the same cancellation policy as Audiveris."""
import json
from pathlib import Path

from local_process import run_local, RecognitionCancelled
from musicxml_reference import RecognitionError
from tab_ocr import recognize_tab, check_tuning, UncertainTuning

AI_HOME = Path(__file__).resolve().parents[1] / ".tools" / "score-ai"
PYTHON = AI_HOME / "venv/bin/python"
AI_ENGINE = "Sheet Music Scanner 1.0"
TAB_ENGINE = "TAB · 本机弦品识别"


def available():
    return (PYTHON.is_file() and (AI_HOME / "ready").is_file()
            and all((AI_HOME / f).is_file() for f in ("config.json", "vocabulary.json",
                    "reader.safetensors", "finder.safetensors", "src/sheet_model/hub.py")))


def analyze(path, timeout):
    if not available():
        return None
    child = run_local([str(PYTHON), "-B", str(Path(__file__).with_name("ai_worker.py")), str(path)],
                      capture_output=True, timeout=timeout)
    if child.returncode:
        raise RecognitionError("本机识谱模型运行失败，请检查安装或重新运行 npm run setup:ai。")
    data = json.loads(child.stdout)
    if data["kind"] == "reject":
        raise RecognitionError(data["reason"])
    if data["kind"] not in {"ai", "staff", "tab"}:
        raise RecognitionError("本机识谱模型返回无效结果。")
    return data


VISUAL_ONLY = {"harmonic", "mute", "bend"}
TECHNIQUES = VISUAL_ONLY | {"slideUp", "slideDown", "hammer", "pull", "tie", "pickUp", "pickDown"}


def checked_rhythm(value):
    def valid(v):
        return (type(v) in (float, int) and 0 < v <= 16
                and (v*16 == int(v*16) or v in (2/3, 1/3, 1/6, 1/12)))

    if (not isinstance(value, dict) or value.keys() - {"step", "rest"}
            or not valid(value.get("step")) or "rest" in value and (
                not valid(value["rest"]) or value["rest"] >= value["step"])):
        raise RecognitionError("六线谱节奏标注无效。")
    return value


def tab_reference(rows, page, offset):
    tuning = (64, 59, 55, 50, 45, 40)
    events = []
    for system, row in enumerate(rows):
        for col in row:
            pairs = col["frets"]
            strings = {s for s, f in pairs}
            marks = col.get("techniques", [])
            seen, muted = set(), set()
            if not isinstance(marks, list):
                raise RecognitionError("技法列表无效。")
            for mark in marks:
                if not isinstance(mark, dict):
                    raise RecognitionError("技法标注无效。")
                string, kind = mark.get("string"), mark.get("kind")
                if (type(string) is not int or string not in strings or not isinstance(kind, str)
                        or kind not in TECHNIQUES or (string, kind) in seen):
                    raise RecognitionError("技法与弦品不匹配。")
                seen.add((string, kind))
                if kind == "mute":
                    muted.add(string)
            if (len(strings) != len(pairs) or not pairs or any(
                    type(s) is not int or type(f) is not int or not 1 <= s <= 6 or not (-1 if s in muted else 0) <= f <= 24
                    for s, f in pairs)):
                raise RecognitionError("无效的弦号或品位。")
            cursor = {k: col[k] for k in ("x", "y", "height")}
            cursor["system"] = system
            event = {"frets": pairs, "cursor": cursor,
                     "position": page + (system + col.get("order", col["x"])) / len(rows),
                     "beat": offset + len(events), "durationBeats": 1}
            if "rhythm" in col:
                event["rhythm"] = checked_rhythm(col["rhythm"])
            if marks:
                event["techniques"] = marks
            if not any(kind in VISUAL_ONLY for _, kind in seen):
                event["midi"] = sorted({tuning[s - 1] + f for s, f in pairs})
            events.append(event)
    # The follower accepts a single interval per attack. Keep ordinal keys
    # throughout an incomplete page. Never use ordinal keys to infer a step.
    duration = float(len(events))
    if events and all("rhythm" in event for event in events):
        duration = 0.
        for event in events:
            rhythm = event["rhythm"]
            event["beat"] = offset + duration
            event["durationBeats"] = rhythm["step"] - rhythm.get("rest", 0.)
            duration += rhythm["step"]
    return {"events": events}, duration


def read_guitar(data, path, output, page, offset):
    """Only previously supported prints confirmed by both readers can skip review."""
    reference, duration = tab_reference(data["rows"], page, offset)
    try:
        check_tuning(path)
    except UncertainTuning as exc:
        for event in reference["events"]:
            event.pop("midi", None)
        return (reference, duration), str(exc)
    if any("rhythm" in event for event in reference["events"]):
        prefix = "照片已校正，" if data.get("corrected") else ""
        return (reference, duration), prefix + "请核对标准调弦、弦品和起音间隔。"
    if data.get("corrected"):
        return (reference, duration), "照片已校正，请核对标准调弦、弦品和技法。"
    if any(event.get("techniques") for event in reference["events"]):
        return (reference, duration), "请核对标准调弦、弦品和技法。"
    if not data["mixed"]:
        try:
            other = recognize_tab(path, output, page, offset, tuning_checked=True)
        except RecognitionCancelled:
            raise
        except RecognitionError:
            other = None
        if other and [e["frets"] for e in other[0]["events"]] == [e["frets"] for e in reference["events"]]:
            return (reference, duration), None
    return (reference, duration), "按标准调弦识别，请核对弦品和演奏顺序。"
