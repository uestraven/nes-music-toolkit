#!/usr/bin/env python3
"""Musical-activity verification: does each channel play the notes the score has?

HMP-5-R2.1. This replaces the attack-count check that HMP-5-R2 removed. That
check counted writes to the register that loads the length counter, on the
reasoning that it is the APU's own record of a re-articulation. Measured against
MUS-001-01, the engine wrote `$4003` ONCE in 400 frames while the score attacks
the melody dozens of times -- it avoids rewriting the high period byte because
doing so resets the pulse sequencer and clicks -- so the check reported every
healthy composition in the repertoire and had to go.

THE REPLACEMENT IS NOT A NEW INSTRUMENT. `tools/oracle.py` already asks the
right question and asks it correctly: for every note the score attacks, did
ANYTHING in the APU change within one frame of the score's own frame number --
period, volume, duty, or the triangle's linear counter? That is re-articulation
observed rather than inferred from one register, and `tools/run_controls.py`
already proves it discriminates. What was missing is WHERE IT WAS POINTED: the
oracle ran over seven diagnostic compositions and one demonstration, so the five
other demonstration arrangements and all three MUS-001-B arrangements had never
had their musical activity verified at all.

It also carries a distinction a trigger count cannot: `Trace.unobservable_onsets`
records attacks that CANNOT change a register -- the same pitch re-attacked with
an instrument whose envelopes are all constant -- instead of counting them as
failures. Those are reported here as unobservable, not as passes.

THE WINDOW IS THE WHOLE COMPOSITION. The playback oracle has traced 600 frames
since HMP-1, which suited diagnostic compositions that fit inside it. The
production arrangements do not: MUS-001-01 is 4,608 frames, and these checks
rightly REFUSE to pass a note they could not observe -- pointed at a prefix they
report "score frame 628 is past the end of the 600-frame trace" rather than
quietly verifying the opening and calling the piece checked. So the trace runs
the whole composition plus a short tail. Measured at about 33 ms per frame, that
is roughly twelve minutes for the nine production arrangements, which is
affordable for an answer that would otherwise cover only the first ten seconds.
`--frames` overrides it, and the report records whether the trace covered the
whole composition or a prefix.

Usage: verify_activity.py [composition ...] [--frames N] [--json-out PATH]
"""
import argparse
import json
import pathlib
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import cpu_budget                                            # noqa: E402
import oracle                                                # noqa: E402
from nmt import audibility, emit_famistudio, mml             # noqa: E402

TRACE_TAIL_FRAMES = 8

# The checks that together answer "is this channel playing the written music".
# Deliberately a SUBSET: envelope, vibrato, slide and arpeggio checks verify
# sound design rather than activity, they already run over the diagnostic
# compositions, and running everything over the whole repertoire would cost
# hours for no additional answer to this question.
ACTIVITY_CHECKS = ("note_onsets", "pitches", "rests", "retrigger")

# `pitches` compares the programmed period against the BARE note's pitch, so it
# is only valid where nothing is modulating the pitch at the attack. An
# instrument with an arpeggio or a pitch envelope legitimately programmes a
# different period on the note's first frame, and the oracle verifies those
# through `check_arpeggio` and `check_pitch_envelope` instead.
#
# MEASURED, not assumed: pointed at the whole repertoire without this guard,
# `pitches` reported `mus001a_candC_p1` 1,204 cents out on pulse 2 -- which is
# `bell.chime`'s arpeggio envelope [12, 7, 0] adding exactly an octave on the
# first frame -- and `demo_dungeon` 69 cents out on the triangle, which is
# `bass.percussive`'s pitch envelope [-24, -12, -5, -2, 0] sweeping into the
# note. Both are the instrument doing what it was designed to do. Reporting
# approved music as out of tune because the checker ignored the instrument
# would have been the second time this work shipped a check that fires on
# healthy compositions, so the guard is explicit and the skip is reported.
PITCH_MODULATING_FIELDS = ("arpeggio", "pitch")

CHECK_BY_NAME = dict(oracle.ALL_CHECKS)


def trace_for(source, frames, name=None):
    """Build a bench ROM for one composition and trace it."""
    source = pathlib.Path(source)
    name = name or source.stem.replace("_", "-")
    score = mml.parse_file(source)
    gen = ROOT / "build/gen"
    gen.mkdir(parents=True, exist_ok=True)
    data_s = gen / ("%s_activity_fs.s" % name)
    data_s.write_text(
        emit_famistudio.FamiStudioEmitter(score, name="bench").emit())
    rom, mapfile = cpu_budget.build_rom("activity-%s" % name, data_s)
    tr = oracle.Trace(rom, frames, map_path=mapfile)
    return score, tr


def pitch_is_modulated(score, chan):
    """Which pitch-moving envelopes the instruments on this channel define."""
    used = {e.instrument for e in score.flatten().get(chan, [])
            if e.kind == "instrument"}
    by_name = {i.name: i for i in score.instruments}
    found = []
    for field in PITCH_MODULATING_FIELDS:
        for name in used:
            env = getattr(by_name.get(name), field, None)
            if env is not None and getattr(env, "values", None) \
                    and any(v for v in env.values):
                found.append("a %s envelope" % field)
                break
    return found


def verify(source, frames=None):
    """`frames` None means the whole composition plus a short tail."""
    started = time.time()
    if frames is None:
        frames = max(1, mml.parse_file(source).length_frames) \
            + TRACE_TAIL_FRAMES
    score, tr = trace_for(source, frames)
    out = {
        "source": pathlib.Path(source).as_posix(),
        "title": score.title,
        "length_frames": score.length_frames,
        "frames_traced": frames,
        "covers_whole_composition": frames >= score.length_frames,
        "channels": {},
        "failures": [],
    }
    for chan in audibility.CHANNELS:
        exp = audibility.expect(score, chan)
        row = {"intended_audible": exp.intended_audible,
               "exemption": exp.exemption, "checks": {}}
        if exp.intended_audible:
            modulated = pitch_is_modulated(score, chan)
            for check in ACTIVITY_CHECKS:
                if check == "pitches" and modulated:
                    row["checks"][check] = {
                        "verdict": "NOT APPLICABLE",
                        "detail": "an instrument on this channel defines %s, "
                                  "which moves the pitch at the attack, so the "
                                  "programmed period is not the bare note's. "
                                  "The oracle verifies this through its "
                                  "arpeggio and pitch-envelope checks."
                                  % " and ".join(modulated)}
                    continue
                fn = CHECK_BY_NAME[check]
                try:
                    row["checks"][check] = {"checked": fn(score, tr, chan),
                                            "verdict": "PASS"}
                except oracle.Failure as exc:
                    row["checks"][check] = {"verdict": "FAIL",
                                            "detail": str(exc)}
                    out["failures"].append({"channel": chan, "check": check,
                                            "detail": str(exc)})
        row["unobservable_onsets"] = sum(
            1 for c, _f, _n in tr.unobservable_onsets if c == chan)
        out["channels"][chan] = row
    out["verdict"] = "FAILED" if out["failures"] else "VERIFIED"
    out["seconds"] = round(time.time() - started, 1)
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("sources", nargs="+")
    ap.add_argument("--frames", type=int, default=None,
                    help="override the trace length; the default is the whole "
                         "composition plus a short tail")
    ap.add_argument("--json-out")
    args = ap.parse_args()

    report = {"verification": "musical activity against the canonical score",
              "checks": list(ACTIVITY_CHECKS),
              "frames": args.frames or "whole composition plus a tail",
              "window_note": ("the whole composition is traced: these checks "
                              "refuse to pass a note they could not observe, "
                              "so a prefix would report every arrangement "
                              "longer than the window as a failure rather "
                              "than verify its opening"),
              "compositions": []}
    failed = False
    for src in args.sources:
        rep = verify(src, args.frames)
        report["compositions"].append(rep)
        covered = "whole" if rep["covers_whole_composition"] else "prefix"
        print("%-10s %-34s %s of %d frames, %.0fs"
              % (rep["verdict"], src, covered, rep["length_frames"],
                 rep["seconds"]))
        for chan, row in rep["channels"].items():
            if not row["intended_audible"]:
                continue
            notes = row["checks"].get("note_onsets", {})
            print("    %-9s onsets %-16s %s"
                  % (chan,
                     "%s (%s)" % (notes.get("verdict", "-"),
                                  notes.get("checked", "-")),
                     "unobservable %d" % row["unobservable_onsets"]
                     if row["unobservable_onsets"] else ""))
        for f in rep["failures"]:
            print("    FAIL %s/%s: %s" % (f["channel"], f["check"],
                                          f["detail"]))
        failed = failed or bool(rep["failures"])

    report["verdict"] = "FAILED" if failed else "VERIFIED"
    if args.json_out:
        p = pathlib.Path(args.json_out)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(report, indent=2) + "\n")
        print("wrote %s" % p)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
