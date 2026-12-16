#!/usr/bin/env python3
"""Run the toolkit test suite and report the inventory as well as the result.

A count alone can pass while running one test twice and omitting another, so
the inventory is printed and skips are named. A gate run should report zero
skips; a run before `tools/run_benchmarks.py` legitimately skips the emulated
tests and says which.
"""
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def main():
    loader = unittest.TestLoader()
    suite = loader.discover(str(ROOT / "tests"), pattern="test_*.py",
                            top_level_dir=str(ROOT))
    if loader.errors:
        for err in loader.errors:
            sys.stderr.write("%s\n" % err)
        return 2
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    if result.skipped:
        print("\nSKIPPED (%d):" % len(result.skipped))
        for test, reason in result.skipped:
            print("  %s: %s" % (test.id(), reason))
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
