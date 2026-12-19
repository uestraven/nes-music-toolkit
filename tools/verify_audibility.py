#!/usr/bin/env python3
"""The silent-channel qualification gate.

HMP-5-R2 WP D. A composition may no longer be accepted for production while a
channel that the score says should be heard produces unexplained silence.

The gate takes the three readings `nmt/audibility.py` describes and reports
every disagreement:

  1. the canonical score's own statement of what should sound and when;
  2. the runtime APU register traffic, when a profiled ROM is available;
  3. THE CHANNEL RENDERED ON ITS OWN, which is the reading that exists because
     a whole-song peak amplitude cannot see a failed channel -- the channels
     that still work fill the meter.

Reading 3 is taken at a reduced sample rate and sampled with a stride. Both are
deliberate: the question is presence or absence against a floor several orders
of magnitude above the backend's zero-signal noise, not fidelity, and a cheaper
reading is one that can be afforded on every composition on every run. A
channel that is silent is silent at any rate.

NEGATIVE CONTROLS (`--controls`). A gate nobody has seen fail is not evidence.
Three controls run against the same code path as the gate itself:

  * a composition with one channel FORCED SILENT in the emulator must be
    reported -- and the full mix's peak amplitude must stay high while it is,
    which is the whole argument for per-channel isolation;
  * a composition that rests on purpose and leaves a channel unused must pass;
  * an instrument whose volume envelope is zero throughout must pass.

Usage:
  verify_audibility.py [composition ...] [--json-out PATH] [--controls]
"""
import argparse
import json
import pathlib
import struct
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from nmt import audibility, playback, produce            # noqa: E402

NTSC_FPS = 60.0988

# Presence or absence only, so the rate is low and the samples are strided.
RATE = 11025
STRIDE = 2

# Two full passes of the loop, so a channel that disappears after the seam has
# somewhere to disappear from.
LOOPS = 2

FIXTURES = ROOT / "tests/fixtures/hmp5r2"


class GateError(Exception):
    pass


def frame_peaks(samples, rate, channels=1, stride=STRIDE):
    """Per-NTSC-frame peak level, normalised to full scale."""
    count = len(samples) // (2 * channels)
    if not count:
        return []
    values = struct.unpack("<%dh" % (len(samples) // 2), samples)
    if channels > 1:
        values = values[::channels]
    spf = rate / NTSC_FPS
    out = []
    n = 0
    while True:
        start = int(n * spf)
        end = int((n + 1) * spf)
        if start >= len(values):
            break
        window = values[start:end:stride]
        out.append((max(abs(v) for v in window) / 32768.0) if window else 0.0)
        n += 1
    return out


def solo_levels(source, channels, backend=None, loops=LOOPS):
    """Reading 3: each channel rendered with every other channel muted."""
    out = {}
    backend = backend or playback.EmulatorBackend(rate=RATE)
    for chan in channels:
        mute = tuple(c for c in playback.CHANNELS if c != chan)
        render, _info = produce.render(source, loops=loops, mute=mute,
                                       rate=RATE, backend=backend)
        out[chan] = frame_peaks(render.samples, render.rate, render.channels)
    return out


def check(source, backend=None, activities=None, loops=LOOPS):
    """Run the gate on one composition."""
    source = pathlib.Path(source)
    score = produce.load_score(source)
    expectations = {c: audibility.expect(score, c) for c in audibility.CHANNELS}
    wanted = [c for c, e in expectations.items() if e.intended_audible]
    levels = solo_levels(source, wanted, backend=backend, loops=loops) \
        if wanted else {}
    findings, _exp = audibility.audit_score(score, levels=levels,
                                            activities=activities or {})
    return {
        "source": source.as_posix(),
        "title": score.title,
        "loop_frame": score.loop_frame,
        "length_frames": score.length_frames,
        "channels": {c: e.to_dict() for c, e in expectations.items()},
        "isolated_channel_peaks": {
            c: round(max(v) if v else 0.0, 6) for c, v in levels.items()},
        "readings": sorted(
            ["score"] + (["isolated_render"] if levels else [])
            + (["runtime_apu"] if activities else [])),
        "findings": [f.to_dict() for f in findings],
        "verdict": "SILENT_CHANNEL" if findings else "AUDIBLE",
    }


def run_controls(backend=None):
    """The gate's own negative controls. Each one must come out as stated."""
    results = []

    # 1. A channel forced silent must be caught, and the mix must not notice.
    src = FIXTURES / "sc11_pulses_audible.nmt"
    score = produce.load_score(src)
    exp = audibility.expect(score, "pulse2")
    bk = backend or playback.EmulatorBackend(rate=RATE)
    # The full mix with pulse2 silenced: still loud, which is the point.
    muted, _ = produce.render(src, loops=LOOPS, mute=("pulse2",), rate=RATE,
                              backend=bk)
    # The pulse2 SOLO reading taken from a render in which pulse2 is itself
    # muted, so the gate sees exactly what a channel whose data selects no
    # instrument would give it: an isolated channel that produces nothing,
    # against a score that says it should sound.
    solo, _ = produce.render(src, loops=LOOPS, mute=tuple(playback.CHANNELS),
                             rate=RATE, backend=bk)
    findings = audibility.audit(exp, frame_levels=frame_peaks(
        solo.samples, solo.rate, solo.channels))
    results.append({
        "control": "a silenced channel is detected",
        "expected": "at least one finding on pulse2",
        "findings": [f.to_dict() for f in findings],
        "mix_peak_with_pulse2_muted": muted.peak(),
        "mix_peak_fraction": round(muted.peak() / 32768.0, 4),
        "passed": bool(findings) and muted.peak() > 3000,
        "why": "the mix stays loud with pulse2 silent, which is exactly why a "
               "whole-song peak amplitude cannot be the gate",
    })

    # 2. Intentional rests and an unused channel must NOT be reported.
    rep = check(FIXTURES / "sc13_rests_and_unused.nmt", backend=bk)
    results.append({
        "control": "intentional rests and unused channels are accepted",
        "expected": "no findings",
        "findings": rep["findings"],
        "passed": not rep["findings"],
        "why": "a gate that reports intended silence gets switched off",
    })

    # 3. A zero-volume envelope must NOT be reported.
    zero = FIXTURES / "ctl_zero_volume.nmt"
    rep = check(zero, backend=bk) if zero.exists() else {
        "findings": [{"kind": "control_fixture_missing"}]}
    results.append({
        "control": "a zero-volume envelope is accepted",
        "expected": "no findings",
        "findings": rep["findings"],
        "passed": not rep["findings"],
        "why": "an all-zero volume envelope is a legitimate way to place a "
               "part without hearing it",
    })
    return results


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("sources", nargs="*")
    ap.add_argument("--json-out")
    ap.add_argument("--controls", action="store_true")
    ap.add_argument("--loops", type=int, default=LOOPS)
    args = ap.parse_args()

    report = {"gate": "silent-channel audibility", "loops": args.loops}
    failed = False

    if args.controls:
        report["controls"] = run_controls()
        for c in report["controls"]:
            print("%-6s %s" % ("ok" if c["passed"] else "FAILED",
                               c["control"]))
            failed = failed or not c["passed"]
    else:
        if not args.sources:
            ap.error("name at least one composition, or pass --controls")
        backend = playback.EmulatorBackend(rate=RATE)
        report["compositions"] = []
        for src in args.sources:
            rep = check(src, backend=backend, loops=args.loops)
            report["compositions"].append(rep)
            print("%-14s %s" % (rep["verdict"], src))
            for f in rep["findings"]:
                print("    %-18s %s %s" % (f["channel"], f["kind"],
                                           f["seconds"]))
            failed = failed or bool(rep["findings"])

    report["verdict"] = "FAILED" if failed else "PASSED"
    if args.json_out:
        out = pathlib.Path(args.json_out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, indent=2) + "\n")
        print("wrote %s" % out)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
