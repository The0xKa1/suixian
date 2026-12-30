"""Offline comparison. Keep all rejections and missing intervals in the denominator."""

import argparse
import csv
import importlib.util
import io
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location("layout", HERE.parent / "005-tab-layout/verify.py")
p = importlib.util.module_from_spec(spec)
spec.loader.exec_module(p)
D = p.CACHE / HERE.name
FROZEN = {
    "base.sha256": "aacac0b9cb0f1a58d97a5911967f3dbed27968a1927fbabe7e0489c8dd5df206",
    "final.sha256": "c351d8924393b29b56511ab845181e58d14496b76ef41fb72e4f68b922b86e38",
    "release.sha256": "b2544a63a76a751963eaa713ee342076cd9e92f308b073b0580c60323500fb7a",
    "bench/setAA-gt.json": "e614efe34153cda823c7182a3fe02467a7ed9aef7de3d02be5bd32d15e52c9fc",
    "bench/setV-gt.json": "ac5520fd312bbc8f9dadcc8435a5394809527a0edf57585f8425d463dd11246c",
    "bench/setW-gt.json": "c3131b27a6b938e7dd2c00205efe96d4fec03611450b3ee06f651479dcf8a8f9",
    "bench/setX-gt.json": "5b0b826065b7cb48439e80ca1e222ea1cf379e35b0a4bd2c034fa945027b68ef",
    "bench/setY-gt.json": "11214179dc1e438156d3376b6f321f4480d2b60a2c69cb1d1674984ec018b084",
    "bench/setZ-gt.json": "a1d08903753c1bb42432cbf50bce7ef36a69e379ef51c0f9c9cb40e89dbf535c",
    "bench/evaluate.py": "7bebd7d3fcabd65f0c2f8f7edaf48e1e5af67265f8417db79e7f995efe4228ba",
    "bench/second.py": "522adec5543d5af728f88c04c2969a3df231b3730376aeb1fd2dba182e6b98b3",
    "regression-final/replay.py": "e476f9ac04b058f8983c8856e548559bbb43e86c69b2231b745fe27053e04b47",
    "regression/replay.py": "68e4290c080398406bb1fc40b44d4d0ad7ce2a842ba072d6ba682df90f1fea72",
    "live-final/verify.py": "e124c88cdfe68b8bbc2d8fd7ba11d8a23be646b575dec8968f26de6d1358ab3d",
    "live/verify.py": "e124c88cdfe68b8bbc2d8fd7ba11d8a23be646b575dec8968f26de6d1358ab3d",
}
BUILDS = ("base", "release", "final")
REPLAY = {"release": "regression", "final": "regression-final"}


def builds():
    p.verify_builds()
    for name, h in FROZEN.items():
        assert p.digest(D / name) == h, name
    for version in BUILDS:
        manifest = {}
        for line in (D / (version + ".sha256")).read_text().splitlines():
            h, name = line.split("  ", 1)
            assert name not in manifest and p.digest(D / version / name) == h, name
            manifest[name] = h
        files = {n: h for n, h in manifest.items() if n.startswith(("server/", "dist/"))}
        assert files == p.read(D / "bench" / version / "files.json")
        if version == "base":
            assert p.digest(D / "base.sha256") == p.LOCKS["v5"]
        else:
            service = {n: h for n, h in files.items() if n.startswith("server/") and n.endswith(".py")}
            assert service == p.read(D / REPLAY[version] / "files.json")


def live():
    for name in ("live", "live-final"):
        summary = p.read(D / name / "summary.json")
        assert summary["ui_pass"] and summary["version"] == (D / "bench/chromium.txt").read_text()
        assert summary["script_sha256"] == p.digest(D / name / "verify.py")
        for device in ("desktop", "mobile"):
            d = summary["devices"][device]
            assert d["total"] == d["ui_pass"] == d["timed_exact"] == 10
            assert d["fret_hits"] == d["step_hits"] == d["expected"] == 205
            assert d["rest_hits"] == d["rest_targets"] == 4 and d["two_thirds_visible"] == 2
            for file, post in summary["expected_posts"].items():
                row = p.read(D / name / (device + "-" + Path(file).stem + ".json"))
                assert row["requests"][0]["post"] == post and row["ui_pass"]


def items():
    domains, images, sequences = p.legacy()
    previous = {(r["group"], r["file"]): r for r in p.items() if r["build"] == "v5"}
    assert len(previous) == 171
    for (group, name), row in previous.items():
        root = p.OLD if group[-1] < "H" else p.D
        truth = next(t for t in p.records(root / "bench" / (group + "-gt.json")) if t["file"] == name)
        images.add(row["sha256"])
        domains.update(p.hosts(row["source"]) | p.hosts(row["image"]))
        sequences.add(p.fingerprint(truth))
        post = root / "bench/base" / group / name / "post.json"
        for version in BUILDS:
            stats = (
                {} if version == "base" else p.grade(truth, D / REPLAY[version] / group / name, post, False)
            )
            yield {
                **row,
                **stats,
                "split": "diagnostic" if group in ("setT", "setU") else "historical",
                "build": version,
                "tuplet_page": int(bool(truth.get("tuplets"))),
                "empty_bars": 0,
            }
    for phase, groups in (("first", ["V", "W", "X"]), ("blind", ["Y", "Z", "AA"])):
        sites = set()
        for k in groups:
            group = "set" + k
            source = D / "sources" / group
            labels = D / "bench" / (group + "-gt.json")
            assert p.digest(source / "gt.json") == p.digest(labels)
            for t in p.records(labels):
                p.verify_source(source, t)
                name, h, score = t["file"], t["sha256"], p.fingerprint(t)
                assert h not in images and score not in sequences, name
                images.add(h)
                sequences.add(score)
                url = t["notation_source"]
                hosts = p.hosts(url)
                sites.update(hosts)
                assert hosts
                split = phase
                if hosts & domains:
                    assert k == "X" and hosts == {"jazzguitarstyle.com"}
                    split = "related"
                elif t["voice_type"] != "independent-voices":
                    split = phase + "-extra"
                post = D / "bench/base" / group / name / "post.json"
                for version in BUILDS if phase == "first" else ("base", "final"):
                    stats = p.grade(t, D / "bench" / version / group / name, post, True)
                    yield dict(
                        split=split,
                        batch="bench",
                        group=group,
                        file=name,
                        build=version,
                        same_frets_as="",
                        columns=len(score),
                        frets=sum(map(len, score)),
                        multi=sum(len(x) > 1 for x in score),
                        **stats,
                        voice_type=t["voice_type"],
                        bars=len(t["bar_columns"]),
                        cross_bars=len(p.cross_bars(t)),
                        alternating_bass=p.feature(t, "alternating_bass"),
                        has_tie=p.feature(t, "ties"),
                        has_rest=p.feature(t, "rests"),
                        sha256=h,
                        source=url,
                        image=t["url"],
                        credit=t.get("author"),
                        rights=t.get("license"),
                        notes=t.get("note"),
                        tuplet_page=int(bool(t.get("tuplets"))),
                        empty_bars=len(t.get("empty_bars", [])),
                    )
        domains.update(sites)


def main():
    if not __debug__:
        raise RuntimeError("Run without -O")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    builds()
    rows = list(items())
    assert len(rows) == 607
    keys = "bars columns frets hit returned interval_hit rhythm_returned strict_joint exact timed_exact rejected cross_bars cross_hits pause_targets pause_hits".split()
    for group, n in {
        "historical": 161,
        "diagnostic": 10,
        "first": 18,
        "first-extra": 3,
        "related": 3,
        "blind": 9,
        "blind-extra": 2,
    }.items():
        for version in BUILDS:
            if version == "release" and group.startswith("blind"):
                continue
            sub = [r for r in rows if r["split"] == group and r["build"] == version]
            assert len(sub) == n
            print(group, version, n, {k: sum(x[k] for x in sub) for k in keys})
    live()
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
    writer.writeheader()
    writer.writerows(rows)
    path = HERE / "comparison.csv"
    data = stream.getvalue().encode("utf-8-sig")
    if args.write:
        path.write_bytes(data)
    assert path.read_bytes() == data
    print("Verified", len(rows), "rows.", p.sha(data))


if __name__ == "__main__":
    main()
