#!/usr/bin/env python3
"""Verify that vendored third-party trees are unmodified.

The hash covers UPSTREAM FILES ONLY. `VENDORED.md` is our own provenance
record and lives inside the tree, so including it would make the hash cover a
file that records the hash -- self-referential, and it changed every time the
record was edited. Excluding it makes the figure mean exactly one thing: the
upstream content is untouched.

    python3 -I tools/verify_vendored.py [--json-out out.json]
"""
import argparse
import hashlib
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
THIRD_PARTY = ROOT / "third_party"
OURS = {"VENDORED.md"}

# Expected upstream-tree hashes. A mismatch means either the tree was modified
# or a different upstream version was vendored; both need a licence review.
EXPECTED = {
    "famistudio": "a7d98742ce5a49b5dfc5b4108c9e04efd72f5d3fbb2f501e6fdc101afdccf051",
    "gme": "76dd2acec35ecc0858f0680d39a05aeb3c064786d48700ce763c538f3c786762",
}


def tree_hash(root):
    digest = hashlib.sha256()
    count = 0
    for path in sorted(p for p in root.rglob("*") if p.is_file()):
        if path.name in OURS:
            continue
        digest.update(path.relative_to(root).as_posix().encode())
        digest.update(hashlib.sha256(path.read_bytes()).digest())
        count += 1
    return digest.hexdigest(), count


def licence_file(root):
    """Upstream projects do not agree on the name."""
    for name in ("LICENSE", "LICENSE.txt", "license.txt", "COPYING",
                 "COPYING.LESSER"):
        if (root / name).exists():
            return name
    return None


def verify():
    rows = []
    for child in sorted(p for p in THIRD_PARTY.iterdir() if p.is_dir()):
        digest, count = tree_hash(child)
        expected = EXPECTED.get(child.name)
        rows.append({
            "component": child.name,
            "files": count,
            "sha256": digest,
            "expected": expected,
            "matches": None if expected is None else (digest == expected),
            "licence_file": licence_file(child),
            "has_provenance_record": (child / "VENDORED.md").exists(),
        })
    return rows


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--json-out")
    args = ap.parse_args(argv)
    rows = verify()
    bad = 0
    for row in rows:
        state = "unpinned" if row["expected"] is None else (
            "OK" if row["matches"] else "MISMATCH")
        if row["matches"] is False or not row["licence_file"]:
            bad += 1
        print("  %-12s %4d files  %s  licence=%s  record=%s"
              % (row["component"], row["files"], state,
                 row["licence_file"] or "MISSING",
                 "yes" if row["has_provenance_record"] else "MISSING"))
        if row["expected"] is None:
            print("      sha256 %s" % row["sha256"])
    if args.json_out:
        out = pathlib.Path(args.json_out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(rows, indent=2) + "\n")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
