#!/usr/bin/env python3
"""Format-level round-trip qualification for every demonstration composition.

HMP-4 §8 Direction A, as far as it can be taken without the application:

    NMT-MML -> NMT-IR -> FamiStudio Text -> [FamiStudio] -> NMT-IR

The bracketed step is BLOCKED. What this tool qualifies is the conversion
either side of it, which is necessary and is not sufficient
(`docs/evidence/hmp4/WP_A_BLOCKED.json`).

It also writes the interchange files the external qualification package needs,
so the Executive's run on a compatible computer starts from exactly the files
this qualification was performed on, identified by hash.

    python3 -I tools/roundtrip.py
"""
import argparse
import hashlib
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from nmt import compare, emit_fstext, import_fstext, mml       # noqa: E402

DEMOS = ["music/demo_wayfarer.nmt", "music/demo_village.nmt",
         "music/demo_overworld.nmt", "music/demo_battle.nmt",
         "music/demo_character.nmt", "music/demo_dungeon.nmt"]


def qualify(source, out_dir, verbose=True):
    score = mml.parse_file(ROOT / source)
    stem = pathlib.Path(source).stem
    text = emit_fstext.emit(score)
    path = out_dir / ("%s.txt" % stem)
    path.write_text(text)
    row = {
        "source": source,
        "asset_id": score.asset_id,
        "title": score.title,
        "interchange_file": path.relative_to(ROOT).as_posix(),
        "interchange_sha256": hashlib.sha256(text.encode()).hexdigest(),
        "interchange_bytes": len(text),
        "classification": import_fstext.FORMAT_VERIFIED,
        "application_verified": False,
    }
    try:
        result = import_fstext.import_file(path)
    except (import_fstext.ImportRefused, import_fstext.ImportError_) as exc:
        row["status"] = "FAILED"
        row["error"] = str(exc)[:300]
        if verbose:
            print("  %-22s FAILED  %s" % (stem, str(exc)[:90]))
        return row
    report = compare.compare(score.flat_score(), result.score)
    row["equivalence"] = report["equivalence"]
    row["events_compared"] = report["events_compared"]
    row["material_differences"] = report["material_differences"]
    row["tolerated_differences"] = len(report["tolerated_differences"])
    row["cosmetic_differences"] = len(report["cosmetic_differences"])
    row["status"] = "PASS" if not report["material_differences"] else "DIVERGENT"
    if verbose:
        print("  %-22s %-9s %-10s %s"
              % (stem, row["status"], report["equivalence"],
                 report["summary"]))
    return row


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("sources", nargs="*", default=None)
    ap.add_argument("--out", default="build/interchange")
    ap.add_argument("--json-out")
    args = ap.parse_args()
    out_dir = ROOT / args.out
    out_dir.mkdir(parents=True, exist_ok=True)
    print("format-level round-trip qualification [FORMAT-VERIFIED]")
    print("  the FamiStudio application step is BLOCKED; see "
          "docs/evidence/hmp4/WP_A_BLOCKED.json")
    print("-" * 78)
    rows = [qualify(s, out_dir) for s in (args.sources or DEMOS)]
    bad = [r for r in rows if r["status"] != "PASS"]
    doc = {
        "classification": import_fstext.FORMAT_VERIFIED,
        "application_verified": False,
        "note": "Direction A with the application step BLOCKED. Semantic "
                "equivalence over the canonical representation, event by "
                "event. NOT application-level qualification and NOT playback "
                "equivalence.",
        "compositions": rows,
        "failing": len(bad),
    }
    if args.json_out:
        path = ROOT / args.json_out
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(doc, indent=2, sort_keys=True))
        print("\nwrote %s" % path.relative_to(ROOT).as_posix())
    print("%d composition(s), %d with a material difference"
          % (len(rows), len(bad)))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
