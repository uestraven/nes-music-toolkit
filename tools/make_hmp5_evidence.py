#!/usr/bin/env python3
"""Consolidate the HMP-5 evidence into one hashed manifest.

HMP-5 §12 item 11 asks for artifact identities and SHA-256 manifests. This
records IDENTITIES, not artifacts: the ROMs, NSFs and audio live under build/,
which is never committed, so what is preserved is the hash of each, allowing a
regenerated artifact to be checked against the one that was actually
qualified.

    python3 -I tools/make_hmp5_evidence.py
"""
import hashlib
import json
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
EVIDENCE = ROOT / "docs/evidence/hmp5"

# Reports the gate produces, copied into the evidence directory.
REPORTS = [
    "build/gen/fidelity.json",
    "build/gen/fidelity_controls.json",
    "build/gen/studio_controls.json",
    "build/gen/performance.json",
    "build/gen/performance_long.json",
    "build/gen/distribution.json",
    "build/gen/export.json",
    "build/gen/cpu_demos.json",
    "build/gen/bound_original.json",
]

# Artifact trees whose identities are recorded without committing them.
TREES = [
    ("build/dist", "the Executive distribution package"),
    ("build/export", "every output format, per composition"),
    ("build/gen/auditions", "per-instrument diagnostic phrases"),
]


def sha256(path):
    return hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest()


def git(*args):
    return subprocess.run(["git"] + list(args), cwd=ROOT,
                          capture_output=True, text=True).stdout.strip()


def main():
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    doc = {
        "milestone": "HMP-5",
        "status": "IMPLEMENTATION COMPLETE -- EXECUTIVE VALIDATION PENDING",
        "source_revision": git("rev-parse", "HEAD"),
        "branch": git("rev-parse", "--abbrev-ref", "HEAD"),
        "tree_clean": git("status", "--porcelain") == "",
        "reports": {},
        "artifact_identities": {},
        "pending": [
            "AC-02: the studio page has never been opened in a browser -- "
            "this host has none",
            "AC-03/AC-15: nothing has been heard -- this host has no /dev/snd",
            "WP L: MUS-001 awaits source delivery",
            "SFX rendered audio: an NSF carries music only; register "
            "behaviour remains verified on the ROM path",
            "macOS and Windows: platform tables complete, not executed",
            "HARDWARE-VERIFIED audio: out of scope for HMP-5",
        ],
    }

    for relative in REPORTS:
        path = ROOT / relative
        if not path.exists():
            # `make qualify` starts from a clean tree, so a report produced
            # outside the gate -- the 30-minute stability run, the bound
            # investigation -- will not be in build/. If a copy is already in
            # the evidence directory, record that rather than dropping it.
            existing = EVIDENCE / pathlib.Path(relative).name
            if existing.exists():
                doc["reports"][existing.name] = {
                    "bytes": existing.stat().st_size,
                    "sha256": sha256(existing),
                    "from": "%s (produced outside the gate; the gate's clean "
                            "tree removes build/)" % relative}
            continue
        target = EVIDENCE / path.name
        target.write_bytes(path.read_bytes())
        doc["reports"][path.name] = {"bytes": target.stat().st_size,
                                     "sha256": sha256(target),
                                     "from": relative}

    for relative, note in TREES:
        root = ROOT / relative
        if not root.is_dir():
            continue
        files = {}
        for child in sorted(p for p in root.rglob("*") if p.is_file()):
            files[child.relative_to(root).as_posix()] = {
                "bytes": child.stat().st_size, "sha256": sha256(child)}
        doc["artifact_identities"][relative] = {
            "note": note, "file_count": len(files), "files": files}

    # Headline figures, pulled from the reports rather than restated by hand.
    headline = {}
    fidelity = EVIDENCE / "fidelity.json"
    if fidelity.exists():
        rows = json.loads(fidelity.read_text())
        headline["fidelity"] = {
            "compositions": len(rows),
            "confirmed": sum(1 for r in rows
                             if r["verdict"] == "FIDELITY CONFIRMED"),
            "failed_checks": sum(r["failed"] for r in rows),
            "inconclusive_checks": sum(r.get("inconclusive", 0) for r in rows),
        }
    for name, key in (("fidelity_controls.json", "fidelity_controls"),
                      ("studio_controls.json", "studio_controls")):
        path = EVIDENCE / name
        if path.exists():
            rows = json.loads(path.read_text())
            headline[key] = {"controls": len(rows),
                             "detected": sum(1 for r in rows
                                             if r["detected"])}
    performance = EVIDENCE / "performance_long.json"
    if performance.exists():
        report = json.loads(performance.read_text())
        headline["performance"] = report["measurements"]
        headline["performance_host"] = report["host"]
    doc["headline"] = headline

    out = EVIDENCE / "ARTIFACT_IDENTITIES.json"
    out.write_text(json.dumps(doc, indent=2) + "\n")
    total = sum(t["file_count"] for t in doc["artifact_identities"].values())
    print("HMP-5 evidence: %d report(s), %d artifact identit(ies)"
          % (len(doc["reports"]), total))
    for name in sorted(doc["reports"]):
        print("   %s" % name)
    print("wrote %s" % out.relative_to(ROOT))
    return 0


if __name__ == "__main__":
    sys.exit(main())
