#!/usr/bin/env python3
"""NMT-IR v2 -> FamiStudio Sound Engine music data (ca65).

This is the production back end. It shows that a custom composition and
compilation front end can target an established NES playback engine without
writing a new runtime and without FamiStudio itself being in the build path.

The data format is not published as a specification. Every field below was
derived from two authoritative sources read together, and the derivation is
recorded at the point of use so a future reader can redo it rather than trust
it:

  * the engine that consumes the data -- `SoundEngine/famistudio_ca65.s` in
    BleuBleu/FamiStudio, which is the thing that actually has to be right;
  * the exporter that produces it -- `FamiStudio/Source/IO/FamitoneMusicFile.cs`,
    which fixes the conventions the engine leaves open.

Where the two could disagree, the ENGINE wins, because the engine is what runs.
Where neither settles a question, it was MEASURED on a built ROM; the empty-row
accounting in `_empty_run_bytes` is the example, and measuring it corrected a
defect that had shipped in HMP-0.

KNOWN BOUNDS, stated rather than discovered later:

  * **NTSC only.** In FamiStudio tempo mode the tempo envelope exists solely to
    skip or double a frame when a song plays on the other region's hardware. On
    NTSC `famistudio_tempo_frame_lookup[0]` is 1 and the engine stores a frame
    count of 1 on every path, so the envelope's CONTENT cannot affect NTSC
    playback -- only its well-formedness can. A PAL or dual-region build needs
    FamiStudio's tempo-envelope optimiser, which this module deliberately does
    not reimplement.
  * **No DPCM, no expansion audio.** Neither is authorised.
  * **One level of pattern reference.** The engine keeps a single return
    pointer per channel (`famistudio_chn_return_lo/hi`), so a phrase may not
    contain a reference. The IR's phrases are flat, so this is structural
    rather than a rule anyone has to remember.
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
OP_VOLUME_SLIDE = 0x51
OP_VOLUME_BITS = 0x70

# `@common_note` in the engine adds 12 to the data byte with the carry set,
# giving the index into `famistudio_note_table`. Index 1 of that table is
# period 3419, i.e. 1789773/(16*3420) = 32.71 Hz = C1 = MIDI 24 -- verified by
# reading SoundEngine/NoteTables/famistudio_note_table_lsb.bin, where index 46
# holds period 253 and 1789773/(16*254) = 440.4 Hz = A4 = MIDI 69. A test
# re-derives all 96 entries from the formula and compares them to that file.
NOTE_INDEX_FOR_MIDI_0 = -23
NOTE_TABLE_LAST = 96
SINGLE_BYTE_NOTE_MIN = 12
SINGLE_BYTE_NOTE_MAX = SINGLE_BYTE_NOTE_MIN + (OP_EXTENDED_NOTE - 1)

# The triangle channel's period divisor is 32, not 16, so one note table serves
# both at a one-octave offset: a triangle fed index n sounds an octave BELOW a
# pulse fed index n. NMT-IR's pitch is the SOUNDING pitch on every channel -- a
# composer and an AI agent both assume that -- so the emitter shifts the
# triangle up by twelve semitones here, and an oracle checks the period the ROM
# actually programs against the frequency the score asked for.
TRIANGLE_SEMITONE_OFFSET = 12

# The noise channel does not use the note table. The engine computes its period
# register as `(note_index & $0F) EOR $0F`, so the low nibble selects the APU
# period INVERSELY and the high nibble is ignored. NMT-IR carries the APU
# period register value directly, so the emitter picks an index whose low
# nibble is the complement and whose high nibble keeps it inside the
# single-byte note range: 32..47 sits comfortably inside 13..75.
NOISE_NOTE_INDEX_BASE = 32

CHANNEL_ORDER = ("pulse1", "pulse2", "triangle", "noise", "dpcm")

# FIXED-OVERHEAD SIZES, in bytes. Defined once here and imported by
# nmt/collection.py and tools/capacity.py so that no two places can disagree
# about them, and every one is checked against an ASSEMBLED segment size by
# tools/verify_accounting.py.
#
# INSTRUMENT_RECORD_BYTES IS EIGHT, NOT FOUR. Each instrument record is
# `.word v, a, d, p` -- four SIXTEEN-BIT envelope pointers. It was counted as
# four bytes, which halved every instrument-table figure in the capacity model
# and in the deduplication savings. Corrected at HMP-2-R1 on Headquarters'
# finding.
INSTRUMENT_RECORD_BYTES = 8     # four 16-bit envelope pointers
SONG_RECORD_BYTES = 14          # five channel pointers + tempo env + 2 pad
COLLECTION_HEADER_BYTES = 5     # song count + instrument ptr + sample ptr
SAMPLE_STUB_BYTES = 4           # the DPCM list must exist even when unused
TEMPO_ENV_BYTES = 3             # NTSC: counter, one entry, immediate loop

# Resource limits the engine imposes, checked rather than assumed.
MAX_INSTRUMENTS = 64            # without FAMISTUDIO_USE_INSTRUMENT_EXTENDED_RANGE
MAX_REFERENCE_ROWS = 255        # `famistudio_chn_ref_len` is one byte
MAX_EMPTY_ROWS_PER_BYTE = 63    # $80 | (count << 1) | 1; count is six bits

# FamiStudio's vibrato is a pitch-envelope override rather than a runtime
# oscillator. Both tables are copied from Envelope.cs (read 2026-12-16) so an
# NMT vibrato produces exactly the envelope FamiStudio would.
VIBRATO_SPEED_LENGTH = (0, 64, 32, 21, 16, 13, 11, 9, 8, 7, 6, 5, 4)
VIBRATO_DEPTH = (0x01, 0x03, 0x05, 0x07, 0x09, 0x0D, 0x13, 0x17, 0x1B,
                 0x21, 0x2B, 0x3B, 0x57, 0x7F, 0xBF, 0xFF)

DEFAULT_ENV = (0xC0, 0x7F, 0x00, 0x01)
DEFAULT_DUTY_ENV = (0x7F, 0x00, 0x00)
DEFAULT_PITCH_OR_RELEASE_ENV = (0x00, 0xC0, 0x7F, 0x00, 0x02)

# Event kinds this back end implements. HMP-1 section 4 requires an
# unsupported effect to produce an explicit error; anything in
# `ir.EVENT_KINDS` and not in here is refused by name.
SUPPORTED_EVENTS = frozenset((
    "note", "rest", "release", "instrument", "volume", "volume_slide",
    "duty", "vibrato", "slide", "arpeggio", "tempo",
))



class EmitError(Exception):
    pass


def _last_selection(events):
    """The instrument an event run leaves selected, or None if it selects
    nothing. By FRAME, not by list position: the IR does not promise order."""
    best = None
    for ev in events:
        if ev.kind == "instrument" and (best is None
                                        or ev.frame >= best.frame):
            best = ev
    return best.instrument if best is not None else None


def _famistudio_period(idx):
    """The engine's own table value for a note index, from the NTSC formula.

    Recomputed rather than read from the vendored .bin so the check has no file
    dependency; the two were compared entry for entry and agree, which is
    itself the evidence that the index-to-pitch mapping used throughout this
    module is right.
    """
    midi = idx - NOTE_INDEX_FOR_MIDI_0
    f = 440.0 * (2.0 ** ((midi - 69) / 12.0))
    return int(round(1789773.0 / (16.0 * f))) - 1


def _lowest_playable(shift):
    for idx in range(1, NOTE_TABLE_LAST + 1):
        if _famistudio_period(idx) <= 0x7FF:
            return idx - NOTE_INDEX_FOR_MIDI_0 - shift
    raise EmitError("no note table entry fits the APU timer")


# ------------------------------------------------------------- envelopes
def encode_envelope(env, lead_byte=None):
    """Encode one envelope into the engine's run-length form.

    The engine reads a byte and branches on its value:
      >= 128   an output value; the real value is byte - 192 (signed -64..63)
      0        the loop marker; the NEXT byte is the index to jump to
      1..127   a repeat count: hold the previous value that many more frames

    `lead_byte` is the byte the engine reads at index 0 for envelopes that have
    one: the release pointer for a volume envelope, or the absolute/relative
    type for a pitch envelope. Arpeggio and duty envelopes have none.
    """
    if env is None or not env.values:
        raise EmitError("cannot encode an empty envelope")

    data = []
    if lead_byte is not None:
        data.append(lead_byte)
    base = len(data)

    # A one-value envelope gets a 127-frame repeat so the engine touches it as
    # rarely as possible; duty envelopes are almost always this shape and
    # updating one every frame is pure waste.
    if len(env.values) == 1 and env.loop is None and env.release is None:
        v = _clamp_env(env.values[0])
        return list(data) + [(192 + v) & 0xFF, 0x7F, 0x00, base]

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
                if loop_ptr is None:
                    raise EmitError(
                        "envelope has a release point at index %d but no loop "
                        "point at or before it. The engine's model is "
                        "[attack][sustain loop][release tail]: the loop point "
                        "opens the sustain and the release point closes it, so "
                        "`loop` must come BEFORE `release`." % env.release)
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
    return -64 if v < -64 else (63 if v > 63 else v)


def vibrato_envelope(depth, speed):
    """Reproduce FamiStudio's vibrato pitch envelope for (depth, speed)."""
    if speed == 0 or depth == 0:
        return ir.Envelope(values=[0], loop=0)
    if speed >= len(VIBRATO_SPEED_LENGTH):
        raise EmitError("vibrato speed %d exceeds the engine's table (0..%d)"
                        % (speed, len(VIBRATO_SPEED_LENGTH) - 1))
    length = VIBRATO_SPEED_LENGTH[speed]
    amp = VIBRATO_DEPTH[depth] // 2
    return ir.Envelope(
        values=[int(round(-math.sin(i * 2.0 * math.pi / length) * amp))
                for i in range(length)],
        loop=0)


# -------------------------------------------------------- row accounting
def _empty_run_bytes(frames):
    """Bytes that advance the stream by exactly `frames` silent frames.

    MEASURED, and measuring it corrected a defect. `@set_repeat` stores the
    count into `famistudio_chn_repeat` and then falls through to `@done`, so
    the frame on which the byte is READ is itself one of the frames it covers;
    the next `count` frames are short-circuited by `@no_repeat`. One byte with
    count N therefore covers **N + 1** frames, not N.

    The HMP-0 emitter treated it as N. Every note was one frame too long, so a
    score with fifteen-frame notes played at sixteen -- about 6.7% slow -- and
    the HMP-0 pitch oracle passed throughout, because the pitches were right.
    The onset oracle added in HMP-1 measured sixteen-frame onsets against the
    score's fifteen, which is exactly the case HMP-1 section 8 has in mind when
    it says a compiler and its oracle must not repeat the same mistake.
    """
    out = []
    remaining = frames
    while remaining > 0:
        take = min(MAX_EMPTY_ROWS_PER_BYTE + 1, remaining)
        out.append(0x80 | ((take - 1) << 1) | 1)
        remaining -= take
    return out


def _note_byte(chan, midi, out):
    if chan == "noise":
        idx = NOISE_NOTE_INDEX_BASE + (15 - (midi & 0x0F))
        out.append(("b", idx - SINGLE_BYTE_NOTE_MIN))
        return
    idx = midi + NOTE_INDEX_FOR_MIDI_0
    if chan == "triangle":
        idx += TRIANGLE_SEMITONE_OFFSET
    if not (1 <= idx <= NOTE_TABLE_LAST):
        raise EmitError(
            "note MIDI %d maps to note-table index %d on %s, outside the "
            "engine's table (1..%d)" % (midi, idx, chan, NOTE_TABLE_LAST))
    # The APU timer is ELEVEN bits. The engine's shipped note table stores
    # periods for notes below the hardware's floor -- index 1 is 3419 against a
    # maximum of 2047 -- and the engine writes them without checking, so the
    # low byte lands and the high bits are dropped: the note plays, at a pitch
    # roughly two octaves wrong. That is silent corruption at the exact point
    # where a composer would blame the engine, so it is refused here.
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


class _Lane:
    """One run's frame-by-frame picture, built before any byte is emitted.

    The IR is an event list; the engine's data is a frame stream. Converting
    straight from one to the other interleaves two different kinds of mistake,
    so the conversion goes through this explicit per-frame table and the
    encoder then has only one job.
    """

    def __init__(self, frames):
        n = frames + 1
        self.note = [None] * n
        self.stop = [False] * n
        self.release = [False] * n
        self.instrument = [None] * n
        self.volume = [None] * n
        self.volume_slide = [None] * n      # (target, frames)
        self.duty = [None] * n
        self.vibrato = [None] * n           # (depth, speed)
        self.arpeggio = [None] * n          # tuple of semitone offsets
        self.slide = [None] * n             # (target_midi, frames)


def _build_lane(chan, events, frames):
    lane = _Lane(frames)
    for ev in events:
        if ev.kind not in SUPPORTED_EVENTS:
            raise EmitError(
                "event kind %r on channel %s is not implemented by the "
                "FamiStudio back end" % (ev.kind, chan))
        f = ev.frame
        if f > frames:
            continue
        if ev.kind == "note":
            lane.note[f] = ev.note
            if ev.release_at is not None and f + ev.release_at <= frames:
                lane.release[f + ev.release_at] = True
            end = f + ev.duration
            if end <= frames:
                lane.stop[end] = True
        elif ev.kind == "rest":
            lane.stop[f] = True
        elif ev.kind == "release":
            lane.release[f] = True
        elif ev.kind == "instrument":
            lane.instrument[f] = ev.instrument
        elif ev.kind == "volume":
            lane.volume[f] = ev.value
        elif ev.kind == "volume_slide":
            lane.volume_slide[f] = (ev.value, ev.duration)
        elif ev.kind == "duty":
            lane.duty[f] = ev.value
        elif ev.kind == "vibrato":
            lane.vibrato[f] = (ev.depth, ev.speed)
        elif ev.kind == "arpeggio":
            lane.arpeggio[f] = tuple(ev.offsets or [0])
        elif ev.kind == "slide":
            lane.slide[f] = (ev.note, ev.duration)
        # "tempo" carries no opcode: in FamiStudio tempo mode the tempo IS the
        # note durations in frames, and the compiler has already applied it
        # through the frame clock. On NTSC the engine's tempo envelope only
        # ever skips or doubles a frame for the other region, so there is
        # nothing to emit and nothing is lost. A test asserts that changing the
        # tempo changes the compiled note durations.
    for f in range(frames + 1):
        if lane.note[f] is not None:
            lane.stop[f] = False            # an abutting attack wins
    return lane


class FamiStudioEmitter:
    def __init__(self, score, name=None, use_volume_track=True,
                 use_release_notes=True, use_duty_effect=True,
                 use_vibrato=True, use_arpeggio=True, use_slide=True,
                 use_volume_slides=True, dpcm_support=False,
                 data_budget_bytes=None, prefix="fsd", envelope_pool=None,
                 song_index=0, inline_at_loop=True):
        self.score = score.validate()
        self.name = name or _asm_name(score.asset_id or score.title or "song")
        # `prefix` namespaces every generated label and `envelope_pool` lets a
        # COLLECTION share one envelope table across several songs. Both
        # default to exactly what a single-song build produced before they
        # existed, and a test compares the single-song output byte for byte
        # against a recorded baseline so that adding multi-song support cannot
        # have changed any already-qualified artifact.
        self.prefix = prefix
        self.song_index = song_index
        # Inlining the first repetition at the loop point moves cost off the
        # loop seam at the price of one phrase's bytes per channel. It is ON by
        # default because it is LOAD-BEARING, measured both ways:
        #
        #   with it on   demo_battle 3,443 cycles, demo_village 3,380  (pass)
        #   with it off  demo_battle 3,671 cycles, demo_village 3,542  (FAIL)
        #
        # and with it off the peak returns to the loop seam in both. The flag
        # exists so that the trade can be measured again rather than assumed,
        # and so the cost in bytes is visible.
        self.inline_at_loop = inline_at_loop
        self.use_volume_track = use_volume_track
        self.use_release_notes = use_release_notes
        self.use_duty_effect = use_duty_effect
        self.use_vibrato = use_vibrato
        self.use_arpeggio = use_arpeggio
        self.use_slide = use_slide
        self.use_volume_slides = use_volume_slides
        self.dpcm_support = dpcm_support
        self.data_budget_bytes = data_budget_bytes
        if envelope_pool is None:
            envelope_pool = ([], {})
        self._envelopes, self._env_index = envelope_pool
        self._referenced = set()
        self.stats = {"phrase_bytes": 0, "channel_bytes": 0,
                      "envelope_bytes": 0, "references": 0, "phrases": 0}

    # ------------------------------------------------------------ helpers
    def _env(self, data):
        key = tuple(data)
        if key not in self._env_index:
            self._env_index[key] = len(self._envelopes)
            self._envelopes.append(key)
        return self._env_index[key]

    def _label(self, suffix):
        return "%s_%s" % (self.prefix, suffix)

    def _song_label(self, chan, extra=""):
        return "%s_song%d_%s%s" % (self.prefix, self.song_index, chan, extra)

    def _phrase_label(self, key):
        name, chan = key.rsplit("@", 1)
        return "%s_phrase_%s_%s" % (self.prefix, _asm_name(name), chan)

    def _instrument_envelopes(self, inst):
        vol = self._env(encode_envelope(inst.volume, lead_byte=0x00)
                        if inst.volume else DEFAULT_PITCH_OR_RELEASE_ENV)
        arp = self._env(encode_envelope(inst.arpeggio) if inst.arpeggio
                        else DEFAULT_ENV)
        duty = self._env(encode_envelope(inst.duty) if inst.duty
                         else DEFAULT_DUTY_ENV)
        pitch = self._env(
            encode_envelope(inst.pitch,
                            lead_byte=0x80 if inst.pitch_relative else 0x00)
            if inst.pitch else DEFAULT_PITCH_OR_RELEASE_ENV)
        return vol, arp, duty, pitch

    # --------------------------------------------------------------- emit
    def check_instrument_count(self):
        if len(self.score.instruments) > MAX_INSTRUMENTS:
            raise EmitError(
                "the score has %d instruments and this build allows %d. "
                "FAMISTUDIO_USE_INSTRUMENT_EXTENDED_RANGE raises it to 256 at "
                "the cost of higher CPU on every instrument change"
                % (len(self.score.instruments), MAX_INSTRUMENTS))

    def instrument_table(self):
        """The four envelope pointers per instrument, interning the envelopes.

        Called before any song body so that a collection's shared envelope pool
        is populated in instrument order regardless of which song is encoded
        first.
        """
        return [self._instrument_envelopes(i) for i in self.score.instruments]

    def song_body(self):
        """This song's phrases and channel streams, as assembly lines.

        Separated from `emit` so that a multi-song collection can place several
        songs' bodies in one blob behind one shared instrument and envelope
        table, without a second implementation of the encoding.
        """
        # Phrases are encoded first because a channel stream references them by
        # label and needs their ROW COUNTS. Which of them are actually EMITTED
        # is decided after the channels are encoded: inlining at the loop point
        # can leave a phrase with no references at all, and a phrase nothing
        # refers to is dead bytes.
        phrase_streams = {}
        for key in sorted(self.score.phrases):
            phrase = self.score.phrases[key]
            rows, stream = self._encode_events(
                phrase.channel, phrase.events, phrase.length_frames,
                boundary_reachable=False)
            if rows > MAX_REFERENCE_ROWS:
                raise EmitError(
                    "phrase %r compiles to %d rows and the engine's reference "
                    "row counter is one byte (maximum %d). Split the phrase"
                    % (phrase.name, rows, MAX_REFERENCE_ROWS))
            if rows == 0:
                # `famistudio_chn_ref_len` is DECREMENTED AND TESTED, so a
                # reference whose length is zero wraps to 255 and the engine
                # plays the phrase for 255 rows. A phrase can only reach zero
                # rows by containing nothing that occupies a frame -- an
                # instrument selection and nothing else -- which is a shape the
                # author should write as a bare selection, not a pattern.
                # Refused rather than miscompiled, because the symptom would be
                # a channel that runs away rather than an error.
                raise EmitError(
                    "phrase %r on %s occupies no frames: it sets state but "
                    "contains no notes or rests, and the engine's reference "
                    "row counter cannot express a zero-row reference. Write "
                    "the selection outside the pattern" % (phrase.name,
                                                           phrase.channel))
            phrase_streams[key] = (rows, stream)

        self._referenced = set()
        channel_streams = {}
        for chan in CHANNEL_ORDER:
            channel_streams[chan] = self._encode_channel(chan, phrase_streams)
            self.stats["channel_bytes"] += _stream_bytes(channel_streams[chan])

        lines = []
        add = lines.append
        for key in sorted(self.score.phrases):
            if key not in self._referenced:
                self.stats["phrases_dropped"] = \
                    self.stats.get("phrases_dropped", 0) + 1
                continue
            phrase = self.score.phrases[key]
            add("; phrase %s on %s: %d frames, %d rows"
                % (phrase.name, phrase.channel, phrase.length_frames,
                   phrase_streams[key][0]))
            add("%s:" % self._phrase_label(key))
            body = _format_stream(phrase_streams[key][1])
            if body:
                add(body)
            add("")
            self.stats["phrase_bytes"] += _stream_bytes(phrase_streams[key][1])
            self.stats["phrases"] += 1
        for chan in CHANNEL_ORDER:
            add("%s:" % self._song_label(chan))
            add(_format_stream(channel_streams[chan]))
            add("")
        return lines

    def song_pointer_row(self, tempo_env_label=None):
        """The 14-byte song record: five channel pointers and the tempo
        envelope pointer, which is what `famistudio_music_play` indexes.

        `tempo_env_label` lets a COLLECTION point every song at the one shared
        tempo envelope. Without it each song named a label derived from its own
        prefix while only the first song's was ever defined, and a multi-song
        blob failed to assemble with `Symbol 'lab_pulse_s1_tempo_env' is
        undefined`. On NTSC the envelope's CONTENT cannot affect playback at
        all -- see the module docstring -- so one envelope genuinely serves
        every song in a collection.
        """
        label = tempo_env_label or self._label("tempo_env")
        return [
            "\t.word %s" % ", ".join(self._song_label(c)
                                     for c in CHANNEL_ORDER),
            "\t.byte <%s, >%s, 0, 0" % (label, label),
        ]

    def envelope_lines(self):
        out = []
        for i, data in enumerate(self._envelopes):
            out.append("%s%d:" % (self._label("env"), i))
            out.append("\t.byte %s" % ", ".join("$%02X" % b for b in data))
            self.stats["envelope_bytes"] += len(data)
        return out

    def emit(self):
        self.check_instrument_count()
        inst_envs = self.instrument_table()
        body = self.song_body()

        lines = []
        add = lines.append
        add("; Generated by the NES Music Toolkit from NMT-IR v%d. Do not edit."
            % ir.IR_VERSION)
        add("; Target: FamiStudio Sound Engine, ca65, NTSC, 2A03 only.")
        add("; asset_id: %s" % (self.score.asset_id or "(none)"))
        add("; source_revision: %s" % (self.score.source_revision or "(none)"))
        add("; title: %s" % self.score.title)
        add("; tempo: %g BPM, %s" % (self.score.tempo_bpm,
                                     self.score.time_signature))
        add("; length: %d frames; loop: %s"
            % (self.score.length_frames,
               "frame %d" % self.score.loop_frame
               if self.score.loop_frame is not None else "none"))
        add("")
        add('.segment "MUSICDATA"')
        add("")
        add(".export music_data_%s" % self.name)
        add("music_data_%s:" % self.name)
        add("\t.byte 1\t\t\t; one song")
        add("\t.word %s" % self._label("instruments"))
        # The engine reads the sample-list pointer unconditionally, so the
        # label must exist even with DPCM compiled out. The -4 bias matches the
        # exporter: the list is indexed from one, four bytes per entry.
        add("\t.word %s-4" % self._label("samples"))
        for row in self.song_pointer_row():
            add(row)
        add("")
        add("%s:" % self._label("instruments"))
        if not self.score.instruments:
            add("\t.word %s%d, %s%d, %s%d, %s%d\t; placeholder"
                % (self._label("env"), self._env(DEFAULT_PITCH_OR_RELEASE_ENV),
                   self._label("env"), self._env(DEFAULT_ENV),
                   self._label("env"), self._env(DEFAULT_DUTY_ENV),
                   self._label("env"),
                   self._env(DEFAULT_PITCH_OR_RELEASE_ENV)))
        for inst, (v, a, d, p) in zip(self.score.instruments, inst_envs):
            add("\t.word %s%d, %s%d, %s%d, %s%d\t; %s"
                % (self._label("env"), v, self._label("env"), a,
                   self._label("env"), d, self._label("env"), p, inst.name))
        add("")
        add("%s:" % self._label("samples"))
        add("\t.byte 0, 0, 0, 0\t; no DPCM samples; the list must still exist")
        add("")
        # NTSC-only tempo envelope: counter 1, one entry, immediate loop. See
        # the module docstring for why the content cannot matter here.
        add("%s:" % self._label("tempo_env"))
        add("\t.byte $00, $01, $80")
        add("")
        for line in self.envelope_lines():
            add(line)
        add("")
        lines.extend(body)

        # THE COMPLETE SEGMENT, not just the streams. This used to total only
        # phrases, channels and envelopes, omitting the header, the song
        # record, the instrument table, the sample stub and the tempo
        # envelope -- 58 bytes for a four-instrument song, which is 14% of it.
        # `tools/verify_accounting.py` checks this figure against the
        # assembled MUSICDATA segment and a test asserts they agree.
        instruments = max(1, len(self.score.instruments))
        self.stats["instrument_table_bytes"] = \
            INSTRUMENT_RECORD_BYTES * instruments
        self.stats["fixed_overhead_bytes"] = (
            COLLECTION_HEADER_BYTES + SONG_RECORD_BYTES
            + SAMPLE_STUB_BYTES + TEMPO_ENV_BYTES)
        self.stats["stream_bytes"] = (self.stats["phrase_bytes"]
                                      + self.stats["channel_bytes"]
                                      + self.stats["envelope_bytes"])
        total = (self.stats["stream_bytes"]
                 + self.stats["instrument_table_bytes"]
                 + self.stats["fixed_overhead_bytes"])
        self.stats["total_data_bytes"] = total
        if self.data_budget_bytes is not None and total > self.data_budget_bytes:
            raise EmitError(
                "the compiled music data is %d bytes and the budget is %d "
                "(phrases %d, channels %d, envelopes %d, instrument table %d, "
                "fixed overhead %d)"
                % (total, self.data_budget_bytes, self.stats["phrase_bytes"],
                   self.stats["channel_bytes"], self.stats["envelope_bytes"],
                   self.stats["instrument_table_bytes"],
                   self.stats["fixed_overhead_bytes"]))
        return "\n".join(lines) + "\n"

    # ----------------------------------------------------------- channels
    def _silent_stream(self, chan):
        """A silent, SELF-LOOPING stream, COMMENSURATE with the song's loop.

        Not a bare end-of-song opcode: `@opcode_end_song` sets the pause flag
        and then falls through to `@read_byte`, so it consumes one more byte
        before returning -- with a bare $44 at the end of the segment that byte
        is whatever the linker put next, and the engine executed it. Measured:
        a DPCM build died on `undocumented opcode $FF at $6000`, which is
        PRG-RAM.

        THE LOOP PERIOD MATTERS, and getting it wrong cost HMP-1 a
        qualification result rather than a wrong sound.

        This stream used to be one maximal 64-frame empty run looping on
        itself, for any song. An unused channel therefore read two bytes once
        every 64 frames -- cheap, but on a 64-frame cycle of its OWN that has
        nothing to do with the song's. When the song's loop length is not a
        multiple of 64 the two are incommensurate: the phase of the silent
        channel's cycle shifts every pass and the per-frame cost series only
        repeats after lcm(loop, 64) frames.

        Measured on `bench7_expression`: a 433-frame loop with the noise and
        DPCM channels unused. 433 mod 64 = 49, so 21 of 433 frames differed
        between every pair of consecutive loop passes, for ever -- the true
        period is lcm(433, 64) = 27,712 frames, about 7.7 minutes. The
        qualifier correctly reported SAMPLED and the composition could never
        have been qualified PERIODIC whatever was written in it: ablating the
        volume slides, the tempo change and the note releases in turn changed
        nothing at all, because none of them was the cause.

        So the silent stream is now built to occupy EXACTLY the song's loop
        period before looping, which makes it commensurate by construction. It
        costs a handful of extra bytes on a long loop -- one byte per 64 frames
        instead of one byte total -- and it is what lets a looping song obtain
        a periodic bound at all.
        """
        label = self._song_label(chan, "_silent")
        period = None
        if self.score.loop_frame is not None:
            period = self.score.length_frames - self.score.loop_frame
        if not period or period < 1:
            # A song that does not loop has no period to be commensurate with,
            # and its silent channels are never compared pass to pass.
            return [("label", label), ("b", 0x80 | (63 << 1) | 1),
                    ("b", OP_LOOP), ("word", label)]
        out = [("label", label)]
        for byte in _empty_run_bytes(period):
            out.append(("b", byte))
        out.append(("b", OP_LOOP))
        out.append(("word", label))
        return out

    def _encode_channel(self, chan, phrase_streams):
        items = self.score.channels.get(chan, [])
        if (chan == "dpcm" and not self.dpcm_support) or not items:
            return self._silent_stream(chan)

        out = []
        loop_label = None
        at = 0
        # When a channel selects ONE instrument and never changes it, the
        # selection can sit BEFORE the loop label: the engine keeps the
        # instrument in RAM, so looping back does not need to re-select it.
        # That saves a byte and, more usefully, takes an instrument change off
        # the loop seam -- the frame where every channel takes its jump and
        # reads its first row at once, and normally the dearest frame in a
        # looping song. Only safe for a single-instrument channel: a channel
        # that switches would loop back holding the LAST instrument, not the
        # first.
        selections = [e for e in self.score.flatten().get(chan, [])
                      if e.kind == "instrument"]
        used = {e.instrument for e in selections}

        hoist_instrument = None
        if self.score.loop_frame == 0 and len(used) == 1 and selections \
                and selections[0].frame == 0:
            hoist_instrument = selections[0].instrument
            out.append(("b", 0x80 | (self.score.instrument_index(
                hoist_instrument) << 1)))

        # RESTORING THE INSTRUMENT ON A LOOP RETURN.
        #
        # A loop is a jump into the channel stream, and the engine keeps the
        # selected instrument in RAM across it. So the instrument a channel
        # holds when it arrives back at the loop label is the LAST one the
        # stream selected, not the one the score has in effect at the loop
        # frame. Those differ on any channel that changes instrument after its
        # loop point, and the channel then plays its second pass -- and every
        # pass after it -- with the wrong instrument. If the two agree, as they
        # do on a single-instrument channel, nothing need be emitted and the
        # seam stays as cheap as it was.
        #
        # A selection emitted at the loop label is also read on the first pass
        # through, where it re-selects the instrument already in effect there,
        # so it is correct in both arrivals rather than only the second.
        #
        # It is only needed when nothing in the stream re-establishes the
        # instrument at the loop frame itself. A score that selects AT the loop
        # frame -- the common shape, since a loop usually starts a section and a
        # section usually names its instrument -- already emits one there, and
        # the only thing required is that the select not be SUPPRESSED against
        # state that the loop path invalidates. That case costs no bytes and
        # leaves the seam exactly as it was.
        at_loop = None
        for e in selections:
            if self.score.loop_frame is not None \
                    and e.frame <= self.score.loop_frame:
                at_loop = e.instrument
        at_end = selections[-1].instrument if selections else None
        reselects_at_loop = any(
            e.frame == self.score.loop_frame and e.instrument == at_loop
            for e in selections)
        restore = None
        if at_loop is not None and at_loop != at_end and not reselects_at_loop:
            restore = at_loop

        # `selected` is what the channel provably holds at this point in the
        # stream, and it is what lets a redundant select be SUPPRESSED. It
        # carries across item boundaries, which are reached only in sequence --
        # except the loop label, which is also reached from the end of the
        # stream, so the knowledge is re-established there and nowhere else.
        selected = hoist_instrument

        def open_loop():
            nonlocal loop_label, selected
            loop_label = self._song_label(chan, "_loop")
            out.append(("label", loop_label))
            if restore is not None:
                out.append(("b", 0x80 | (self.score.instrument_index(
                    restore) << 1)))
                self.stats["loop_instrument_restored"] = \
                    self.stats.get("loop_instrument_restored", 0) + 1
                selected = restore
            elif at_loop is not None and at_loop == at_end:
                # The stream ends holding what the loop frame wants, so the
                # knowledge survives the jump and a redundant select can still
                # be suppressed -- which is what the hoist relies on.
                selected = at_loop
            else:
                # Reached from two places that hold different instruments:
                # nothing is known here and nothing may be suppressed.
                selected = None

        for item in items:
            if self.score.loop_frame is not None \
                    and at == self.score.loop_frame and loop_label is None:
                open_loop()
            if item.kind == "call":
                key = "%s@%s" % (item.phrase, chan)
                rows, _stream = phrase_streams[key]
                repeats = item.repeat
                # AT THE LOOP POINT, INLINE THE FIRST REPETITION.
                #
                # The loop seam is the dearest frame in a looping song: every
                # channel takes its jump and reads its first row in the same
                # update. When the loop target is a phrase REFERENCE the
                # channel does three opcode dispatches there -- the loop jump,
                # then `set_reference`, then the phrase's first row -- because
                # `@opcode_set_reference` falls through to `@read_byte` rather
                # than ending the row.
                #
                # Measured on the HMP-2 demonstration arrangements, which reach
                # 100% phrase reuse on all four channels: every one of them
                # peaked at the seam, at 3,436 to 3,833 cycles against a median
                # near 1,650, and four of the five therefore exceeded the
                # 3,500-cycle hard limit once sound effects were mixed in. The
                # HMP-1 demonstration, whose loop point lands on inline events,
                # peaked mid-song at 2,582.
                #
                # So pattern reuse trades data size for peak CPU on exactly one
                # frame, and inlining just the first repetition buys the peak
                # back for the cost of one phrase's bytes per channel. The
                # phrase is still shared by every other call site; if there are
                # none left, `song_body` drops it entirely.
                if (self.inline_at_loop
                        and self.score.loop_frame is not None
                        and at == self.score.loop_frame and repeats >= 1):
                    phrase = self.score.phrases[key]
                    _r, inline_stream = self._encode_events(
                        chan, phrase.events, phrase.length_frames,
                        already_selected=selected,
                        boundary_reachable=False)
                    out.extend(inline_stream)
                    repeats -= 1
                    self.stats["loop_inlined"] = \
                        self.stats.get("loop_inlined", 0) + 1
                # The engine has no repeat count for a reference, so a repeated
                # call is `repeat` four-byte references. Four bytes against the
                # phrase inlined again is still a large saving for anything
                # longer than two rows.
                for _ in range(repeats):
                    out.append(("b", OP_SET_REFERENCE))
                    out.append(("b", rows))
                    out.append(("word", self._phrase_label(key)))
                    self.stats["references"] += 1
                    self._referenced.add(key)
                # A PHRASE CAN SELECT TOO. Whatever a phrase leaves selected
                # is what the channel holds when the reference returns, so the
                # knowledge has to follow it out; otherwise the next item would
                # suppress a select against a stale answer. A phrase that
                # selects nothing leaves the state alone, which is exactly the
                # inheritance the engine implements.
                after = _last_selection(self.score.phrases[key].events)
                if after is not None:
                    selected = after
            else:
                _rows, stream = self._encode_events(
                    chan, item.events, item.length_frames,
                    already_selected=selected)
                out.extend(stream)
                after = _last_selection(item.events)
                if after is not None:
                    selected = after
            at += item.length_frames

        if loop_label is None and self.score.loop_frame is not None \
                and self.score.loop_frame == at:
            open_loop()

        if loop_label:
            out.append(("b", OP_LOOP))
            out.append(("word", loop_label))
        else:
            # `@opcode_end_song` sets the pause flag and then FALLS THROUGH to
            # `@read_byte`, so whatever follows it is read in the same update.
            # Pointing a loop straight back at the end-song byte therefore
            # spins for ever inside one call and the ROM hangs -- measured, and
            # found by the `loop_replaced_by_end` negative control, which could
            # not discriminate anything because the ROM it built never got past
            # the first frame.
            #
            # The terminator is instead: end-song, a 64-frame empty run, then a
            # loop back to THE EMPTY RUN. The empty run sets a repeat count and
            # returns, so each update does a bounded amount of work and the
            # channel stays quiet for ever.
            park_label = self._song_label(chan, "_park")
            out.append(("b", OP_END_SONG))
            out.append(("label", park_label))
            out.append(("b", 0x80 | (63 << 1) | 1))
            out.append(("b", OP_LOOP))
            out.append(("word", park_label))
        return out

    def _encode_events(self, chan, events, frames, already_selected=None,
                       boundary_reachable=True):
        """Encode one run of events occupying `frames` frames.

        Returns (rows, stream). A ROW is a frame on which the engine reads
        data; `famistudio_chn_ref_len` counts exactly those, so the count is
        produced here rather than derived later.

        State elision -- skipping a redundant instrument, volume or duty byte
        -- is deliberately scoped to ONE run and reset at every boundary. A
        phrase is emitted once and referenced from several places with
        different inherited state, so eliding across a boundary would be
        correct at the call site that was compiled and wrong at the others.
        """
        lane = _build_lane(chan, events, frames)
        state = {"instrument": already_selected, "volume": None, "duty": None}

        # A ZERO-FRAME ITEM STILL CARRIES STATE.
        #
        # A channel-level `@instrument` compiles to an events item of length
        # ZERO -- `mml.py` emits an item whenever it has events, whatever the
        # length -- and `for f in range(frames)` never runs when frames is 0,
        # so every event in such an item used to be discarded silently, with no
        # diagnostic. On a channel whose only selection is written that way
        # that dropped the ONLY instrument select, and a channel that never
        # selects an instrument sounds nothing at all: the HMP-5-R2
        # silent-channel defect. `_encode_channel`'s hoist concealed it for the
        # most common shape (loop at frame 0, one instrument, selected at frame
        # 0) and for nothing else.
        #
        # Emitting the bytes with no row of their own is exactly right: every
        # state opcode falls through to `@read_byte` rather than ending the
        # row, which is what lets one row carry a selection AND a note, so the
        # engine applies them and reads straight on into whatever the next item
        # put there, in the same update.
        #
        # Events that need a frame to happen in -- notes, rests, releases,
        # slides, volume slides -- cannot be honoured in zero frames. They are
        # counted so the loss is visible instead of silent.
        #
        # A zero-frame item is only the DEGENERATE case of a more general one:
        # an event at frame `frames`, the boundary the item shares with the
        # next. `_build_lane` deliberately allocates frames + 1 entries and
        # keeps such events -- `if f > frames: continue` admits f == frames --
        # but `for f in range(frames)` never reads the last entry, so they were
        # dropped for every item length, not just zero. SC-05 measures it: a
        # channel that rests a bar and then selects an instrument puts the
        # selection at frame 120 of a 120-frame item and lost it. The boundary
        # is handled once, after the loop, which is also where a zero-frame
        # item's only frame lands.
        out = []
        rows = 0
        pending_empty = 0

        def flush_empty():
            nonlocal pending_empty, rows
            for byte in _empty_run_bytes(pending_empty):
                out.append(("b", byte))
                rows += 1
            pending_empty = 0

        for f in range(frames):
            row = self._state_row(chan, lane, f, state)
            if lane.release[f]:
                if not self.use_release_notes:
                    raise EmitError("the score releases a note but this build "
                                    "has FAMISTUDIO_USE_RELEASE_NOTES off")
                row.append(("b", OP_RELEASE_NOTE))

            if lane.slide[f] is not None:
                if not self.use_slide:
                    raise EmitError("the score uses a slide but this build has "
                                    "FAMISTUDIO_USE_SLIDE_NOTES off")
                # The slide opcode's three operands ARE the note: the
                # exporter emits no separate note byte after it
                # (`if (!emittedSlideNote)` in FamitoneMusicFile.cs).
                row.extend(self._slide_row(chan, lane, f))
            elif lane.note[f] is not None:
                _note_byte(chan, lane.note[f], row)
            elif lane.stop[f]:
                row.append(("b", 0x00))

            if row:
                flush_empty()
                out.extend(row)
                rows += 1
            else:
                pending_empty += 1

        flush_empty()

        # THE BOUNDARY FRAME. Frame `frames` of this item is frame 0 of the
        # next one, so state set there belongs at the END of this item's
        # stream: the engine applies it and reads straight on into the next
        # item's first row, in the same update. It occupies no row of its own
        # and so does not change `rows`, which is what a phrase reference's
        # length counter counts.
        #
        # Events that need a frame cannot be placed here -- there is no frame
        # left in this item and the next item's own row 0 would be read in the
        # same update -- so they are counted rather than mis-placed. A bare
        # release written after a channel's last note is the usual case.
        timed = [lane.note[frames] is not None, lane.stop[frames],
                 lane.release[frames], lane.slide[frames] is not None,
                 lane.volume_slide[frames] is not None]
        if any(timed):
            self.stats["events_without_a_frame"] = \
                self.stats.get("events_without_a_frame", 0) + sum(timed)
            lane.volume_slide[frames] = None    # needs frames it does not have

        if not boundary_reachable:
            # INSIDE A PHRASE THE BOUNDARY IS UNREACHABLE. A reference plays
            # exactly `famistudio_chn_ref_len` rows and then restores the
            # channel pointer, so bytes written after the last row are never
            # read: emitting them here would be dead weight AND would look, to
            # anything inspecting the data, like a selection that happens.
            # Nor can the call site emit them, because under a repeated call
            # the state has to take effect between repetitions and the call
            # site is only reached after the last one. So it is refused, with
            # the fix named, rather than compiled into something inaudible.
            if lane.instrument[frames] is not None:
                raise EmitError(
                    "a phrase on %s selects instrument %r at its very last "
                    "frame, where the engine's reference row counter has "
                    "already expired and the selection can never be read. "
                    "Move the selection out of the pattern, to the channel, "
                    "where it becomes the first thing read after the "
                    "reference returns"
                    % (chan, lane.instrument[frames]))
            return rows, out

        out.extend(self._state_row(chan, lane, frames, state))
        return rows, out

    def _state_row(self, chan, lane, f, state):
        """The state-setting prefix of one row.

        Instrument, volume, volume slide, duty, vibrato and arpeggio -- every
        opcode that FALLS THROUGH to `@read_byte` instead of ending the row,
        which is what lets a single row carry a selection and then a note.

        Separated from `_encode_events` so a zero-frame item can emit exactly
        this prefix and nothing else. The ORDER of the blocks is part of the
        emitted byte stream and a baseline test compares it, so the sequence
        here is the sequence the engine reads.

        `state` holds the elision bookkeeping -- the instrument, volume and
        duty last written -- and is updated in place. Its scope is one run,
        reset at every boundary, for the reason `_encode_events` documents.
        """
        row = []
        if lane.instrument[f] is not None \
                and lane.instrument[f] != state["instrument"]:
            idx = self.score.instrument_index(lane.instrument[f])
            row.append(("b", 0x80 | (idx << 1)))
            state["instrument"] = lane.instrument[f]
        if lane.volume[f] is not None and lane.volume[f] != state["volume"]:
            if not self.use_volume_track:
                raise EmitError(
                    "the score uses the channel volume track but this "
                    "build has FAMISTUDIO_USE_VOLUME_TRACK off")
            row.append(("b", OP_VOLUME_BITS | (lane.volume[f] & 0x0F)))
            state["volume"] = lane.volume[f]
        if lane.volume_slide[f] is not None:
            if not (self.use_volume_track and self.use_volume_slides):
                raise EmitError(
                    "the score uses a volume slide but this build has "
                    "FAMISTUDIO_USE_VOLUME_SLIDES off")
            row.extend(self._volume_slide_row(lane, f, state["volume"]))
            state["volume"] = lane.volume_slide[f][0]
        if lane.duty[f] is not None and lane.duty[f] != state["duty"]:
            if not self.use_duty_effect:
                raise EmitError(
                    "the score uses the duty-cycle effect but this build "
                    "has FAMISTUDIO_USE_DUTYCYCLE_EFFECT off")
            row.append(("b", OP_DUTY_CYCLE))
            row.append(("b", lane.duty[f] & 0x03))
            state["duty"] = lane.duty[f]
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
                row.append(("word", "%s%d" % (self._label("env"), env)))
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
                row.append(("word", "%s%d" % (self._label("env"), env)))
        return row

    def _volume_slide_row(self, lane, f, last_volume):
        """`$51 <step> <target << 4>`.

        `famistudio_chn_volume_track` is a 4.4 fixed-point byte -- the
        volume-track opcode stores `v << 4` -- and the slide adds `step` to it
        once per frame, stopping at or past the target. The step is
        `ceil(|delta << 4| / frames) * -sign(delta)` with
        `delta = from - target`, exactly as `ComputeVolumeSlideNoteParams`
        computes it (Channel.cs, read 2026-12-16).
        """
        target, frames = lane.volume_slide[f]
        start = last_volume if last_volume is not None else 15
        delta = start - target
        if delta == 0:
            return [("b", OP_VOLUME_BITS | (target & 0x0F))]
        step = int(math.ceil(abs(delta << 4) / max(1, frames))) \
            * (-1 if delta > 0 else 1)
        if not (-128 <= step <= 127):
            raise EmitError(
                "a volume slide from %d to %d over %d frames needs a step of "
                "%d, outside the engine's signed byte. Lengthen the slide"
                % (start, target, frames, step))
        return [("b", OP_VOLUME_BITS | (start & 0x0F)),
                ("b", OP_VOLUME_SLIDE), ("b", step & 0xFF),
                ("b", (target << 4) & 0xFF)]

    def _slide_row(self, chan, lane, f):
        target, dur = lane.slide[f]
        # The sliding note has to come from somewhere: the engine's slide
        # opcode carries BOTH endpoints, so the previously attacked note on
        # this channel is the origin. A slide with nothing sounding is an
        # author error and is refused rather than sliding from whatever the
        # channel happened to hold.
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
        for idx, midi in ((from_idx, origin), (to_idx, target)):
            if not (1 <= idx <= NOTE_TABLE_LAST):
                raise EmitError(
                    "a slide endpoint MIDI %d maps to note-table index %d on "
                    "%s, outside 1..%d" % (midi, idx, chan, NOTE_TABLE_LAST))
            if _famistudio_period(idx) > 0x7FF:
                raise EmitError(
                    "a slide endpoint MIDI %d on %s needs an APU period the "
                    "eleven-bit timer cannot hold" % (midi, chan))
        if dur <= 0:
            raise EmitError("a slide needs a duration in frames")
        # THE STEP IS IN PERIOD UNITS AND ITS SIGN IS INVERTED, and getting
        # either wrong looks like a working slide that arrives instantly.
        # `ComputeSlideNoteParams` (Channel.cs, read 2026-12-16):
        #
        #     pitchDelta = noteTable[from] - noteTable[to]
        #     stepSize   = ceil(|pitchDelta| / frames) * -sign(pitchDelta)
        #
        # so a slide UP, which lowers the period, carries a NEGATIVE step. A
        # first version computed the step from the semitone indices and scaled
        # by 16; the sign came out positive, the engine's "stop when the offset
        # crosses zero" test fired on the first frame, and the note snapped to
        # its target and held. The `slides` oracle is what caught it.
        if chan == "noise":
            pitch_delta = from_idx - to_idx
        else:
            pitch_delta = _famistudio_period(from_idx) - _famistudio_period(to_idx)
        if pitch_delta == 0:
            return [("b", OP_SLIDE), ("b", 0),
                    ("b", from_idx), ("b", to_idx)]
        step = int(math.ceil(abs(pitch_delta) / float(max(1, dur)))) \
            * (-1 if pitch_delta > 0 else 1)
        if not (-128 <= step <= 127):
            raise EmitError(
                "a slide from MIDI %d to MIDI %d over %d frames needs a step "
                "of %d period units, outside the engine's signed byte. "
                "Lengthen the slide or narrow the interval"
                % (origin, target, dur, step))
        return [("b", OP_SLIDE), ("b", step & 0xFF),
                ("b", from_idx), ("b", to_idx)]


def _stream_bytes(stream):
    return sum(1 if kind == "b" else (2 if kind == "word" else 0)
               for kind, _ in stream)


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
    out = [ch if ch.isalnum() else "_" for ch in text]
    return "".join(out).strip("_").lower() or "song"


def emit(score, **kwargs):
    return FamiStudioEmitter(score, **kwargs).emit()
