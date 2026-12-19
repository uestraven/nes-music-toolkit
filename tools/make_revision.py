#!/usr/bin/env python3
"""Import a FamiStudio Text file as a revision, through the production path.

WHY THIS EXISTS. `tests/test_hmp5.HostFamiStudioTextImport` asserts that an
imported revision compiles through the same production compiler a `.nmt` does,
with no separate path. It can only assert that if a revision is present --
otherwise it SKIPS, and the project's own rule is that a qualification run
reports zero skips, because a skipped test is not a passing one.

The sibling tests in that class create a revision and delete it again in
teardown, correctly: a test must not leave state behind for another test to
depend on. So the gate has to produce one, the same way it produces the isolated
and faded exports that exist so their labels are actually exercised.

This was found by running the gate from a CLEAN TREE. Every earlier run of the
suite reported zero skips because `build/revisions/` still held a revision from
earlier work -- which is precisely the kind of thing a clean serial gate is for.

It imports through `nmt.studio.import_files`, the production entry point, not a
private helper: a fixture built by a different path would not exercise the path
the test is about.
"""
import argparse
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from nmt import studio                                       # noqa: E402

DEFAULT_SOURCE = "handoff/return/demo_village_unmodified.txt"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("source", nargs="?", default=DEFAULT_SOURCE,
                    help="a FamiStudio Text export")
    args = ap.parse_args(argv)

    src = ROOT / args.source
    if not src.exists():
        print("no FamiStudio Text file at %s; nothing to import" % args.source)
        return 1

    report = studio.import_files([(src.name, src.read_bytes())],
                                 overwrite=True)
    for row in report.get("imported", []):
        print("%-10s %s%s"
              % ("revision" if row.get("revision") else "source",
                 row.get("file", "?"),
                 "" if row.get("ok", True)
                 else "  REJECTED: %s" % row.get("error")))
    if report.get("rejected"):
        print("%d file(s) rejected" % report["rejected"])
        return 1
    present = studio.revisions()
    if not present:
        print("the import reported success but no revision is present")
        return 1
    print("revisions present: %s" % ", ".join(present))
    return 0


if __name__ == "__main__":
    sys.exit(main())
