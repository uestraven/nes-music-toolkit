#!/usr/bin/env python3
"""Investigate why a composition's CPU bound comes out SAMPLED rather than
PERIODIC.

HMP-2 section 13 asks for the outstanding `bench7_expression` finding to be
resolved, and names the candidate causes: genuine runtime state progression,
envelope phase, tempo or modulation state, sound effect scheduling, measurement
alignment, an overly restrictive periodicity detector, or something else
demonstrated.

It also says, in terms: "Do not change the acceptance criteria merely to make
the existing benchmark pass." So this tool does not relax anything. It measures
MORE passes than the qualifier does and reports where the cost series settles,
which either identifies a transient -- in which case the bound is periodic from
some pass onwards and the qualifier was comparing too early -- or shows that it
never settles, in which case SAMPLED is the correct and final answer.

    python3 -I tools/investigate_bound.py music/bench7_expression.nmt
"""
import argparse
import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT))

import cpu_budget                                   # noqa: E402
from nmt import ir, mml, emit_famistudio            # noqa: E402


def passes_of(costs, length, loop_len, count):
    """Slice the per-frame cost series into successive loop passes."""
    out = []
    for n in range(count):
        lo = length + n * loop_len
        hi = lo + loop_len
        if hi > len(costs):
            break
        out.append(costs[lo:hi])
    return out


def investigate(source, max_passes=6, verbose=True):
    source = pathlib.Path(source)
    score = mml.parse_file(source) if source.suffix != ".json" \
        else ir.Score.from_json(source.read_text())
    name = source.stem.replace("_", "-")

    gen = ROOT / "build/gen"
    gen.mkdir(parents=True, exist_ok=True)
    data_s = gen / ("%s_investigate_fs.s" % name)
    emitter = emit_famistudio.FamiStudioEmitter(score, name="bench")
    data_s.write_text(emitter.emit())

    length = max(1, score.length_frames)
    looping = score.loop_frame is not None
    if not looping:
        raise SystemExit("%s does not loop, so there is no periodicity "
                         "question to investigate" % source)
    loop_len = length - score.loop_frame

    frames = length + max_passes * loop_len + 8
    rom, mapfile = cpu_budget.build_rom("investigate-%s" % name, data_s)
    costs, _machine = cpu_budget.measure_service(rom, mapfile, frames)
    steady = costs[1:]

    series = passes_of(steady, length, loop_len, max_passes)
    report = {
        "source": source.as_posix(),
        "asset_id": score.asset_id,
        "length_frames": length,
        "loop_frame": score.loop_frame,
        "loop_frames": loop_len,
        "passes_measured": len(series),
        "comparisons": [],
    }

    if verbose:
        print("%s: %d-frame loop, %d passes measured"
              % (source.name, loop_len, len(series)))

    first_stable = None
    for i in range(len(series) - 1):
        a, b = series[i], series[i + 1]
        diffs = [(k, a[k], b[k]) for k in range(loop_len) if a[k] != b[k]]
        entry = {
            "pass_a": i + 2, "pass_b": i + 3,
            "differing_frames": len(diffs),
            "first_differing_frame": diffs[0][0] if diffs else None,
            "max_abs_delta": max((abs(x - y) for _f, x, y in diffs),
                                 default=0),
            "examples": [{"frame": f, "a": x, "b": y}
                         for f, x, y in diffs[:12]],
        }
        report["comparisons"].append(entry)
        if verbose:
            print("  pass %d vs %d: %d of %d frames differ%s"
                  % (i + 2, i + 3, len(diffs), loop_len,
                     ", max delta %d cycles" % entry["max_abs_delta"]
                     if diffs else ""))
        if not diffs and first_stable is None:
            first_stable = i + 2

    report["first_stable_pass_pair"] = first_stable
    if first_stable is not None:
        report["conclusion"] = (
            "the cost series is identical from loop pass %d onwards, so the "
            "playback IS periodic over the loop and the earlier difference is "
            "a transient that had not finished settling by pass 2"
            % first_stable)
        report["bound_class_if_compared_later"] = "PERIODIC"
    else:
        report["conclusion"] = (
            "no two consecutive passes out of %d are identical, so the cost "
            "series does not settle and SAMPLED is the correct bound"
            % len(series))
        report["bound_class_if_compared_later"] = "SAMPLED"

    # What the music is doing at the frames that differ, so the cause can be
    # attributed to a construct rather than to a frame number.
    if report["comparisons"] and report["comparisons"][0]["examples"]:
        causes = {}
        for ex in report["comparisons"][0]["examples"]:
            frame = score.loop_frame + ex["frame"]
            for line in cpu_budget.event_at(score, frame, window=1):
                kind = line.split(": ")[-1].split()[0] if ": " in line else line
                causes[kind] = causes.get(kind, 0) + 1
        report["events_near_differing_frames"] = causes
        if verbose:
            print("  events near the differing frames: %s"
                  % ", ".join("%s x%d" % kv
                              for kv in sorted(causes.items(),
                                               key=lambda kv: -kv[1])))

    if verbose:
        print("  %s" % report["conclusion"])
    return report


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("sources", nargs="+")
    ap.add_argument("--passes", type=int, default=6)
    ap.add_argument("--json-out")
    args = ap.parse_args()
    reports = [investigate(s, max_passes=args.passes) for s in args.sources]
    if args.json_out:
        out = ROOT / args.json_out
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(reports, indent=2, sort_keys=True))
        print("wrote %s" % out.relative_to(ROOT).as_posix())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
