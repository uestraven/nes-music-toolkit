#!/usr/bin/env python3
"""Production CPU budget validation for a compiled track.

HMP-1 section 7 establishes the provisional toolkit profile and requires the
compiler to REJECT production material that exceeds the hard limit. This is
that check, and it is a measurement rather than an estimate: the track is
compiled, built into the banked qualification ROM, and run.

THE ACCOUNTING, stated once so nothing is excluded or double-counted
====================================================================

HMP-1 section 7 asks for the six-cycle discrepancy between HMP-0's headline
table and its benchmark methodology to be reconciled. Here it is.

HMP-0 measured a window that began at the audio routine's first instruction
and closed when the stack pointer returned, so it INCLUDED the routine's `rts`
and EXCLUDED the caller's `jsr` -- 6 cycles. Its integration arithmetic then
added the engine's documented 149-cycle far call on top, and that 149 already
contains a 6-cycle `jsr` of its own. The two figures were measured against
different boundaries and adding them counted one `jsr` twice while omitting
another.

HMP-1 replaces the arithmetic with one measurement. The AUDIO SERVICE COST is

    service = 6  (the main loop's `jsr bench_audio_update`)
            + the measured window of `bench_audio_update`

where that window runs from the service's first instruction to the stack
pointer returning, and therefore contains, with nothing left out:

    the service wrapper, the far-call trampoline's prologue, BOTH MMC3 bank
    maps (four mapper writes), the switchable-bank entry, the playback
    runtime's whole update, any sound-effect streams, the trampoline's
    epilogue and every return.

The 6 is added explicitly and exactly once. There is no second figure to add.

COVERAGE
========

A fixed 600-frame sample is not production qualification. This tool plays the
whole song and then two further passes through its loop, and reports the class
of the bound it obtained:

  * **PERIODIC** -- the per-frame cost series of loop pass 2 is identical to
    pass 3. The playback is then periodic over the loop, so every frame of the
    looping section has been measured and the maximum over one pass IS the
    maximum over all time for that section. This is the strongest bound the
    tool can obtain and it is still not a proof about the engine's entire
    internal state space; it is a measured periodicity, and it is labelled as
    one.
  * **STABLE_MAXIMUM** -- the cost series is NOT periodic over the loop, but
    the maximum of every one of several independent passes is the same figure.
    The bound is therefore well supported and is still not exhaustive, and it
    is deliberately a SEPARATE and weaker class rather than being folded into
    either of the others. `production_qualified` stays false for it and the
    limitation is retained, exactly as HMP-2 section 13 requires: "A
    composition with insufficient coverage must not receive an unconditional
    production qualification verdict solely because sampled measurements remain
    below the limit."
  * **SAMPLED** -- neither periodic nor stable across passes, so the figure is
    a sample. Reported, and a production verdict on it is explicitly
    provisional.

WHY A SONG CAN FAIL TO BE PERIODIC FOR A REASON THAT IS NOT ITS FAULT
=====================================================================

HMP-2 section 13 asked for the outstanding `bench7_expression` finding to be
resolved. It was, and the cause was in the COMPILER rather than in the music:
the stream emitted for an unused channel looped on a 64-frame cycle of its own,
incommensurate with any song whose loop length is not a multiple of 64. See
`nmt/emit_famistudio.FamiStudioEmitter._silent_stream` for the measurement and
the fix. Fixing it moved several compositions from SAMPLED to PERIODIC; it did
not fix bench7, whose residual non-periodicity is smaller, is not caused by its
volume slides, its tempo change or its note releases -- each ablated in turn
with no effect at all -- and leaves a maximum that is identical across nine
independent passes. That is what STABLE_MAXIMUM exists to describe honestly.

Sound-effect interaction is covered by re-running with effects triggered at
several different periods, so an effect lands at different phases of the music.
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

import benchlib                                   # noqa: E402
import oracle                                     # noqa: E402
from nmt import audibility, ir, mml, emit_famistudio   # noqa: E402

PY = [sys.executable, "-I"]

# The provisional toolkit profile, from HMP-1 section 7. These are the
# toolkit's numbers, not an engine reservation: HMP-1 section 16 does not
# authorise an actual reservation draw and this tool does not make one.
PREFERRED_CYCLES = 3000
HARD_LIMIT_CYCLES = 3500
REPORTED_ENGINE_CEILING = 3750

CALLER_JSR_CYCLES = 6

# Sound-effect trigger periods, chosen to be coprime with common bar lengths so
# an effect lands at a different phase of the music in each pass.
SFX_PERIODS = (17, 23, 31)

# How many loop passes the qualifier measures.
#
# THREE, because three is sufficient and more is waste. Periodicity is
# established by pass 2 being identical to pass 3, and three passes also give
# the three independent maxima STABLE_MAXIMUM compares. This was set to five
# for a while, which inflated every measurement by about 40% and changed no
# verdict; the one case that genuinely needed more passes -- establishing that
# bench7_expression never settles -- was measured with nine by
# tools/investigate_bound.py, which is where a deeper analysis belongs.
PASSES_COMPARED = 3

# The bound classes that may carry an UNCONDITIONAL production qualification.
# Named as a constant rather than written inline so that it is one editable
# thing with one test against it: HMP-2 section 13 requires that a composition
# with insufficient coverage must not receive an unconditional verdict merely
# because its sampled measurements are below the limit, and the way that rule
# gets broken is someone adding a class to an inline tuple.
PRODUCTION_BOUNDS = ("PERIODIC", "COMPLETE_SINGLE_PASS")


class BudgetError(Exception):
    pass


def build_rom(name, data_s, defines=(), banked=True):
    sources = ["bench/src/header.s", "bench/src/harness.s"]
    if banked:
        sources += ["bench/src/farcall.s", "bench/src/shim_banked.s"]
    sources += [str(data_s), "bench/src/sfx_famistudio.s",
                "bench/src/shim_famistudio.s"]
    cmd = PY + ["tools/build_bench.py", "--name", name,
                "--include-dir", "third_party/famistudio"]
    if banked:
        cmd += ["--config", "bench/cfg/banked.cfg", "--define", "BENCH_BANKED=1"]
    for s in sources:
        cmd += ["--source", s]
    for d in defines:
        cmd += ["--define", d]
    proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    if proc.returncode != 0:
        raise BudgetError("build failed:\n%s%s" % (proc.stdout, proc.stderr))
    out = ROOT / "build/bench" / name
    return out / (name + ".nes"), out / (name + ".map")


def measure_service(rom, mapfile, frames):
    """Per-call service cost, with the caller's `jsr` included explicitly."""
    addr = oracle._lookup_symbol(mapfile, "bench_audio_update")
    if addr is None:
        raise BudgetError("the ROM does not export bench_audio_update")
    prof, machine = benchlib.profile_rom(rom, addr, frames)
    if prof.nmi_during_update:
        raise BudgetError(
            "%d measured windows were interrupted by an NMI, so every cycle "
            "figure would be wrong. The harness is built to make that "
            "impossible" % prof.nmi_during_update)
    return [c + CALLER_JSR_CYCLES for c in prof.samples], machine


def event_at(score, frame, window=1):
    """What the music is doing at a frame, for the failure report.

    The frame is wrapped into the loop first. Without that, the single most
    expensive frame in a looping song -- the SEAM, where every channel
    processes its loop jump and then its first row in the same update --
    reported "no event within 1 frame", which is the least useful thing a
    failure report could say about the frame that caused it.
    """
    seam = False
    if score.loop_frame is not None and frame >= score.length_frames:
        period = score.length_frames - score.loop_frame
        if period > 0:
            wrapped = score.loop_frame + (frame - score.loop_frame) % period
            seam = (wrapped == score.loop_frame)
            frame = wrapped
    out = []
    if seam:
        out.append("THE LOOP SEAM: every channel takes its loop jump and then "
                   "reads its first row in the same update, which is why this "
                   "is normally the dearest frame in a looping song")
    for chan, events in sorted(score.flatten().items()):
        for ev in events:
            if abs(ev.frame - frame) <= window:
                if ev.kind == "note":
                    bits = "note %d" % ev.note
                elif ev.kind == "instrument":
                    bits = "instrument %s" % ev.instrument
                elif ev.value is not None:
                    bits = "%s %d" % (ev.kind, ev.value)
                else:
                    bits = ev.kind
                out.append("%s @%d: %s" % (chan, ev.frame, bits))
    return out or ["(no event within %d frame(s) of frame %d)"
                   % (window, frame)]


def qualify(source, name=None, profile="production", sfx=True, verbose=True):
    """Compile, build, measure and judge one composition."""
    source = pathlib.Path(source)
    score = mml.parse_file(source) if source.suffix != ".json" \
        else ir.Score.from_json(source.read_text())
    name = name or source.stem.replace("_", "-")

    gen = ROOT / "build/gen"
    gen.mkdir(parents=True, exist_ok=True)
    data_s = gen / ("%s_budget_fs.s" % name)
    emitter = emit_famistudio.FamiStudioEmitter(score, name="bench")
    data_s.write_text(emitter.emit())

    length = max(1, score.length_frames)
    looping = score.loop_frame is not None
    loop_len = (length - score.loop_frame) if looping else length

    # The whole song, then PASSES_COMPARED further passes through the loop.
    # Three passes would be the minimum -- comparing pass 2 against pass 3 is
    # what establishes periodicity, and pass 1 may differ legitimately because
    # the envelopes were still settling -- but more are measured so that a
    # non-periodic series can still be characterised: a maximum that is
    # identical across several independent passes is much better evidence than
    # a single sample, and the two must not be reported as the same thing.
    frames = length + PASSES_COMPARED * loop_len + 8 if looping \
        else length + 8

    rom, mapfile = build_rom("budget-%s" % name, data_s)
    costs, machine = measure_service(rom, mapfile, frames)

    segs, _exports = benchlib.parse_map(mapfile)
    # The fingerprint of everything this measurement depends on: the source,
    # every instrument library it imports, the compiler modules and the
    # toolchain. Without it a cached measurement can only be matched to a
    # composition BY NAME, and a name does not change when the music does --
    # so a stale figure would be shown against an edited composition as though
    # it had been measured.
    try:
        from nmt import produce as _produce
        measurement_key, measurement_inputs = _produce.cache_key(source)
    except Exception as exc:                        # never block a measurement
        measurement_key, measurement_inputs = None, {"error": str(exc)}

    report = {
        "asset_id": score.asset_id,
        "title": score.title,
        "source": str(source),
        "measurement_key": measurement_key,
        "measurement_inputs": measurement_inputs,
        "profile": profile,
        "configuration": {
            "placement": "switchable bank, one far call per frame",
            "runtime_bytes": segs.get("AUDIOCODE", {}).get("size", 0),
            "trampoline_bytes": segs.get("TRAMPOLINE", {}).get("size", 0),
            "service_wrapper_and_harness_bytes":
                segs.get("CODE", {}).get("size", 0),
            "music_data_bytes": segs.get("MUSICDATA", {}).get("size", 0),
            "sfx_data_bytes": segs.get("SFXDATA", {}).get("size", 0),
            "zeropage_bytes": segs.get("AUDIOZP", {}).get("size", 0)
                              + segs.get("ZEROPAGE", {}).get("size", 0),
            "ram_bytes": segs.get("AUDIORAM", {}).get("size", 0),
            "sound_effects": bool(sfx),
            "smooth_vibrato": False,
            "dpcm": False,
        },
        "accounting": {
            "window": "bench_audio_update entry to stack-pointer restore",
            "includes": ["service wrapper", "far-call prologue",
                         "both MMC3 bank maps", "switchable-bank entry",
                         "playback runtime update", "sound-effect streams",
                         "far-call epilogue", "all returns"],
            "plus_explicitly": "%d cycles for the main loop's jsr"
                               % CALLER_JSR_CYCLES,
            "counted_twice": "nothing",
        },
        "budget": {
            "preferred": PREFERRED_CYCLES,
            "hard_limit": HARD_LIMIT_CYCLES,
            "reported_engine_ceiling": REPORTED_ENGINE_CEILING,
        },
    }

    # The first call is made in boot, in forced blank, under the initialisation
    # scheduling contract -- it is reported but it is not judged against the
    # per-frame limit, which is what HMP-1 section 7 asks for.
    init_cost = costs[0] if costs else 0
    steady = costs[1:]
    if not steady:
        raise BudgetError("no steady-state calls were measured at all")

    ordered = sorted(steady)
    worst = max(steady)
    worst_frame = steady.index(worst) + 1
    report["initialisation"] = {
        "first_call_cycles": init_cost,
        "contract": "made inside boot, in forced blank, where there is no "
                    "frame deadline; not judged against the per-frame limit",
        "exceeds_per_frame_limit": init_cost > HARD_LIMIT_CYCLES,
    }
    report["measured"] = {
        "calls": len(steady),
        "min": ordered[0],
        "median": ordered[len(ordered) // 2],
        "mean": round(sum(ordered) / len(ordered), 1),
        "p90": ordered[int(0.90 * (len(ordered) - 1))],
        "p99": ordered[int(0.99 * (len(ordered) - 1))],
        "max": worst,
        "worst_frame": worst_frame,
        "worst_frame_events": event_at(score, worst_frame),
        "margin_to_preferred": PREFERRED_CYCLES - worst,
        "margin_to_hard_limit": HARD_LIMIT_CYCLES - worst,
    }

    # ---- coverage and the class of the bound ---------------------------
    coverage = {"frames_measured": len(steady), "song_frames": length,
                "looping": looping, "loop_frames": loop_len}
    bound = "SAMPLED"
    if looping and len(steady) >= length + 2 * loop_len:
        passes = []
        for n in range(PASSES_COMPARED):
            lo = length + n * loop_len
            if lo + loop_len <= len(steady):
                passes.append(steady[lo:lo + loop_len])
        pass2, pass3 = passes[0], passes[1]
        coverage["passes_compared"] = len(passes)
        coverage["pass_maxima"] = [max(p) for p in passes]
        if pass2 == pass3 and loop_len > 0:
            bound = "PERIODIC"
            coverage["periodicity"] = (
                "the per-frame cost series of loop pass 2 is identical to "
                "pass 3 over %d frames, so playback is periodic over the loop "
                "and every frame of the looping section has been measured"
                % loop_len)
        else:
            diffs = [i for i, (a, b) in enumerate(zip(pass2, pass3)) if a != b]
            maxima = set(coverage["pass_maxima"])
            if len(passes) >= 3 and len(maxima) == 1:
                # Not periodic, but every pass peaks at the same figure. That
                # is strictly weaker than periodicity and strictly stronger
                # than one sample, so it gets its own class and stays
                # unqualified for production.
                bound = "STABLE_MAXIMUM"
                coverage["periodicity"] = (
                    "loop passes 2 and 3 differ at %d of %d frames (first at "
                    "frame %s), so the series is NOT periodic over the loop. "
                    "The maximum is %d in every one of the %d passes measured, "
                    "so the figure is well supported but is not an exhaustive "
                    "bound"
                    % (len(diffs), loop_len, diffs[0] if diffs else "n/a",
                       coverage["pass_maxima"][0], len(passes)))
            else:
                coverage["periodicity"] = (
                    "loop passes 2 and 3 differ at %d of %d frames (first at "
                    "frame %s) and the per-pass maxima are %s, so the bound is "
                    "a sample"
                    % (len(diffs), loop_len, diffs[0] if diffs else "n/a",
                       ", ".join(str(m) for m in coverage["pass_maxima"])))
    else:
        coverage["periodicity"] = (
            "the score does not loop, so the whole song was measured once; "
            "that is complete for the song and says nothing about repeated "
            "playback")
        if not looping:
            bound = "COMPLETE_SINGLE_PASS"
    report["coverage"] = coverage
    report["bound_class"] = bound

    # ---- sound-effect interaction --------------------------------------
    if sfx:
        sfx_results = []
        for period in SFX_PERIODS:
            r, m = build_rom("budget-%s-sfx%d" % (name, period), data_s,
                             defines=["BENCH_SFX_EVERY=%d" % period])
            c, _ = measure_service(r, m, min(frames, length + loop_len + 8))
            s = c[1:]
            sfx_results.append({"period_frames": period, "calls": len(s),
                                "median": sorted(s)[len(s) // 2],
                                "max": max(s)})
        report["sound_effects"] = {
            "periods_tested": list(SFX_PERIODS),
            "results": sfx_results,
            "max_with_effects": max(r["max"] for r in sfx_results),
        }
        worst = max(worst, report["sound_effects"]["max_with_effects"])
        report["measured"]["max_including_effects"] = worst
        report["measured"]["margin_to_hard_limit"] = HARD_LIMIT_CYCLES - worst

    # ---- the verdict ----------------------------------------------------
    if worst > HARD_LIMIT_CYCLES:
        verdict = "REJECTED"
        reason = ("the worst measured audio-service frame costs %d cycles and "
                  "the hard limit is %d, over by %d. The worst frame is %d, "
                  "where the music does: %s"
                  % (worst, HARD_LIMIT_CYCLES, worst - HARD_LIMIT_CYCLES,
                     worst_frame, "; ".join(report["measured"]
                                            ["worst_frame_events"])))
    elif worst > PREFERRED_CYCLES:
        verdict = "ACCEPTED_OVER_PREFERRED"
        reason = ("the worst measured frame costs %d cycles, inside the %d "
                  "hard limit but above the %d preferred target, leaving %d "
                  "cycles of margin"
                  % (worst, HARD_LIMIT_CYCLES, PREFERRED_CYCLES,
                     HARD_LIMIT_CYCLES - worst))
    else:
        verdict = "ACCEPTED"
        reason = ("the worst measured frame costs %d cycles against a "
                  "preferred target of %d, leaving %d cycles of margin"
                  % (worst, PREFERRED_CYCLES, PREFERRED_CYCLES - worst))
    report["verdict"] = verdict
    report["reason"] = reason

    # ---- the silent-channel gate (HMP-5-R2 WP D) ------------------------
    # A composition may no longer be accepted for production while a channel
    # the SCORE says should be heard produces unexplained silence. The reading
    # is taken here because this is where production acceptance is decided and
    # because the register traffic it needs has already been captured: the
    # profiling run above played the real data through the real engine for the
    # whole composition and several further passes.
    #
    # This is the REGISTER reading only -- "did the engine ever drive this
    # channel at a non-zero level". The rendered, per-channel-isolated reading
    # is the separate gate step `tools/verify_audibility.py`, which needs an
    # audio backend this measurement deliberately does not depend on. Both
    # must pass; neither substitutes for the other.
    activities = {c: audibility.apu_activity(machine.apu_writes, c)
                  for c in audibility.CHANNELS}
    silent, expectations = audibility.audit_score(score,
                                                  activities=activities)
    report["audibility"] = {
        "reading": "runtime APU register traffic over the whole measured run",
        "frames_captured": frames,
        "channels": {c: dict(e.to_dict(),
                             driven_stamps=len(activities[c]["active"]),
                             note_triggers=activities[c]["triggers"])
                     for c, e in expectations.items()},
        "findings": [f.to_dict() for f in silent],
        "verdict": "SILENT_CHANNEL" if silent else "AUDIBLE",
        "limitation": "a channel can be driven and still be inaudible, so "
                      "this reading cannot replace the isolated rendered "
                      "reading in tools/verify_audibility.py",
    }
    if silent:
        report["silent_channels"] = sorted({f.channel for f in silent})

    report["production_qualified"] = (verdict != "REJECTED"
                                      and bound in PRODUCTION_BOUNDS
                                      and not silent)
    if silent:
        report["limitation"] = (
            "production acceptance is WITHHELD: %s"
            % "; ".join(f.detail for f in silent))
    if not report["production_qualified"] and verdict != "REJECTED" \
            and not silent:
        report["limitation"] = (
            "the verdict is based on a %s bound, so it is PROVISIONAL and the "
            "limitation is retained as a production qualification gate"
            % bound)

    if verbose:
        _print(report)
    return report


def _print(r):
    m = r["measured"]
    print("%s -- %s" % (r.get("asset_id") or r["source"], r["verdict"]))
    print("  %s" % r["reason"])
    print("  bound class       %s" % r["bound_class"])
    print("  coverage          %d frames (song %d, loop %d)"
          % (r["coverage"]["frames_measured"], r["coverage"]["song_frames"],
             r["coverage"]["loop_frames"]))
    print("                    %s" % r["coverage"]["periodicity"])
    print("  service cycles    min %d, median %d, p90 %d, p99 %d, max %d"
          % (m["min"], m["median"], m["p90"], m["p99"], m["max"]))
    if "max_including_effects" in m:
        print("                    max with sound effects %d"
              % m["max_including_effects"])
    print("  worst frame       %d: %s"
          % (m["worst_frame"], "; ".join(m["worst_frame_events"])))
    print("  margin            %d to the preferred %d, %d to the hard limit %d"
          % (r["budget"]["preferred"] - m["max"], r["budget"]["preferred"],
             m["margin_to_hard_limit"], r["budget"]["hard_limit"]))
    print("  initialisation    %d cycles, in boot under the initialisation "
          "scheduling contract" % r["initialisation"]["first_call_cycles"])
    aud = r.get("audibility")
    if aud:
        driven = ", ".join(
            "%s %s" % (c, "driven" if v["driven_stamps"] else
                       ("exempt" if not v["intended_audible"] else "SILENT"))
            for c, v in sorted(aud["channels"].items()))
        print("  audible channels  %s" % aud["verdict"])
        print("                    %s" % driven)
    if "limitation" in r:
        print("  LIMITATION        %s" % r["limitation"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("sources", nargs="+")
    ap.add_argument("--json-out")
    ap.add_argument("--profile", default="production",
                    choices=("production", "diagnostic"))
    ap.add_argument("--no-sfx", action="store_true")
    args = ap.parse_args()

    reports = []
    failed = False
    for src in args.sources:
        try:
            r = qualify(src, profile=args.profile, sfx=not args.no_sfx)
        except (BudgetError, mml.MMLError, emit_famistudio.EmitError) as exc:
            print("%s -- ERROR: %s" % (src, exc))
            failed = True
            continue
        reports.append(r)
        if r["verdict"] == "REJECTED":
            # A diagnostic or research profile may compile over-budget music,
            # and its artifacts are marked non-production. It still cannot pass
            # production validation.
            if args.profile == "production":
                failed = True
            else:
                r["artifact_class"] = "NON-PRODUCTION (diagnostic profile)"
                print("  marked NON-PRODUCTION: the diagnostic profile permits "
                      "over-budget material and its artifacts may not pass "
                      "production validation")
        print()

    if args.json_out:
        out = ROOT / args.json_out
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(reports, indent=2, sort_keys=True))
        print("wrote %s" % out)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
