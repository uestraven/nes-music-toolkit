#!/usr/bin/env python3
"""Production qualification of IMPORTED music.

HMP-4 §12: the importer must not provide a path around native channel
restrictions, instrument validation, runtime compatibility, the CPU budget,
collection limits, assembled storage accounting or unsupported-feature
rejection. Imported material is production material.

So this runs the same gates toolkit-authored music faces: the density report,
the production compiler, and the measured CPU qualifier. §12 also requires BOTH
outcomes to be demonstrated -- an imported composition that passes, and one
that is rejected for exceeding the budget -- because a gate that has only ever
passed things is not known to reject anything.

    python3 -I tools/qualify_imported.py
"""
import argparse
import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT))

import cpu_budget                                              # noqa: E402
import density                                                 # noqa: E402
from nmt import (emit_famistudio, emit_fstext, import_fstext,  # noqa: E402
                 ir, mml)

# Passing case: the quietest arrangement, imported.
PASS_CASE = "music/demo_character.nmt"
# Rejection case: the deliberately over-budget stress composition, imported.
REJECT_CASE = "music/bench6_stress.nmt"


def _import_round_trip(source, out_dir):
    """Export a composition and import it back, returning the imported IR."""
    score = mml.parse_file(ROOT / source)
    text = emit_fstext.emit(score)
    stem = pathlib.Path(source).stem
    path = out_dir / ("%s.txt" % stem)
    path.write_text(text)
    result = import_fstext.import_file(path)
    ir_path = out_dir / ("%s.imported.json" % stem)
    ir_path.write_text(result.score.to_json())
    return result, ir_path


def qualify(source, out_dir, expect, verbose=True):
    result, ir_path = _import_round_trip(source, out_dir)
    row = {
        "source": source,
        "imported_ir": ir_path.relative_to(ROOT).as_posix(),
        "classification": import_fstext.FORMAT_VERIFIED,
        "application_verified": False,
        "expected": expect,
    }

    # The density report, which is host-side and free.
    row["density"] = density.analyse(ir_path)
    row["peak_coincident_attacks"] = \
        row["density"]["peak_coincident_attacks"]
    row["peak_work_items"] = row["density"]["peak_work_items"]

    # Storage accounting, from the compiler, on the assembled-size basis.
    emitter = emit_famistudio.FamiStudioEmitter(result.score, name="bench")
    emitter.emit()
    row["storage"] = {
        "total_data_bytes": emitter.stats["total_data_bytes"],
        "instrument_table_bytes": emitter.stats["instrument_table_bytes"],
        "stream_bytes": emitter.stats["stream_bytes"],
    }

    # The measured CPU qualification -- the same tool, the same profile.
    report = cpu_budget.qualify(ir_path, name="imported-%s"
                                % pathlib.Path(source).stem, verbose=False)
    row["cpu"] = {
        "verdict": report["verdict"],
        "bound_class": report["bound_class"],
        "worst_cycles": report["measured"].get(
            "max_including_effects", report["measured"]["max"]),
        "hard_limit": report["budget"]["hard_limit"],
        "production_qualified": report["production_qualified"],
    }
    row["status"] = ("AS EXPECTED"
                     if (report["verdict"] == "REJECTED") == (expect ==
                                                              "REJECTED")
                     else "UNEXPECTED")
    if verbose:
        print("  %-22s %-24s %-16s worst %4d / %d  %s"
              % (pathlib.Path(source).stem, report["verdict"],
                 report["bound_class"], row["cpu"]["worst_cycles"],
                 row["cpu"]["hard_limit"], row["status"]))
    return row


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json-out")
    args = ap.parse_args()
    out_dir = ROOT / "build/gen/imported"
    out_dir.mkdir(parents=True, exist_ok=True)
    print("production qualification of IMPORTED music [FORMAT-VERIFIED import]")
    print("  the same density report, compiler and CPU qualifier that "
          "toolkit-authored music faces")
    print("-" * 78)
    rows = [qualify(PASS_CASE, out_dir, "ACCEPTED"),
            qualify(REJECT_CASE, out_dir, "REJECTED")]
    unexpected = [r for r in rows if r["status"] != "AS EXPECTED"]
    doc = {
        "classification": import_fstext.FORMAT_VERIFIED,
        "application_verified": False,
        "note": "Imported material faces the same production gates as "
                "toolkit-authored material. The import itself is "
                "FORMAT-VERIFIED; the CPU measurement is a real measurement "
                "on a built ROM.",
        "cases": rows,
        "unexpected": len(unexpected),
    }
    if args.json_out:
        path = ROOT / args.json_out
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(doc, indent=2, sort_keys=True))
        print("\nwrote %s" % path.relative_to(ROOT).as_posix())
    print("%d case(s), %d unexpected" % (len(rows), len(unexpected)))
    return 1 if unexpected else 0


if __name__ == "__main__":
    raise SystemExit(main())
