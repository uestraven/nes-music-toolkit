#!/usr/bin/env python3
"""PLAYBACK equivalence: compare the APU register traffic of two scores.

WHY THIS EXISTS. Every other comparison in this toolkit works on the canonical
representation, and `nmt/compare.py` says so explicitly: PLAYBACK equivalence
"requires comparing register traffic from two built ROMs" and is never claimed
from the IR alone. This is that comparison. It was written to substantiate an
HMP-4 claim -- that a composition re-exported by the real FamiStudio plays
identically -- rather than to open HMP-5's playback scope.

WHAT IT MEASURES. Each score is emitted, assembled, linked and run under the
verification emulator in tools/nesemu, and every APU write is captured. Two
sequences are compared as (register, value) pairs, in order.

CYCLE TIMESTAMPS ARE DELIBERATELY IGNORED, and this is the one subtlety.
Two ROMs built from different data have different code layout, so their writes
land a few CPU cycles apart even when the music is identical -- the first run
of this comparison reported 184 of 195 writes "differing" when every value was
in fact the same. What matters musically is which register receives which value
in which order, and the engine performs all of its writes inside one frame's
update, so a few cycles of drift within a frame is inaudible. Frame-level
ordering is preserved because the sequence is compared in order.

WHAT A DIFFERENCE MEANS. Not every difference is audible. A write to $4000 or
$4004 changes duty and volume together, so a duty change while volume is zero
is silent; this tool reports the register, both values, and the decoded volume
so that judgement can be made on evidence rather than asserted.

    python3 -I tools/compare_playback.py A.json B.json --json-out out.json
"""
import argparse
import json
import pathlib
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT))

import benchlib                                                 # noqa: E402
import oracle                                                   # noqa: E402
from nmt import emit_famistudio, ir, mml                        # noqa: E402

# Registers whose low nibble is the channel's volume, so a write can be shown
# to be inaudible when that nibble is zero.
VOLUME_REGISTERS = {0x4000: "pulse1", 0x4004: "pulse2", 0x400C: "noise"}


def load(path):
    path = pathlib.Path(path)
    if path.suffix == ".nmt":
        return mml.parse_file(path)
    return ir.Score.from_json(path.read_text())


def build(label, score, out_dir="build/playback"):
    data_s = ROOT / out_dir / ("%s.s" % label)
    data_s.parent.mkdir(parents=True, exist_ok=True)
    data_s.write_text(
        emit_famistudio.FamiStudioEmitter(score, name="bench").emit())
    name = "playback_%s" % label
    cmd = [sys.executable, "-I", "tools/build_bench.py", "--name", name,
           "--include-dir", "third_party/famistudio",
           "--source", "bench/src/header.s",
           "--source", "bench/src/harness.s",
           "--source", str(data_s),
           "--source", "bench/src/sfx_famistudio.s",
           "--source", "bench/src/shim_famistudio.s",
           "--define", "BENCH_NO_SFX=1"]
    result = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    if result.returncode:
        raise SystemExit("build failed for %s:\n%s\n%s"
                         % (label, result.stdout[-2000:],
                            result.stderr[-2000:]))
    out = ROOT / "build/bench" / name
    return out / (name + ".nes"), out / (name + ".map")


def trace(rom, mapfile, frames):
    addr = oracle._lookup_symbol(mapfile, "bench_audio_update")
    if addr is None:
        raise SystemExit("bench_audio_update not found in %s" % mapfile)
    _prof, machine = benchlib.profile_rom(rom, addr, frames)
    return [(write[1], write[2]) for write in machine.apu_writes]


def compare(left_path, right_path, frames=None):
    left, right = load(left_path), load(right_path)
    if frames is None:
        # One full pass of the longer score, plus a little, so the loop seam is
        # included on both sides.
        frames = max(left.length_frames, right.length_frames) + 8
    a = trace(*build("left", left), frames=frames)
    b = trace(*build("right", right), frames=frames)

    diffs = []
    for i, (x, y) in enumerate(zip(a, b)):
        if x == y:
            continue
        entry = {"index": i,
                 "register": "$%04X" % x[0],
                 "left_value": x[1], "right_value": y[1]}
        if x[0] == y[0] and x[0] in VOLUME_REGISTERS:
            entry["channel"] = VOLUME_REGISTERS[x[0]]
            entry["left_volume"] = x[1] & 0x0F
            entry["right_volume"] = y[1] & 0x0F
            entry["silent_on_both_sides"] = (x[1] & 0x0F) == 0 \
                and (y[1] & 0x0F) == 0
        diffs.append(entry)

    audible = [d for d in diffs if not d.get("silent_on_both_sides")]
    report = {
        "left": pathlib.Path(left_path).name,
        "right": pathlib.Path(right_path).name,
        "frames": frames,
        "writes_left": len(a), "writes_right": len(b),
        "length_equal": len(a) == len(b),
        "differing_writes": len(diffs),
        "audibly_differing_writes": len(audible),
        "registers_involved": sorted({d["register"] for d in diffs}),
        "identical": len(a) == len(b) and not diffs,
        "equivalence": None,
        "differences": diffs[:64],
        "note": "Cycle timestamps are ignored on purpose; see the module "
                "docstring. Frame-level ordering is preserved because the "
                "sequences are compared in order.",
    }
    if report["identical"]:
        report["equivalence"] = "PLAYBACK-IDENTICAL"
    elif len(a) == len(b) and not audible:
        report["equivalence"] = "PLAYBACK-EQUIVALENT"
    else:
        report["equivalence"] = "PLAYBACK-DIVERGENT"
    return report


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("left")
    ap.add_argument("right")
    ap.add_argument("--frames", type=int)
    ap.add_argument("--json-out")
    args = ap.parse_args(argv)

    report = compare(args.left, args.right, args.frames)
    print("playback comparison: %s vs %s" % (report["left"], report["right"]))
    print("  APU writes            %d vs %d" % (report["writes_left"],
                                                report["writes_right"]))
    print("  differing writes      %d" % report["differing_writes"])
    print("  audibly differing     %d" % report["audibly_differing_writes"])
    if report["registers_involved"]:
        print("  registers involved    %s"
              % ", ".join(report["registers_involved"]))
    print("  equivalence           %s" % report["equivalence"])
    for d in report["differences"][:6]:
        print("    %s %s: %d vs %d%s"
              % (d["index"], d["register"], d["left_value"], d["right_value"],
                 "  (silent on both sides)"
                 if d.get("silent_on_both_sides") else ""))
    if args.json_out:
        out = pathlib.Path(args.json_out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, indent=2) + "\n")
        print("  wrote %s" % out)
    return 0 if report["equivalence"] != "PLAYBACK-DIVERGENT" else 1


if __name__ == "__main__":
    sys.exit(main())
