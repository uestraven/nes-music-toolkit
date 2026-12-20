#!/usr/bin/env python3
"""NMT-MML v3 -- the human- and agent-readable composition language.

The full specification, including why MML was extended rather than a notation
invented, is `docs/MUSIC_LANGUAGE.md`. This module is the implementation.

WHAT v3 ADDS OVER v2
====================

  * **Shared instrument libraries.** `#IMPORT instruments` pulls in a library of
    NMT-INST definitions and `@lead.clear` references one by its stable id.
    Only the instruments a composition actually plays are embedded in its
    compiled data, so importing a twenty-three instrument library costs nothing
    for the twenty it does not use. HMP-2 section 14.
  * **Tuplets.** `{c d e}4` plays three notes in the time of one quarter note.
    The group is parsed at its natural lengths and then SCALED onto the
    requested total, so the total duration is exact by construction and the
    ordering cannot change. HMP-2 section 14 requires both.
  * **Declared instrument ranges are enforced.** A note outside the range its
    instrument declares is an error naming both, rather than a note that plays
    at a pitch the instrument was never voiced for.

Every v1 and v2 construct still parses and means the same thing.

WHAT v2 ADDED OVER v1
=====================

  * **Pattern structure survives.** A `@pattern` reference or a `[...]*n`
    block becomes a CALL in the canonical representation rather than being
    expanded, so the playback engine's own pattern-reference opcodes can be
    reached. HMP-1 section 5.
  * **Note release** -- `c2^8` releases an eighth into a half note; a bare `^`
    releases the sounding note at that point.
  * **Volume slides** -- `v4:8` slides the channel volume to 4 over an eighth.
  * **LilyPond-style relative octaves** -- `#OCTAVE_MODE relative`, opt-in,
    because accumulated `<`/`>` drift is what sent a HMP-0 benchmark to a pitch
    the triangle cannot play.
  * **A frame grid** -- `#FRAME_GRID on` realises the tempo as a whole number
    of frames per beat, which makes every repetition of a phrase byte-identical
    and therefore reusable. Off by default, so HMP-0 compositions keep their
    exact HMP-0 timing.

Every v1 construct still parses and means the same thing. `#FORMAT 1` sources
are accepted; see `_directive`.
"""
import re
import pathlib

from . import ir
from . import instrument as inst_mod

# The composition language's own version, which is NOT the IR's: the language
# gained imports and tuplets at HMP-2 without the canonical representation
# changing shape, and conflating the two would force an IR migration for a
# syntax addition.
MML_VERSION = 3
SUPPORTED_MML_FORMATS = (1, 2, 3)

NOTE_SEMITONES = {"c": 0, "d": 2, "e": 4, "f": 5, "g": 7, "a": 9, "b": 11}
NOTE_ORDER = "cdefgab"
CHANNEL_ALIASES = {
    "PULSE1": "pulse1", "PULSE2": "pulse2", "TRIANGLE": "triangle",
    "NOISE": "noise", "DPCM": "dpcm", "SQUARE1": "pulse1",
    "SQUARE2": "pulse2", "TRI": "triangle", "DMC": "dpcm",
}
OCTAVE_MODES = ("mml", "relative")

# Command letters and note letters a pattern name may not be, because a
# channel line would read it as music. Refused at the declaration, where the
# author can see why, rather than resolved by precedence.
RESERVED_NAMES = frozenset(
    list("rpnolvwt") + ["end", "absolute", "relative"])


class MMLError(Exception):
    def __init__(self, message, line=None, col=None, source=None):
        self.message = message
        self.line = line
        self.col = col
        self.source = source
        where = ""
        if source:
            where += "%s:" % source
        if line is not None:
            where += "%d:" % line
        if col is not None:
            where += "%d:" % col
        super().__init__("%s %s" % (where, message) if where else message)


class _Cursor:
    """A character cursor over one channel's token text, tracking position so
    every diagnostic can name the line and column the author actually typed."""

    def __init__(self, text, line, col, source):
        self.text = text
        self.i = 0
        self.line = line
        self.col = col
        self.source = source

    def eof(self):
        return self.i >= len(self.text)

    def peek(self, n=0):
        j = self.i + n
        return self.text[j] if j < len(self.text) else ""

    def peek_in(self, chars):
        """True when the next character is one of `chars`.

        This exists because `cur.peek() in "+#-"` reads correctly and is
        WRONG: at end of input `peek()` returns the empty string, and
        `"" in "+#-"` is True in Python, so the caller walks off the end. The
        parser uses this helper everywhere instead and never tests membership
        against a string directly.
        """
        ch = self.peek()
        return bool(ch) and ch in chars

    def take(self):
        ch = self.text[self.i]
        self.i += 1
        if ch == "\n":
            self.line += 1
            self.col = 1
        else:
            self.col += 1
        return ch

    def error(self, message):
        return MMLError(message, self.line, self.col, self.source)

    def take_int(self):
        start = self.i
        while not self.eof() and self.peek().isdigit():
            self.take()
        if self.i == start:
            return None
        return int(self.text[start:self.i])

    def take_signed_int(self):
        sign = 1
        if self.peek_in("-"):
            self.take()
            sign = -1
        elif self.peek_in("+"):
            self.take()
        value = self.take_int()
        if value is None:
            return None
        return sign * value

    def take_name(self):
        """A name, which since v3 may contain DOTS so that a library id reads
        as one token.

        Dots are safe to admit here even though a dotted note length ends in
        one: this is called speculatively at every alphabetic character to test
        for a pattern name, and the cursor is rewound whenever the name turns
        out not to be one. Admitting a trailing dot therefore widens only the
        span that gets rewound.
        """
        start = self.i
        while not self.eof():
            if self.peek().isalnum() or self.peek_in("_-"):
                self.take()
            elif self.peek_in(".") and (self.peek(1).isalnum()
                                        or self.peek(1) == "_"):
                # A dot is part of the name only when something name-like
                # follows it, so a dotted note length (`c4.`) never has its dot
                # eaten and the cursor and the returned text always agree.
                self.take()
            else:
                break
        return self.text[start:self.i]


class _ChannelState:
    def __init__(self, ticks_per_beat, octave_mode):
        self.ticks_per_beat = ticks_per_beat
        self.octave_mode = octave_mode
        self.octave = 4
        self.default_length = 4          # a quarter note
        self.instrument = None
        self.tick = 0
        # `relative` mode's reference pitch. LilyPond starts from the F below
        # middle C; MML mode ignores this entirely.
        self.last_note = 65              # F4


class _Mark:
    """A top-level phrase or repeat invocation, recorded for reuse.

    Each repetition is (start_tick, end_tick, start_index, end_index). The
    INDEX range matters as much as the tick range: a command written
    immediately before a pattern reference lands on the same tick as the
    pattern's first note, and only the order in which the parser saw them says
    which side of the boundary it belongs to. Keying on ticks alone pulled a
    channel's `@instrument` selection inside the phrase and forced a
    specialised duplicate of every first invocation.
    """

    def __init__(self, name, repeats):
        self.name = name
        self.repeats = repeats
        self.start_tick = repeats[0][0] if repeats else 0
        self.end_tick = repeats[-1][1] if repeats else self.start_tick
        self.start_index = repeats[0][2] if repeats else 0
        self.end_index = repeats[-1][3] if repeats else 0


class Parser:
    def __init__(self, text, source="<string>", library=None,
                 search_root=None):
        self.lines = text.splitlines()
        self.source = source
        self.score = ir.Score()
        self.octave_mode = "mml"
        self.frame_grid = False
        self.patterns = {}
        self._channel_text = {}          # channel -> [(line, col, text)]
        self.stats = {}                  # reported by the CLI
        # Imported instrument definitions, by id. An import makes an instrument
        # AVAILABLE; only a `@reference` to it embeds it in the score, so the
        # cost of a library is paid per instrument used and not per instrument
        # offered.
        self.library = library if library is not None else inst_mod.Library()
        self.imported_paths = []
        self.imported = []
        # HMP-5.5: an OPTIONAL analysis collector. The canonical representation
        # is frame-based -- it carries no authored ticks, no source locations
        # and no phrase ancestry -- and HMP-5.5 section F.1 forbids recovering
        # musical ticks by reversing rounded frame values when the authored
        # timing is still available. It is available HERE, before FrameClock
        # rounds anything, so the analyzer collects it here rather than
        # implementing a second parser.
        #
        # When this is None the collector costs one branch per emitted event
        # and NOTHING is recorded. The IR this parser produces is identical
        # either way, which a test asserts by compiling with and without it and
        # comparing the emitted bytes.
        self.analysis = None
        self._used_defs = {}             # IR name -> InstrumentDef
        self._search_root = pathlib.Path(search_root) if search_root \
            else (pathlib.Path(source).parent if source not in
                  ("<string>", "<test>") else pathlib.Path.cwd())

    # ------------------------------------------------------------- phase 1
    def _collect(self):
        """Directives, instrument and pattern blocks, and the raw text of each
        channel. Separate from parsing so a channel may reference a pattern or
        instrument declared later in the file: an author ordering a file
        musically should not have to order it for the parser."""
        i = 0
        current_channel = None
        while i < len(self.lines):
            raw = self.lines[i]
            lineno = i + 1
            line = raw.split(";")[0].rstrip()
            stripped = line.strip()
            if not stripped:
                i += 1
                continue

            if stripped.startswith("#"):
                self._directive(stripped, lineno)
                current_channel = None
                i += 1
                continue

            if stripped.startswith("@instrument") or stripped.startswith("@pattern"):
                block, i = self._gather_block(i)
                if stripped.startswith("@instrument"):
                    self._instrument(block, lineno)
                else:
                    self._pattern(block, lineno)
                current_channel = None
                continue

            m = re.match(r"^([A-Za-z0-9_]+)\s*:\s*(.*)$", stripped)
            if m and m.group(1).upper() in CHANNEL_ALIASES:
                current_channel = CHANNEL_ALIASES[m.group(1).upper()]
                self._channel_text.setdefault(current_channel, [])
                if m.group(2):
                    self._channel_text[current_channel].append(
                        (lineno, 1, m.group(2)))
                i += 1
                continue

            if current_channel is None:
                raise MMLError("expected a directive, a block or a channel "
                               "label, found %r" % stripped[:24],
                               lineno, 1, self.source)
            indent = len(raw) - len(raw.lstrip())
            self._channel_text[current_channel].append(
                (lineno, indent + 1, stripped))
            i += 1

    def _gather_block(self, i):
        block = []
        start = i
        while i < len(self.lines):
            line = self.lines[i].split(";")[0].rstrip()
            block.append((i + 1, line))
            if line.strip() == "end":
                return block, i + 1
            i += 1
        raise MMLError("block opened here was never closed with 'end'",
                       start + 1, 1, self.source)

    def _directive(self, text, lineno):
        m = re.match(r"^#([A-Za-z_]+)\s*(.*)$", text)
        if not m:
            raise MMLError("malformed directive %r" % text, lineno, 1,
                           self.source)
        name, value = m.group(1).upper(), m.group(2).strip()
        quoted = value[1:-1] if len(value) >= 2 and value[0] == value[-1] == '"' \
            else value
        if name == "TITLE":
            self.score.title = quoted
        elif name == "AUTHOR":
            self.score.author = quoted
        elif name == "ASSET_ID":
            self.score.asset_id = quoted
        elif name == "NOTE":
            self.score.notes.append(quoted)
        elif name == "TEMPO":
            self.score.tempo_bpm = float(value)
        elif name == "TIME":
            if not re.match(r"^\d+/\d+$", value):
                raise MMLError("time signature %r is not of the form N/D"
                               % value, lineno, 1, self.source)
            self.score.time_signature = value
        elif name == "KEY":
            self.score.key = quoted
        elif name == "TICKS_PER_BEAT":
            self.score.ticks_per_beat = int(value)
        elif name == "OCTAVE_MODE":
            if value not in OCTAVE_MODES:
                raise MMLError(
                    "octave mode %r is not one of %s" % (value,
                                                         ", ".join(OCTAVE_MODES)),
                    lineno, 1, self.source)
            self.octave_mode = value
        elif name == "FRAME_GRID":
            if value not in ("on", "off"):
                raise MMLError("#FRAME_GRID takes on or off", lineno, 1,
                               self.source)
            self.frame_grid = (value == "on")
        elif name == "FORMAT":
            # A v1 source is still valid v3 source: every earlier construct
            # parses and means the same thing. The directive records what the
            # author wrote against, not what the toolkit speaks.
            try:
                written = int(value)
            except ValueError:
                raise MMLError("#FORMAT takes a version number, found %r"
                               % value, lineno, 1, self.source)
            if written not in SUPPORTED_MML_FORMATS:
                raise MMLError(
                    "#FORMAT %s; this toolkit speaks composition formats %s"
                    % (value,
                       ", ".join(str(v) for v in SUPPORTED_MML_FORMATS)),
                    lineno, 1, self.source)
        elif name == "IMPORT":
            self._import(quoted, lineno)
        else:
            raise MMLError("unknown directive #%s" % name, lineno, 1,
                           self.source)

    def _import(self, spec, lineno):
        """`#IMPORT instruments` or `#IMPORT instruments/pulse.nmtinst`.

        Resolved against the composition's own directory first and then against
        the working directory, so a score in `music/` can write
        `#IMPORT instruments` and mean the repository's library. Both
        candidates are named in the failure, because "file not found" without
        the paths tried is the least useful diagnostic a build can emit.
        """
        if not spec:
            raise MMLError("#IMPORT needs a path to an instrument library",
                           lineno, 1, self.source)
        tried = []
        target = None
        # The repository's canonical instrument directory is tried LAST, after
        # every existing location, so no composition that resolves today
        # resolves differently -- this can only succeed where it previously
        # failed. It exists so that a delivery whose library is imported into
        # `instruments/` resolves when the composition names it by bare file
        # name, which is what a Music Agent naturally writes.
        library_dir = pathlib.Path(__file__).resolve().parent.parent \
            / "instruments"
        for base in (self._search_root, self._search_root.parent,
                     pathlib.Path.cwd(), library_dir):
            candidate = (base / spec)
            tried.append(candidate.as_posix())
            if candidate.exists():
                target = candidate
                break
        if target is None:
            raise MMLError(
                "#IMPORT %r: no such instrument library. Tried: %s"
                % (spec, ", ".join(tried)), lineno, 1, self.source)
        try:
            loaded = inst_mod.Library.load(target)
        except inst_mod.InstrumentError as exc:
            raise MMLError("#IMPORT %r: %s" % (spec, exc), lineno, 1,
                           self.source)
        # Recorded so a playback cache can tell when an instrument library
        # changed underneath a composition. Without this the cache key covers
        # the .nmt and misses the .nmtinst files it depends on, and editing an
        # instrument would replay stale audio.
        self.imported_paths.append(target)
        for key in loaded:
            try:
                self.library.add(loaded.get(key))
            except inst_mod.InstrumentError as exc:
                raise MMLError(str(exc), lineno, 1, self.source)
        self.imported.append({"spec": spec, "path": target.as_posix(),
                              "instruments": len(loaded)})

    def _check_channel_fit(self, name, chan, cur):
        """An imported instrument must declare the channel it is selected on.

        Only checked for LIBRARY instruments, because a `@instrument` block
        declared inside a composition carries no channel list -- that is the
        difference the library format adds, and silently accepting a triangle
        instrument on a pulse channel would throw it away.
        """
        definition = self._used_defs.get(name)
        if definition is None:
            return
        if chan in definition.channels:
            return
        raise cur.error(
            "instrument %r (%s) declares compatibility with %s and is being "
            "selected on the %s channel. Its envelopes are written for a %s "
            "channel; a %s envelope set means something different here"
            % (name, definition.name, ", ".join(definition.channels), chan,
               definition.wave, definition.wave))

    def _check_note_range(self, state, chan, note, cur):
        """A note must lie inside its instrument's declared range."""
        definition = self._used_defs.get(state.instrument)
        if definition is None or definition.range_lo is None:
            return
        if definition.covers(note):
            return
        if chan == "noise":
            raise cur.error(
                "noise period index %d is outside the range %d..%d that "
                "instrument %r (%s) declares"
                % (note, definition.range_lo, definition.range_hi,
                   definition.id, definition.name))
        raise cur.error(
            "%s is outside the range %s..%s that instrument %r (%s) declares. "
            "Either transpose the part or select an instrument voiced for this "
            "register"
            % (inst_mod.note_name(note), inst_mod.note_name(definition.range_lo),
               inst_mod.note_name(definition.range_hi), definition.id,
               definition.name))

    def _use_library_instrument(self, instrument_id, cur):
        """Embed an imported instrument in the score on first reference.

        The IR name is the library id, so a compiled artifact names the
        definition it was built from and a catalogue can be joined to it by id
        alone.
        """
        if instrument_id in self._used_defs:
            return instrument_id
        try:
            definition = self.library.get(instrument_id)
        except inst_mod.InstrumentError as exc:
            raise cur.error(str(exc))
        self.score.instruments.append(definition.to_ir())
        self._used_defs[instrument_id] = definition
        return instrument_id

    def _instrument(self, block, lineno):
        header = block[0][1].strip().split()
        if len(header) != 2:
            raise MMLError("@instrument needs exactly one name", lineno, 1,
                           self.source)
        inst = ir.Instrument(name=header[1])
        for ln, line in block[1:-1]:
            s = line.strip()
            if not s:
                continue
            m = re.match(r"^([a-z_]+)\s*=\s*(.*)$", s)
            if not m:
                raise MMLError("expected 'field = value' inside @instrument %s"
                               % inst.name, ln, 1, self.source)
            field, value = m.group(1), m.group(2).strip()
            if field == "wave":
                if value not in ir.WAVES:
                    raise MMLError("wave %r is not one of %s"
                                   % (value, ", ".join(ir.WAVES)), ln, 1,
                                   self.source)
                inst.wave = value
            elif field in ("volume", "duty", "arpeggio", "pitch"):
                setattr(inst, field, self._envelope(value, ln))
            elif field == "pitch_mode":
                if value not in ("absolute", "relative"):
                    raise MMLError("pitch_mode must be absolute or relative",
                                   ln, 1, self.source)
                inst.pitch_relative = (value == "relative")
            else:
                raise MMLError(
                    "unknown instrument field %r. Fields are: wave, volume, "
                    "duty, arpeggio, pitch, pitch_mode" % field, ln, 1,
                    self.source)
        try:
            inst.validate()
        except ir.IRError as exc:
            raise MMLError(str(exc), lineno, 1, self.source)
        self.score.instruments.append(inst)

    def _envelope(self, value, lineno):
        """`1 2 3 | loop 2 | release 4`.

        Delegated to the instrument module so that the composition language and
        the instrument library format cannot drift apart: an envelope written
        in an `@instrument` block and the same envelope written in a
        `.nmtinst` file must mean exactly the same thing.
        """
        return inst_mod.parse_envelope(
            value, lambda msg: MMLError(msg, lineno, 1, self.source))

    def _pattern(self, block, lineno):
        header = block[0][1].strip().split()
        if len(header) != 2:
            raise MMLError("@pattern needs exactly one name", lineno, 1,
                           self.source)
        name = header[1]
        if re.match(r"^[a-g][+#\-]*[0-9]*\.*$", name) or name in RESERVED_NAMES:
            raise MMLError(
                "pattern name %r would also parse as music or as a command; "
                "choose a name that is not a note letter or a command letter"
                % name, lineno, 1, self.source)
        if name in self.patterns:
            raise MMLError("pattern %r is declared twice" % name, lineno, 1,
                           self.source)
        self.patterns[name] = [(ln, 1, line.strip())
                               for ln, line in block[1:-1] if line.strip()]

    # ------------------------------------------------------------- phase 2
    def parse(self):
        self._collect()

        raw = {}
        loop_tick = None
        for chan in ir.CHANNELS:
            chunks = self._channel_text.get(chan)
            if not chunks:
                continue
            events, marks, end_tick, lt = self._channel(chan, chunks)
            raw[chan] = (events, marks, end_tick)
            if lt is not None:
                if loop_tick is not None and lt != loop_tick:
                    raise MMLError("two channels put the loop point at "
                                   "different positions (%d and %d ticks); a "
                                   "score has one loop point"
                                   % (loop_tick, lt), None, None, self.source)
                loop_tick = lt

        clock = self._build_clock(raw)
        if self.analysis is not None:
            # HMP-5.5-R1 WP B: navigation needs a FRAME for a musical position.
            # Only the clock can convert, and it is only built here, so the
            # collector is handed it rather than the analysis layer guessing a
            # linear map that a tempo change would break.
            self.analysis.set_clock(clock)
        self._build_timelines(raw, clock, loop_tick)

        try:
            return self.score.validate()
        except ir.IRError as exc:
            raise MMLError("the compiled score is not valid: %s" % exc,
                           None, None, self.source)

    # ------------------------------------------------------------- the clock
    def _build_clock(self, raw):
        """Tempo is a property of the SCORE, not of a channel.

        The `t` commands every channel emitted are reconciled here and the
        clock is built from the result. Done after the single parsing pass
        rather than by a pre-scan: a pre-scan would need its own copy of the
        note-length arithmetic AND of patterns, repeat blocks and the `l`
        default -- a second copy of the one piece of arithmetic the whole
        representation depends on.
        """
        tempo_at = {}
        for chan, (events, _marks, _end) in raw.items():
            for tick, ev in events:
                if ev.kind != "tempo":
                    continue
                prior = tempo_at.get(tick)
                if prior is not None and prior[0] != ev.value:
                    raise MMLError(
                        "channels %s and %s set different tempos (%d and %d "
                        "BPM) at the same point; tempo belongs to the score"
                        % (prior[1], chan, prior[0], ev.value),
                        None, None, self.source)
                tempo_at[tick] = (ev.value, chan)

        clock = ir.FrameClock(self.score.ticks_per_beat, self.score.tempo_bpm)
        if self.frame_grid:
            self._grid_advice(raw)
            realised = self._grid_tempo(self.score.tempo_bpm)
            if tempo_at:
                raise MMLError(
                    "#FRAME_GRID on and the score also changes tempo with `t`. "
                    "The frame grid realises ONE tempo as a whole number of "
                    "frames per beat; a mid-score change would need a second "
                    "grid. Remove the `t` command or turn the grid off",
                    None, None, self.source)
            self.score.tempo_bpm = realised
            clock = ir.FrameClock(self.score.ticks_per_beat, realised)
        else:
            for tick in sorted(tempo_at):
                clock.set_tempo(tick, tempo_at[tick][0])
        return clock

    def _grid_advice(self, raw):
        """Warn when the grid's frames-per-beat does not divide the music.

        `#FRAME_GRID on` makes a BEAT a whole number of frames. It does not
        make an EIGHTH a whole number of frames, and that is the difference
        between every repetition of a phrase being identical and none of them
        being identical. 108 BPM realises as 33 frames per beat; an eighth is
        then 16.5 frames and alternates 16/17 depending on where it falls, so
        a one-bar phrase compiles to a different byte sequence every time.

        Measured on the HMP-1 demonstration composition: at 108 BPM its
        eight-bar percussion part produced five specialised phrases; at 112 BPM
        -- 32 frames per beat, which an eighth and a sixteenth both divide --
        it produced two.
        """
        tpb = self.score.ticks_per_beat
        fpb = int(round(60.0 / self.score.tempo_bpm * ir.NTSC_FRAME_HZ))
        import math
        unit = 0
        for _chan, (events, _marks, _end) in raw.items():
            for tick, ev in events:
                unit = math.gcd(unit, tick)
                unit = math.gcd(unit, ev.duration_ticks)
        if unit <= 0:
            return
        if (unit * fpb) % tpb == 0:
            return
        better = []
        for candidate in range(max(1, fpb - 6), fpb + 7):
            if (unit * candidate) % tpb == 0:
                better.append((candidate,
                               round(60.0 * ir.NTSC_FRAME_HZ / candidate, 1)))
        self.stats.setdefault("warnings", []).append(
            "#FRAME_GRID is on and the realised tempo is %d frames per beat, "
            "but the shortest unit this score uses is %d tick(s) of %d per "
            "beat, which is %g frames -- not a whole number. Phrases will be "
            "specialised instead of shared. Tempos that divide cleanly "
            "nearby: %s"
            % (fpb, unit, tpb, unit * fpb / tpb,
               ", ".join("%g BPM (%d frames/beat)" % (bpm, f)
                         for f, bpm in better) or "(none within six)"))

    def _grid_tempo(self, bpm):
        """Realise `bpm` as a whole number of NTSC frames per beat.

        The NES sequences in frames. 120 BPM is 30.0494 frames per beat, which
        no engine can play; every real driver rounds it. Rounding ONCE, here,
        and reporting the realised tempo is honest and makes every repetition
        of a phrase byte-identical. FamiStudio's groove machinery exists to hit
        the exact BPM over long spans and this deliberately does not
        reimplement it.
        """
        frames_per_beat = int(round(60.0 / bpm * ir.NTSC_FRAME_HZ))
        if frames_per_beat < 1:
            raise MMLError("#TEMPO %g is faster than one frame per beat" % bpm,
                           None, None, self.source)
        realised = 60.0 * ir.NTSC_FRAME_HZ / frames_per_beat
        self.stats["frame_grid"] = {
            "requested_bpm": bpm,
            "realised_bpm": round(realised, 4),
            "frames_per_beat": frames_per_beat,
        }
        return realised

    # ---------------------------------------------------------- timelines
    def _build_timelines(self, raw, clock, loop_tick):
        reuse = {"calls": 0, "phrases": 0, "call_frames": 0,
                 "inline_frames": 0}
        end_frame = 0
        for chan in ir.CHANNELS:
            if chan not in raw:
                continue
            events, marks, _end_tick = raw[chan]
            items = self._timeline_for(chan, events, marks, clock, loop_tick,
                                       reuse)
            self.score.channels[chan] = items
            end_frame = max(end_frame, sum(i.length_frames for i in items))
        self.score.length_frames = end_frame
        if loop_tick is not None:
            self.score.loop_frame = clock.frame(loop_tick)
        self.stats["reuse"] = reuse

    def _timeline_for(self, chan, events, marks, clock, loop_tick, reuse):
        """Turn one channel's ordered (tick, raw event) list and its marks into
        items.

        A MARK is a top-level phrase reference or repeat block, carrying both a
        tick range and an INDEX range into `events`. Its repetitions are
        compared AFTER conversion to local frames, because two repetitions are
        interchangeable only if their local frame offsets and their frame
        length agree -- and under a non-grid tempo they often do not, since the
        absolute-position rounding differs between them. Repetitions that do
        agree become one call with a repeat count; the rest become calls to
        specialised phrases. Nothing is inlined silently, and `reuse` records
        what was actually achieved rather than what was hoped for.
        """
        extent_ticks = 0
        for tick, ev in events:
            extent_ticks = max(extent_ticks, tick + ev.duration_ticks)

        items = []
        cursor_tick = 0
        cursor_index = 0

        def inline(lo_tick, hi_tick, lo_i, hi_i):
            """Emit inline items for events[lo_i:hi_i], splitting at the loop
            point so the loop lands on an item boundary."""
            if hi_tick < lo_tick:
                return
            cuts = [lo_tick, hi_tick]
            if loop_tick is not None and lo_tick < loop_tick < hi_tick:
                cuts.insert(1, loop_tick)
            # Membership is decided by the INDEX range; the tick cuts only
            # choose which sub-item an event lands in, and the LAST sub-item is
            # closed at the top. Filtering on `a <= tick < b` alone dropped a
            # zero-duration event sitting exactly at the channel's extent --
            # a bare `^` release after the final note vanished, measured.
            spans = list(zip(cuts, cuts[1:]))
            for n, (a, b) in enumerate(spans):
                last = (n == len(spans) - 1)
                origin = clock.frame(a)
                evs = []
                for idx in range(lo_i, hi_i):
                    tick, ev = events[idx]
                    if tick < a:
                        continue
                    if not last and tick >= b:
                        continue
                    if last and tick > b:
                        continue
                    if ev.kind == "tempo":
                        continue                # consumed by the clock
                    evs.append(self._convert(ev, tick,
                                             clock.frame(tick) - origin, clock))
                length = clock.frame(b) - origin
                if evs or length > 0:
                    items.append(ir.Item(kind="events", length_frames=length,
                                         events=evs))
                    reuse["inline_frames"] += length

        for mark in sorted(marks, key=lambda m: m.start_index):
            if mark.start_index < cursor_index:
                raise MMLError(
                    "two pattern invocations overlap on channel %s; this is a "
                    "compiler defect, not an authoring error" % chan,
                    None, None, self.source)
            inline(cursor_tick, mark.start_tick, cursor_index, mark.start_index)
            if loop_tick is not None and mark.start_tick < loop_tick \
                    < mark.end_tick:
                raise MMLError(
                    "the loop marker `$` falls inside the invocation of %r. "
                    "The loop point must be an item boundary, because both "
                    "target engines implement a loop as a jump into the "
                    "channel stream and jumping into a phrase reference "
                    "resumes without its row counter set. Move `$` to before "
                    "or after the pattern" % mark.name,
                    None, None, self.source)
            for rep_events, rep_len, count in self._group_repeats(mark, events,
                                                                 clock):
                if rep_len <= 0 and not rep_events:
                    continue
                key = self._register_phrase(chan, mark.name, rep_events,
                                            rep_len, reuse)
                items.append(ir.Item(kind="call",
                                     phrase=key.rsplit("@", 1)[0],
                                     repeat=count,
                                     length_frames=rep_len * count))
                reuse["calls"] += 1
                reuse["call_frames"] += rep_len * count
            cursor_tick = mark.end_tick
            cursor_index = mark.end_index

        inline(cursor_tick, extent_ticks, cursor_index, len(events))
        return items

    def _group_repeats(self, mark, events, clock):
        """Convert each repetition to local frames and group identical runs."""
        converted = []
        for start_tick, end_tick, lo_i, hi_i in mark.repeats:
            origin = clock.frame(start_tick)
            evs = []
            for idx in range(lo_i, hi_i):
                tick, ev = events[idx]
                if True:
                    if ev.kind == "tempo":
                        raise MMLError(
                            "there is a tempo change inside %r. A pattern or "
                            "repeat block may not change tempo: its "
                            "repetitions would be different lengths and could "
                            "not share one phrase. Put tempo changes between "
                            "patterns" % mark.name, None, None, self.source)
                    evs.append(self._convert(ev, tick,
                                             clock.frame(tick) - origin, clock))
            converted.append((evs, clock.frame(end_tick) - origin))

        groups = []
        for evs, length in converted:
            signature = (length, tuple(_event_signature(e) for e in evs))
            if groups and groups[-1][3] == signature:
                groups[-1][2] += 1
            else:
                groups.append([evs, length, 1, signature])
        return [(g[0], g[1], g[2]) for g in groups]

    def _register_phrase(self, chan, name, events, length, reuse):
        """Store a phrase, de-duplicating by CONTENT.

        Content-keying rather than name-keying is what makes the structure
        survive without any reasoning about inherited state: two invocations of
        the same pattern from different octaves produce different events and
        therefore become two specialised phrases, which is correct and needs no
        analysis. A phrase specialised more than once gets a numbered name.
        """
        signature = (length, tuple(_event_signature(e) for e in events))
        for key, phrase in self.score.phrases.items():
            if phrase.channel != chan:
                continue
            if (phrase.length_frames,
                    tuple(_event_signature(e) for e in phrase.events)) \
                    == signature:
                return key
        candidate = name
        n = 1
        while "%s@%s" % (candidate, chan) in self.score.phrases:
            n += 1
            candidate = "%s_%d" % (name, n)
        phrase = ir.Phrase(name=candidate, channel=chan,
                           length_frames=length, events=events)
        self.score.phrases[phrase.key] = phrase
        reuse["phrases"] += 1
        return phrase.key

    def _convert(self, ev, tick, local_frame, clock):
        """Turn a parse-time event into an IR event at `local_frame`."""
        out = ir.Event(frame=max(0, local_frame), kind=ev.kind,
                       note=ev.note, instrument=ev.instrument, value=ev.value,
                       depth=ev.depth, speed=ev.speed,
                       offsets=list(ev.offsets) if ev.offsets else None)
        if ev.duration_ticks:
            out.duration = max(1, clock.frame(tick + ev.duration_ticks)
                               - clock.frame(tick))
        if ev.release_ticks is not None:
            out.release_at = max(1, min(
                out.duration,
                clock.frame(tick + ev.release_ticks) - clock.frame(tick)))
        return out

    # ------------------------------------------------------------- channel
    def _channel(self, chan, chunks):
        state = _ChannelState(self.score.ticks_per_beat, self.octave_mode)
        events = []                     # [(tick, _RawEvent)]
        marks = []
        loop_tick = None
        beats_per_bar, beat_unit = (int(x) for x in
                                    self.score.time_signature.split("/"))
        bar_ticks = beats_per_bar * (4 * state.ticks_per_beat) // beat_unit

        # Where the author's cursor is, and which pattern it is inside. Kept
        # as a mutable marker because `emit` is a closure here while the cursor
        # and the pattern stack live inside `run`.
        site = {"line": None, "col": None, "stack": ()}

        def emit(ev):
            events.append((state.tick, ev))
            if self.analysis is not None:
                self.analysis.record(
                    channel=chan, tick=state.tick, event=ev,
                    bar_ticks=bar_ticks, line=site["line"], col=site["col"],
                    pattern_path=site["stack"])

        def run(chunks, depth, record_marks):
            nonlocal loop_tick
            if depth > 32:
                raise MMLError("pattern recursion deeper than 32 levels",
                               None, None, self.source)
            for lineno, col, text in chunks:
                cur = _Cursor(text, lineno, col, self.source)
                while not cur.eof():
                    ch = cur.peek()
                    site["line"], site["col"] = cur.line, cur.col

                    # A pattern name may begin with a note letter -- `bassline`
                    # starts with `b`. Resolve by LONGEST MATCH against the
                    # declared pattern names before the note letters are
                    # considered, then rewind if it was not one. Taking the
                    # note branch first consumed `ba` as B natural and reported
                    # `ssline` as an unknown command, which names the symptom
                    # and not the cause.
                    if ch.isalpha() or ch == "_":
                        mark_i, mark_l, mark_c = cur.i, cur.line, cur.col
                        name = cur.take_name()
                        if name in self.patterns:
                            start, start_i = state.tick, len(events)
                            outer_stack = site["stack"]
                            site["stack"] = outer_stack + (name,)
                            run(self.patterns[name], depth + 1, False)
                            site["stack"] = outer_stack
                            if record_marks and len(events) > start_i:
                                marks.append(_Mark(name, [(
                                    start, state.tick, start_i, len(events))]))
                            continue
                        cur.i, cur.line, cur.col = mark_i, mark_l, mark_c

                    if ch.isspace():
                        cur.take()
                    elif ch in NOTE_SEMITONES:
                        self._emit_note(cur, state, chan, emit)
                    elif cur.peek_in("rp"):
                        cur.take()
                        length = self._length(cur, state)
                        emit(_RawEvent("rest", duration_ticks=length))
                        state.tick += length
                    elif cur.peek_in("n"):
                        cur.take()
                        if chan != "noise":
                            raise cur.error(
                                "`n` is the NOISE channel's pitch command and "
                                "this is the %s channel. Write a note letter "
                                "instead" % chan)
                        pitch = cur.take_int()
                        if pitch is None:
                            raise cur.error("n needs a noise pitch 0..15")
                        if not (0 <= pitch <= 15):
                            raise cur.error("noise pitch %d is outside 0..15; "
                                            "the APU noise period register has "
                                            "four bits" % pitch)
                        self._check_note_range(state, chan, pitch, cur)
                        length = self._length(cur, state)
                        release = self._release_suffix(cur, state, length)
                        emit(_RawEvent("note", note=pitch,
                                       duration_ticks=length,
                                       instrument=state.instrument,
                                       release_ticks=release))
                        state.tick += length
                    elif cur.peek_in("o"):
                        cur.take()
                        value = cur.take_int()
                        if value is None or not (0 <= value <= 8):
                            raise cur.error("o needs an octave 0..8")
                        state.octave = value
                        state.last_note = (value + 1) * 12
                    elif cur.peek_in("<"):
                        cur.take()
                        state.octave = max(0, state.octave - 1)
                        state.last_note = max(0, state.last_note - 12)
                    elif cur.peek_in(">"):
                        cur.take()
                        state.octave = min(8, state.octave + 1)
                        state.last_note = min(127, state.last_note + 12)
                    elif cur.peek_in("l"):
                        cur.take()
                        if cur.peek_in("%"):
                            raise cur.error("l takes a note denominator, not a "
                                            "tick count; write l8 not l%6")
                        value = cur.take_int()
                        if value is None:
                            raise cur.error("l needs a note denominator")
                        state.default_length = value
                    elif cur.peek_in("v"):
                        cur.take()
                        value = cur.take_int()
                        if value is None or not (0 <= value <= 15):
                            raise cur.error("v needs a volume 0..15")
                        if cur.peek_in(":"):
                            cur.take()
                            span = self._length(cur, state)
                            emit(_RawEvent("volume_slide", value=value,
                                           duration_ticks=span))
                        else:
                            emit(_RawEvent("volume", value=value))
                    elif cur.peek_in("w"):
                        cur.take()
                        value = cur.take_int()
                        if value is None or not (0 <= value <= 3):
                            raise cur.error("w needs a duty cycle 0..3")
                        emit(_RawEvent("duty", value=value))
                    elif cur.peek_in("t"):
                        cur.take()
                        value = cur.take_int()
                        if value is None:
                            raise cur.error("t needs a tempo in BPM")
                        emit(_RawEvent("tempo", value=value))
                    elif cur.peek_in("^"):
                        cur.take()
                        emit(_RawEvent("release"))
                    elif cur.peek_in("~"):
                        cur.take()
                        depth_v = cur.take_int()
                        if depth_v is None or not cur.peek_in(","):
                            raise cur.error("vibrato is ~depth,speed")
                        cur.take()
                        speed_v = cur.take_int()
                        if speed_v is None:
                            raise cur.error("vibrato is ~depth,speed")
                        if not (0 <= depth_v <= 15) or not (0 <= speed_v <= 15):
                            raise cur.error("vibrato depth and speed are 0..15")
                        emit(_RawEvent("vibrato", depth=depth_v, speed=speed_v))
                    elif cur.peek_in("*"):
                        cur.take()
                        offsets = []
                        while True:
                            value = cur.take_signed_int()
                            if value is None:
                                raise cur.error("* needs semitone offsets, "
                                                "e.g. *0,4,7; *0 clears")
                            offsets.append(value)
                            if cur.peek_in(","):
                                cur.take()
                                continue
                            break
                        emit(_RawEvent("arpeggio", offsets=offsets))
                    elif cur.peek_in("/"):
                        cur.take()
                        if cur.peek() not in NOTE_SEMITONES:
                            raise cur.error("/ must be followed by the note to "
                                            "slide to")
                        target, length = self._read_pitch(cur, state)
                        emit(_RawEvent("slide", note=target,
                                       duration_ticks=length))
                        state.tick += length
                    elif cur.peek_in("@"):
                        cur.take()
                        name = cur.take_name()
                        if not name:
                            raise cur.error("@ needs an instrument name")
                        known = [i.name for i in self.score.instruments]
                        if name not in known:
                            if name in self.library:
                                self._use_library_instrument(name, cur)
                            else:
                                raise cur.error(
                                    "no instrument named %r. Declared in this "
                                    "file: %s. Imported libraries offer: %s"
                                    % (name, ", ".join(known) or "(none)",
                                       ", ".join(self.library) or "(none "
                                       "imported; use #IMPORT instruments)"))
                        self._check_channel_fit(name, chan, cur)
                        state.instrument = name
                        emit(_RawEvent("instrument", instrument=name))
                    elif cur.peek_in("["):
                        cur.take()
                        depthc = 1
                        start_i = cur.i
                        while not cur.eof() and depthc:
                            c = cur.take()
                            if c == "[":
                                depthc += 1
                            elif c == "]":
                                depthc -= 1
                        if depthc:
                            raise cur.error("'[' was never closed with ']'")
                        body = cur.text[start_i:cur.i - 1]
                        if not cur.peek_in("*"):
                            raise cur.error("a [...] block needs a repeat "
                                            "count, e.g. [c d e]*2")
                        cur.take()
                        count = cur.take_int()
                        if count is None or count < 1:
                            raise cur.error("repeat count must be 1 or more")
                        reps = []
                        for _ in range(count):
                            start, start_i = state.tick, len(events)
                            run([(lineno, col, body)], depth + 1, False)
                            reps.append((start, state.tick, start_i,
                                         len(events)))
                        if record_marks and reps and reps[-1][1] > reps[0][0]:
                            # Name the mark after the pattern when the block is
                            # exactly one pattern reference, which is the usual
                            # shape. `rep_49_3@pulse1` tells a reader nothing;
                            # `phrase_a@pulse1` tells them everything.
                            inner = body.strip()
                            mark_name = (inner if inner in self.patterns
                                         else "rep_%d_%d" % (lineno, col))
                            marks.append(_Mark(mark_name, reps))
                    elif cur.peek_in("{"):
                        # A TUPLET: `{c d e}4` plays the group in the time of
                        # one quarter note.
                        #
                        # The body is parsed at its NATURAL lengths and the
                        # result is then scaled onto the requested total. Doing
                        # it that way, rather than dividing the total by a note
                        # count, is what makes the duration exact and the
                        # ordering impossible to disturb: a group may mix
                        # lengths (`{c8 d16 d16}4`), may contain rests and
                        # commands, and may itself contain a tuplet, and all of
                        # those fall out of the scaling without a special case.
                        cur.take()
                        braces = 1
                        body_start = cur.i
                        while not cur.eof() and braces:
                            c = cur.take()
                            if c == "{":
                                braces += 1
                            elif c == "}":
                                braces -= 1
                        if braces:
                            raise cur.error("'{' was never closed with '}'")
                        body = cur.text[body_start:cur.i - 1]
                        total = self._length(cur, state)
                        start_tick = state.tick
                        start_idx = len(events)
                        run([(lineno, col, body)], depth + 1, False)
                        natural = state.tick - start_tick
                        if natural <= 0:
                            raise cur.error(
                                "a tuplet group must contain at least one note "
                                "or rest; {%s} occupies no time" % body.strip())
                        self._scale_span(events, start_idx, start_tick,
                                         natural, total, cur, body)
                        state.tick = start_tick + total
                    elif cur.peek_in("$"):
                        cur.take()
                        if depth > 0:
                            raise cur.error(
                                "the loop marker `$` is inside a pattern or a "
                                "repeat block. The loop point must be an item "
                                "boundary, so put `$` in the channel line")
                        loop_tick = state.tick
                    elif cur.peek_in("|"):
                        cur.take()
                        if bar_ticks and state.tick % bar_ticks:
                            raise cur.error(
                                "bar line falls %d ticks into a %d-tick bar; "
                                "the music before it does not add up to a "
                                "whole number of %s bars"
                                % (state.tick % bar_ticks, bar_ticks,
                                   self.score.time_signature))
                    else:
                        raise cur.error("unexpected character %r" % ch)

        run(chunks, 0, True)
        events.sort(key=lambda te: te[0])
        end_tick = max((t for t, _ in events), default=0)
        if self.analysis is not None:
            # The structural facts this channel established, in AUTHORED ticks:
            # the bar length, where the music ends, where the loop marker sits
            # and which patterns were invoked over which tick spans. None of it
            # survives into the frame-based canonical representation.
            self.analysis.channel_summary(
                channel=chan, bar_ticks=bar_ticks, end_tick=end_tick,
                loop_tick=loop_tick, marks=marks)
        return events, marks, end_tick, loop_tick

    # -------------------------------------------------------------- tuplets
    def _scale_span(self, events, start_idx, start_tick, natural, total, cur,
                    body=""):
        """Rescale `events[start_idx:]` from `natural` ticks onto `total`.

        The map is on ABSOLUTE OFFSETS within the group:

            m(o) = (o * total + natural // 2) // natural

        which is monotone, fixes 0, and satisfies `m(natural) == total`
        exactly, so the group occupies precisely the requested time and no
        rounding escapes it. Each event's duration is then `m(end) - m(start)`
        rather than a scaled duration, which is what makes consecutive notes
        TILE: the end of one is the start of the next by construction, so no
        gap or overlap can be introduced by rounding.
        """
        def m(offset):
            return (offset * total + natural // 2) // natural

        quantized = []
        for idx in range(start_idx, len(events)):
            tick, ev = events[idx]
            offset = tick - start_tick
            new_offset = m(offset)
            if offset * total % natural:
                quantized.append(offset)
            if ev.duration_ticks:
                new_duration = m(offset + ev.duration_ticks) - new_offset
                if new_duration < 1:
                    raise cur.error(
                        "the tuplet {%s} squeezes %d tick(s) of music into %d, "
                        "and one of its notes comes out shorter than a single "
                        "tick. Raise #TICKS_PER_BEAT (currently %d) or write a "
                        "longer group"
                        % (body.strip(), natural, total,
                           self.score.ticks_per_beat))
                ev.duration_ticks = new_duration
            if ev.release_ticks is not None:
                scaled = m(offset + ev.release_ticks) - new_offset
                ev.release_ticks = max(1, min(scaled,
                                             max(1, ev.duration_ticks - 1)))
            events[idx] = (start_tick + new_offset, ev)

        if quantized:
            # HMP-2 section 14 asks for timing quantization to be documented
            # AND reported when it prevents optimal pattern reuse. A tuplet
            # whose members do not land on whole ticks produces a different
            # tick pattern each time the figure appears at a different offset,
            # which is exactly what stops two repetitions sharing one phrase.
            #
            # The advice is COMPUTED rather than guessed. Raising
            # #TICKS_PER_BEAT by a factor k scales every offset, the natural
            # total and the requested total alike, so the condition
            # `natural | offset * total` becomes `natural | k * offset * total`;
            # the smallest k that clears every offending offset is found by
            # trying them, which is cheap and cannot be wrong the way a
            # closed-form guess can.
            factor = None
            for k in range(2, 97):
                if all((k * o * total) % natural == 0 for o in quantized):
                    factor = k
                    break
            advice = ("Raise #TICKS_PER_BEAT from %d to %d (a factor of %d) to "
                      "remove the quantization"
                      % (self.score.ticks_per_beat,
                         self.score.ticks_per_beat * factor, factor)) \
                if factor else \
                ("No #TICKS_PER_BEAT within a factor of 96 removes the "
                 "quantization; this grouping cannot be expressed exactly in "
                 "ticks")
            self.stats.setdefault("warnings", []).append(
                "the tuplet {%s} divides %d tick(s) of music into %d, which "
                "does not divide evenly: %d of its events were quantized to "
                "the nearest tick. The group's TOTAL duration is still exact, "
                "but its members are not evenly spaced and two appearances of "
                "the figure at different offsets may not share one compiled "
                "phrase. %s"
                % (body.strip(), natural, total, len(quantized), advice))
            self.stats.setdefault("tuplets", []).append({
                "body": body.strip(), "natural_ticks": natural,
                "total_ticks": total, "quantized_events": len(quantized),
                "ticks_per_beat_factor": factor,
            })

    # ---------------------------------------------------------------- notes
    def _length(self, cur, state):
        """A tick count. `%N` is N ticks; `N` is a 1/N note; trailing dots each
        add half the previous value. Absent, the channel default applies."""
        tpb = state.ticks_per_beat
        if cur.peek_in("%"):
            cur.take()
            value = cur.take_int()
            if value is None:
                raise cur.error("%% needs an explicit tick count")
            return value
        denom = cur.take_int()
        if denom is None:
            denom = state.default_length
        if denom <= 0:
            raise cur.error("note length denominator must be positive")
        # In MML a digit after a note letter is its LENGTH, so `c5` is a 1/5
        # note and not "C in octave 5". That is the single most likely mistake
        # for both a human and a generating agent, and the arithmetic error it
        # produces says nothing about the cause -- so say it here.
        if denom & (denom - 1):
            raise cur.error(
                "%d is not a valid note length: lengths are 1, 2, 4, 8, 16, 32 "
                "or 64, optionally dotted, or %%N for an explicit tick count. "
                "A digit after a note letter is its LENGTH -- if you meant "
                "octave %d, write o%d before the note, or use < and > to step "
                "the octave down and up." % (denom, denom, denom))
        base = 4 * tpb
        if base % denom:
            raise cur.error(
                "a 1/%d note is %g ticks at %d ticks per beat, which is not a "
                "whole number; raise #TICKS_PER_BEAT to a multiple of %d"
                % (denom, base / denom, tpb, denom // 4))
        length = base // denom
        total = length
        half = length
        while cur.peek_in("."):
            cur.take()
            if half % 2:
                raise cur.error("a dotted 1/%d note needs an even tick count; "
                                "raise #TICKS_PER_BEAT" % denom)
            half //= 2
            total += half
        return total

    def _release_suffix(self, cur, state, note_length):
        """`^<length>` after a note: release that far into it."""
        if not cur.peek_in("^"):
            return None
        cur.take()
        if not (cur.peek().isdigit() or cur.peek_in("%")):
            # A bare `^` after a note is a release event at the note's end,
            # which is handled by the main loop; put the character back.
            cur.i -= 1
            cur.col -= 1
            return None
        at = self._length(cur, state)
        if at >= note_length:
            raise cur.error(
                "the release point is %d ticks into a %d-tick note, so the "
                "note ends before it is released. Lengthen the note or "
                "shorten the release offset" % (at, note_length))
        return at

    def _read_pitch(self, cur, state):
        """Read one pitch, honouring the octave mode, and its length."""
        ch = cur.take()
        letter = ch
        semis = NOTE_SEMITONES[ch]
        accidental = 0
        while cur.peek_in("+#-"):
            accidental += 1 if cur.take() in "+#" else -1

        if state.octave_mode == "relative":
            # LilyPond semantics, done on the DIATONIC POSITION rather than on
            # octaves and semitones separately.
            #
            #   position = octave * 7 + letter_index
            #
            # The new note takes the position nearest the previous one, i.e.
            # the letter delta normalised into -3..+3, and `'` and `,` then
            # move it by whole octaves. Working in positions is what makes it
            # exact; a first version juggled octave numbers and semitone values
            # and DRIFTED AN OCTAVE PER BAR -- measured, 60, 84, 96, 108, 120
            # on a figure that should have returned to 60 every time.
            prev_letter = _letter_of_midi(state.last_note)
            prev_octave = (state.last_note - NOTE_SEMITONES[prev_letter]) // 12
            prev_pos = prev_octave * 7 + NOTE_ORDER.index(prev_letter)
            delta = NOTE_ORDER.index(letter) - NOTE_ORDER.index(prev_letter)
            delta = ((delta + 3) % 7) - 3        # into -3..+3
            pos = prev_pos + delta
            while cur.peek_in("'"):
                cur.take()
                pos += 7
            while cur.peek_in(","):
                cur.take()
                pos -= 7
            base = (pos // 7) * 12 + NOTE_SEMITONES[NOTE_ORDER[pos % 7]]
            state.last_note = base
            note = base + accidental
            state.octave = base // 12 - 1
        else:
            note = (state.octave + 1) * 12 + semis + accidental
            state.last_note = (state.octave + 1) * 12 + semis

        length = self._length(cur, state)
        return note, length

    def _emit_note(self, cur, state, chan, emit):
        note, length = self._read_pitch(cur, state)
        if not (0 <= note <= 127):
            raise cur.error("note is outside MIDI 0..127; check the octave")
        self._check_note_range(state, chan, note, cur)
        total = length
        while cur.peek_in("&"):
            cur.take()
            if cur.peek() in NOTE_SEMITONES:
                mark = (cur.i, cur.line, cur.col)
                tied, extra = self._read_pitch(cur, state)
                if tied != note:
                    cur.i, cur.line, cur.col = mark
                    raise cur.error("a tie joins the SAME pitch; to slide to "
                                    "another note use /")
                total += extra
            elif cur.peek_in("rp"):
                cur.take()
                total += self._length(cur, state)
            else:
                raise cur.error("'&' must be followed by the tied note")
        release = self._release_suffix(cur, state, total)
        emit(_RawEvent("note", note=note, duration_ticks=total,
                       instrument=state.instrument, release_ticks=release))
        state.tick += total


class _RawEvent:
    """A parse-time event, in ticks. Converted to an `ir.Event` once the clock
    is known."""

    __slots__ = ("kind", "note", "duration_ticks", "instrument", "value",
                 "depth", "speed", "offsets", "release_ticks")

    def __init__(self, kind, note=None, duration_ticks=0, instrument=None,
                 value=None, depth=None, speed=None, offsets=None,
                 release_ticks=None):
        self.kind = kind
        self.note = note
        self.duration_ticks = duration_ticks
        self.instrument = instrument
        self.value = value
        self.depth = depth
        self.speed = speed
        self.offsets = offsets
        self.release_ticks = release_ticks


def _letter_of_midi(midi):
    semis = midi % 12
    best = "c"
    for letter, value in NOTE_SEMITONES.items():
        if value <= semis:
            if NOTE_SEMITONES[best] <= value:
                best = letter
    return best


def _event_signature(ev):
    return (ev.frame, ev.kind, ev.note, ev.duration, ev.instrument, ev.value,
            ev.depth, ev.speed, tuple(ev.offsets) if ev.offsets else None,
            ev.release_at)


def _finish(parser, score):
    parser.stats["mml_version"] = MML_VERSION
    if parser.imported:
        parser.stats["imports"] = parser.imported
        parser.stats["library_instruments_used"] = sorted(parser._used_defs)
    score.compile_stats = parser.stats
    # The definitions behind the embedded instruments, for the catalogue and
    # for the oracles, which need to know that a triangle volume envelope is a
    # gate before they compare one.
    score.instrument_defs = dict(parser._used_defs)
    return score


def parse_file(path, library=None):
    path = pathlib.Path(path)
    parser = Parser(path.read_text(), source=str(path), library=library)
    return _finish(parser, parser.parse())


def parse_file_with_analysis(path, library=None):
    """Parse once and return (score, analysis_score).

    HMP-5.5. ONE parse produces both: the canonical representation the compiler
    consumes, and the authored-time representation the analyzer consumes. They
    cannot disagree about what the file says, because they came from the same
    read of it.

    The declared directives are captured separately from the score's own
    fields, because the score carries REALISED values -- `tempo_bpm` is the
    tempo after #FRAME_GRID quantisation, not the number the author typed --
    and a metadata check must compare what was declared.
    """
    from . import analysis_model
    path = pathlib.Path(path)
    text = path.read_text()
    parser = Parser(text, source=str(path), library=library)
    collector = analysis_model.Collector()
    parser.analysis = collector
    score = _finish(parser, parser.parse())
    declared = _declared_directives(text)
    return score, collector.build(score, source=path.as_posix(),
                                  declared=declared)


def _declared_directives(text):
    """The directives exactly as written, before any interpretation."""
    out = {}
    for raw in text.splitlines():
        line = raw.split(";", 1)[0].strip()
        if not line.startswith("#"):
            continue
        parts = line[1:].split(None, 1)
        if not parts:
            continue
        name = parts[0].upper()
        value = parts[1].strip() if len(parts) > 1 else ""
        if value[:1] == '"' and value[-1:] == '"':
            value = value[1:-1]
        key = {"TEMPO": "tempo", "TIME": "time_signature", "KEY": "key",
               "TITLE": "title", "ASSET_ID": "asset_id",
               "TICKS_PER_BEAT": "ticks_per_beat", "AUTHOR": "author",
               "OCTAVE_MODE": "octave_mode", "FRAME_GRID": "frame_grid",
               "FORMAT": "format"}.get(name)
        if key is None:
            out.setdefault("notes", []).append((name, value))
            continue
        if key in ("tempo", "ticks_per_beat"):
            try:
                value = float(value) if key == "tempo" else int(value)
            except ValueError:
                pass
        out[key] = value
    return out


def source_files(path, library=None):
    """Every file a parse of `path` actually read: the source and each
    instrument library it imported, resolved.

    A playback cache keyed on the composition alone is wrong -- editing an
    instrument would replay stale audio -- so the key has to cover these too.
    """
    path = pathlib.Path(path)
    parser = Parser(path.read_text(), source=str(path), library=library)
    parser.parse()
    seen, out = set(), []
    for candidate in [path] + list(parser.imported_paths):
        resolved = candidate.resolve()
        if resolved in seen:
            continue
        seen.add(resolved)
        out.append(candidate)
    return out


def parse_string(text, source="<string>", library=None, search_root=None):
    parser = Parser(text, source=source, library=library,
                    search_root=search_root)
    return _finish(parser, parser.parse())
