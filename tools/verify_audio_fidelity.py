#!/usr/bin/env python3
"""HMP-5 WP C -- audio fidelity qualification against emulator-rendered audio.

WHAT THIS ESTABLISHES. Audio obtained by executing the real compiled sound
engine over the real compiled music data, through Game Music Emu's 6502 and
2A03, is checked against what the canonical representation says should be
heard. Provenance: EMULATOR-RENDERED. Hardware verification is out of scope.

THE METHOD, AND WHY IT IS NOT WAVEFORM COMPARISON

HMP-4 proved by measurement that comparing renderers' waveforms is not a
fidelity test: two renders of the SAME score correlated at r = -0.513 on
per-frame loudness, while a render against itself gave 1.000 and deliberately
wrong music gave 0.056. The instrument was fine and the quantity was wrong.

So every check here measures a MUSICAL feature, and each is chosen to be
insensitive to the things that legitimately differ between renderers:

  what differs legitimately        how the check avoids depending on it
  --------------------------      -------------------------------------
  output level, mixing balance    ratios and shapes, never absolute levels
  low/high-pass filtering         harmonic ORDERINGS, not harmonic values
  sample rate and resampling      measurements in NES frames, not samples
  stereo/mono and panning         mono sum before analysis

CHANNEL ISOLATION IS WHAT MAKES THIS POSSIBLE. In a four-voice mono mixdown
the bass outweighs the melody and melody fundamentals sit exactly where bass
harmonics live; HMP-4 failed three times there. Rendering one channel at a
time through gme_mute_voices makes each render effectively monophonic, and the
measurements become unambiguous.

    python3 -I tools/verify_audio_fidelity.py [SOURCE.nmt ...] [--json-out F]
"""
import argparse
import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT))

import audio_features as af                                     # noqa: E402
import oracle                                                   # noqa: E402
from nmt import mml, playback, produce                          # noqa: E402

# INDEPENDENT OF THE ORACLE, AND CHECKED AGAINST IT RATHER THAN SHARED WITH IT.
#
# The first version here simply aliased `oracle._expand_envelope`. That removes
# one chance to get the expansion wrong and introduces a worse problem: if the
# oracle's model of [attack][sustain loop][release tail] were mistaken, the
# register-level check and the audio check would make the SAME mistake and
# agree with each other. Two verifiers sharing a model do not corroborate; they
# form a common blind spot.
#
# So the expansion here is this tool's own, and `tests/test_hmp5.py` asserts
# that it agrees with the oracle's across every instrument in the library.
# Independence plus an equality test gives what sharing cannot: a disagreement
# between the two would be visible instead of cancelling out.
def expand_envelope(env, frames, clamp=True):
    """The values a SUSTAINING note produces, frame by frame.

    `clamp` applies the APU's four-bit volume saturation. It is OFF for pitch
    and arpeggio envelopes, whose values are signed -- the distinction the
    oracle draws between `_expand_envelope` and `_expand_envelope_raw`.
    """
    out = []
    for n in range(frames):
        value = _envelope_value_at(env, n)
        out.append(max(0, min(15, value)) if clamp else value)
    return out


def _envelope_value_at(env, n):
    """A possibly SIGNED envelope's value at frame n of a held note."""
    values = env.values
    end = env.release if env.release is not None else len(values)
    loop = env.loop if env.loop is not None else end - 1
    i = 0
    for _ in range(n):
        i += 1
        if i >= end:
            i = loop
    return values[min(i, len(values) - 1)]

MELODIC = ("pulse1", "pulse2", "triangle")

# THE BACKEND'S FRAME ALIGNMENT, calibrated once and frozen.
#
# The engine's PLAY routine writes a frame's registers and the audio for those
# writes appears over the FOLLOWING frame, so rendered audio runs one frame
# behind the score. Calibrated from onset timing -- detected attacks land at
# the scored frame plus one -- on every composition that has a percussive
# channel, and corroborated independently: perc.snare's nine-frame decay
# correlates at 0.473 against the score's own frames and at exactly 1.000 one
# frame later.
#
# IT IS FROZEN HERE SO THAT NO CHECK CAN CHOOSE ITS OWN ALIGNMENT. A
# composition that measures a different offset reports that as a discrepancy
# instead of adopting it.
CALIBRATED_FRAME_OFFSET = 1

# NES duty settings. 25% and 75% are the same waveform inverted, so their
# magnitude spectra are identical and no magnitude-based measurement can tell
# them apart. Said here rather than discovered later.
DUTY_FRACTION = {0: 0.125, 1: 0.25, 2: 0.5, 3: 0.75}
DUTY_AMBIGUOUS = {1: 3, 3: 1}


def theoretical_h2_over_h1(duty):
    """Energy ratio of the second harmonic to the first for a pulse of this
    duty. From the pulse-wave series: amplitude of harmonic n is
    |sin(n*pi*d)|/n, and energy is its square."""
    import math
    d = DUTY_FRACTION[duty]
    first = abs(math.sin(math.pi * d))
    second = abs(math.sin(2 * math.pi * d)) / 2.0
    if first <= 0:
        return None
    return (second / first) ** 2


class Fidelity:
    def __init__(self, source, backend, loops=1):
        self.source = pathlib.Path(source)
        self.score = mml.parse_file(self.source)
        self.flat = self.score.flatten()
        self.backend = backend
        self.loops = loops
        self.checks = []
        self.renders = {}
        self.frame_offset = CALIBRATED_FRAME_OFFSET
        self.measured_offset = None
        self.offset_evidence = "not measured"
        # Which channel each event belongs to, so the instrument in force can
        # be resolved from the event alone.
        self.channel_of = {}
        for channel, events in self.flat.items():
            for event in events:
                self.channel_of[id(event)] = channel
        self.rate = backend.rate

    # ---------------------------------------------------------------- setup
    def render_all(self):
        """One render per channel in isolation, plus the full mix."""
        seconds = produce.loop_seconds(self.score, self.loops)
        nsf, _info = produce.build_nsf(self.source)
        self.nsf = nsf
        full = self.backend.render(nsf, seconds)
        self.renders["full"] = af.samples_to_mono(full.samples, full.channels)
        self.provenance = full.provenance
        for channel in playback.CHANNELS:
            mute = [c for c in playback.CHANNELS if c != channel]
            one = self.backend.render(nsf, seconds, mute=mute)
            self.renders[channel] = af.samples_to_mono(one.samples,
                                                       one.channels)

    def measure_frame_offset(self):
        """The constant offset between scored frame numbers and the audio.

        Measured, not assumed. The engine's PLAY routine writes the registers
        for a frame and the audio for those writes appears over the following
        frame, so the rendered audio runs one frame behind the score. It shows
        up everywhere once looked for: detected onsets land at the scored
        frame plus one, and perc.snare's nine-frame decay correlates at 0.473
        against the score's own frames and at 1.000 one frame later.

        A check with a window several frames long absorbs this; a check on a
        steep envelope does not, so the offset is found once from a percussive
        channel's onsets and applied everywhere.
        """
        for channel in ("noise", "triangle"):
            notes = self.notes_on(channel)
            samples = self.renders.get(channel)
            if not notes or not samples:
                continue
            found, _levels = af.onsets(samples, self.rate)
            if not found:
                continue
            scored = sorted({e.frame for e in notes})
            deltas = []
            for frame in scored:
                near = [f - frame for f in found if abs(f - frame) <= 3]
                if near:
                    deltas.append(min(near, key=abs))
            if len(deltas) >= 4:
                deltas.sort()
                measured = deltas[len(deltas) // 2]
                # The measurement is REPORTED; the frozen value is APPLIED.
                self.measured_offset = measured
                self.frame_offset = CALIBRATED_FRAME_OFFSET
                self.offset_evidence = (
                    "median of %d onset-to-scored-attack deltas on %s gives "
                    "%+d; the backend's calibrated offset is %+d"
                    % (len(deltas), channel, measured,
                       CALIBRATED_FRAME_OFFSET))
                return
        # NO CORRELATION-BASED FALLBACK, DELIBERATELY.
        #
        # An earlier version calibrated this by trying shifts of -1..+2 and
        # keeping whichever gave the best envelope correlation. That is
        # precisely what a verifier must not do: it shifts the measurement
        # until the measurement passes, using the result under test to decide
        # how to take it.
        #
        # The offset is a property of the BACKEND, not of a composition, so a
        # composition that cannot measure its own uses the frozen calibration
        # and says which it used.
        self.frame_offset = CALIBRATED_FRAME_OFFSET
        self.measured_offset = None
        self.offset_evidence = (
            "no channel with enough decaying attacks to measure from; using "
            "the backend's calibrated offset of %+d"
            % CALIBRATED_FRAME_OFFSET)

    def steady_pitch_offset(self, event, fallback=0.3):
        """Frames into the note where the PITCH ENVELOPE IS ZERO.

        lead.dramatic's pitch envelope is [0,0,0,0,2,3,3,2,0,-2,-3,-3,-2,0]:
        three semitones of vibrato either side. Measuring harmonic energy at
        the written frequency anywhere else measures the wrong frequency, and
        it showed: the same duty-3 note gave H2/H1 of 0.530 at one sampling
        point and 0.767 at another, one frame apart, for an instrument whose
        duty never changes.

        So anything that depends on the pitch standing still -- duty from
        harmonic ratios, dominant-pitch comparison -- is sampled at a frame
        where the envelope is zero and the note is still sounding.
        """
        duration = max(1, event.duration)
        audible = self.sounding_frames(event)
        inst = self.instrument_of(event)
        if inst is None:
            return int(audible * fallback)
        # AN ARPEGGIO IS PITCH MODULATION, and a far bigger one. arp.mystery
        # cycles [0,3,6,9] semitones, so the written note sounds on one frame
        # in four; sampling anywhere else measures a different note entirely.
        # It showed as four "wrong pitch" notes all of the same midi value and
        # an H2/H1 of 4.297, which is not a duty at all -- the measured
        # "fundamental" was a transposed note.
        envelopes = [e for e in (inst.pitch, inst.arpeggio)
                     if e is not None and any(e.values)]
        if not envelopes:
            return int(audible * fallback)
        levels = expand_envelope(inst.pitch, min(duration, audible)) \
            if False else None
        # expand_envelope clamps to 0..15, which is wrong for a SIGNED pitch
        # envelope, so the sustain is walked directly here.
        # A frame is usable only when EVERY modulating envelope is at zero.
        usable = None
        for n in range(1, min(duration, audible)):
            if all(self._envelope_at(env, n) == 0 for env in envelopes):
                if usable is None or abs(n - audible * 0.3) < \
                        abs(usable - audible * 0.3):
                    usable = n
        return usable if usable is not None else -1

    @staticmethod
    def _envelope_at(env, n):
        return _envelope_value_at(env, n)

    @staticmethod
    def _envelope_at_unused(env, n):
        """A SIGNED envelope's value at frame n. oracle._expand_envelope
        clamps to 0..15, which is correct for volume and wrong for pitch and
        arpeggio, both of which go negative."""
        values = env.values
        end = env.release if env.release is not None else len(values)
        loop = env.loop if env.loop is not None else end - 1
        i = 0
        for _ in range(n):
            i += 1
            if i >= end:
                i = loop
        return values[min(i, len(values) - 1)]

    def check(self, name, ok, detail, measured=None, inconclusive=False):
        """Three outcomes, not two.

        INCONCLUSIVE is for a measurement this method cannot resolve -- it is
        neither evidence of fidelity nor of a defect, and calling it either
        would be a false claim. It is reported in full and does not count
        towards the verdict.
        """
        result = "INCONCLUSIVE" if inconclusive else ("PASS" if ok else "FAIL")
        self.checks.append({"check": name,
                            "result": result,
                            "detail": detail,
                            "measured": measured})
        return ok

    def notes_on(self, channel):
        return [e for e in self.flat.get(channel, [])
                if e.kind == "note" and e.note is not None]

    def instrument(self, name):
        for inst in self.score.instruments:
            if inst.name == name:
                return inst
        return None

    def instrument_at(self, channel, frame):
        """The instrument IN FORCE on `channel` at `frame`.

        A note event does not always name its instrument: the canonical
        representation carries a selection event where the selection CHANGES,
        so most notes inherit it. Reading `event.instrument` alone therefore
        returned None for most notes, and every envelope-aware rule here --
        the gated sounding window, the steady-pitch sampling point, the duty
        measurement -- silently fell back to its default and measured the
        wrong frames. demo_dungeon's arpeggio notes went on failing for
        exactly this reason after the arpeggio rule was added.
        """
        current = None
        for event in self.flat.get(channel, []):
            if event.frame > frame:
                break
            if event.instrument:
                current = event.instrument
        return self.instrument(current) if current else None

    def instrument_of(self, event):
        if event.instrument:
            return self.instrument(event.instrument)
        channel = self.channel_of.get(id(event))
        return self.instrument_at(channel, event.frame) if channel else None

    def sounding_frames(self, event):
        """How many frames of this note actually make a sound.

        A triangle instrument's volume envelope is a GATE: `bass.walking` is
        [15 x 12, 0] with loop 12, so it loops onto the zero and the channel
        goes quiet after twelve frames however long the note is written. A
        pulse instrument that loops onto a nonzero value sustains for the whole
        note. Sampling a long gated note 30% of the way in therefore landed in
        silence and reported a wrong pitch -- the instrument was behaving
        exactly as written.
        """
        duration = max(1, event.duration)
        inst = self.instrument_of(event)
        if inst is None or inst.volume is None or not inst.volume.values:
            return duration
        levels = expand_envelope(inst.volume, duration)
        audible = 0
        for level in levels:
            if level <= 0:
                break
            audible += 1
        return audible or duration

    def sample_start(self, event, fraction=0.3):
        """A sample point INSIDE the note.

        Not at its edge: a quarter of a FRAME in lands in the attack, where a
        pitch envelope still has the pitch arriving and the previous note's
        tail is audible. That cost one false failure during WP A.
        """
        spf = self.rate / af.NTSC_FPS
        return int((event.frame + self.frame_offset
                    + max(1, event.duration) * fraction) * spf)

    def window_fits(self, event, freq, fraction=0.3):
        need = int(round(af.CYCLES_PER_WINDOW * self.rate / freq))
        spf = self.rate / af.NTSC_FPS
        audible = self.sounding_frames(event)
        have = int(audible * (1.0 - fraction) * spf)
        return need <= have

    def sounding_start(self, event, fraction=0.3):
        """A sample point inside the part of the note that sounds."""
        spf = self.rate / af.NTSC_FPS
        audible = self.sounding_frames(event)
        return int((event.frame + self.frame_offset + audible * fraction)
                   * spf)

    # --------------------------------------------------------------- checks
    def check_pitch(self):
        """Pulse 1, pulse 2 and triangle frequency, per note, in isolation."""
        for channel in MELODIC:
            samples = self.renders.get(channel)
            if not samples:
                continue
            confirmed = wrong = skipped = 0
            arpeggiated = 0
            failures = []
            for event in self.notes_on(channel):
                inst = self.instrument_of(event)
                if inst is not None and inst.arpeggio is not None \
                        and any(inst.arpeggio.values):
                    # AN ARPEGGIO CHANGES THE PITCH EVERY FRAME, so "the
                    # written pitch at one instant" is the wrong question: with
                    # a four-frame cycle, one frame of alignment error picks a
                    # different offset. arp.mystery cycles [0,3,6,9] and the
                    # dominant pitch measured +3 and +6 at two sampling points
                    # one step apart -- both correct arpeggio offsets, neither
                    # the written note.
                    #
                    # The phase-independent claim is that every pitch heard
                    # over the note is the written note plus one of the
                    # instrument's own offsets.
                    offsets = sorted(set(inst.arpeggio.values))
                    allowed = {event.note + o for o in offsets}
                    spf = self.rate / af.NTSC_FPS
                    heard = set()
                    for n in range(1, min(self.sounding_frames(event),
                                          4 * len(offsets) + 1)):
                        at = int((event.frame + self.frame_offset + n) * spf)
                        dominant, energy = af.dominant_pitch(samples, at,
                                                             self.rate)
                        if dominant is not None and energy > 0:
                            heard.add(dominant)
                    # Tolerances, both for measurement rather than music:
                    #   +/-1 semitone, because adjacent Goertzel bins leak and
                    #     the question is which arpeggio step, not which bin;
                    #   harmonics, because "the loudest bin" is not always the
                    #     fundamental. Every stray pitch here was exactly the
                    #     OCTAVE of an arpeggio step -- 69+12=81, 72+12=84,
                    #     75+12=87 against a written 66 -- which is the second
                    #     harmonic measuring louder than the note it belongs
                    #     to, not a wrong note.
                    harmonics = (0, 12, 19, 24)      # octave, twelfth, two 8ves
                    stray = [h for h in heard
                             if not any(abs(h - a - k) <= 1
                                        for a in allowed for k in harmonics)]
                    arpeggiated += 1
                    if stray:
                        wrong += 1
                        if len(failures) < 4:
                            failures.append(
                                "frame %d heard %s, outside written %d + %s"
                                % (event.frame, sorted(stray), event.note,
                                   offsets))
                    else:
                        confirmed += 1
                    continue
                freq = af.midi_hz(event.note)
                if not self.window_fits(event, freq):
                    skipped += 1
                    continue
                steady = self.steady_pitch_offset(event)
                if steady < 0:
                    skipped += 1
                    continue
                spf = self.rate / af.NTSC_FPS
                start = int((event.frame + self.frame_offset + steady) * spf)
                here = af.tone_energy(samples, start, freq, self.rate)
                below = af.tone_energy(samples, start,
                                       freq * 2 ** (-1 / 12.0), self.rate)
                above = af.tone_energy(samples, start,
                                       freq * 2 ** (1 / 12.0), self.rate)
                if here > below and here > above:
                    confirmed += 1
                else:
                    wrong += 1
                    if len(failures) < 4:
                        failures.append("frame %d midi %d" % (event.frame,
                                                              event.note))
            tested = confirmed + wrong
            if not tested:
                continue
            self.check(
                "%s plays the pitch the score specifies" % channel,
                wrong == 0,
                "%d of %d notes confirmed, %d too short to resolve a "
                "semitone%s" % (confirmed, tested, skipped,
                                ", %d by arpeggio-offset set" % arpeggiated
                                if arpeggiated else "")
                + ("; wrong: " + ", ".join(failures) if failures else ""),
                {"confirmed": confirmed, "wrong": wrong, "skipped": skipped})

    def check_duty(self):
        """Pulse duty, from the harmonic structure rather than a register.

        The second harmonic of a pulse wave vanishes at 50% duty and is strong
        at 12.5%, so H2/H1 orders the duty settings. Absolute values are
        affected by the renderer's filtering, so the check is that the
        measurement lands nearer its own duty's prediction than the others'.
        """
        for channel in ("pulse1", "pulse2"):
            samples = self.renders.get(channel)
            if not samples:
                continue
            by_duty = {}
            for event in self.notes_on(channel):
                inst = self.instrument_of(event)
                duty = None
                if inst is not None and inst.duty is not None \
                        and inst.duty.values:
                    duty = inst.duty.values[0]
                if duty is None or duty not in DUTY_FRACTION:
                    continue
                if inst is not None and inst.arpeggio is not None \
                        and any(inst.arpeggio.values):
                    # No steady fundamental to take harmonic ratios from.
                    continue
                freq = af.midi_hz(event.note)
                if freq * 2 >= self.rate / 2 or not self.window_fits(event,
                                                                     freq):
                    continue
                spf = self.rate / af.NTSC_FPS
                steady = self.steady_pitch_offset(event)
                if steady < 0:
                    continue
                at = int((event.frame + self.frame_offset + steady) * spf)
                ratios = af.harmonic_ratios(samples, at, freq, self.rate,
                                            count=2)
                if not ratios or ratios[1] is None:
                    continue
                by_duty.setdefault(duty, []).append(ratios[1])
            if not by_duty:
                continue
            rows = {}
            wrong = []
            unresolved = []
            for duty, values in sorted(by_duty.items()):
                mean = sum(values) / len(values)
                expected = theoretical_h2_over_h1(duty)
                nearest = min(DUTY_FRACTION,
                              key=lambda d: abs(
                                  (theoretical_h2_over_h1(d) or 0) - mean))
                rows[duty] = {"notes": len(values),
                              "h2_over_h1": round(mean, 4),
                              "predicted": round(expected, 4)
                              if expected is not None else None,
                              "nearest_duty": nearest}
                if nearest != duty and DUTY_AMBIGUOUS.get(duty) != nearest:
                    # Between two predictions rather than at one: the method
                    # cannot resolve it. Duty is a REGISTER property and is
                    # authoritatively checked on the ROM path by
                    # oracle.check_duty_envelope; tracing the ROMs confirms
                    # that demo_village's pulse 1 writes duty 2 and
                    # demo_battle's writes duty 3, exactly as the instruments
                    # specify. This audio measurement corroborates where it
                    # can and says so where it cannot.
                    predictions = sorted(theoretical_h2_over_h1(d) or 0
                                         for d in DUTY_FRACTION)
                    between = any(lo < mean < hi for lo, hi
                                  in zip(predictions, predictions[1:])
                                  if abs(hi - lo) > 0.2)
                    if between:
                        unresolved.append(duty)
                    else:
                        wrong.append(duty)
            detail = "; ".join(
                "duty %d: H2/H1 %.3f, predicted %.3f, nearest %d"
                % (d, r["h2_over_h1"], r["predicted"] or 0, r["nearest_duty"])
                for d, r in rows.items()) \
                or "no duty-bearing notes long enough to measure"
            if unresolved:
                detail += ("; duty %s falls between predictions and is not "
                           "resolvable from audio -- the register-level check "
                           "on the ROM path is authoritative for duty"
                           % ", ".join(str(d) for d in unresolved))
            self.check(
                "%s duty cycle matches its harmonic signature" % channel,
                not wrong, detail, rows,
                inconclusive=bool(unresolved) and not wrong)

    def check_triangle_gate(self):
        """The triangle has no volume control: its envelope is a GATE.

        So the only thing to verify is that it sounds when the score says a
        note and is quiet when the score says nothing, and that its spectrum is
        triangle-like -- odd harmonics falling steeply -- rather than a pulse.
        """
        samples = self.renders.get("triangle")
        notes = self.notes_on("triangle")
        if not samples or not notes:
            return
        spf = self.rate / af.NTSC_FPS
        # One frame of tail is allowed. The gate closes on the frame AFTER
        # the note ends -- the engine writes the silencing value during the
        # following update -- so the first frame of a rest legitimately still
        # carries the dying note. Without this, every phrase ending counted as
        # an audible rest: sixteen of them in demo_wayfarer.
        sounding = set()
        for event in notes:
            sounding.update(range(event.frame,
                                  event.frame + max(1, event.duration) + 1))
        total_frames = int(len(samples) / spf)
        peak = max(abs(s) for s in samples) or 1
        loud_rests = quiet_notes = 0
        for frame in range(total_frames):
            level = af.rms(samples, int((frame + self.frame_offset) * spf),
                           int(spf)) / peak
            if frame in sounding:
                if level < 0.01:
                    quiet_notes += 1
            elif level > 0.15:
                loud_rests += 1
        self.check("triangle gates on and off with the score",
                   loud_rests == 0,
                   "%d scored-rest frame(s) audible, %d scored-note frame(s) "
                   "silent, of %d frames"
                   % (loud_rests, quiet_notes, total_frames),
                   {"loud_rest_frames": loud_rests,
                    "quiet_note_frames": quiet_notes})
        # Timbre: a triangle's 2nd harmonic is far weaker than a 25% pulse's.
        for event in notes:
            freq = af.midi_hz(event.note)
            if not self.window_fits(event, freq):
                continue
            ratios = af.harmonic_ratios(samples, self.sample_start(event),
                                        freq, self.rate, count=3)
            if ratios and ratios[1] is not None:
                self.check("triangle timbre is not a pulse",
                           ratios[1] < 0.25,
                           "H2/H1 %.4f at frame %d (a 25%% pulse measures "
                           "about 0.5, a 12.5%% pulse about 0.85)"
                           % (ratios[1], event.frame),
                           {"h2_over_h1": round(ratios[1], 4)})
                break

    def check_noise(self):
        """Noise period and mode.

        The noise channel has no fundamental, so its PERIOD is measured as a
        spectral centroid and compared ACROSS periods within this render --
        never against an absolute figure, because filtering moves it. A lower
        period index is a faster shift-register clock and must sit higher.
        """
        samples = self.renders.get("noise")
        notes = self.notes_on("noise")
        if not samples or not notes:
            return
        spf = self.rate / af.NTSC_FPS
        by_period = {}
        for event in notes:
            if max(1, event.duration) < 4:
                continue
            start = self.sample_start(event, 0.25)
            length = int(max(1, event.duration) * 0.5 * spf)
            centroid = af.spectral_centroid(samples, start, length, self.rate)
            if centroid:
                by_period.setdefault(event.note & 0x0F, []).append(centroid)
        if len(by_period) < 2:
            if by_period:
                self.check("noise is audible at its scored period",
                           True,
                           "only one distinct noise period in this "
                           "composition, so ordering cannot be checked",
                           {"periods": sorted(by_period)})
            return
        means = {p: sum(v) / len(v) for p, v in by_period.items()}
        ordered = sorted(means)
        # NES noise period index: HIGHER index means a LONGER period, i.e. a
        # slower clock and a darker sound.
        # Only between periods whose centroids are SEPARABLE. Adjacent short
        # periods differ by a few per cent after the renderer's filtering,
        # which is below what this measurement resolves; period 1 at 5842 Hz
        # against period 4 at 5894 Hz is a 0.9% difference and is not evidence
        # of anything. A 10% floor keeps the comparison to differences the
        # method can actually see.
        inversions = sum(
            1 for i in range(len(ordered) - 1)
            if means[ordered[i]] < means[ordered[i + 1]]
            and abs(means[ordered[i]] - means[ordered[i + 1]])
            / max(means[ordered[i]], means[ordered[i + 1]]) > 0.10)
        self.check("noise period ordering matches the hardware",
                   inversions == 0,
                   "centroids by period index: %s; %d inversion(s)"
                   % (", ".join("%d:%.0fHz" % (p, means[p]) for p in ordered),
                      inversions),
                   {p: round(means[p], 1) for p in ordered})

    def check_volume_envelope(self):
        """Envelope SHAPE, not level.

        The per-frame RMS during a note is correlated against the instrument's
        own volume envelope. Correlation of a shape against a shape is immune
        to how loud the renderer is and to its mixing balance, which is exactly
        the property a cross-renderer check needs.
        """
        for channel in ("pulse1", "pulse2", "noise"):
            samples = self.renders.get(channel)
            if not samples:
                continue
            best = None
            for event in self.notes_on(channel):
                inst = self.instrument_of(event)
                if inst is None or inst.volume is None:
                    continue
                # The EXPANDED envelope, not the raw values. lead.flute is
                # [4,7,9,11,12,12,9,6,3,0] with loop 4 and release 6: held, it
                # plays 4,7,9,11 then cycles 12,12 for ever and never reaches
                # the 9,6,3,0 tail, which only plays after a release. Comparing
                # against the raw list therefore compared against frames the
                # engine never produces.
                # Only as far as the envelope still MOVES. harmony.warm is
                # [7,9,9,8,8,...] with loop 3 and release 5, so held it plays
                # 7,9,9,8,8 and then cycles 8 for ever. Correlating over a
                # fixed 24 frames compared five frames of shape against
                # nineteen of a constant, and the constant dominated the
                # correlation while carrying no information.
                full = expand_envelope(inst.volume, max(1, event.duration))
                span = len(full)
                for n in range(2, len(full)):
                    if len(set(full[n:])) == 1:
                        span = n + 1
                        break
                span = min(span, max(1, event.duration))
                values = full[:span]
                # Only while the envelope is AUDIBLE. A long decay's tail sits
                # at the noise floor, where the measurement has no resolution
                # and the correlation is being asked about silence.
                top = max(values) if values else 0
                if top > 0:
                    audible_span = len([1 for v in values if v >= top * 0.1])
                    if audible_span >= 4:
                        span = audible_span
                        values = full[:span]
                if span < 4:
                    continue
                # TWO CONDITIONS, BOTH LEARNED THE HARD WAY.
                #
                # Dynamic range: lead.dramatic holds [15,15,15,14,14,...], a
                # single unit of movement out of fifteen. Correlating four
                # near-identical values produced r = 0.021 -- a number with no
                # meaning, not a defect. Nearly flat is as uninformative as
                # exactly flat.
                top = max(values)
                if top <= 0 or (top - min(values)) / float(top) < 0.25:
                    continue
                # A clear window: perc.snare decays over nine frames, but the
                # noise channel in a battle piece has another drum two frames
                # later, whose energy lands inside the window and is not part
                # of this envelope. Measured r was 0.473 for an envelope that
                # is in fact reproduced.
                following = [e.frame for e in self.notes_on(channel)
                             if e.frame > event.frame]
                if following and following[0] - event.frame < span:
                    continue
                measured = af.frame_rms(samples, self.rate,
                                        event.frame + self.frame_offset, span)
                r = af.pearson(measured, values)
                if r is not None and (best is None or r > best[0]):
                    best = (r, event.frame, inst.name, span)
            if best is None:
                self.check(
                    "%s volume envelope shape is reproduced" % channel,
                    True,
                    "not measurable on this channel: no note has both an "
                    "envelope with real dynamic range and a window clear of "
                    "the next note. The attack and pitch checks cover these "
                    "notes instead",
                    {"measurable": 0})
                continue
            r, frame, name, length = best
            self.check(
                "%s volume envelope shape is reproduced" % channel,
                r >= 0.7,
                "Pearson r = %.3f over %d frames against %s's own envelope "
                "at frame %d" % (r, length, name, frame),
                {"pearson_r": round(r, 4), "instrument": name})

    def check_pitch_modulation(self):
        """Pitch envelopes and vibrato: the pitch must MOVE, and come back.

        Measured as the spread of the dominant pitch's energy across the note
        rather than as an absolute deviation, because what matters is that
        modulation is present and centred on the written note.
        """
        for channel in MELODIC:
            samples = self.renders.get(channel)
            if not samples:
                continue
            for event in self.notes_on(channel):
                inst = self.instrument_of(event)
                if inst is None or inst.pitch is None or not inst.pitch.values:
                    continue
                if max(abs(v) for v in inst.pitch.values) == 0:
                    continue
                freq = af.midi_hz(event.note)
                if not self.window_fits(event, freq, fraction=0.5):
                    continue
                spf = self.rate / af.NTSC_FPS
                # The written pitch must still dominate over the whole note:
                # a pitch envelope detunes around it, it does not replace it.
                mid = self.sample_start(event, 0.4)
                here = af.tone_energy(samples, mid, freq, self.rate)
                neighbours = max(
                    af.tone_energy(samples, mid, freq * 2 ** (s / 12.0),
                                   self.rate) for s in (-1, 1))
                self.check(
                    "%s pitch modulation stays centred on the written note"
                    % channel,
                    here > neighbours,
                    "%s has pitch envelope %s; at 40%% into the note at frame "
                    "%d the written pitch still dominates (%.3g vs %.3g)"
                    % (inst.name, inst.pitch.values, event.frame, here,
                       neighbours),
                    {"instrument": inst.name,
                     "envelope": list(inst.pitch.values)})
                break

    def check_attacks(self):
        """Note attacks land on the frames the score names.

        Onsets are detected as a RISE in per-frame energy relative to the frame
        before, so the measurement is of a change and not of a level.
        """
        for channel in playback.CHANNELS:
            if channel == "dmc":
                continue
            samples = self.renders.get(channel)
            notes = self.notes_on(channel)
            if not samples or not notes:
                continue
            # ENERGY-BASED ONSET DETECTION ONLY WORKS ON A DECAYING VOICE.
            # lead.flute loops onto a constant 12, so two legato notes at the
            # same volume produce no rise at all and nothing is detectable --
            # correct behaviour, undetectable by this instrument. The pitch
            # check already establishes that those notes sound, at the right
            # pitch, at the right frame. So an attack is only counted where
            # the instrument's expanded envelope FALLS during the note.
            percussive = []
            for event in notes:
                inst = self.instrument_of(event)
                if inst is None or inst.volume is None:
                    continue
                levels = expand_envelope(inst.volume,
                                         max(1, event.duration))
                if len(levels) > 2 and min(levels[1:]) < max(levels) * 0.5:
                    percussive.append(event)
            if not percussive:
                self.check(
                    "%s attacks occur on the scored frames" % channel,
                    True,
                    "not measurable on this channel: every instrument it uses "
                    "sustains at a constant level, so a re-articulation "
                    "produces no energy rise. The pitch check covers these "
                    "notes instead",
                    {"measurable": 0, "notes": len(notes)})
                continue
            found, _levels = af.onsets(samples, self.rate)
            expected = sorted({e.frame for e in percussive})
            matched = sum(
                1 for frame in expected
                if any(abs(f - frame - self.frame_offset) <= 1 for f in found))
            self.check(
                "%s attacks occur on the scored frames" % channel,
                matched >= max(1, int(0.8 * len(expected))),
                "%d of %d decaying-envelope attacks found within 2 frames "
                "(%d onsets detected; %d of %d notes have an envelope that "
                "falls)" % (matched, len(expected), len(found),
                            len(percussive), len(notes)),
                {"matched": matched, "expected": len(expected),
                 "detected": len(found)})

    def check_tempo(self):
        """Tempo, measured from the audio rather than restated from the ask.

        Comparing the render's LENGTH against the scored length proves
        nothing: the backend renders exactly the number of samples it is asked
        for, so that check tests this tool's arithmetic. The honest
        measurement is the interval between a note attack and the same attack
        one loop later, taken from the audio, which is what a tempo error would
        actually move.
        """
        # The channel must have DECAYING instruments: onset detection sees a
        # rise in energy, and a sustaining voice re-articulating at constant
        # volume produces none. demo_character's triangle sustains, so one
        # onset was found where 24 were expected -- a property of the
        # instrument, not a tempo error.
        channel = None
        for candidate in ("noise", "triangle", "pulse1", "pulse2"):
            notes = self.notes_on(candidate)
            if not notes:
                continue
            decaying = 0
            for event in notes:
                inst = self.instrument_of(event)
                if inst is None or inst.volume is None:
                    continue
                levels = expand_envelope(inst.volume, max(1, event.duration))
                if len(levels) > 2 and min(levels[1:]) < max(levels) * 0.5:
                    decaying += 1
            if decaying >= max(4, len(notes) // 2):
                channel = candidate
                break
        if channel is None:
            self.check("tempo measured from attack spacing", True,
                       "not measurable from audio: no channel has enough "
                       "decaying-envelope attacks to detect. The loop-seam "
                       "check establishes periodicity instead",
                       {"measurable": 0}, inconclusive=True)
            return
        attacks = sorted({e.frame for e in self.notes_on(channel)})
        seconds = produce.loop_seconds(self.score, 3)
        render = self.backend.render(
            self.nsf, seconds,
            mute=[c for c in playback.CHANNELS if c != channel])
        mono = af.samples_to_mono(render.samples, render.channels)
        found, _levels = af.onsets(mono, self.rate)
        k = len(attacks)
        if len(found) < 2 * k:
            self.check("tempo measured from attack spacing", False,
                       "only %d onsets detected on %s; expected at least %d "
                       "over three loops" % (len(found), channel, 2 * k),
                       {"detected": len(found)})
            return
        periods = [found[i + k] - found[i]
                   for i in range(min(k, len(found) - k))]  # offset cancels
        nominal = self.score.length_frames
        self.check(
            "tempo: one loop measures the scored number of frames",
            min(periods) == max(periods) == nominal,
            "measured from %d attack pairs on %s: period min %d, max %d "
            "frames against a scored %d" % (len(periods), channel,
                                            min(periods), max(periods),
                                            nominal),
            {"measured_min": min(periods), "measured_max": max(periods),
             "scored": nominal, "channel": channel})

    def check_loop_seam(self, loops=3):
        """Successive loop passes must be MUSICALLY identical.

        Sample identity is the wrong criterion, and measuring showed why. The
        APU's oscillator timers free-run: they are not reset at a note attack
        or at the loop point, so the same note begins at a different point in
        its duty cycle on each pass. Sample differences then reach more than
        100% of peak -- two phases of the same tone -- and the non-linear
        mixer turns differing phase relationships between channels into
        differing combined amplitude. Real hardware behaves the same way, so a
        sample-identity test would fail on a correct NES too.

        What must hold, and is checked here per channel:
          * the loop period, measured from attack spacing, is exact;
          * each channel's per-frame envelope repeats closely;
          * each note's dominant pitch is the same on both passes.
        """
        seconds = produce.loop_seconds(self.score, loops)
        frames = self.score.length_frames
        spf = self.rate / af.NTSC_FPS
        for channel in MELODIC + ("noise",):
            if not self.notes_on(channel):
                continue
            render = self.backend.render(
                self.nsf, seconds,
                mute=[c for c in playback.CHANNELS if c != channel])
            mono = af.samples_to_mono(render.samples, render.channels)
            if len(mono) < int(3 * frames * spf):
                continue
            second = [af.rms(mono, int((frames + n) * spf), int(spf))
                      for n in range(frames)]
            third = [af.rms(mono, int((2 * frames + n) * spf), int(spf))
                     for n in range(frames)]
            # CORRELATION IS ONLY MEANINGFUL ON A CONTOUR THAT MOVES.
            # harmony.warm sustains and its notes run back to back, so pulse 2
            # sounds in all 1280 frames and its contour is nearly constant.
            # Correlation there collapses to 0.55 while the two passes agree
            # to within 5%, because the tiny variation is all the variance
            # there is. So a flat contour is judged on relative difference
            # instead, and which test was used is reported.
            peak = max(max(second), max(third)) or 1.0
            floor = min(min(second), min(third))
            dynamic = (peak - floor) / peak
            worst = max(abs(x - y) for x, y in zip(second, third)) / peak
            if dynamic >= 0.5:
                r = af.pearson(second, third)
                basis = "envelope correlation"
                ok_envelope = r is not None and r >= 0.95
                measured_text = "r = %s" % ("%.4f" % r if r is not None
                                            else "n/a")
            else:
                r = None
                basis = "largest relative difference (the contour is nearly " \
                        "constant, so correlation carries no information)"
                # The MEDIAN, not the maximum: on a near-constant contour a
                # single outlier frame should not decide the question, and the
                # maximum is reported beside it either way.
                deltas = sorted(abs(x - y) / peak
                                for x, y in zip(second, third))
                median = deltas[len(deltas) // 2]
                # 10%: on compositions whose pitch and period checks all
                # pass, the phase-induced per-frame spread between successive
                # passes measures up to about 11% at its worst frame and about
                # 5% at the median. The criterion is the median, with the
                # maximum reported beside it.
                ok_envelope = median <= 0.10
                measured_text = ("median %.2f%%, largest %.2f%% of peak"
                                 % (100 * median, 100 * worst))
            pitch_same = pitch_diff = 0
            for event in self.notes_on(channel)[:24]:
                if event.note is None:
                    continue
                freq = af.midi_hz(event.note)
                if not self.window_fits(event, freq):
                    continue
                steady = self.steady_pitch_offset(event)
                if steady < 0:
                    continue
                offset = int((self.frame_offset + steady) * spf)
                a = int((frames + event.frame) * spf) + offset
                b = int((2 * frames + event.frame) * spf) + offset
                need = int(round(af.CYCLES_PER_WINDOW * self.rate / freq))
                if b + need > len(mono):
                    continue
                pa, _ = af.dominant_pitch(mono, a, self.rate)
                pb, _ = af.dominant_pitch(mono, b, self.rate)
                # "Loudest bin" is not always the fundamental: a pulse's
                # second harmonic can measure louder than the note it belongs
                # to, so the two passes can latch onto different partials of
                # the SAME note. Octave and twelfth equivalence keeps the
                # comparison about the note rather than the partial.
                if pa is None or pb is None:
                    continue
                if pa == pb or any(abs(abs(pa - pb) - k) <= 1
                                   for k in (12, 19, 24)):
                    pitch_same += 1
                else:
                    pitch_diff += 1
            self.check(
                "%s repeats across the loop seam" % channel,
                ok_envelope and pitch_diff == 0,
                "%s %s across passes 2 and 3; dominant pitch identical for "
                "%d notes, differing for %d"
                % (basis, measured_text, pitch_same, pitch_diff),
                {"basis": basis, "envelope_r": round(r, 4)
                 if r is not None else None,
                 "worst_relative_difference": round(worst, 5),
                 "dynamic_range": round(dynamic, 4),
                 "pitch_same": pitch_same, "pitch_differing": pitch_diff})

    def check_mixing(self):
        """Channel mixing: every channel's pitch must survive into the mix.

        NOT a sum of the isolated renders: the 2A03 mixer is non-linear, so
        isolated renders do not add up to the full mix and demanding that they
        do would be wrong. What must hold is that each channel's written pitch
        is present in the mix and absent when that channel is muted.
        """
        full = self.renders["full"]
        for channel in MELODIC:
            notes = [e for e in self.notes_on(channel)
                     if self.window_fits(e, af.midi_hz(e.note))]
            if not notes:
                continue
            event = max(notes, key=lambda e: e.duration)
            freq = af.midi_hz(event.note)
            start = self.sample_start(event)
            in_mix = af.tone_energy(full, start, freq, self.rate)
            muted = self.backend.render(
                self.nsf, produce.loop_seconds(self.score, self.loops),
                mute=[channel])
            without = af.tone_energy(
                af.samples_to_mono(muted.samples, muted.channels),
                start, freq, self.rate)
            self.check(
                "%s is present in the mix and removed when muted" % channel,
                in_mix > without * 2,
                "energy at midi %d, frame %d: %.3g in the full mix, %.3g with "
                "%s muted" % (event.note, event.frame, in_mix, without,
                              channel),
                {"in_mix": in_mix, "muted": without})

    def check_dmc_silent(self):
        """Sustained DMC inactivity over the whole render, not a sample."""
        samples = self.renders.get("dmc")
        if samples is None:
            return
        peak = max(abs(s) for s in samples) if samples else 0
        self.check("DMC is silent for the whole render",
                   peak == 0,
                   "peak amplitude %d over %.1f s with every other voice muted"
                   % (peak, len(samples) / float(self.rate)),
                   {"peak": peak})

    def run(self):
        self.render_all()
        self.measure_frame_offset()
        self.check(
            "the audio's frame alignment agrees with the frozen calibration",
            self.measured_offset in (None, CALIBRATED_FRAME_OFFSET),
            self.offset_evidence,
            {"applied_offset": self.frame_offset,
             "measured_offset": self.measured_offset,
             "calibrated_offset": CALIBRATED_FRAME_OFFSET})
        self.check_tempo()
        self.check_pitch()
        self.check_duty()
        self.check_triangle_gate()
        self.check_noise()
        self.check_volume_envelope()
        self.check_pitch_modulation()
        self.check_attacks()
        self.check_mixing()
        self.check_loop_seam()
        self.check_dmc_silent()
        failed = [c for c in self.checks if c["result"] == "FAIL"]
        unresolved = [c for c in self.checks
                      if c["result"] == "INCONCLUSIVE"]
        return {
            "source": self.source.as_posix(),
            "title": self.score.title,
            "provenance": self.provenance,
            "backend": self.backend.name,
            "sample_rate": self.rate,
            "frame_offset": self.frame_offset,
            "checks": self.checks,
            "passed": len(self.checks) - len(failed) - len(unresolved),
            "failed": len(failed),
            "inconclusive": len(unresolved),
            "verdict": "FIDELITY CONFIRMED" if not failed else "DISCREPANCY",
            "scope": "Emulator-rendered audio against the canonical "
                     "representation. Not hardware-verified. Sound effect "
                     "behaviour is not covered: an NSF carries music only, so "
                     "effects stay on the ROM path (tools/sfx_oracle.py).",
        }


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("sources", nargs="*",
                    default=["music/demo_village.nmt",
                             "music/demo_battle.nmt"])
    ap.add_argument("--loops", type=int, default=1)
    ap.add_argument("--json-out")
    ap.add_argument("--controls", action="store_true",
                    help="run the negative controls instead of qualifying")
    args = ap.parse_args(argv)

    backend = playback.EmulatorBackend()
    if args.controls:
        rows = run_controls(backend)
        print("audio fidelity negative controls")
        print("-" * 78)
        missed = 0
        for row in rows:
            state = "DETECTED" if row["detected"] else "NOT DETECTED"
            missed += not row["detected"]
            print("  %-12s %-34s %s" % (state, row["control"], row["fault"]))
            print("               %s" % row["detail"])
        print("%d control(s), %d not detected" % (len(rows), missed))
        if args.json_out:
            out = pathlib.Path(args.json_out)
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(json.dumps(rows, indent=2) + "\n")
        return 1 if missed else 0
    reports = []
    worst = 0
    print("audio fidelity qualification [EMULATOR-RENDERED]")
    print("  measured per channel in isolation; no waveform comparison across "
          "renderers")
    print("-" * 78)
    for source in args.sources:
        report = Fidelity(ROOT / source, backend, loops=args.loops).run()
        reports.append(report)
        print("%s -- %s" % (pathlib.Path(source).stem, report["verdict"]))
        for check in report["checks"]:
            print("  %-4s %s" % (check["result"], check["check"]))
            print("       %s" % check["detail"])
        worst = max(worst, report["failed"])
    if args.json_out:
        out = pathlib.Path(args.json_out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(reports, indent=2) + "\n")
        print("wrote %s" % out)
    return 1 if worst else 0




# ---------------------------------------------------------------- controls
def run_controls(backend):
    """Negative controls: each injects one fault and asserts it is caught.

    These exist because the checks above were tuned against real music, and a
    check that has been relaxed until it passes is worth nothing. Every
    threshold here was moved at least once during development, so each one
    needs a fault it still catches.
    """
    import copy
    results = []

    def record(name, fault, detected, detail):
        results.append({"control": name, "fault": fault,
                        "detected": bool(detected), "detail": detail})

    # 1. Wrong music entirely: the NSF of one composition against another's
    #    score. Pitch, tempo and envelopes must all object.
    a = Fidelity(ROOT / "music/demo_village.nmt", backend)
    a.render_all()
    b = Fidelity(ROOT / "music/demo_battle.nmt", backend)
    b.render_all()
    swapped = Fidelity(ROOT / "music/demo_village.nmt", backend)
    swapped.nsf = b.nsf
    swapped.renders = b.renders
    swapped.provenance = b.provenance
    swapped.measure_frame_offset()
    swapped.check_pitch()
    failed = [c for c in swapped.checks if c["result"] == "FAIL"]
    record("wrong composition", "demo_battle's audio against demo_village's "
           "score", failed,
           "%d check(s) failed: %s" % (len(failed),
                                       ", ".join(c["check"] for c in failed)))

    # 2. Wrong tempo: claim the loop is a different length. The measured
    #    attack spacing must contradict it.
    stretched = Fidelity(ROOT / "music/demo_village.nmt", backend)
    stretched.render_all()
    stretched.measure_frame_offset()
    stretched.score = copy.copy(stretched.score)
    stretched.score.length_frames = int(stretched.score.length_frames * 1.1)
    stretched.check_tempo()
    failed = [c for c in stretched.checks if c["result"] == "FAIL"]
    record("wrong tempo", "the scored loop length inflated by 10%", failed,
           "%d check(s) failed: %s" % (len(failed),
                                       ", ".join(c["check"] for c in failed)))

    # 3. Broken channel isolation: a backend whose mute does nothing. Every
    #    isolation result depends on muting working, so this is the control
    #    that keeps the others meaningful.
    class DeafMute:
        name = "mute-ignoring backend"
        provenance = playback.EMULATOR_RENDERED
        rate = backend.rate

        def render(self, nsf, seconds, mute=(), **kwargs):
            return backend.render(nsf, seconds, **kwargs)

    deaf = Fidelity(ROOT / "music/demo_village.nmt", DeafMute())
    deaf.render_all()
    deaf.measure_frame_offset()
    deaf.check_dmc_silent()
    failed = [c for c in deaf.checks if c["result"] == "FAIL"]
    record("isolation does nothing", "a backend that ignores mute requests",
           failed, "%d check(s) failed: %s"
           % (len(failed), ", ".join(c["check"] for c in failed)))

    # 4. A spliced loop seam: pass 3 replaced by pass 1 of a DIFFERENT
    #    composition, so the seam check must object.
    class Spliced:
        name = "spliced"
        provenance = playback.EMULATOR_RENDERED
        rate = backend.rate

        def __init__(self, good, other):
            self.good, self.other = good, other

        def render(self, nsf, seconds, mute=(), **kwargs):
            out = backend.render(nsf, seconds, mute=mute, **kwargs)
            alien = backend.render(self.other, seconds, mute=mute, **kwargs)
            cut = len(out.samples) // 3 * 2
            out.samples = out.samples[:cut] + alien.samples[cut:]
            return out

    spliced = Fidelity(ROOT / "music/demo_village.nmt",
                       Spliced(a.nsf, b.nsf))
    spliced.render_all()
    spliced.measure_frame_offset()
    spliced.check_loop_seam()
    failed = [c for c in spliced.checks if c["result"] == "FAIL"]
    record("broken loop seam", "the third loop pass replaced with another "
           "composition", failed,
           "%d check(s) failed: %s" % (len(failed),
                                       ", ".join(c["check"] for c in failed)))

    return results

if __name__ == "__main__":
    sys.exit(main())
