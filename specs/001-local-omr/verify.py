"""Recompute the paired OMR comparison from the local captures, without inference."""
from collections import Counter
import csv
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
CACHE = ROOT / ".omr-cache" / HERE.name
INPUTS = CACHE / "inputs"
sys.path.insert(0, str(ROOT / "server"))
from musicxml_reference import parse_reference


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def digest(sequence):
    return sha256(json.dumps(sequence, separators=(",", ":")).encode()).hexdigest()


def musical_events(events):
    return [[round(e["beat"], 5), sorted(e["midi"]), round(e["durationBeats"], 5)] for e in events]


def matched(target, returned):
    """Longest common subsequence. A chord is a single indivisible observation."""
    counts = [0] * (len(returned) + 1)
    for item in target:
        previous = counts[:]
        for j, other in enumerate(returned, 1):
            counts[j] = previous[j-1] + 1 if item == other else max(previous[j], counts[j-1])
    return counts[-1]


def check(condition, sample, target, frets, totals):
    prefix, folder = condition
    stem = Path(sample["文件"]).stem
    name = "tab-" + stem if sample["文件"].endswith(".png") else stem
    record = read(CACHE / folder / f"log-{name}.json")
    assert record["file"] == sample["文件"] and record["hash"] == sample["SHA256"]
    assert "exception" not in record and record.get("status", 422) in (422, 200)
    state = "待核对" if record.get("review") else "可跟随" if record.get("follow") else (
        "拒识" if "status" in record else "未导入")
    assert state == sample[prefix+"状态"]
    if prefix == "修复":
        assert not record.get("follow")
    events = []
    if record.get("status") == 200:
        raw = read(CACHE / folder / f"events-{name}.json")
        events = [e["frets"] for e in raw] if frets else musical_events(raw)
        assert digest(events) == sample[prefix+"输出序列SHA256"]
    assert len(events) == int(sample[prefix+"返回"])
    totals.update(inputs=1, returned=int(bool(events)), groups=len(events))
    if target:
        hits = matched(target, events)
        assert hits == int(sample[prefix+"吻合"])
        assert (events == target) == bool(int(sample[prefix+"全对"]))
        totals.update(exact=int(events == target), correct=hits, expected=len(target))
    else:
        assert not events and not sample[prefix+"全对"]


def main():
    if not (CACHE / "guitar.json").is_file():
        raise SystemExit("缺少本机复核资料。详见 results.md 的复核部分。")
    if not __debug__:
        raise SystemExit("请移除 -O，复核需要启用断言。")
    with (HERE / "comparison.csv").open(encoding="utf-8-sig") as file:
        rows = list(csv.DictReader(file))
    assert len(rows) == len({r["SHA256"] for r in rows}) == 70
    guitar = read(CACHE / "guitar.json")
    counts = {}
    for sample in rows:
        name, group = sample["文件"], sample["分组"]
        assert sha256((INPUTS / name).read_bytes()).hexdigest() == sample["SHA256"]
        target = None
        if name in guitar:
            target = guitar[name]["events"]
        elif sample["标准组数"]:
            ref, _ = parse_reference((INPUTS / (name[0]+".musicxml")).read_bytes())
            target = musical_events(ref["events"])
        if target:
            assert digest(target) == sample["参考序列SHA256"] and len(target) == int(sample["标准组数"])
        for version in ("旧版", "首轮", "修复"):
            if version == "首轮" and group in {"钢琴扫描", "TAB 留出"}:
                assert not sample[version+"状态"]
                continue
            folder = {"旧版": "before", "首轮": "after", "修复":
                      "regression" if group == "钢琴扫描" else "final"}[version]
            check((version, folder), sample, target, name in guitar, counts.setdefault((group, version), Counter()))
    for key, totals in sorted(counts.items()):
        print(*key, dict(totals))
    browser = [read(p) for p in (CACHE / "ui-live-final").glob("*.json")]
    assert len(browser) == 10 and all(r["passed"] and r["same_events"] for r in browser)
    controls = list((CACHE / "control").glob("*.json"))
    assert len(controls) == 8
    for path in controls:
        result = read(path)
        if path.stem == "a1":
            ref, _ = parse_reference((INPUTS / "a.musicxml").read_bytes())
            events = musical_events(result["reference"]["events"])
            assert result["reviewRequired"] and len(events) == 139
            assert matched(musical_events(ref["events"]), events) == 7
        else:
            assert result["error"]
    full = list((CACHE / "finalFull").glob("log-*.json"))
    assert len(full) == 7
    for path in full:
        record = read(path)
        name = record["file"]
        old = read(CACHE / "beforeFull" / path.name)
        assert sha256((INPUTS / name).read_bytes()).hexdigest() == old["hash"] == record["hash"]
        assert old["status"] == 422 and not record["follow"]
        cropped = read(CACHE / "final" / path.name.replace("full", "w"))
        assert record["status"] == cropped["status"]
        if record["status"] == 200:
            events = read(path.with_name(path.name.replace("log-", "events-")))
            assert [e["frets"] for e in events] == guitar[name.replace("full", "w")]["events"]
    print("70 份文件、7 张原图、8 份关闭模型对照与 10 组浏览器结果复核通过。")


if __name__ == "__main__":
    main()
