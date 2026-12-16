#!/usr/bin/env python3
"""Assemble and link one benchmark ROM for an HMP-0 playback-engine candidate.

Deterministic by construction: the output depends only on the named sources,
the linker configuration and the pinned toolchain. Nothing is post-processed,
no timestamp or path reaches the image.

Usage:
    python3 -I tools/build_bench.py --name famistudio-basic \\
        --source bench/src/harness.s --source bench/src/header.s \\
        --source build/gen/basic_famistudio.s \\
        --source bench/src/shim_famistudio.s \\
        --define FAMISTUDIO_CFG_EXTERNAL=1 ...
"""
import argparse
import hashlib
import os
import pathlib
import shutil
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent.parent


def run(cmd, cwd=None):
    proc = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if proc.returncode != 0:
        sys.stderr.write("FAILED: %s\n" % " ".join(str(c) for c in cmd))
        sys.stderr.write(proc.stdout)
        sys.stderr.write(proc.stderr)
        raise SystemExit(proc.returncode)
    return proc.stdout + proc.stderr


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", required=True)
    ap.add_argument("--source", action="append", default=[],
                    help="assembly source, repeatable, order preserved")
    ap.add_argument("--include-dir", action="append", default=[])
    ap.add_argument("--define", action="append", default=[],
                    help="ca65 -D symbol=value, repeatable")
    ap.add_argument("--config", default="bench/cfg/bench.cfg")
    ap.add_argument("--out-dir", default="build/bench")
    ap.add_argument("--ca65", default=os.environ.get(
        "CA65", str(pathlib.Path.home() / ".local/cc65-2.19/bin/ca65")))
    ap.add_argument("--ld65", default=os.environ.get(
        "LD65", str(pathlib.Path.home() / ".local/cc65-2.19/bin/ld65")))
    args = ap.parse_args()

    out = HERE / args.out_dir / args.name
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)

    include_dirs = list(args.include_dir) or []
    include_dirs.insert(0, "bench/src")

    objs = []
    for src in args.source:
        src_path = HERE / src
        obj = out / (src_path.stem + ".o")
        # `-g` emits symbol records. They go into the object and the debug
        # file, never into the ROM, and the oracles need them to align a score
        # frame with an emulated frame exactly. ld65's MAP file lists only
        # exports another module imports, so the map is not a usable source
        # for a symbol nothing imports.
        cmd = [args.ca65, "--cpu", "6502", "-g", "-o", str(obj)]
        for d in include_dirs:
            cmd += ["-I", str(HERE / d)]
        for d in args.define:
            cmd += ["-D", d]
        cmd.append(str(src_path))
        run(cmd)
        objs.append(obj)

    rom = out / (args.name + ".nes")
    mapfile = out / (args.name + ".map")
    dbgfile = out / (args.name + ".dbg")
    cmd = [args.ld65, "-C", str(HERE / args.config), "-o", str(rom),
           "-m", str(mapfile), "--dbgfile", str(dbgfile)] + [str(o) for o in objs]
    run(cmd)

    data = rom.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    print("%s  %s  %d bytes" % (digest, rom.relative_to(HERE), len(data)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
