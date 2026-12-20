#!/usr/bin/env python3
"""Analyse every composition and report the false-positive picture.

HMP-5.5 §K.2 requires false-positive behaviour on the existing repertoire to be
MEASURED, not assumed. That is the number that decides whether this analyzer is
usable: a tool that reports healthy approved music as defective will be ignored,
and then the defects it would have caught ship anyway.

So this runs the analyzer over the whole repertoire, writes one report per
composition, and prints the distribution of severities with the actionable
findings named. It also records the host performance §6 asks for.

It does not pass or fail anything. Deciding whether a WARNING on a candidate
sketch is a defect or a style is a musical judgement, and §2.8 leaves that to
the Executive.
"""
import argparse
import json
import pathlib
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from nmt import analysis, findings as F, intent as intent_mod   # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("sources", nargs="+")
    ap.add_argument("--out-dir", default="build/analysis")
    ap.add_argument("--json-out")
    args = ap.parse_args()

    out_dir = pathlib.Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    rows, totals, durations = [], {}, []
    for source in args.sources:
        source = pathlib.Path(source)
        started = time.time()
        try:
            report, details = analysis.analyse(source)
        except intent_mod.IntentError as exc:
            rows.append({"source": source.as_posix(),
                         "specification_error": str(exc)})
            print("%-40s SPECIFICATION ERROR" % source.name)
            continue
        elapsed = time.time() - started
        durations.append(elapsed)
        (out_dir / (source.stem + ".json")).write_text(
            analysis.to_json(report, details))
        # HMP-5.5-R1 WP E: the written report carries its coverage, so a
        # reader of the .txt sees the denominator the verdict rests on.
        from nmt import cli as cli_mod
        (out_dir / (source.stem + ".txt")).write_text(
            report.to_text() + "\n"
            + cli_mod._coverage_text(details.get("coverage") or {}) + "\n")

        counts = report.totals()["by_severity"]
        for severity, count in counts.items():
            totals[severity] = totals.get(severity, 0) + count
        actionable = [f for f in report.ordered() if f.actionable]
        rows.append({
            "source": source.as_posix(),
            "asset_id": report.asset_id,
            "verdict": report.verdict,
            "seconds": round(elapsed, 3),
            "by_severity": {k: v for k, v in counts.items() if v},
            "checks_not_applicable": len(report.not_applicable),
            "actionable": [{"finding_id": f.finding_id, "severity": f.severity,
                            "where": f.where(), "reason": f.reason}
                           for f in actionable],
        })
        print("%-40s %-40s %s"
              % (source.name, report.verdict,
                 " ".join("%s=%d" % (k.split()[0].lower(), v)
                          for k, v in counts.items() if v)))
        for finding in actionable:
            print("    %-16s %-28s %s" % (finding.severity, finding.where(),
                                          finding.reason[:62]))

    summary = {
        "compositions": len(rows),
        "severity_totals": {k: v for k, v in totals.items() if v},
        "compositions_with_actionable_findings": sum(
            1 for r in rows if r.get("actionable")),
        "host_performance": {
            "slowest_seconds": round(max(durations), 3) if durations else None,
            "median_seconds": (round(sorted(durations)[len(durations) // 2], 3)
                               if durations else None),
            "target": "section 6: ordinary score-only analysis within one "
                      "second where practical",
            "met": (max(durations) < 1.0) if durations else None,
        },
        "false_positive_note": (
            "Severity counts across the existing repertoire. A WARNING here is "
            "not necessarily a defect: section 2.4 permits intentional "
            "dissonance and stylistic deviation, and deciding which is which is "
            "a musical judgement reserved to the Executive by section 2.8. "
            "What this number is for is noticing when the analyzer starts "
            "reporting healthy music."),
        "rows": rows,
    }
    print("")
    print("severity totals: %s" % summary["severity_totals"])
    print("compositions with actionable findings: %d of %d"
          % (summary["compositions_with_actionable_findings"], len(rows)))
    perf = summary["host_performance"]
    print("host performance: slowest %ss, median %ss, one-second target %s"
          % (perf["slowest_seconds"], perf["median_seconds"],
             "met" if perf["met"] else "NOT met"))

    if args.json_out:
        out = pathlib.Path(args.json_out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(summary, indent=2) + "\n")
        print("wrote %s" % out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
