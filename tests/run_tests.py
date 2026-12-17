#!/usr/bin/env python3
"""Run the toolkit test suite and report the inventory as well as the result.

A count alone can pass while running one test twice and omitting another, so
the inventory is printed and skips are named. A gate run should report zero
skips; a run before `tools/run_benchmarks.py` legitimately skips the emulated
tests and says which.

TWO SPEEDS (HMP-2 section 15 asks for fast development checks to be separated
from comprehensive qualification):

    python3 -I tests/run_tests.py            everything
    python3 -I tests/run_tests.py --fast     host-only, no assembler, no
                                             emulator

`--fast` selects test classes whose names begin with `Host`, which is the
convention this suite already used to mark a test that touches nothing but the
compiler. It is a development aid and is NOT a qualification run: it is
reported as such, so that a fast pass can never be mistaken for the gate.
"""
import argparse
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def _host_only(suite):
    """Keep only tests whose class name begins with `Host`."""
    out = unittest.TestSuite()
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            out.addTest(_host_only(item))
        elif type(item).__name__.startswith("Host"):
            out.addTest(item)
    return out


def _count(suite):
    total = 0
    for item in suite:
        total += _count(item) if isinstance(item, unittest.TestSuite) else 1
    return total


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fast", action="store_true",
                    help="host-only tests: no assembler, no emulator")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args()

    loader = unittest.TestLoader()
    suite = loader.discover(str(ROOT / "tests"), pattern="test_*.py",
                           top_level_dir=str(ROOT))
    if loader.errors:
        for err in loader.errors:
            sys.stderr.write("%s\n" % err)
        return 2

    full = _count(suite)
    if args.fast:
        suite = _host_only(suite)
        print("FAST CHECK: %d of %d tests (host-only). This is a development "
              "aid, NOT a qualification run -- it builds no ROM and runs no "
              "emulator. The gate is `make qualify`.\n"
              % (_count(suite), full))

    runner = unittest.TextTestRunner(verbosity=1 if args.quiet else 2)
    result = runner.run(suite)
    if result.skipped:
        print("\nSKIPPED (%d):" % len(result.skipped))
        for test, reason in result.skipped:
            print("  %s: %s" % (test.id(), reason))
        if not args.fast:
            print("\nA qualification run must report zero skips "
                  "(HMP-2 section 15).")
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
