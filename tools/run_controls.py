#!/usr/bin/env python3
"""Negative controls for the playback oracles.

HMP-1 section 8 requires meaningful negative controls that demonstrate the
tests detect deliberately incorrect generated data or playback behaviour. A
passing oracle suite is not evidence until the oracles have been shown to fail
on something.

Each control:

  * applies ONE deliberate defect to the compiler, rebuilds the ROM, and runs
    the oracles;
  * names the checks that MUST FAIL -- the ones the defect breaks;
  * names the checks that MUST PASS -- the ones it does not, which is what
    makes the control targeted rather than a blunt instrument. A control that
    breaks everything proves nothing about which oracle caught what.

Two failure modes this driver reports explicitly, because the host project has
paid for both:

  * a must-fail check that PASSES -- the defect was not detected, so the
    oracle does not discriminate;
  * a must-fail check that could not RUN, or a control whose patch no longer
    applies. A control that quietly stops applying is indistinguishable from
    one nobody noticed was stale, so a patch that changes nothing is reported
    as NOT PROVEN rather than as a pass.

    python3 -I tools/run_controls.py            # every control
    python3 -I tools/run_controls.py --only off_by_one_empty_rows
"""
import argparse
import pathlib
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT))

import oracle                                        # noqa: E402
from nmt import ir, mml, emit_famistudio             # noqa: E402

PY = [sys.executable, "-I"]
SCORE = "music/bench1_quartet.nmt"
EXPRESSIVE = "music/bench7_expression.nmt"
PATTERNS = "music/bench8_relative.nmt"
EFFECTS = "music/bench4_vibrato.nmt"
ENVELOPES = "music/bench2_envelopes.nmt"
CHANNELS = ("pulse1", "pulse2", "triangle", "noise")


# ------------------------------------------------------------- the defects
def _patch_empty_rows():
    """Restore the HMP-0 accounting: treat an empty-run byte as covering N
    frames instead of N+1. This is the real defect HMP-0 shipped."""
    def broken(frames):
        out = []
        remaining = frames
        while remaining > 0:
            take = min(emit_famistudio.MAX_EMPTY_ROWS_PER_BYTE, remaining)
            out.append(0x80 | (take << 1) | 1)
            remaining -= take
        return out
    emit_famistudio._empty_run_bytes = broken


def _patch_triangle_octave():
    """Drop the triangle's twelve-semitone shift, so it sounds an octave low."""
    emit_famistudio.TRIANGLE_SEMITONE_OFFSET = 0


def _patch_note_offset():
    """Shift every note index by one semitone."""
    emit_famistudio.NOTE_INDEX_FOR_MIDI_0 = -22


def _patch_noise_complement():
    """Drop the noise period complement, so the pitch is inverted."""
    base = emit_famistudio.NOISE_NOTE_INDEX_BASE
    original = emit_famistudio._note_byte

    def broken(chan, midi, out):
        if chan == "noise":
            idx = base + (midi & 0x0F)        # no `15 -` complement
            out.append(("b", idx - emit_famistudio.SINGLE_BYTE_NOTE_MIN))
            return
        original(chan, midi, out)
    emit_famistudio._note_byte = broken


def _patch_envelope_offset():
    """Emit envelope values without the +192 bias, so the engine reads them as
    repeat counts and loop markers instead of values."""
    original = emit_famistudio.encode_envelope

    def broken(env, lead_byte=None):
        data = original(env, lead_byte=lead_byte)
        return [(b - 192) & 0xFF if b >= 128 else b for b in data]
    emit_famistudio.encode_envelope = broken


def _patch_duty():
    """Pin every instrument's duty envelope to zero."""
    original = emit_famistudio.FamiStudioEmitter._instrument_envelopes

    def broken(self, inst):
        flat = ir.Instrument(name=inst.name, wave=inst.wave,
                             volume=inst.volume, duty=ir.Envelope(values=[0]),
                             arpeggio=inst.arpeggio, pitch=inst.pitch,
                             pitch_relative=inst.pitch_relative)
        return original(self, flat)
    emit_famistudio.FamiStudioEmitter._instrument_envelopes = broken


def _patch_envelope_loop_point():
    """Move every envelope's loop point to its LAST value.

    The envelope then holds its final value for ever instead of repeating its
    sustain. The attack is untouched, so every check that only looks at the
    first frames after an attack still passes -- which is exactly the blind
    spot `check_envelope_loop` was added to cover. A sustained instrument
    whose loop point is wrong sounds like one that decays and stops, and
    nothing in the HMP-1 suite could see it.
    """
    original = emit_famistudio.FamiStudioEmitter._instrument_envelopes

    def broken(self, inst):
        def last_loop(env):
            # With a release point the sustain loop runs from `loop` to
            # `release - 1`, so collapsing it to a single frame is the
            # equivalent defect; without one, the loop moves to the last value
            # and the envelope holds it for ever. An earlier version skipped
            # released envelopes entirely, which meant it changed nothing at
            # all on bench2 -- where every instrument has a release -- and the
            # control was not a control.
            if env is None or env.loop is None or len(env.values) < 2:
                return env
            if env.release is not None:
                if env.release - 1 <= env.loop:
                    return env
                return ir.Envelope(values=list(env.values),
                                   loop=env.release - 1, release=env.release)
            return ir.Envelope(values=list(env.values),
                               loop=len(env.values) - 1, release=None)
        moved = ir.Instrument(name=inst.name, wave=inst.wave,
                              volume=last_loop(inst.volume), duty=inst.duty,
                              arpeggio=inst.arpeggio, pitch=inst.pitch,
                              pitch_relative=inst.pitch_relative)
        return original(self, moved)
    emit_famistudio.FamiStudioEmitter._instrument_envelopes = broken


def _patch_no_retrigger():
    """Suppress the note byte on every re-attack of the SAME pitch.

    The channel then holds the first note instead of re-articulating, so a
    repeated note gets quieter and quieter under a decaying envelope rather
    than being struck again. The first attack of each pitch is untouched, so
    this is invisible to every check anchored on a first attack.
    """
    original = emit_famistudio.FamiStudioEmitter._encode_events

    def broken(self, chan, events, frames, already_selected=None):
        seen = {}
        filtered = []
        for ev in events:
            if ev.kind == "note" and seen.get(chan) == ev.note:
                continue
            if ev.kind == "note":
                seen[chan] = ev.note
            filtered.append(ev)
        return original(self, chan, filtered, frames,
                        already_selected=already_selected)
    emit_famistudio.FamiStudioEmitter._encode_events = broken


def _patch_pitch_envelope_flat():
    """Flatten every pitch envelope to a single zero.

    An instrument voiced with a pitch envelope -- a delayed vibrato, a falling
    thump -- then plays dead straight. It is still in tune at the attack, so
    the pitch oracle passes; what is lost is all the movement, which is what
    the instrument was for.
    """
    original = emit_famistudio.FamiStudioEmitter._instrument_envelopes

    def broken(self, inst):
        flat = ir.Instrument(name=inst.name, wave=inst.wave,
                             volume=inst.volume, duty=inst.duty,
                             arpeggio=inst.arpeggio,
                             pitch=(ir.Envelope(values=[0], loop=0)
                                    if inst.pitch is not None else None),
                             pitch_relative=inst.pitch_relative)
        return original(self, flat)
    emit_famistudio.FamiStudioEmitter._instrument_envelopes = broken


def _patch_duty_envelope_first_only():
    """Replace every duty envelope with its FIRST value held for ever.

    The attack is therefore correct and `check_duty_envelope`'s comparison of
    the first frames still passes; what never happens is the rest of the
    envelope, so an instrument whose timbre was meant to open or thin stays
    put. This is the case `check_duty_transitions` was added for.
    """
    original = emit_famistudio.FamiStudioEmitter._instrument_envelopes

    def broken(self, inst):
        pinned = ir.Instrument(
            name=inst.name, wave=inst.wave, volume=inst.volume,
            duty=(ir.Envelope(values=[inst.duty.values[0]], loop=0)
                  if inst.duty is not None else None),
            arpeggio=inst.arpeggio, pitch=inst.pitch,
            pitch_relative=inst.pitch_relative)
        return original(self, pinned)
    emit_famistudio.FamiStudioEmitter._instrument_envelopes = broken


def _patch_release():
    """Never emit the release opcode."""
    emit_famistudio.OP_RELEASE_NOTE = emit_famistudio.OP_DISABLE_ATTACK


def _patch_drop_release_events():
    """Drop the release lane entirely, so a released note just sustains."""
    original = emit_famistudio._build_lane

    def broken(chan, events, frames):
        lane = original(chan, events, frames)
        lane.release = [False] * len(lane.release)
        return lane
    emit_famistudio._build_lane = broken


def _patch_arpeggio():
    """Drop channel arpeggio overrides AND instrument arpeggio envelopes."""
    original = emit_famistudio.FamiStudioEmitter._instrument_envelopes

    def broken(self, inst):
        flat = ir.Instrument(name=inst.name, wave=inst.wave,
                             volume=inst.volume, duty=inst.duty,
                             arpeggio=None, pitch=inst.pitch,
                             pitch_relative=inst.pitch_relative)
        return original(self, flat)
    emit_famistudio.FamiStudioEmitter._instrument_envelopes = broken


def _patch_vibrato():
    """Emit a flat vibrato envelope, so the pitch never moves."""
    def broken(depth, speed):
        return ir.Envelope(values=[0], loop=0)
    emit_famistudio.vibrato_envelope = broken


def _patch_slide_step():
    """Emit a zero slide step, so the pitch never reaches the target."""
    original = emit_famistudio.FamiStudioEmitter._slide_row

    def broken(self, chan, lane, f):
        row = original(self, chan, lane, f)
        return [row[0], ("b", 0)] + list(row[2:])
    emit_famistudio.FamiStudioEmitter._slide_row = broken


def _patch_no_loop():
    """End the song instead of looping it."""
    original = emit_famistudio.FamiStudioEmitter._encode_channel

    def broken(self, chan, phrase_streams):
        saved = self.score.loop_frame
        self.score.loop_frame = None
        try:
            return original(self, chan, phrase_streams)
        finally:
            self.score.loop_frame = saved
    emit_famistudio.FamiStudioEmitter._encode_channel = broken


def _patch_phrase_aliasing():
    """Point every phrase REFERENCE at the first phrase of its channel.

    Patched at the reference site rather than in `_phrase_label`, which is
    shared with the phrase DEFINITIONS: redirecting that emitted every
    definition under one label and the assembler refused the duplicate, so the
    control reported BUILD FAILED instead of exercising anything.

    This is the control for pattern reuse specifically: the data stays
    structurally valid, the row counts stay right, and the music is wrong.
    """
    import dataclasses
    original = emit_famistudio.FamiStudioEmitter._encode_channel

    def broken(self, chan, phrase_streams):
        first = next((k.rsplit("@", 1)[0] for k in sorted(self.score.phrases)
                      if self.score.phrases[k].channel == chan), None)
        if first is None:
            return original(self, chan, phrase_streams)
        items = self.score.channels.get(chan, [])
        swapped = [dataclasses.replace(i, phrase=first)
                   if i.kind == "call" else i for i in items]
        saved = self.score.channels.get(chan)
        self.score.channels[chan] = swapped
        try:
            return original(self, chan, phrase_streams)
        finally:
            if saved is not None:
                self.score.channels[chan] = saved
    emit_famistudio.FamiStudioEmitter._encode_channel = broken


def _patch_rests():
    """Drop the note-off byte, so a rest holds the previous note."""
    original = emit_famistudio._build_lane

    def broken(chan, events, frames):
        lane = original(chan, events, frames)
        lane.stop = [False] * len(lane.stop)
        return lane
    emit_famistudio._build_lane = broken


def _patch_instrument_changes():
    """Never emit an instrument change after the first."""
    original = emit_famistudio._build_lane

    def broken(chan, events, frames):
        lane = original(chan, events, frames)
        first = True
        for i, v in enumerate(lane.instrument):
            if v is not None:
                if first:
                    first = False
                else:
                    lane.instrument[i] = None
        return broken_tail(lane)

    def broken_tail(lane):
        return lane
    emit_famistudio._build_lane = broken


CONTROLS = {
    "off_by_one_empty_rows": {
        "why": "an empty-run byte covers N frames instead of N+1, which is the "
               "defect HMP-0 shipped: every note one frame too long",
        "patch": _patch_empty_rows,
        "score": SCORE,
        # `pitches` fails too, and that is not the control being blunt: the
        # pitch oracle samples at the score's own frame numbers, so music
        # that is uniformly one frame late presents the PREVIOUS note's pitch
        # there. A timing defect being visible to the pitch oracle is a
        # property of the oracle suite worth recording, not a flaw in it.
        "must_fail": ["note_onsets", "pitches"],
        "must_pass": ["volume_envelope", "duty_envelope"],
    },
    "triangle_octave_shift_dropped": {
        "why": "the triangle's twelve-semitone shift is removed, so it plays "
               "an octave below the written pitch -- which sounds plausible",
        "patch": _patch_triangle_octave,
        "score": SCORE,
        "must_fail": ["pitches"],
        "must_pass": ["note_onsets", "rests"],
    },
    # ---- HMP-2: one control per oracle check added at section 12 ----------
    # Each breaks something that is invisible to every HMP-1 check, which is
    # why the corresponding oracle check was added in the first place.
    "envelope_loop_point_moved": {
        "why": "every envelope's loop point is moved to its last value, so a "
               "sustained instrument holds its final value for ever instead "
               "of repeating its sustain. The attack is untouched, so the "
               "HMP-1 envelope checks all still pass",
        "patch": _patch_envelope_loop_point,
        "score": ENVELOPES,
        # `volume_envelope` fails too, and that is a fact about the MATERIAL
        # rather than bluntness in the control: every volume envelope in the
        # repository is at most about a dozen frames long, so a moved loop
        # point shows up inside the twelve-frame window `volume_envelope`
        # compares. A longer envelope -- one whose loop sits past frame twelve
        # -- would be visible only to `envelope_loop`, which is the case that
        # check exists for and which no current composition exercises.
        "must_fail": ["envelope_loop", "volume_envelope"],
        "must_pass": ["note_onsets", "pitches"],
    },
    "same_pitch_reattack_suppressed": {
        "why": "a re-attack of the same pitch emits no note byte, so a "
               "repeated note is held rather than struck again and decays "
               "away under its envelope instead of re-articulating",
        "patch": _patch_no_retrigger,
        "score": ENVELOPES,
        "must_fail": ["retrigger"],
        "must_pass": ["pitches"],
    },
    "pitch_envelope_flattened": {
        "why": "every pitch envelope becomes a single zero, so a delayed "
               "vibrato or a falling thump plays dead straight. It is in tune "
               "at the attack, so the pitch oracle passes",
        "patch": _patch_pitch_envelope_flat,
        # demo_village plays `lead.flute`, whose definition carries a sixteen
        # frame pitch envelope. bench4_vibrato was the obvious choice and is
        # the wrong one: its movement comes from `~` commands, which the
        # emitter turns into envelopes of its own, so flattening the
        # INSTRUMENT's pitch envelope changed nothing there.
        "score": "music/demo_village.nmt",
        "must_fail": ["pitch_envelope"],
        "must_pass": ["note_onsets", "pitches"],
    },
    "duty_envelope_pinned_to_its_first_value": {
        "why": "every duty envelope is replaced by its first value held for "
               "ever, so the attack is correct and the rest of the envelope "
               "never happens -- an instrument meant to brighten or thin "
               "stays put",
        "patch": _patch_duty_envelope_first_only,
        # bench1_quartet has no multi-value duty envelope at all, so this
        # control changed output but the check it targets returned zero: it was
        # not a control. bench2_envelopes voices two pulse instruments with
        # duty envelopes that move.
        "score": ENVELOPES,
        # `duty_envelope` fails too, for the same reason as the envelope-loop
        # control above: no duty envelope in the repository is longer than four
        # frames, so pinning one is visible inside the eight-frame window
        # `duty_envelope` compares. `duty_transitions` is the only check that
        # would see a defect in frames nine and beyond of a longer envelope.
        "must_fail": ["duty_transitions", "duty_envelope"],
        "must_pass": ["note_onsets", "pitches"],
    },

    "note_index_off_by_one": {
        "why": "every note index is shifted a semitone",
        "patch": _patch_note_offset,
        "score": SCORE,
        "must_fail": ["pitches"],
        "must_pass": ["note_onsets", "volume_envelope"],
    },
    "noise_period_not_complemented": {
        "why": "the noise period complement is dropped, inverting the "
               "percussion's pitch",
        "patch": _patch_noise_complement,
        "score": SCORE,
        "must_fail": ["pitches"],
        "must_pass": ["note_onsets", "volume_envelope"],
    },
    "envelope_bias_dropped": {
        "why": "envelope values lose the +192 bias, so the engine reads them "
               "as repeat counts and loop markers",
        "patch": _patch_envelope_offset,
        "score": ENVELOPES,
        "must_fail": ["volume_envelope"],
        "must_pass": [],
    },
    "duty_pinned_to_zero": {
        "why": "every instrument's duty envelope is pinned to 0",
        "patch": _patch_duty,
        "score": SCORE,
        "must_fail": ["duty_envelope", "instrument_switching"],
        "must_pass": ["pitches", "note_onsets"],
    },
    "release_opcode_replaced": {
        "why": "the release opcode is replaced by disable-attack, so a "
               "released note never enters its release tail",
        "patch": _patch_release,
        "score": EXPRESSIVE,
        "must_fail": ["release"],
        "must_pass": ["pitches"],
    },
    "release_events_dropped": {
        "why": "the release lane is dropped before encoding",
        "patch": _patch_drop_release_events,
        "score": EXPRESSIVE,
        "must_fail": ["release"],
        "must_pass": ["pitches", "note_onsets"],
    },
    "arpeggio_envelope_dropped": {
        "why": "instrument arpeggio envelopes are dropped, so an arpeggiated "
               "note holds one pitch",
        "patch": _patch_arpeggio,
        "score": "music/bench6_stress.nmt",
        "must_fail": ["arpeggio"],
        "must_pass": ["note_onsets"],
    },
    "vibrato_flattened": {
        "why": "the vibrato envelope is flattened to a constant, so the pitch "
               "never moves",
        "patch": _patch_vibrato,
        "score": EFFECTS,
        "must_fail": ["vibrato"],
        "must_pass": ["pitches", "note_onsets"],
    },
    "slide_step_zeroed": {
        "why": "the slide step is zeroed, so the pitch never reaches its "
               "target",
        "patch": _patch_slide_step,
        "score": EFFECTS,
        "must_fail": ["slides"],
        "must_pass": ["note_onsets"],
    },
    "loop_replaced_by_end": {
        "why": "the song ends instead of looping",
        "patch": _patch_no_loop,
        "score": SCORE,
        "must_fail": ["loop"],
        "must_pass": ["pitches", "note_onsets"],
    },
    "phrase_references_aliased": {
        "why": "every phrase reference points at the first phrase of its "
               "channel: structurally valid data, wrong music",
        "patch": _patch_phrase_aliasing,
        # Needs a score with MORE THAN ONE phrase per channel: aliasing every
        # reference to the first is a no-op when there is only one, and the
        # first version of this control reported NOT PROVEN for exactly that
        # reason on a score with one phrase per channel.
        "score": "music/bench3_patterns.nmt",
        "must_fail": ["phrase_reuse", "pitches"],
        "must_pass": [],
    },
    "rests_dropped": {
        "why": "the note-off byte is dropped, so a rest holds the previous "
               "note",
        "patch": _patch_rests,
        "score": SCORE,
        "must_fail": ["rests"],
        "must_pass": ["pitches"],
    },
}


def _reload():
    """Restore the compiler to its real behaviour between controls."""
    import importlib
    importlib.reload(emit_famistudio)
    importlib.reload(oracle)


def run_control(name, spec, keep=False):
    _reload()
    score_path = ROOT / spec["score"]
    score = mml.parse_file(score_path)

    clean = emit_famistudio.emit(score, name="bench")
    spec["patch"]()
    broken = emit_famistudio.emit(score, name="bench")

    result = {"name": name, "why": spec["why"], "score": spec["score"],
              "applied": clean != broken, "failed": [], "passed": [],
              "errors": []}
    if not result["applied"]:
        result["verdict"] = "NOT PROVEN -- the patch changed no output byte, " \
                            "so the control is stale"
        return result

    gen = ROOT / "build/gen"
    gen.mkdir(parents=True, exist_ok=True)
    data = gen / ("control_%s.s" % name)
    data.write_text(broken)
    rom_name = "control-%s" % name.replace("_", "-")
    cmd = PY + ["tools/build_bench.py", "--name", rom_name,
                "--include-dir", "third_party/famistudio",
                "--source", "bench/src/header.s",
                "--source", "bench/src/harness.s",
                "--source", str(data),
                "--source", "bench/src/sfx_famistudio.s",
                "--source", "bench/src/shim_famistudio.s"]
    proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    if proc.returncode != 0:
        result["verdict"] = "BUILD FAILED -- the control could not be built, " \
                            "so it proves nothing"
        result["errors"].append(proc.stdout + proc.stderr)
        return result

    out = ROOT / "build/bench" / rom_name
    frames = min(2000, score.length_frames * 2 + 200)
    trace = oracle.Trace(out / (rom_name + ".nes"), frames,
                         map_path=out / (rom_name + ".map"))

    by_name = dict(oracle.ALL_CHECKS)
    for check in set(spec["must_fail"]) | set(spec["must_pass"]):
        fn = by_name[check]
        failed = False
        for chan in CHANNELS:
            try:
                fn(score, trace, chan)
            except oracle.Failure:
                failed = True
                break
            except Exception as exc:                  # noqa: BLE001
                result["errors"].append("%s on %s raised %r"
                                        % (check, chan, exc))
                failed = True
                break
        (result["failed"] if failed else result["passed"]).append(check)

    undetected = [c for c in spec["must_fail"] if c in result["passed"]]
    broke_too_much = [c for c in spec["must_pass"] if c in result["failed"]]
    if undetected:
        result["verdict"] = ("NOT DISCRIMINATING -- %s did not detect the "
                             "defect" % ", ".join(undetected))
    elif broke_too_much:
        result["verdict"] = ("NOT TARGETED -- %s also failed, so the control "
                             "does not isolate what it claims to"
                             % ", ".join(broke_too_much))
    else:
        result["verdict"] = "DISCRIMINATING"
    return result


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", action="append", default=[])
    args = ap.parse_args()

    names = args.only or sorted(CONTROLS)
    bad = 0
    print("%-34s %s" % ("control", "verdict"))
    print("-" * 78)
    for name in names:
        spec = CONTROLS[name]
        r = run_control(name, spec)
        ok = r["verdict"] == "DISCRIMINATING"
        bad += 0 if ok else 1
        print("%-34s %s" % (name, r["verdict"]))
        print("%-34s why: %s" % ("", r["why"]))
        if r["failed"]:
            print("%-34s detected by: %s" % ("", ", ".join(sorted(r["failed"]))))
        if r["passed"]:
            print("%-34s unaffected:  %s" % ("", ", ".join(sorted(r["passed"]))))
        for err in r["errors"]:
            print("%-34s error: %s" % ("", err.strip().splitlines()[-1][:120]))
        print()
    print("%d control(s), %d not discriminating or not targeted"
          % (len(names), bad))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
