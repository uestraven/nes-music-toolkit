#!/usr/bin/env python3
"""Launcher for the `nmt` command line.

Named with a hyphen so it can never be imported as the `nmt` package, and it
puts the repository root on `sys.path` itself so the tool works under
`python3 -I` -- which the toolkit uses everywhere, because `-I` is what stops
an interpreter picking up a module from the current directory or from
PYTHONPATH.
"""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from nmt.cli import main   # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
