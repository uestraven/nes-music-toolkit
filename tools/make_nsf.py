#!/usr/bin/env python3
"""Build an NSF from the same engine, shim and music data as a benchmark ROM.

An NSF is a review artifact: it plays in any chiptune player and in Mesen, and
it carries the REAL playback engine and the REAL music data, so it sits on the
same rung of HMP-0 §10's ladder as the cartridge ROM. It is NOT the production
artifact -- the cartridge ROM is -- because an NSF has no mapper, no NMI
handler of ours and no frame budget shared with a game.

Deterministic: the 128-byte header is built from the arguments and the body is
whatever ld65 wrote. No timestamp, path or hostname reaches the file.

Reference: https://www.nesdev.org/wiki/NSF (read 2026-12-16).
"""
import argparse
import hashlib
import pathlib
import re
import struct
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent

NTSC_PLAY_PERIOD_US = 16639        # 1 / 60.0988 Hz, in microseconds
PAL_PLAY_PERIOD_US = 19997


def run(cmd):
    proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    if proc.returncode != 0:
        sys.stderr.write("FAILED: %s\n%s%s"
                         % (" ".join(map(str, cmd)), proc.stdout, proc.stderr))
        raise SystemExit(proc.returncode)
    return proc.stdout


def latin1_field(text, width):
    data = text.encode("latin-1", errors="replace")[:width - 1]
    return data + b"\x00" * (width - len(data))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", required=True)
    ap.add_argument("--source", action="append", default=[], required=True)
    ap.add_argument("--include-dir", action="append", default=[])
    ap.add_argument("--define", action="append", default=[])
    ap.add_argument("--title", default="Untitled")
    ap.add_argument("--artist", default="")
    ap.add_argument("--copyright", default="")
    ap.add_argument("-o", "--out", required=True)
    ap.add_argument("--ca65", default=str(pathlib.Path.home()
                                          / ".local/cc65-2.19/bin/ca65"))
    ap.add_argument("--ld65", default=str(pathlib.Path.home()
                                         / ".local/cc65-2.19/bin/ld65"))
    args = ap.parse_args()

    work = ROOT / "build/nsf" / args.name
    if work.exists():
        for child in sorted(work.iterdir()):
            child.unlink()
    work.mkdir(parents=True, exist_ok=True)

    include_dirs = ["bench/src"] + list(args.include_dir)
    objs = []
    for src in args.source:
        obj = work / (pathlib.Path(src).stem + ".o")
        # `-g` is required: without it ca65 writes no symbol records and
        # the debug file reports `sym=0`, so the INIT and PLAY lookup
        # finds nothing even though the labels exist in the object.
        cmd = [args.ca65, "--cpu", "6502", "-g", "-o", str(obj)]
        for d in include_dirs:
            cmd += ["-I", str(ROOT / d)]
        for d in args.define:
            cmd += ["-D", d]
        cmd.append(str(ROOT / src) if not src.startswith("/") else src)
        run(cmd)
        objs.append(obj)

    body = work / "body.bin"
    mapfile = work / "nsf.map"
    dbgfile = work / "nsf.dbg"
    run([args.ld65, "-C", str(ROOT / "bench/cfg/nsf.cfg"), "-o", str(body),
         "-m", str(mapfile), "--dbgfile", str(dbgfile)]
        + [str(o) for o in objs])

    # The INIT and PLAY addresses come from the DEBUG file, not the map file.
    # ld65's map lists only exports another module imports, and nothing imports
    # these two -- the NSF PLAYER is the caller. Reading the map gave a
    # KeyError that looked like a missing `.export`.
    init = play = None
    for line in dbgfile.read_text().splitlines():
        if not line.startswith("sym\t"):
            continue
        fields = dict(f.split("=", 1) for f in line[4:].split(",") if "=" in f)
        name = fields.get("name", "").strip('"')
        if name == "nsf_init":
            init = int(fields["val"], 0)
        elif name == "nsf_play":
            play = int(fields["val"], 0)
    if init is None or play is None:
        raise SystemExit("nsf_init / nsf_play not found in %s" % dbgfile)

    data = body.read_bytes()
    # ld65 fills the whole 32 KiB area. Trim the trailing fill so the NSF is
    # only as large as the code and data actually occupy -- a player loads it
    # at $8000 and anything past the last real byte is noise in the file.
    end = len(data)
    while end > 0 and data[end - 1] == 0xFF:
        end -= 1
    body_bytes = data[:end]

    header = bytearray(128)
    header[0:5] = b"NESM\x1a"
    header[5] = 0x01                          # version
    header[6] = 1                             # total songs
    header[7] = 1                             # starting song, 1-based
    struct.pack_into("<HHH", header, 8, 0x8000, init, play)
    header[14:46] = latin1_field(args.title, 32)
    header[46:78] = latin1_field(args.artist, 32)
    header[78:110] = latin1_field(args.copyright, 32)
    struct.pack_into("<H", header, 110, NTSC_PLAY_PERIOD_US)
    # Bytes 112-119 are the initial bank values. All zero means "not banked",
    # which is what this configuration is.
    struct.pack_into("<H", header, 120, PAL_PLAY_PERIOD_US)
    header[122] = 0x00                        # NTSC only
    header[123] = 0x00                        # no expansion audio
    # 124-127 are reserved and must be zero.

    out = ROOT / args.out if not args.out.startswith("/") else pathlib.Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(bytes(header) + body_bytes)
    print("%s  %s  %d bytes  init=$%04X play=$%04X"
          % (hashlib.sha256(out.read_bytes()).hexdigest(), out, out.stat().st_size,
             init, play))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
