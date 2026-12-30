"""Re-score local TAB captures without running recognition or accessing the network."""
import argparse
from collections import Counter
import csv
from hashlib import sha256
import io
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
CACHE = HERE.parents[1] / ".omr-cache" / HERE.name
ROUNDS = [("eval", "new", ["art", "extra"]), ("retest", "final", ["fresh", "more"]),
          ("blind", "release", ["last"])]
BUILDS = {
    "base": "f1f2fd12f2b4784d894bf04782bb350cf9a97465619b63becfd3a020a5b81d4b",
    "new": "af2981ef867c02495ebfbd172974076ff3270fb8647b8d6c0ba36794fba96569",
    "final": "812eb22ef694fc5a8bcd5ab9c85ce76e02b3a269cf3795f8d0d8bfda0fe09175",
    "release": "aa08ca4b7ff72e7e483b107bd0037918e5ef108a0b0c4fdb3c27d50fbe5dda55",
}


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def align(a, b):
    # LCS of exact whole columns. Prefer a match, then skip predicted columns.
    table = [[0] * (len(b) + 1) for _ in range(len(a) + 1)]
    for i in reversed(range(len(a))):
        for j in reversed(range(len(b))):
            table[i][j] = (1 + table[i+1][j+1] if a[i] == b[j]
                           else max(table[i+1][j], table[i][j+1]))
    pairs, i, j = {}, 0, 0
    while i < len(a) and j < len(b):
        if a[i] == b[j]:
            pairs[j] = i
            i += 1
            j += 1
        elif table[i][j+1] >= table[i+1][j]:
            j += 1
        else:
            i += 1
    return pairs


def score(gt, folder, request_hash, browser):
    row, body = read(folder/"row.json"), read(folder/"reply.json")
    assert row["post_sha256"] == request_hash and row["status"] in (200, 422)
    assert not row.get("backend_exception") and not row.get("exception") and not row.get("page_errors")
    if browser:
        assert digest(folder/"post.json") == request_hash and row["requests"] == 1
    events = body.get("tabPreview") or body.get("reference", {}).get("events", [])
    events = [c for c in events if "frets" in c]
    if "tabPreview" in body:
        assert "reference" not in body and all("midi" not in x for x in events)
    a = [sorted(col) for col in gt["events"]]
    b = [sorted(c["frets"]) for c in events]
    pairs = align(a, b)
    expected = Counter((m["col"], m["string"], m["kind"]) for m in gt["techniques"])
    actual = Counter((pairs.get(j, -1), m["string"], m["kind"])
                     for j, c in enumerate(events) for m in c.get("techniques", []))
    hit = sum((actual & expected).values())
    if browser:
        assert row["shown_columns"] == len(b) and not row["follow"], folder
    if b:
        assert row["review"], folder
    assert (a == b, len(pairs), hit) == (row["fret_exact"], row["lcs"], row["tech_hit"])
    return [int(a == b), int(a == b and actual == expected), len(pairs), len(b), hit,
            sum(actual.values()), row["mode"], body.get("error", "")]


def collect():
    for build, expected in BUILDS.items():
        manifest = CACHE / (("files" if build == "base" else build) + ".sha256")
        assert digest(manifest) == expected
        for line in manifest.read_text().splitlines():
            value, path = line.split("  ", 1)
            assert digest(CACHE/build/path) == value
    files = set()
    for number, (study, build, originals) in enumerate(ROUNDS, 1):
        folder = CACHE/study
        for group in [*originals, "sim"]:
            truth = read(folder/(group+"-gt.json"))
            source = folder/"sim" if group == "sim" else CACHE/"sources"/group
            assert truth == read(source/"gt.json")
            for gt in truth.values() if isinstance(truth, dict) else truth:
                name = gt["file"]
                image_hash = digest(source/name)
                assert image_hash not in files
                files.add(image_hash)
                base, tested = [folder/v/group/name for v in ("base", "new")]
                assert image_hash == read(base/"row.json")["file_sha256"] == read(tested/"row.json")["file_sha256"]
                fingerprint = digest(base/"post.json")
                old = score(gt, base, fingerprint, True)
                blind = score(gt, tested, fingerprint, True)
                current = blind if build == "release" else score(gt, CACHE/"replay"/group/name, fingerprint, False)
                columns = gt["events"]
                poly = sum(len(c) > 1 for c in columns)
                simultaneous = sum(min(s for s, _ in c) <= 3 < max(s for s, _ in c) for c in columns)
                yield [number, gt.get("parent_group", group), "模拟" if group == "sim" else "原图",
                       name, gt["category"], len(columns), poly, simultaneous, len(gt["techniques"]),
                       *old, *blind, *current, image_hash, fingerprint, gt["author"], gt["license"],
                       gt.get("licenseUrl") or gt.get("license_url"), gt["url"], gt.get("processing", ""), gt["note"]]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--export", action="store_true", help="regenerate the CSV from local evidence")
    args = parser.parse_args()
    fields = ["轮次", "来源组", "版本", "文件", "类型", "总列", "多音列", "高低同列", "技法总数"]
    for stage in ("旧版", "本轮盲测", "当前版"):
        fields.extend(stage + k for k in ("弦品全对", "含技法全对", "命中列", "返回列", "技法命中", "技法预测", "输出", "拒识"))
    fields += ["文件SHA256", "请求SHA256", "作者", "许可", "许可链接", "来源", "图像处理", "标注说明"]
    rows = list(collect())
    generated = io.StringIO()
    csv.writer(generated, lineterminator="\n").writerows([fields, *rows])
    csv_path = HERE / "comparison.csv"
    if args.export:
        csv_path.write_bytes(generated.getvalue().encode("utf-8-sig"))
    assert csv_path.read_bytes().decode("utf-8-sig") == generated.getvalue()
    for wave in (1, 2, 3):
        for kind in ("原图", "模拟"):
            batch = [r for r in rows if r[0] == wave and r[2] == kind]
            print(wave, kind, len(batch), "旧版、盲测、当前版整图",
                  [sum(r[j] for r in batch) for j in (9, 17, 25)])
    print(len(rows), "paired uploads verified")


if __name__ == "__main__":
    main()
