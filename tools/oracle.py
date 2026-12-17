#!/usr/bin/env python3
"""Register-level playback oracles.

HMP-1 section 8 asks for playback qualification beyond note frequency, and for
musical semantics to be tested INDEPENDENTLY of the compiler implementation
wherever practical, because a compiler and its oracle must not merely repeat
the same encoding mistake.

The separation here is structural rather than a promise:

    composition source --(front end)--> NMT-IR --(emitter)--> engine data --> ROM
                                          |                                   |
                                          |                                   v
                                          +----------> ORACLE <------- register trace

The IR is the SPECIFICATION of what should be heard. The emitter reads it and
produces bytes; this module reads it and produces expectations, and compares
them against the APU register traffic the ROM actually generated. The two
readers share no code. That separation is not theoretical: the HMP-0 emitter
encoded every note one frame too long, the HMP-0 pitch oracle passed
throughout because the pitches were right, and `check_note_onsets` found it on
the first run.

Every observation is MEASURED under the verification emulator in
tools/nesemu, which models the 6502 cycle-exactly, models MMC3, the PPU
registers and NTSC frame timing, and captures APU register traffic. It does
NOT model APU analogue behaviour. Nothing here may be reported as a hardware
measurement.
"""
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))

from nesemu import nes as nes_mod            # noqa: E402
from nmt import ir                           # noqa: E402

CPU_HZ = 1789773.0

# The harness boots with two vertical-blank waits and a RAM clear, so the first
# `bench_audio_update` lands a few frames in. The oracle finds the offset
# rather than assuming it: `find_start_frame` looks for the first frame on
# which the engine wrote anything at all.
CHANNEL_REGS = {
    "pulse1": {"ctrl": 0x00, "lo": 0x02, "hi": 0x03, "enable": 0x01},
    "pulse2": {"ctrl": 0x04, "lo": 0x06, "hi": 0x07, "enable": 0x02},
    "triangle": {"ctrl": 0x08, "lo": 0x0A, "hi": 0x0B, "enable": 0x04},
    "noise": {"ctrl": 0x0C, "lo": 0x0E, "hi": 0x0F, "enable": 0x08},
}


class Failure(Exception):
    """An oracle check failed. The message always names the frame, the channel
    and both the expected and the observed value, because a failure that does
    not is a failure nobody can act on."""


class Observation:
    """One frame of APU state, as the ROM left it."""

    __slots__ = ("frame", "period", "volume", "duty", "enabled", "tri_linear")

    def __init__(self, frame):
        self.frame = frame
        self.period = {}
        self.volume = {}
        self.duty = {}
        self.enabled = {}
        self.tri_linear = 0

    def sounding(self, chan):
        """True when the channel would produce output this frame.

        The rules are the hardware's: a pulse or noise channel is silent at
        volume 0 or when disabled in $4015; a pulse is also silent below timer
        8; the triangle has no volume and is silenced by a zero linear-counter
        reload.
        """
        if not self.enabled.get(chan, False):
            return False
        if chan == "triangle":
            return self.tri_linear != 0 and self.period.get(chan, 0) >= 2
        if chan in ("pulse1", "pulse2"):
            return self.volume.get(chan, 0) > 0 and self.period.get(chan, 0) >= 8
        return self.volume.get(chan, 0) > 0


class Trace:
    """A ROM's per-frame APU state over a run, aligned to SCORE frames.

    The alignment comes from the harness's own `bench_frames` counter, read out
    of RAM, rather than from guessing where boot ended. Guessing was tried:
    "the first frame on which a channel is enabled" is the frame
    `famistudio_init` runs, not the frame the first update runs, and every
    envelope comparison came out two frames early.
    """

    def __init__(self, rom, frames, model_dmc_dma=False, map_path=None):
        self.rom = str(rom)
        self.frames = []
        self.score_frame_of = {}
        self._counter = 0
        self._settled = []
        self.unobservable_onsets = []
        counter_addr = None
        if map_path is not None:
            counter_addr = _lookup_symbol(map_path, "bench_frames")
        machine = nes_mod.NES(self.rom, model_dmc_dma=model_dmc_dma)
        machine.reset()
        for n in range(frames):
            machine.run_frames(1)
            obs = Observation(n)
            if counter_addr is not None:
                done = machine.ram[counter_addr] \
                    | (machine.ram[counter_addr + 1] << 8)
                # Map every score frame the counter says has completed to the
                # first emulated frame by whose end it had. More than one may
                # land on the same emulated frame at boot -- the harness's
                # first updates and the emulator's frame boundaries do not line
                # up until the stream settles -- so the EARLIEST score frame
                # whose state is separately observable is recorded and the
                # checks skip anything before it rather than comparing a state
                # that belongs to a later frame.
                for k in range(self._counter, done):
                    self.score_frame_of.setdefault(k, n)
                if done - self._counter == 1:
                    self._settled.append(done - 1)
                self._counter = done
            regs = machine.apu_regs
            status = regs[0x15]
            for chan, r in CHANNEL_REGS.items():
                obs.enabled[chan] = bool(status & r["enable"])
                obs.period[chan] = regs[r["lo"]] | ((regs[r["hi"]] & 0x07) << 8)
                if chan == "noise":
                    obs.period[chan] = regs[0x0E] & 0x0F
                obs.volume[chan] = regs[r["ctrl"]] & 0x0F
                obs.duty[chan] = regs[r["ctrl"]] >> 6
            obs.tri_linear = regs[0x08] & 0x7F
            self.frames.append(obs)
        self.machine = machine
        # The first score frame whose APU state is separately observable.
        self.first_score_frame = self._settled[0] if self._settled else 0
        self.start = (self.score_frame_of.get(self.first_score_frame)
                      if self.score_frame_of else self.find_start_frame())
        if self.score_frame_of:
            self.start -= self.first_score_frame

    def find_start_frame(self):
        """The first frame on which the playback engine had run.

        Found rather than assumed: the harness's boot length is an
        implementation detail of the harness and an oracle that hard-coded it
        would break for a reason that has nothing to do with the music.
        """
        for obs in self.frames:
            if any(obs.enabled.values()):
                return obs.frame
        raise Failure("the ROM never enabled a single APU channel, so nothing "
                      "was played at all")

    def at(self, score_frame):
        """The observation for a score frame."""
        idx = self.score_frame_of.get(score_frame)
        if idx is None:
            idx = self.start + score_frame
        if idx >= len(self.frames):
            raise Failure("score frame %d is past the end of the %d-frame "
                          "trace" % (score_frame, len(self.frames)))
        return self.frames[idx]

    def window(self, lo, hi):
        return [self.at(f) for f in range(lo, hi)]


# ------------------------------------------------------------ expectations
def midi_hz(midi):
    return 440.0 * (2.0 ** ((midi - 69) / 12.0))


def period_hz(period, chan):
    divisor = 32.0 if chan == "triangle" else 16.0
    return CPU_HZ / (divisor * (period + 1))


def cents(a, b):
    import math
    return 1200.0 * math.log2(a / b) if a > 0 and b > 0 else 9999.0


def _pitch_is_modulated(score, chan, note):
    """True when something is deliberately moving this note off its period."""
    if note.instrument is not None:
        inst = score.instrument(note.instrument)
        if inst.pitch is not None and len(set(inst.pitch.values)) > 1:
            return True
        if inst.arpeggio is not None and len(set(inst.arpeggio.values)) > 1:
            return True
    depth = 0
    for ev in score.flatten().get(chan, []):
        if ev.kind == "vibrato" and ev.frame <= note.frame:
            depth = ev.depth or 0
        # A slide still in flight leaves its offset on the pitch, so a note
        # attacked inside one is legitimately off its nominal period.
        if ev.kind == "slide" and ev.frame <= note.frame \
                < ev.frame + ev.duration:
            return True
    return depth > 0


def _first_observable_note(score, trace, chan, skip=0):
    """The first note whose whole comparison window is separately observable.

    The boot transient makes the first score frame or two share one emulated
    frame, so a check anchored on "the note at index 0" compares against a
    state that belongs to a later frame. Anchoring on the first OBSERVABLE note
    instead was the difference between an envelope comparison reading
    [12, 11, 10, ...] and reading [11, 11, 10, ...].
    """
    notes = notes_of(score, chan)
    candidates = [n for n in notes
                  if _observable(trace, n.frame) and n.instrument is not None]
    if len(candidates) <= skip:
        candidates = [n for n in notes if _observable(trace, n.frame)]
    if len(candidates) <= skip:
        return None
    return candidates[skip]


def _observable(trace, frame):
    return frame >= getattr(trace, "first_score_frame", 0)


def notes_of(score, chan):
    """Every note on one channel, in absolute frames, from the IR.

    Derived from the IR and not from the emitter, which is the whole point.
    """
    return [e for e in score.flatten().get(chan, []) if e.kind == "note"]


# ----------------------------------------------------------------- checks
def _attack_is_observable(score, chan, notes, i):
    """Can a re-attack be seen in the APU registers at all?

    Register-level observation has a real blind spot: re-attacking the SAME
    pitch with an instrument whose envelopes are all constant changes no
    register, so the second note is indistinguishable from the first being
    held. The triangle part of benchmark 1 is exactly that -- `o2 c c g g`
    with a flat volume envelope -- and an oracle that demanded a visible change
    there would be demanding something the hardware does not expose.

    So those notes are counted as UNOBSERVABLE rather than passed or failed,
    and `Trace.unobservable_onsets` records how many, so a suite can report
    its own coverage honestly instead of implying it checked everything.
    """
    if i == 0:
        return True
    prev = notes[i - 1]
    note = notes[i]
    if prev.note != note.note:
        return True
    if prev.frame + prev.duration != note.frame:
        return True             # a gap means the channel was silenced between
    name = note.instrument or prev.instrument
    if name is None:
        return False
    inst = score.instrument(name)
    for env in (inst.volume, inst.duty, inst.arpeggio, inst.pitch):
        if env is not None and len(set(env.values)) > 1:
            return True
    return False


def check_note_onsets(score, trace, chan, tolerance=1):
    """Every note sounds on the frame the score says, within `tolerance`.

    This is the check that found the HMP-0 empty-row defect. A playback engine
    that is uniformly one frame slow produces perfectly correct pitches in a
    perfectly wrong rhythm, and only a comparison against the score's own frame
    numbers sees it.
    """
    notes = notes_of(score, chan)
    if not notes:
        return 0
    checked = 0
    for i, note in enumerate(notes):
        if not _observable(trace, note.frame - tolerance - 1):
            continue
        if not _attack_is_observable(score, chan, notes, i):
            trace.unobservable_onsets.append((chan, note.frame, note.note))
            continue
        before = trace.at(max(0, note.frame - tolerance - 1))
        found = None
        for probe in range(note.frame - tolerance, note.frame + tolerance + 1):
            if probe < 1:
                continue
            obs = trace.at(probe)
            prev = trace.at(probe - 1)
            changed = (obs.period[chan] != prev.period[chan]
                       or obs.volume[chan] != prev.volume[chan]
                       or obs.duty[chan] != prev.duty[chan]
                       or (chan == "triangle"
                           and obs.tri_linear != prev.tri_linear))
            if changed:
                found = probe
                break
        if found is None:
            raise Failure(
                "%s: the score attacks MIDI %d at frame %d and nothing in the "
                "APU changed within %d frame(s) of it. The channel held period "
                "%d and volume %d throughout"
                % (chan, note.note, note.frame, tolerance,
                   before.period[chan], before.volume[chan]))
        if abs(found - note.frame) > tolerance:
            raise Failure(
                "%s: the score attacks MIDI %d at frame %d and the APU changed "
                "at frame %d, %d frame(s) away"
                % (chan, note.note, note.frame, found, found - note.frame))
        checked += 1
    return checked


def check_pitches(score, trace, chan, max_period_error=1):
    """At each note's onset the programmed period is that note's pitch.

    The comparison is on PERIODS, within one, rather than on frequencies within
    a cents figure. Two independent roundings of the same formula differ by one
    period, and one period is about 7 cents at A4 and about 128 cents at the
    top of the table -- so a cents tolerance is either too tight at the bottom
    or admits a whole semitone at the top. One period is exact everywhere, and
    an off-by-a-semitone defect moves the period by far more than one at every
    pitch the table holds.
    """
    notes = notes_of(score, chan)
    checked = 0
    for note in notes:
        if not _observable(trace, note.frame):
            continue
        obs = trace.at(note.frame)
        if chan == "noise":
            want = note.note & 0x0F
            if obs.period[chan] != want:
                raise Failure(
                    "noise: the score asks for period index %d at frame %d and "
                    "the ROM programmed %d"
                    % (want, note.frame, obs.period[chan]))
            checked += 1
            continue
        ideal = _nearest_period(note.note, chan)
        got = obs.period[chan]
        # An instrument with a pitch envelope, or a channel with vibrato in
        # force, is MEANT to be off the nominal period at the attack. Widen to
        # half a semitone there, which still catches a whole-semitone or
        # octave error -- the failure modes that matter -- while not testing
        # the envelope, which `check_vibrato` and the instrument's own tests
        # do. Measured: without this, a note under a relative pitch envelope
        # read two periods out and the check called it a defect.
        tolerance = max_period_error
        if _pitch_is_modulated(score, chan, note):
            tolerance = max(max_period_error,
                            abs(ideal - _nearest_period(note.note + 0.5, chan)))
        if abs(got - ideal) > tolerance:
            raise Failure(
                "%s: the score asks for MIDI %d (%.2f Hz, period %d) at frame "
                "%d; the ROM programmed period %d, which is %.2f Hz -- %.0f "
                "cents out"
                % (chan, note.note, midi_hz(note.note), ideal, note.frame, got,
                   period_hz(got, chan), cents(period_hz(got, chan),
                                              midi_hz(note.note))))
        checked += 1
    return checked


def check_rests(score, trace, chan):
    """A rest silences the channel.

    Checked one frame after the rest begins, because the engine writes the
    whole output buffer once per frame and the write for the rest's own frame
    may land after this frame's snapshot.
    """
    events = score.flatten().get(chan, [])
    checked = 0
    for ev in events:
        if ev.kind != "rest" or ev.duration < 2:
            continue
        if not _observable(trace, ev.frame + 1):
            continue
        obs = trace.at(ev.frame + 1)
        if obs.sounding(chan):
            raise Failure(
                "%s: the score rests from frame %d for %d frames and the "
                "channel was still sounding at frame %d (period %d, volume "
                "%d, enabled %s)"
                % (chan, ev.frame, ev.duration, ev.frame + 1,
                   obs.period[chan], obs.volume[chan], obs.enabled[chan]))
        checked += 1
    return checked


def check_volume_envelope(score, trace, chan, note_index=0, frames=None):
    """The volume after an attack follows the instrument's volume envelope.

    The triangle has no volume control, so it is skipped with a reason rather
    than silently passing.
    """
    if chan == "triangle":
        return 0
    note = _first_observable_note(score, trace, chan, note_index)
    if note is None:
        return 0
    inst_name = note.instrument
    if inst_name is None:
        for ev in score.flatten()[chan]:
            if ev.kind == "instrument" and ev.frame <= note.frame:
                inst_name = ev.instrument
    if inst_name is None:
        return 0
    inst = score.instrument(inst_name)
    if inst.volume is None:
        return 0
    want = _expand_envelope(inst.volume, frames or min(note.duration, 12))
    got = []
    for n, _ in enumerate(want):
        got.append(trace.at(note.frame + n).volume[chan])
    # The channel volume track scales the envelope, so compare the SHAPE: the
    # engine multiplies envelope by track volume through a lookup, and an
    # oracle that demanded equality would be testing the lookup rather than
    # the envelope. Equality is required when the track is at maximum.
    if got != want:
        track_max = all(e.kind != "volume" for e in score.flatten()[chan])
        if track_max:
            raise Failure(
                "%s: instrument %r has volume envelope %s and the ROM produced "
                "%s over the %d frames from the attack at frame %d"
                % (chan, inst_name, want, got, len(want), note.frame))
        if not _monotone_like(want, got):
            raise Failure(
                "%s: instrument %r has volume envelope %s; the ROM produced "
                "%s, which does not follow its shape even allowing for the "
                "channel volume track" % (chan, inst_name, want, got))
    return len(want)


def check_duty_envelope(score, trace, chan, note_index=0):
    """The duty after an attack follows the instrument's duty envelope."""
    if chan not in ("pulse1", "pulse2"):
        return 0
    note = _first_observable_note(score, trace, chan, note_index)
    if note is None:
        return 0
    inst_name = note.instrument
    if inst_name is None:
        return 0
    inst = score.instrument(inst_name)
    if inst.duty is None:
        return 0
    want = _expand_envelope(inst.duty, min(note.duration, 8))
    got = [trace.at(note.frame + n).duty[chan] for n in range(len(want))]
    if got != want:
        raise Failure(
            "%s: instrument %r has duty envelope %s and the ROM produced %s "
            "over the %d frames from the attack at frame %d"
            % (chan, inst_name, want, got, len(want), note.frame))
    return len(want)


def check_arpeggio(score, trace, chan, note_index=0):
    """A note whose instrument has an arpeggio envelope changes pitch."""
    if chan == "noise":
        return 0
    note = _first_observable_note(score, trace, chan, note_index)
    if note is None or note.instrument is None:
        return 0
    inst = score.instrument(note.instrument)
    if inst.arpeggio is None or len(set(inst.arpeggio.values)) < 2:
        return 0
    span = min(note.duration, len(inst.arpeggio.values) * 2)
    periods = [trace.at(note.frame + n).period[chan] for n in range(span)]
    if len(set(periods)) < 2:
        raise Failure(
            "%s: instrument %r has arpeggio envelope %s, so the pitch must "
            "move within the note at frame %d, and the ROM held period %d for "
            "all %d frames"
            % (chan, note.instrument, inst.arpeggio.values, note.frame,
               periods[0], span))
    # Every period observed must be one of the pitches the arpeggio names.
    allowed = set()
    for offset in inst.arpeggio.values:
        allowed.add(_nearest_period(note.note + offset, chan))
    unexpected = [p for p in periods if p not in allowed]
    if unexpected:
        raise Failure(
            "%s: the arpeggio on MIDI %d names offsets %s, i.e. periods %s, "
            "and the ROM also programmed %s"
            % (chan, note.note, inst.arpeggio.values, sorted(allowed),
               sorted(set(unexpected))))
    return span


def check_vibrato(score, trace, chan):
    """A vibrato event makes the pitch oscillate about the note."""
    events = score.flatten().get(chan, [])
    checked = 0
    for n, ev in enumerate(events):
        if ev.kind != "vibrato" or (ev.depth == 0 or ev.speed == 0):
            continue
        note = next((e for e in events[n:]
                     if e.kind == "note" and e.duration >= 16), None)
        if note is None:
            continue
        periods = [trace.at(note.frame + k).period[chan]
                   for k in range(min(note.duration, 24))]
        if len(set(periods)) < 2:
            raise Failure(
                "%s: vibrato depth %d speed %d is in force at frame %d and the "
                "ROM held period %d for the whole note"
                % (chan, ev.depth, ev.speed, note.frame, periods[0]))
        base = _nearest_period(note.note, chan)
        # One period of slack, for the same reason `check_pitches` compares
        # periods rather than cents: two roundings of one formula differ by one.
        if not (min(periods) - 1 <= base <= max(periods) + 1):
            raise Failure(
                "%s: vibrato must oscillate ABOUT the note. MIDI %d is period "
                "%d and the ROM stayed within %d..%d"
                % (chan, note.note, base, min(periods), max(periods)))
        checked += 1
    return checked


def check_slides(score, trace, chan):
    """A pitch slide starts near its ORIGIN and arrives near its TARGET.

    The origin comes from the SCORE -- the last note attacked on this channel
    -- and not from the first observed period. Taking it from the observation
    was tried and made the check vacuous in the one case that matters: with a
    zero slide step the engine's slide processing early-outs, the note plays at
    its target pitch immediately, and an oracle that defined the origin as
    "whatever was observed first" concluded the slide had already arrived.
    A slide that does not slide is exactly the defect to catch.

    The comparison is "closer to the origin than to the target" rather than an
    absolute tolerance, because a slide may legitimately be vibrating at the
    same time and the vibrato moves the period by more than the first slide
    step does.
    """
    events = score.flatten().get(chan, [])
    checked = 0
    for n, ev in enumerate(events):
        if ev.kind != "slide":
            continue
        origin_midi = None
        for prev in reversed(events[:n]):
            if prev.kind == "note":
                origin_midi = prev.note
                break
        if origin_midi is None:
            raise Failure(
                "%s: a slide to MIDI %d at frame %d has no preceding note, so "
                "there is nothing to slide from" % (chan, ev.note, ev.frame))
        origin = _nearest_period(origin_midi, chan)
        target = _nearest_period(ev.note, chan)
        if origin == target:
            continue
        periods = [trace.at(ev.frame + k).period[chan]
                   for k in range(ev.duration)]

        first, last = periods[0], periods[-1]
        if abs(first - origin) > abs(first - target):
            raise Failure(
                "%s: a slide from MIDI %d (period %d) to MIDI %d (period %d) "
                "begins at frame %d, and the first observed period was %d -- "
                "closer to the TARGET than to the origin, so the slide arrived "
                "instantly instead of sliding. Observed: %s"
                % (chan, origin_midi, origin, ev.note, target, ev.frame,
                   first, periods[:8]))
        if abs(last - target) > abs(last - origin):
            raise Failure(
                "%s: a slide from MIDI %d to MIDI %d (period %d) over %d "
                "frames finished at period %d, closer to the origin (%d) than "
                "to the target. Observed: %s"
                % (chan, origin_midi, ev.note, target, ev.duration, last,
                   origin, periods[-8:]))
        direction = 1 if target > origin else -1
        moved = (last - first) * direction
        if moved <= 0:
            raise Failure(
                "%s: a slide from MIDI %d to MIDI %d should move the period "
                "%s and it moved from %d to %d. Observed: %s"
                % (chan, origin_midi, ev.note,
                   "up" if direction > 0 else "down", first, last, periods))
        checked += 1
    return checked


def check_release(score, trace, chan):
    """After a release point the volume follows the envelope's release tail."""
    if chan == "triangle":
        return 0
    checked = 0
    for note in notes_of(score, chan):
        if note.release_at is None or note.instrument is None:
            continue
        inst = score.instrument(note.instrument)
        if inst.volume is None or inst.volume.release is None:
            continue
        tail = inst.volume.values[inst.volume.release:]
        got = [trace.at(note.frame + note.release_at + k).volume[chan]
               for k in range(min(len(tail), note.duration - note.release_at))]
        want = tail[:len(got)]
        if got != want:
            raise Failure(
                "%s: MIDI %d at frame %d is released %d frames in; its "
                "envelope's release tail is %s and the ROM produced %s"
                % (chan, note.note, note.frame, note.release_at, want, got))
        checked += 1
    return checked


def check_instrument_switching(score, trace, chan):
    """After an instrument change the duty follows the NEW instrument."""
    if chan not in ("pulse1", "pulse2"):
        return 0
    events = score.flatten().get(chan, [])
    checked = 0
    current = None
    for n, ev in enumerate(events):
        if ev.kind == "instrument":
            current = ev.instrument
            continue
        if ev.kind != "note" or current is None:
            continue
        if not _observable(trace, ev.frame):
            continue
        inst = score.instrument(ev.instrument or current)
        if inst.duty is None:
            continue
        want = inst.duty.values[0]
        got = trace.at(ev.frame).duty[chan]
        if got != want:
            raise Failure(
                "%s: instrument %r has duty %d at its attack and the note at "
                "frame %d was programmed with duty %d"
                % (chan, inst.name, want, ev.frame, got))
        checked += 1
        if checked >= 8:
            break
    return checked


def check_channel_silent(score, trace, chan):
    """A channel the score never uses is never heard."""
    if score.flatten().get(chan):
        return 0
    for obs in trace.frames[trace.start:]:
        if obs.sounding(chan):
            raise Failure(
                "%s carries no events in the score and was sounding at frame "
                "%d (period %d, volume %d)"
                % (chan, obs.frame, obs.period[chan], obs.volume[chan]))
    return len(trace.frames) - trace.start


def check_loop(score, trace, chan, cycles=1):
    """The register stream repeats from the loop point.

    Compares loop pass 2 against pass 3, not pass 1 against pass 2. The first
    pass starts from boot silence, so a channel that begins with a rest is
    genuinely in a different state there than it is on every later pass -- and
    an oracle that compared the first two reported a correct engine as broken.
    `tools/cpu_budget.py` establishes periodicity the same way and for the same
    reason.

    The comparison is of OBSERVED STATE, not of the data: two passes through a
    looping song must put the APU in the same state frame for frame. That is a
    property of playback and is checkable without reading a byte of the
    compiled data.
    """
    if score.loop_frame is None:
        return 0
    period = score.length_frames - score.loop_frame
    if period <= 0:
        return 0
    base = score.loop_frame + period          # the start of pass 2
    checked = 0
    # Two identical silences agree. If the channel has notes in the looping
    # section, at least one of the compared frames must be SOUNDING, or the
    # check passes on a song that simply stopped -- which is exactly what
    # happens when the loop opcode is replaced by end-of-song, and is how the
    # `loop_replaced_by_end` control stopped discriminating once the
    # comparison moved to passes 2 and 3.
    expects_sound = any(
        e.kind == "note" and e.frame >= score.loop_frame
        for e in score.flatten().get(chan, []))
    sounding = 0
    limit = max(trace.score_frame_of) if trace.score_frame_of \
        else len(trace.frames)
    for k in range(period):
        if base + k + period * cycles > limit:
            break
        a = trace.at(base + k)
        b = trace.at(base + k + period * cycles)
        for field in ("period", "volume", "duty", "enabled"):
            if getattr(a, field)[chan] != getattr(b, field)[chan]:
                raise Failure(
                    "%s: the song loops from frame %d with a period of %d "
                    "frames, so frame %d and frame %d must leave the APU in "
                    "the same state; %s was %r then %r"
                    % (chan, score.loop_frame, period, base + k,
                       base + k + period * cycles, field,
                       getattr(a, field)[chan], getattr(b, field)[chan]))
        if a.sounding(chan):
            sounding += 1
        checked += 1
    if expects_sound and checked and not sounding:
        raise Failure(
            "%s: the score has notes in the looping section and the channel "
            "was silent for all %d compared frames of loop pass 2. Two "
            "identical silences agree, so a song that simply stopped would "
            "otherwise pass this check" % (chan, checked))
    return checked


def check_phrase_reuse(score, trace, chan):
    """Two instances of one phrase leave the APU in the same state.

    This is the playback-side proof that pattern structure did not change what
    is heard. It reads the IR's timeline for the instance positions and the
    trace for the behaviour, and it never looks at the compiled bytes.
    """
    items = score.channels.get(chan, [])
    starts = {}
    at = 0
    for item in items:
        if item.kind == "call":
            phrase = score.phrases["%s@%s" % (item.phrase, chan)]
            for r in range(item.repeat):
                starts.setdefault(item.phrase, []).append(
                    at + r * phrase.length_frames)
        at += item.length_frames

    checked = 0
    for name, positions in sorted(starts.items()):
        # An instance at song frame 0 plays out of BOOT SILENCE rather than out
        # of the previous bar, so its first frames legitimately differ from
        # every later instance's. Dropping it costs one instance of coverage
        # and removes a false failure; `check_loop` handles the same effect the
        # same way.
        if positions and positions[0] == 0 and len(positions) > 1:
            positions = positions[1:]
        if len(positions) < 2:
            continue
        phrase = score.phrases["%s@%s" % (name, chan)]
        base = positions[0]
        for other in positions[1:]:
            for k in range(phrase.length_frames):
                a = trace.at(base + k)
                b = trace.at(other + k)
                if a.period[chan] != b.period[chan] \
                        or a.volume[chan] != b.volume[chan] \
                        or a.duty[chan] != b.duty[chan]:
                    raise Failure(
                        "%s: phrase %r is played at frames %d and %d, so "
                        "frame %d of each must be identical; got period "
                        "%d/%d, volume %d/%d, duty %d/%d"
                        % (chan, name, base, other, k,
                           a.period[chan], b.period[chan],
                           a.volume[chan], b.volume[chan],
                           a.duty[chan], b.duty[chan]))
                checked += 1
    return checked


def check_envelope_loop(score, trace, chan):
    """A note held past its envelope's end follows the SUSTAIN LOOP.

    `check_volume_envelope` compares only the first frames after an attack, so
    it passes on an instrument whose loop point is wrong in a way that only
    shows up once the envelope has run out -- which is most of the note, on any
    sustained instrument. This check deliberately looks at the part of the note
    the other one does not: it requires a comparison window that extends PAST
    the envelope's own length, and returns 0 rather than passing vacuously when
    no note on the channel is long enough to reach it.

    HMP-2 section 12 lists "envelope looping" separately from "envelope
    progression" for exactly this reason.
    """
    if chan == "triangle":
        return 0                    # no volume to observe; see the gate note
    checked = 0
    for note in notes_of(score, chan):
        if note.instrument is None or not _observable(trace, note.frame):
            continue
        inst = score.instrument(note.instrument)
        env = inst.volume
        if env is None or env.loop is None:
            continue
        if note.release_at is not None:
            # A released note plays the tail instead of continuing to loop,
            # and `check_release` owns that case.
            continue
        # The sustain loop runs from `loop` to `release - 1` when there is a
        # release point and to the end of the values otherwise. An earlier
        # version skipped released envelopes entirely, which excluded most
        # expressive instruments -- every one in the shared library with a
        # release -- and left the check vacuous on the very score its negative
        # control was pointed at.
        end = env.release if env.release is not None else len(env.values)
        if note.duration <= end + 1:
            continue                # too short to reach the loop at all
        span = min(note.duration, end + max(2, end // 2) + 2)
        if span <= end:
            continue
        want = _expand_envelope(env, span)
        got = [trace.at(note.frame + n).volume[chan] for n in range(span)]
        if got != want:
            # Only report when the disagreement is in the LOOPED part; the
            # attack is the other check's business and a failure there should
            # be reported by it, with its message.
            tail_want, tail_got = want[end:], got[end:]
            if tail_want == tail_got:
                checked += len(want) - end
                continue
            # THE CHANNEL VOLUME TRACK SCALES THE ENVELOPE, so a channel that
            # uses `v` or a volume slide produces values the engine has put
            # through `famistudio_volume_table` and an exact comparison is
            # testing the lookup rather than the loop. `check_volume_envelope`
            # already drew this distinction; this check did not, and on
            # bench7_expression -- which slides the track to 4 -- it predicted
            # a sustain of [10, 10, 10] against an observed [4, 3, 3], called
            # a correct engine broken, and failed the qualification gate.
            #
            # With the track in use the assertion weakens to the SHAPE: a
            # sustain loop that holds one value must still be observed
            # holding one value, and one that moves must still move the same
            # way. That is weaker, and it is what can honestly be claimed.
            if not _track_is_constant(score, chan, note.frame,
                                      note.frame + span):
                # A volume slide in flight moves the track every frame, so a
                # constant sustain legitimately produces a MOVING observation:
                # on bench7_expression the looped value 10 was observed as
                # [4, 3, 3, 3, 3, 3] while the track slid from 15 to 4. There
                # is nothing to assert here without reimplementing
                # `famistudio_volume_table` inside the oracle, which is the one
                # thing this module exists not to do, so the note is excluded
                # and counted as unobservable rather than passed or failed.
                trace.unobservable_onsets.append(
                    (chan, note.frame, "envelope_loop under a moving volume "
                                       "track"))
                continue
            if len(set(tail_want)) == 1 and len(set(tail_got)) != 1:
                raise Failure(
                    "%s: instrument %r loops on the single value %d and the "
                    "channel volume track is constant across the note at "
                    "frame %d, so the sustain must hold steady; after frame %d "
                    "the ROM produced %s"
                    % (chan, note.instrument, tail_want[0], note.frame, end,
                       tail_got))
            if not _monotone_like(tail_want, tail_got):
                raise Failure(
                    "%s: instrument %r has volume envelope %s looping at index "
                    "%d; the channel volume track scales it by a constant "
                    "across this note, so the sustain after frame %d should "
                    "follow the shape of %s and the ROM produced %s"
                    % (chan, note.instrument, env.values, env.loop, end,
                       tail_want, tail_got))
        checked += len(want) - end
    return checked


def check_retrigger(score, trace, chan):
    """Re-attacking a note RESTARTS its envelope.

    A decaying instrument that is re-struck must go back to the top of its
    envelope. If the engine failed to reset the envelope index, a repeated note
    would get quieter and quieter instead of being re-articulated -- audible,
    and invisible to every check that only looks at the first attack.

    Only notes whose re-attack is observable are counted, using the same rule
    `check_note_onsets` uses: re-attacking the same pitch with an instrument
    whose envelopes are all constant changes no register at all, and demanding
    a change there would be demanding something the hardware does not expose.
    """
    if chan == "triangle":
        return 0
    notes = notes_of(score, chan)
    checked = 0
    for i, note in enumerate(notes):
        if i == 0 or note.instrument is None:
            continue
        if not _observable(trace, note.frame):
            continue
        if not _attack_is_observable(score, chan, notes, i):
            continue
        inst = score.instrument(note.instrument)
        env = inst.volume
        if env is None or len(set(env.values)) < 2:
            continue
        # The envelope's first value is what a fresh attack must produce.
        want = max(0, min(15, env.values[0]))
        got = trace.at(note.frame).volume[chan]
        if got != want:
            track_max = all(e.kind != "volume"
                            for e in score.flatten()[chan])
            if track_max:
                raise Failure(
                    "%s: the note at frame %d re-attacks MIDI %d with "
                    "instrument %r, whose volume envelope starts at %d, and "
                    "the ROM programmed volume %d. A re-attack must restart "
                    "the envelope"
                    % (chan, note.frame, note.note, note.instrument, want,
                       got))
        checked += 1
    return checked


def check_pitch_envelope(score, trace, chan):
    """An instrument with a pitch envelope moves the note's period.

    The check is directional rather than exact: an absolute pitch envelope adds
    its value to the period, so the observed periods must span at least as much
    as the envelope's own range does, minus one for rounding. Comparing exact
    periods frame by frame would be re-implementing the engine's envelope
    machinery inside the oracle, which is the one thing this module exists not
    to do.
    """
    if chan == "noise":
        # Measured against the runtime: the noise path never consults the pitch
        # envelope, so there is nothing to observe. `nmt/instrument.py` refuses
        # to define one, and this records why the check is silent here.
        return 0
    checked = 0
    for note in notes_of(score, chan):
        if note.instrument is None or not _observable(trace, note.frame):
            continue
        inst = score.instrument(note.instrument)
        env = inst.pitch
        if env is None or len(set(env.values)) < 2:
            continue
        span = min(note.duration, len(env.values) * 2)
        if span < 2:
            continue
        periods = [trace.at(note.frame + n).period[chan] for n in range(span)]
        if len(set(periods)) < 2:
            raise Failure(
                "%s: instrument %r has pitch envelope %s, so the period must "
                "move within the note at frame %d, and the ROM held period %d "
                "for all %d frames"
                % (chan, note.instrument, env.values, note.frame, periods[0],
                   span))
        observed = max(periods) - min(periods)
        wanted = max(env.values) - min(env.values)
        if observed + 1 < wanted / 2.0:
            raise Failure(
                "%s: instrument %r has pitch envelope %s, a range of %d period "
                "units, and the note at frame %d moved only %d (periods %d..%d)"
                % (chan, note.instrument, env.values, wanted, note.frame,
                   observed, min(periods), max(periods)))
        checked += span
    return checked


def check_duty_transitions(score, trace, chan):
    """Every duty value an envelope names is actually programmed.

    `check_duty_envelope` compares the first few frames against the expansion,
    which catches a wrong starting duty. This catches an envelope whose LATER
    values never reach the register -- for instance one encoded with a loop
    point that skips them.
    """
    if chan not in ("pulse1", "pulse2"):
        return 0
    checked = 0
    for note in notes_of(score, chan):
        if note.instrument is None or not _observable(trace, note.frame):
            continue
        inst = score.instrument(note.instrument)
        env = inst.duty
        if env is None or len(set(env.values)) < 2:
            continue
        span = min(note.duration, len(env.values) + 2)
        if span < len(env.values):
            continue
        seen = {trace.at(note.frame + n).duty[chan] for n in range(span)}
        want = set(_expand_envelope_raw(env, span))
        missing = want - seen
        if missing:
            raise Failure(
                "%s: instrument %r has duty envelope %s, so duty value(s) %s "
                "must appear within %d frames of the attack at frame %d; the "
                "ROM programmed only %s"
                % (chan, note.instrument, env.values,
                   sorted(missing), span, note.frame, sorted(seen)))
        checked += len(want)
    return checked


def check_tempo(score, trace, chan):
    """Onsets after a tempo change use the new spacing.

    The spacing comes from the IR -- the frame clock has already applied the
    tempo -- so this is a check that the compiled data honoured the durations
    the clock produced, which is exactly where the HMP-0 defect was.
    """
    return check_note_onsets(score, trace, chan)


# ----------------------------------------------------------------- helpers
def _expand_envelope(env, frames):
    """The values a SUSTAINING note produces, frame by frame.

    When the envelope has a release point, the sustain loop runs from `loop` to
    `release - 1` and the tail from `release` onwards plays only after the note
    is released. Expanding past the release point was measured: an envelope of
    [15,15,13,11,9,7,6,5,4,3,2] with loop 5 and release 8 produced a predicted
    value of 7 at frame 11 where the engine, correctly, was still looping 7-6-5.
    """
    end = env.release if env.release is not None else len(env.values)
    loop = env.loop if env.loop is not None else end - 1
    out = []
    i = 0
    for _ in range(frames):
        out.append(max(0, min(15, env.values[min(i, len(env.values) - 1)])))
        i += 1
        if i >= end:
            i = loop
    return out


def _track_is_constant(score, chan, start, end):
    """True when the channel volume track does not move over [start, end).

    The track scales every envelope value through the engine's own lookup, so
    an observation is only comparable with a predicted envelope while the track
    holds still. A `volume` event inside the window steps it; a `volume_slide`
    overlapping the window moves it every frame.
    """
    for ev in score.flatten().get(chan, []):
        if ev.kind == "volume" and start <= ev.frame < end:
            return False
        if ev.kind == "volume_slide" \
                and ev.frame <= end and ev.frame + ev.duration >= start:
            return False
    return True


def _expand_envelope_raw(env, frames):
    """`_expand_envelope` without the 0..15 volume clamp.

    Duty values are 0..3 and arpeggio offsets are signed, so clamping them to a
    volume range would be wrong; the volume expansion clamps because the APU's
    volume field is four bits and the engine's own lookup saturates.
    """
    end = env.release if env.release is not None else len(env.values)
    loop = env.loop if env.loop is not None else end - 1
    out = []
    i = 0
    for _ in range(frames):
        out.append(env.values[min(i, len(env.values) - 1)])
        i += 1
        if i >= end:
            i = loop
    return out


def _monotone_like(want, got):
    """The observed sequence rises and falls where the envelope does."""
    for (a, b), (c, d) in zip(zip(want, want[1:]), zip(got, got[1:])):
        if (b - a) * (d - c) < 0:
            return False
    return True


def _nearest_period(midi, chan):
    divisor = 32.0 if chan == "triangle" else 16.0
    f = midi_hz(midi)
    return int(round(CPU_HZ / (divisor * f))) - 1


def _lookup_symbol(path, name):
    """Find a symbol's address, from an ld65 DEBUG file or a map file.

    The debug file is preferred and is why `tools/build_bench.py` passes `-g`:
    ld65's map lists only exports that another module imports, so a symbol
    nothing imports -- such as the harness's own frame counter -- is absent
    from it. Reading the map first produced a `None` that silently fell back
    to inferring the boot length.
    """
    import re
    p = pathlib.Path(path)
    candidates = [p]
    if p.suffix == ".map":
        candidates.insert(0, p.with_suffix(".dbg"))
    for cand in candidates:
        if not cand.exists():
            continue
        text = cand.read_text()
        if cand.suffix == ".dbg":
            for line in text.splitlines():
                if not line.startswith("sym\t"):
                    continue
                fields = dict(f.split("=", 1) for f in line[4:].split(",")
                              if "=" in f)
                if fields.get("name", "").strip('"') == name \
                        and "val" in fields:
                    return int(fields["val"], 0)
            continue
        block = text.split("Exports list by name:")
        if len(block) < 2:
            continue
        tail = block[1].split("Exports list by value:")[0]
        for sym, addr in re.findall(
                r"([A-Za-z_][A-Za-z0-9_]*)\s+([0-9A-F]{6})\s+R?L?[AZ]", tail):
            if sym == name:
                return int(addr, 16)
    return None


ALL_CHECKS = (
    ("note_onsets", check_note_onsets),
    ("pitches", check_pitches),
    ("rests", check_rests),
    ("volume_envelope", check_volume_envelope),
    ("duty_envelope", check_duty_envelope),
    ("arpeggio", check_arpeggio),
    ("vibrato", check_vibrato),
    ("slides", check_slides),
    ("release", check_release),
    ("instrument_switching", check_instrument_switching),
    ("channel_silent", check_channel_silent),
    ("loop", check_loop),
    ("phrase_reuse", check_phrase_reuse),
    ("tempo", check_tempo),
    # Added at HMP-2 section 12: behaviour beyond the first representative
    # attack. Each looks at a part of a note the earlier checks do not.
    ("envelope_loop", check_envelope_loop),
    ("retrigger", check_retrigger),
    ("pitch_envelope", check_pitch_envelope),
    ("duty_transitions", check_duty_transitions),
)

# Behaviour this module deliberately does NOT claim to verify, with the reason.
# HMP-2 section 12 requires that behaviour which cannot be observed through APU
# register traffic alone be reported explicitly rather than implied to be
# covered.
UNOBSERVABLE = {
    "triangle_volume_shape":
        "The triangle has no volume control. The runtime writes the volume "
        "envelope's value into $4008, the linear counter load register, with "
        "the halt bit set, so only zero against nonzero is audible and the "
        "shape of a triangle volume envelope cannot be observed or heard. "
        "nmt/instrument.py refuses any triangle volume envelope that is not a "
        "gate, which turns this blind spot into a compile-time error.",
    "noise_pitch_envelope":
        "The runtime's noise path never consults the pitch envelope, so a "
        "pitch envelope on a noise instrument has no effect to observe. "
        "nmt/instrument.py refuses to define one.",
    "noise_duty_as_timbre":
        "On the noise channel the duty envelope selects the MODE bit only, and "
        "the mode bit changes the shift register's tap rather than any "
        "register this oracle can read back. Mode is verified by reading bit 7 "
        "of $400E, not by hearing the difference.",
    "same_pitch_reattack_with_flat_envelopes":
        "Re-attacking the SAME pitch with an instrument whose envelopes are "
        "all constant changes no APU register at all, so the second attack is "
        "indistinguishable from the first being held. Counted in "
        "Trace.unobservable_onsets rather than passed or failed.",
    "analogue_output":
        "The verification emulator models registers and timing, not the APU's "
        "analogue mixer. Nothing here is evidence about how the hardware "
        "sounds; that gap is assigned to HMP-5.",
    "smooth_vibrato_pitch":
        "With smooth vibrato enabled the runtime moves the pulse period "
        "through the sweep unit and never writes $4003, so the register "
        "shadow goes stale and the pitch is unobservable. It is disabled "
        "throughout this project, which is why these checks can read pitch at "
        "all.",
}


def run_all(score, trace, channels=None):
    """Run every check on every channel. Returns {check: assertions_made}."""
    out = {}
    for name, fn in ALL_CHECKS:
        total = 0
        for chan in (channels or ir.CHANNELS):
            total += fn(score, trace, chan)
        out[name] = total
    return out
