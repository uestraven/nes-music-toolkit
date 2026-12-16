#!/usr/bin/env python3
"""NMT-IR -> FamiStudio Sound Engine music data (ca65).

This module is the HMP-0 §7 Candidate D proof: it shows that a custom
composition and compilation front end can target an established NES playback
engine WITHOUT writing a new runtime, and without FamiStudio itself being in
the production build path.

The data format is not published as a specification. Every field below was
derived from two authoritative sources read together on 2026-12-16, and the
derivation is recorded at the point of use so that a future reader can redo
it rather than trust it:

  * the engine that consumes the data -- `SoundEngine/famistudio_ca65.s` in
    BleuBleu/FamiStudio, which is the thing that actually has to be right;
  * the exporter that produces it -- `FamiStudio/Source/IO/FamitoneMusicFile.cs`,
    which fixes the conventions the engine leaves open.

Where the two could disagree, the ENGINE wins, because the engine is what runs.

KNOWN BOUNDS OF THIS EMITTER, stated rather than discovered later:

  * **NTSC only.** In FamiStudio tempo mode the tempo envelope exists solely to
    skip or double a frame when a song is played on the other region's
    hardware. On an NTSC build `famistudio_tempo_frame_lookup[0]` is 1 and the
    engine stores a frame count of 1 on every path, so the envelope's CONTENT
    cannot affect NTSC playback -- only its well-formedness can. A PAL or
    dual-region build would need FamiStudio's tempo-envelope optimiser, which
    is an iterative search this module deliberately does not reimplement.
    HMP-0 §3 fixes the target as NTSC, so this is a bound and not a gap.
  * **No DPCM.** Deliberate: see the HMP-0 report on why the engine's two fixed
    banks cannot host a sample.
  * **No expansion audio.** Not authorised (HMP-0 §11).
"""
import math

from . import ir

# ---------------------------------------------------------------- opcodes
OP_EXTENDED_NOTE = 0x40
OP_SET_REFERENCE = 0x41
OP_LOOP = 0x42
OP_DISABLE_ATTACK = 0x43
OP_END_SONG = 0x44
OP_RELEASE_NOTE = 0x45
OP_SET_TEMPO_ENV = 0x47
OP_RESET_TEMPO_ENV = 0x48
OP_OVERRIDE_PITCH_ENV = 0x49
OP_CLEAR_PITCH_ENV_OVERRIDE = 0x4A
OP_OVERRIDE_ARP_ENV = 0x4B
OP_CLEAR_ARP_ENV_OVERRIDE = 0x4C
OP_RESET_ARP_ENV = 0x4D
OP_FINE_PITCH = 0x4E
OP_DUTY_CYCLE = 0x4F
OP_SLIDE = 0x50
OP_VOLUME_BITS = 0x70

# `@common_note` in the engine adds 12 to the data byte with the carry set,
# giving the index into `famistudio_note_table`. Index 1 of that table is
# period 3419, i.e. 1789773/(16*3420) = 32.71 Hz = C1 = MIDI 24 -- verified by
# reading SoundEngine/NoteTables/famistudio_note_table_lsb.bin, where index 46
# holds period 253 and 1789773/(16*254) = 440.4 Hz = A4 = MIDI 69.
NOTE_INDEX_FOR_MIDI_0 = -23          # note_index = midi + NOTE_INDEX_FOR_MIDI_0
NOTE_TABLE_LAST = 96
SINGLE_BYTE_NOTE_MIN = 12            # data byte = note_index - 12
SINGLE_BYTE_NOTE_MAX = SINGLE_BYTE_NOTE_MIN + (OP_EXTENDED_NOTE - 1)

# The triangle channel's period divisor is 32, not 16, so one note table
# serves both at a one-octave offset: a triangle fed index n sounds an octave
# BELOW a pulse fed index n. NMT-IR's pitch is the SOUNDING pitch on every
# channel -- a composer and an AI agent both assume that -- so the emitter
# shifts the triangle up by twelve semitones here. A test asserts the emitted
# $400A/$400B period against the intended frequency, because this is exactly
# the kind of off-by-an-octave that sounds plausible.
TRIANGLE_SEMITONE_OFFSET = 12

CHANNEL_ORDER = ("pulse1", "pulse2", "triangle", "noise", "dpcm")

# FamiStudio's vibrato is a pitch-envelope override rather than a runtime
# oscillator. These two tables are copied from Envelope.cs (read 2026-12-16)
# so that an NMT vibrato produces exactly the envelope FamiStudio would.
VIBRATO_SPEED_LENGTH = (0, 64, 32, 21, 16, 13, 11, 9, 8, 7, 6, 5, 4)
VIBRATO_DEPTH = (0x01, 0x03, 0x05, 0x07, 0x09, 0x0D, 0x13, 0x17, 0x1B,
                 0x21, 0x2B, 0x3B, 0x57, 0x7F, 0xBF, 0xFF)

DEFAULT_ENV = (0xC0, 0x7F, 0x00, 0x01)
DEFAULT_DUTY_ENV = (0x7F, 0x00, 0x00)
DEFAULT_PITCH_OR_RELEASE_ENV = (0x00, 0xC0, 0x7F, 0x00, 0x02)


class EmitError(Exception):
    pass


# ------------------------------------------------------------- envelopes
def encode_envelope(env, lead_byte=None):
    """Encode one envelope into the engine's run-length form.

    The engine reads a byte and branches on its value:
      >= 128   an output value; the real value is byte - 192 (signed -64..63)
      0        the loop marker; the NEXT byte is the index to jump to
      1..127   a repeat count: hold the previous value for that many more
               frames

    `lead_byte` is the byte the engine reads at index 0 for envelopes that
    have one: the release pointer for a volume envelope, or the absolute /
    relative type for a pitch envelope. Arpeggio and duty envelopes have none
    and start at index 0.
    """
    if env is None or not env.values:
        raise EmitError("cannot encode an empty envelope")

    data = []
    if lead_byte is not None:
        data.append(lead_byte)
    base = len(data)

    # A one-value envelope is given a 127-frame repeat so the engine touches
    # it as rarely as possible; duty envelopes are almost always this shape
    # and updating one every frame is pure waste.
    if len(env.values) == 1 and env.loop is None and env.release is None:
        v = _clamp_env(env.values[0])
        out = list(data) + [(192 + v) & 0xFF, 0x7F, 0x00, base]
        return out

    loop_ptr = None
    release_ptr = None
    run = 0
    prev = None
    n = len(env.values)

    for j, raw in enumerate(env.values):
        val = (192 + _clamp_env(raw)) & 0xFF
        boundary = (prev != val or j == env.loop or j == env.release
                    or j == n - 1)
        if boundary:
            if run:
                if run == 1:
                    data.append(prev)
                else:
                    while run > 127:
                        data.append(127)
                        run -= 127
                    data.append(run)
                run = 0
            if j == env.loop:
                loop_ptr = len(data)
            if j == env.release and lead_byte is not None:
                # A release implies the end of the loop: the engine jumps to
                # the stored loop pointer when the note is released, so the
                # loop terminator has to be written out before the release
                # section begins.
                if loop_ptr is None:
                    raise EmitError(
                        "envelope has a release point at index %d but no loop "
                        "point at or before it. The engine's model is "
                        "[attack][sustain loop][release tail]: the loop point "
                        "opens the sustain and the release point closes it, so "
                        "`loop` must come BEFORE `release`."
                        % env.release)
                data.append(0x00)
                data.append(loop_ptr)
                release_ptr = len(data)
            data.append(val)
            prev = val
        else:
            run += 1

    if run:
        if run == 1:
            data.append(prev)
        else:
            while run > 127:
                data.append(127)
                run -= 127
            data.append(run)

    if loop_ptr is None or release_ptr is not None:
        loop_ptr = len(data) - 1
    data.append(0x00)
    data.append(loop_ptr)

    if release_ptr is not None:
        data[0] = release_ptr
    return data


def _clamp_env(v):
    if v < -64:
        return -64 & 0xFF if False else -64
    if v > 63:
        return 63
    return v


def vibrato_envelope(depth, speed):
    """Reproduce FamiStudio's vibrato pitch envelope for (depth, speed)."""
    if speed == 0 or depth == 0:
        return ir.Envelope(values=[0], loop=0)
    if speed >= len(VIBRATO_SPEED_LENGTH):
        raise EmitError("vibrato speed %d exceeds the engine's table (0..%d)"
                        % (speed, len(VIBRATO_SPEED_LENGTH) - 1))
    length = VIBRATO_SPEED_LENGTH[speed]
    amp = VIBRATO_DEPTH[depth] // 2
    values = []
    for i in range(length):
        values.append(int(round(-math.sin(i * 2.0 * math.pi / length) * amp)))
    return ir.Envelope(values=values, loop=0)


# -------------------------------------------------------- channel encoding
class _Lane:
    """One channel's frame-by-frame picture, built before any byte is emitted.

    The IR is an event list; the engine's data is a frame stream. Converting
    straight from one to the other interleaves two different kinds of mistake,
    so the conversion goes through this explicit per-frame table and the
    encoder then has only one job.
    """

    def __init__(self, frames):
        self.note = [None] * frames          # MIDI note attacked on this frame
        self.stop = [False] * frames         # explicit note-off
        self.release = [False] * frames
        self.instrument = [None] * frames
        self.volume = [None] * frames
        self.duty = [None] * frames
        self.vibrato = [None] * frames       # (depth, speed)
        self.arpeggio = [None] * frames      # tuple of semitone offsets
        self.slide = [None] * frames         # (target_midi, frames)


def _build_lane(score, chan, events, frames):
    lane = _Lane(frames)
    for ev in events:
        f = ev.frame
        if f >= frames:
            continue
        if ev.kind == "note":
            lane.note[f] = ev.note
            end = min(frames - 1, f + ev.duration)
            # A note is held until its duration expires. The engine holds the
            # last note indefinitely, so an explicit stop is written at the
            # end of the note UNLESS the next frame attacks another note --
            # writing both would cost a byte and silence a frame of music.
            if end < frames:
                lane.stop[end] = True
        elif ev.kind == "rest":
            lane.stop[f] = True
        elif ev.kind == "release":
            lane.release[f] = True
        elif ev.kind == "instrument":
            lane.instrument[f] = ev.instrument
        elif ev.kind == "volume":
            lane.volume[f] = ev.value
        elif ev.kind == "duty":
            lane.duty[f] = ev.value
        elif ev.kind == "vibrato":
            lane.vibrato[f] = (ev.depth, ev.speed)
        elif ev.kind == "arpeggio":
            lane.arpeggio[f] = tuple(ev.offsets or [0])
        elif ev.kind == "slide":
            lane.slide[f] = (ev.note, ev.duration)
        elif ev.kind in ("tempo", "loop"):
            pass
        else:
            raise EmitError("event kind %r is not supported by the FamiStudio "
                            "emitter on channel %s" % (ev.kind, chan))
    # A note attack on the same frame as this note's own stop means the two
    # notes abut; the attack wins and the stop is dropped.
    for f in range(frames):
        if lane.note[f] is not None:
            lane.stop[f] = False
    return lane


# The noise channel does not use the note table at all. The engine computes
# its period register as `(note_index & $0F) EOR $0F`, so the low nibble of the
# note index selects the APU noise period INVERSELY and the high nibble is
# ignored. NMT-IR carries the APU period register value directly (0..15, 0
# being the highest pitch), so the emitter picks a note index whose low nibble
# is the complement and whose high nibble keeps it inside the single-byte note
# range. 32 is chosen because 32..47 is comfortably inside 13..75, which keeps
# every noise note one byte instead of two.
NOISE_NOTE_INDEX_BASE = 32


def _famistudio_period(idx):
    """The engine's own table value for a note index, from the NTSC formula.

    Recomputed rather than read from the vendored .bin so that the check has
    no file dependency; the two were compared entry for entry on 2026-12-16 and
    agree, which is itself the evidence that the index-to-pitch mapping used
    throughout this module is right.
    """
    midi = idx - NOTE_INDEX_FOR_MIDI_0
    f = 440.0 * (2.0 ** ((midi - 69) / 12.0))
    return int(round(1789773.0 / (16.0 * f))) - 1


def _lowest_playable(shift):
    for idx in range(1, NOTE_TABLE_LAST + 1):
        if _famistudio_period(idx) <= 0x7FF:
            return idx - NOTE_INDEX_FOR_MIDI_0 - shift
    raise EmitError("no note table entry fits the APU timer")


def _note_byte(chan, midi, out):
    if chan == "noise":
        period = midi & 0x0F
        idx = NOISE_NOTE_INDEX_BASE + (15 - period)
        out.append(("b", idx - SINGLE_BYTE_NOTE_MIN))
        return
    idx = midi + NOTE_INDEX_FOR_MIDI_0
    if chan == "triangle":
        idx += TRIANGLE_SEMITONE_OFFSET
    if not (1 <= idx <= NOTE_TABLE_LAST):
        raise EmitError(
            "note MIDI %d maps to note-table index %d on %s, outside the "
            "engine's table (1..%d). The playable range is MIDI %d..%d on a "
            "pulse channel and MIDI %d..%d on triangle."
            % (midi, idx, chan, NOTE_TABLE_LAST,
               1 - NOTE_INDEX_FOR_MIDI_0, NOTE_TABLE_LAST - NOTE_INDEX_FOR_MIDI_0,
               1 - NOTE_INDEX_FOR_MIDI_0 - TRIANGLE_SEMITONE_OFFSET,
               NOTE_TABLE_LAST - NOTE_INDEX_FOR_MIDI_0 - TRIANGLE_SEMITONE_OFFSET))
    # The APU timer is ELEVEN bits. The engine's shipped note table stores
    # periods for notes below the hardware's floor -- index 1 is 3419 against a
    # maximum of 2047 -- and the engine writes them without checking, so the
    # low byte lands and the high bits are dropped: the note plays, at a pitch
    # roughly two octaves wrong. That is silent data corruption at the exact
    # point where a composer would be most likely to think the engine was at
    # fault, so it is refused here. Measured against
    # SoundEngine/NoteTables/famistudio_note_table_lsb.bin, 2026-12-16.
    period = _famistudio_period(idx)
    if period > 0x7FF:
        raise EmitError(
            "note MIDI %d on %s needs an APU period of %d and the timer is "
            "eleven bits (maximum 2047). The engine would write the low byte "
            "only and play the wrong pitch. Lowest playable: MIDI %d on a "
            "pulse channel, MIDI %d on the triangle."
            % (midi, chan, period, _lowest_playable(0),
               _lowest_playable(TRIANGLE_SEMITONE_OFFSET)))
    if SINGLE_BYTE_NOTE_MIN < idx <= SINGLE_BYTE_NOTE_MAX:
        out.append(("b", idx - SINGLE_BYTE_NOTE_MIN))
    else:
        out.append(("b", OP_EXTENDED_NOTE))
        out.append(("b", idx))


class FamiStudioEmitter:
    def __init__(self, score, name=None, use_volume_track=True,
                 use_release_notes=True, use_duty_effect=True,
                 use_vibrato=True, use_arpeggio=True, use_slide=True,
                 dpcm_support=False):
        self.score = score.validate()
        self.name = name or _asm_name(score.asset_id or score.title or "song")
        self.use_volume_track = use_volume_track
        self.use_release_notes = use_release_notes
        self.use_duty_effect = use_duty_effect
        self.use_vibrato = use_vibrato
        self.use_arpeggio = use_arpeggio
        self.use_slide = use_slide
        self.dpcm_support = dpcm_support
        self._envelopes = []            # list of tuple(bytes)
        self._env_index = {}

    # ------------------------------------------------------------ helpers
    def _env(self, data):
        key = tuple(data)
        if key not in self._env_index:
            self._env_index[key] = len(self._envelopes)
            self._envelopes.append(key)
        return self._env_index[key]

    def _instrument_envelopes(self, inst):
        vol = self._env(encode_envelope(inst.volume,
                                        lead_byte=0x00) if inst.volume
                        else DEFAULT_PITCH_OR_RELEASE_ENV)
        arp = self._env(encode_envelope(inst.arpeggio) if inst.arpeggio
                        else DEFAULT_ENV)
        duty = self._env(encode_envelope(inst.duty) if inst.duty
                         else DEFAULT_DUTY_ENV)
        pitch = self._env(
            encode_envelope(inst.pitch,
                            lead_byte=0x80 if inst.pitch_relative else 0x00)
            if inst.pitch else DEFAULT_PITCH_OR_RELEASE_ENV)
        return vol, arp, duty, pitch

    # -------------------------------------------------------------- encode
    def emit(self):
        frames = max(1, self.score.length_frames)
        inst_envs = [self._instrument_envelopes(i)
                     for i in self.score.instruments]

        channel_streams = []
        for chan in CHANNEL_ORDER:
            events = self.score.channels.get(chan, [])
            if chan == "dpcm" and not self.dpcm_support:
                # A silent, SELF-LOOPING stream rather than a bare end-of-song
                # opcode. `@opcode_end_song` sets the pause flag and then falls
                # through to `@read_byte`, so it consumes one more byte before
                # returning -- with a bare $44 at the end of the segment that
                # byte is whatever the linker put next, and the engine executed
                # it. Measured: the DPCM build died on `undocumented opcode $FF
                # at $6000`, which is PRG-RAM, i.e. the channel pointer had
                # walked out of the data entirely. 63 empty rows and a jump
                # back to the top cannot do that.
                channel_streams.append([
                    ("label", "fsd_song0_dpcm_silent"),
                    ("b", 0x80 | (63 << 1) | 1),
                    ("b", OP_LOOP),
                    ("word", "fsd_song0_dpcm_silent"),
                ])
                continue
            channel_streams.append(self._encode_channel(chan, events, frames))

        lines = []
        add = lines.append
        add("; Generated by the NES Music Toolkit from NMT-IR. Do not edit.")
        add("; Target: FamiStudio Sound Engine, ca65, NTSC, 2A03 only.")
        add("; asset_id: %s" % (self.score.asset_id or "(none)"))
        add("; source_revision: %s" % (self.score.source_revision or "(none)"))
        add("; title: %s" % self.score.title)
        add("")
        add(".segment \"MUSICDATA\"")
        add("")
        add(".export music_data_%s" % self.name)
        add("music_data_%s:" % self.name)
        add("\t.byte 1\t\t\t; one song")
        add("\t.word fsd_instruments")
        # The engine reads the sample-list pointer unconditionally, so the
        # label must exist even with DPCM compiled out. The -4 bias matches
        # the exporter: the list is indexed from one, four bytes per entry.
        add("\t.word fsd_samples-4")
        add("\t.word %s" % ", ".join("fsd_song0_%s" % c for c in CHANNEL_ORDER))
        add("\t.byte <fsd_tempo_env, >fsd_tempo_env, 0, 0")
        add("")
        add("fsd_instruments:")
        if not self.score.instruments:
            add("\t.word fsd_env%d, fsd_env%d, fsd_env%d, fsd_env%d\t; placeholder"
                % (self._env(DEFAULT_PITCH_OR_RELEASE_ENV),
                   self._env(DEFAULT_ENV), self._env(DEFAULT_DUTY_ENV),
                   self._env(DEFAULT_PITCH_OR_RELEASE_ENV)))
        for inst, (v, a, d, p) in zip(self.score.instruments, inst_envs):
            add("\t.word fsd_env%d, fsd_env%d, fsd_env%d, fsd_env%d\t; %s"
                % (v, a, d, p, inst.name))
        add("")
        add("fsd_samples:")
        add("\t.byte 0, 0, 0, 0\t; no DPCM samples; the list must still exist")
        add("")
        # NTSC-only tempo envelope: counter 1, one entry, immediate loop.
        # See the module docstring for why the content cannot matter here.
        add("fsd_tempo_env:")
        add("\t.byte $00, $01, $80")
        add("")
        for i, data in enumerate(self._envelopes):
            add("fsd_env%d:" % i)
            add("\t.byte %s" % ", ".join("$%02X" % b for b in data))
        add("")
        for chan, stream in zip(CHANNEL_ORDER, channel_streams):
            add("fsd_song0_%s:" % chan)
            add(_format_stream(stream))
            add("")
        return "\n".join(lines) + "\n"

    def _encode_channel(self, chan, events, frames):
        lane = _build_lane(self.score, chan, events, frames)
        out = []
        pending_empty = 0
        loop_frame = self.score.loop_frame
        loop_marker_emitted = False
        loop_label_at = None

        def flush_empty():
            nonlocal pending_empty
            while pending_empty > 0:
                take = min(63, pending_empty)
                out.append(("b", 0x80 | (take << 1) | 1))
                pending_empty -= take

        for f in range(frames):
            row = []
            if loop_frame is not None and f == loop_frame \
                    and not loop_marker_emitted:
                flush_empty()
                out.append(("label", "fsd_song0_%s_loop" % chan))
                loop_label_at = "fsd_song0_%s_loop" % chan
                loop_marker_emitted = True

            if lane.instrument[f] is not None:
                idx = self.score.instrument_index(lane.instrument[f])
                if idx > 63:
                    raise EmitError(
                        "instrument index %d needs the engine's extended "
                        "instrument range; this build allows 64" % idx)
                row.append(("b", 0x80 | (idx << 1)))
            if lane.volume[f] is not None:
                if not self.use_volume_track:
                    raise EmitError(
                        "the score uses the channel volume track but this "
                        "build has FAMISTUDIO_USE_VOLUME_TRACK off")
                row.append(("b", OP_VOLUME_BITS | (lane.volume[f] & 0x0F)))
            if lane.duty[f] is not None:
                if not self.use_duty_effect:
                    raise EmitError(
                        "the score uses the duty-cycle effect but this build "
                        "has FAMISTUDIO_USE_DUTYCYCLE_EFFECT off")
                row.append(("b", OP_DUTY_CYCLE))
                row.append(("b", lane.duty[f] & 0x03))
            if lane.vibrato[f] is not None:
                if not self.use_vibrato:
                    raise EmitError("the score uses vibrato but this build has "
                                    "FAMISTUDIO_USE_VIBRATO off")
                depth, speed = lane.vibrato[f]
                if depth == 0 or speed == 0:
                    row.append(("b", OP_CLEAR_PITCH_ENV_OVERRIDE))
                else:
                    env = self._env(encode_envelope(
                        vibrato_envelope(depth, speed), lead_byte=0x80))
                    row.append(("b", OP_OVERRIDE_PITCH_ENV))
                    row.append(("word", "fsd_env%d" % env))
            if lane.arpeggio[f] is not None:
                if not self.use_arpeggio:
                    raise EmitError("the score uses arpeggio but this build "
                                    "has FAMISTUDIO_USE_ARPEGGIO off")
                offsets = lane.arpeggio[f]
                if offsets == (0,):
                    row.append(("b", OP_CLEAR_ARP_ENV_OVERRIDE))
                else:
                    env = self._env(encode_envelope(
                        ir.Envelope(values=list(offsets), loop=0)))
                    row.append(("b", OP_OVERRIDE_ARP_ENV))
                    row.append(("word", "fsd_env%d" % env))
            if lane.release[f]:
                if not self.use_release_notes:
                    raise EmitError("the score releases a note but this build "
                                    "has FAMISTUDIO_USE_RELEASE_NOTES off")
                row.append(("b", OP_RELEASE_NOTE))
            if lane.slide[f] is not None:
                if not self.use_slide:
                    raise EmitError("the score uses a slide but this build has "
                                    "FAMISTUDIO_USE_SLIDE_NOTES off")
                row.extend(self._slide_row(chan, lane, f))
            elif lane.note[f] is not None:
                _note_byte(chan, lane.note[f], row)
            elif lane.stop[f]:
                row.append(("b", 0x00))

            if row:
                flush_empty()
                out.extend(row)
            else:
                pending_empty += 1

        flush_empty()
        if loop_label_at:
            out.append(("b", OP_LOOP))
            out.append(("word", loop_label_at))
        else:
            # `@opcode_end_song` sets the pause flag and falls through to
            # `@read_byte`, so it reads one more byte in the same call. A bare
            # terminator therefore executes whatever the linker placed after
            # the stream. Parking a loop immediately after it, pointing back at
            # the end-song opcode, makes that read land on a defined byte.
            end_label = "fsd_song0_%s_end" % chan
            out.append(("label", end_label))
            out.append(("b", OP_END_SONG))
            out.append(("b", OP_LOOP))
            out.append(("word", end_label))
        return out

    def _slide_row(self, chan, lane, f):
        target, dur = lane.slide[f]
        # The sliding note has to come from somewhere: the engine's slide
        # opcode carries BOTH endpoints, so the previously attacked note on
        # this channel is the origin. A slide with nothing sounding is an
        # author error and is refused here rather than producing a slide from
        # whatever the channel happened to hold.
        origin = None
        for g in range(f - 1, -1, -1):
            if lane.note[g] is not None:
                origin = lane.note[g]
                break
            if lane.stop[g]:
                break
        if origin is None:
            raise EmitError("a slide on %s at frame %d has no note to slide "
                            "FROM; attack a note before sliding" % (chan, f))
        shift = TRIANGLE_SEMITONE_OFFSET if chan == "triangle" else 0
        from_idx = origin + NOTE_INDEX_FOR_MIDI_0 + shift
        to_idx = target + NOTE_INDEX_FOR_MIDI_0 + shift
        if dur <= 0:
            raise EmitError("a slide needs a duration in frames")
        # The engine applies `slide_step` once per frame to a 16.8 fixed-point
        # pitch, so the step is the pitch delta divided by the frame count.
        # The step is a signed byte; a slide too fast to express is refused
        # rather than silently flattened.
        step = int(round((to_idx - from_idx) * 16.0 / dur))
        if not (-128 <= step <= 127):
            raise EmitError("slide from MIDI %d to %d over %d frames needs a "
                            "step of %d, outside the engine's signed byte; "
                            "lengthen the slide" % (origin, target, dur, step))
        return [("b", OP_SLIDE), ("b", step & 0xFF),
                ("b", from_idx), ("b", to_idx)]


def _format_stream(stream):
    lines = []
    row = []

    def flush():
        if row:
            lines.append("\t.byte " + ", ".join(row))
            del row[:]

    for kind, value in stream:
        if kind == "b":
            row.append("$%02X" % value)
            if len(row) >= 16:
                flush()
        elif kind == "word":
            flush()
            lines.append("\t.word %s" % value)
        elif kind == "label":
            flush()
            lines.append("%s:" % value)
    flush()
    return "\n".join(lines)


def _asm_name(text):
    out = []
    for ch in text:
        out.append(ch if ch.isalnum() else "_")
    name = "".join(out).strip("_").lower()
    return name or "song"


def emit(score, **kwargs):
    return FamiStudioEmitter(score, **kwargs).emit()
