#!/usr/bin/env python3
"""Run a command while holding an exclusive lock on the build tree.

HMP-2 section 15: "Prevent concurrent build processes from corrupting shared
output directories or producing misleading qualification results."

This exists because that failure happened. During HMP-1 a second build sequence
was started while a verification run was still reading the ROMs the first
sequence had produced; the suite reported OK, and that OK had to be withdrawn
because the ROMs underneath it had been rewritten mid-run. Nothing was corrupt
in a way any tool noticed -- which is precisely the danger. A misleading pass is
worse than a failure, because a failure gets investigated.

The lock is advisory and process-level, taken on `build/.lock` with `flock`,
and it is held for the whole child process. A second invocation does not fail:
it WAITS, printing who holds the lock, because a build that silently refused to
run would just move the problem into whatever script invoked it.

    python3 -I tools/with_lock.py -- python3 -I tests/run_tests.py
"""
import argparse
import fcntl
import os
import pathlib
import subprocess
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
LOCK_PATH = ROOT / "build" / ".lock"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", default="",
                    help="what this invocation is doing, recorded in the lock")
    ap.add_argument("--timeout", type=float, default=7200.0)
    ap.add_argument("command", nargs=argparse.REMAINDER)
    args = ap.parse_args()

    command = args.command
    if command and command[0] == "--":
        command = command[1:]
    if not command:
        sys.stderr.write("with_lock.py: no command given\n")
        return 2

    LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    handle = open(LOCK_PATH, "a+")
    label = args.label or " ".join(command)[:120]

    deadline = time.time() + args.timeout
    announced = False
    while True:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except OSError:
            if not announced:
                handle.seek(0)
                holder = handle.read().strip().splitlines()
                sys.stderr.write(
                    "build tree is locked by: %s\nwaiting (this is "
                    "deliberate -- concurrent builds and verification runs "
                    "produce misleading results)\n"
                    % (holder[-1] if holder else "an unknown process"))
                announced = True
            if time.time() > deadline:
                sys.stderr.write("with_lock.py: timed out after %.0fs\n"
                                 % args.timeout)
                return 1
            time.sleep(1.0)

    handle.seek(0)
    handle.truncate()
    handle.write("pid %d  %s  %s\n"
                 % (os.getpid(), time.strftime("%Y-%m-%d %H:%M:%S"), label))
    handle.flush()
    try:
        proc = subprocess.run(command, cwd=ROOT)
        return proc.returncode
    finally:
        handle.seek(0)
        handle.truncate()
        handle.flush()
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        handle.close()


if __name__ == "__main__":
    raise SystemExit(main())
