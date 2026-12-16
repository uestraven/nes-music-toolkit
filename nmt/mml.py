#!/usr/bin/env python3
"""NMT-MML -- the human- and agent-readable composition language.

Why MML rather than a new notation (HMP-0 §8 asks that established options be
considered first):

  * Music Macro Language has been the text notation for chiptune authoring
    since the PC-88 era. Its core vocabulary -- `cdefgab`, `r`, `o`, `l`, `v`,
    `<`, `>` -- is already in the training distribution of every general
    language model, which is the single biggest factor in whether an AI agent
    can write correct music on the first attempt. A new syntax starts with no
    such prior.
  * It is line- and token-oriented, so a parse error has a precise position
    and a useful message, and a diff between two revisions is readable.
  * It expresses the things an NES score needs (notes, rests, octaves,
    explicit durations, loops) without ceremony, and the things it does not
    express (envelopes, duty, vibrato) are declarative data rather than
    sequence, so they belong in a separate block anyway.

What is deliberately NOT inherited from historical MML: per-dialect register
pokes, hardware-specific `y` commands, and the convention that an unknown
character is ignored. Unknown input is an error here, with a position.

GRAMMAR (informal; the authoritative description is docs/MUSIC_LANGUAGE.md)

  directive   := '#' NAME value
  instrument  := '@instrument' NAME ... 'end'
  pattern     := '@pattern' NAME ... 'end'
  channel     := CHANNEL ':' tokens

  token       := note | rest | octave | length | volume | instrument_select
               | tempo | repeat | pattern_ref | barline | loopmark | effect

  note        := [a-g] ('+'|'#'|'-')* [length] ['&']
  rest        := 'r' [length]           ; or 'p'
  noise_note  := 'n' INT [length]       ; noise channel: pitch index 0..15
  length      := INT ['.']* | '%' INT   ; '%' is an explicit tick count
  octave      := 'o' INT | '<' | '>'
  volume      := 'v' INT                ; 0..15, channel volume track
  select      := '@' NAME
  tempo       := 't' INT
  repeat      := '[' tokens ']' '*' INT
  effect      := '~' INT ',' INT        ; vibrato depth,speed
               | '/' note               ; slide to the given note
               | 'w' INT                ; duty cycle override 0..3
               | '*' INT (',' INT)*     ; arpeggio offsets, '*0' clears
  loopmark    := '$'
  barline     := '|'                    ; checked against the time signature
"""
import re
import pathlib

from . import ir

NOTE_SEMITONES = {"c": 0, "d": 2, "e": 4, "f": 5, "g": 7, "a": 9, "b": 11}
CHANNEL_ALIASES = {
    "PULSE1": "pulse1", "PULSE2": "pulse2", "TRIANGLE": "triangle",
    "NOISE": "noise", "DPCM": "dpcm", "SQUARE1": "pulse1",
    "SQUARE2": "pulse2", "TRI": "triangle", "DMC": "dpcm",
}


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

        This exists because `cur.peek_in("+#-")` reads correctly and is
        WRONG: at end of input `peek()` returns the empty string, and
        `"" in "+#-"` is True in Python, so the caller walks off the end. The
        parser uses this helper everywhere instead and never tests membership
        directly.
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
        if self.peek() == "-":
            self.take()
            sign = -1
        elif self.peek() == "+":
            self.take()
        value = self.take_int()
        if value is None:
            return None
        return sign * value

    def take_name(self):
        start = self.i
        while not self.eof() and (self.peek().isalnum() or self.peek() in "_-"):
            self.take()
        return self.text[start:self.i]


class _ChannelState:
    def __init__(self, ticks_per_beat):
        self.ticks_per_beat = ticks_per_beat
        self.octave = 4
        self.default_length = 4          # a quarter note
        self.instrument = None
        self.volume = None
        self.tick = 0
        self.bar_tick = 0
        self.pending_tie = False


class Parser:
    def __init__(self, text, source="<string>"):
        self.lines = text.splitlines()
        self.source = source
        self.score = ir.Score()
        self.patterns = {}
        self._channel_text = {}          # channel -> list of (line, text)

    # ------------------------------------------------------------- phase 1
    def _collect(self):
        """First pass: directives, instrument and pattern blocks, and the raw
        text of each channel. Done separately so that a channel may reference a
        pattern or instrument declared later in the file -- an author ordering
        the file musically should not have to order it for the parser."""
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
                        (lineno, len(raw) - len(raw.lstrip()) +
                         raw.index(m.group(2)) + 1 if m.group(2) in raw else 1,
                         m.group(2)))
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
        elif name == "FORMAT":
            if int(value) != ir.IR_VERSION:
                raise MMLError("#FORMAT %s but this toolkit speaks format %d"
                               % (value, ir.IR_VERSION), lineno, 1, self.source)
        else:
            raise MMLError("unknown directive #%s" % name, lineno, 1,
                           self.source)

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
                raise MMLError("unknown instrument field %r" % field, ln, 1,
                               self.source)
        self.score.instruments.append(inst)

    def _envelope(self, value, lineno):
        """`1 2 3 | loop 2 | release 4` -- the bars separate the value list
        from its loop and release markers. Markers are named rather than
        positional because a bare trailing number is exactly the kind of thing
        an author and an agent both get wrong."""
        parts = [p.strip() for p in value.split("|")]
        try:
            values = [int(tok) for tok in parts[0].split()]
        except ValueError:
            raise MMLError("envelope values must be integers: %r" % parts[0],
                           lineno, 1, self.source)
        env = ir.Envelope(values=values)
        for extra in parts[1:]:
            if not extra:
                continue
            bits = extra.split()
            if len(bits) != 2 or bits[0] not in ("loop", "release"):
                raise MMLError("expected 'loop N' or 'release N', found %r"
                               % extra, lineno, 1, self.source)
            setattr(env, bits[0], int(bits[1]))
        return env

    def _pattern(self, block, lineno):
        header = block[0][1].strip().split()
        if len(header) != 2:
            raise MMLError("@pattern needs exactly one name", lineno, 1,
                           self.source)
        name = header[1]
        # A pattern reference is a bare identifier, so a name a channel line
        # could also read as music would be ambiguous. Refuse it at the
        # declaration, where the author can see why, rather than resolving it
        # by precedence and leaving one of the two meanings unreachable.
        if re.match(r"^[a-g][+#\-]*[0-9]*\.*$", name) or name in (
                "r", "p", "n", "o", "l", "v", "w", "t", "end"):
            raise MMLError(
                "pattern name %r would also parse as music or as a command; "
                "choose a name that is not a note letter or a command letter"
                % name, lineno, 1, self.source)
        if name in self.patterns:
            raise MMLError("pattern %r is declared twice" % name, lineno, 1,
                           self.source)
        self.patterns[name] = [(ln, 1, line.strip())
                                    for ln, line in block[1:-1]
                                    if line.strip()]

    # ------------------------------------------------------------- phase 2
    def parse(self):
        self._collect()
        clock = ir.FrameClock(self.score.ticks_per_beat, self.score.tempo_bpm)

        loop_tick = None
        for chan in ir.CHANNELS:
            chunks = self._channel_text.get(chan)
            if not chunks:
                continue
            events, lt = self._channel(chan, chunks)
            self.score.channels[chan] = events
            if lt is not None:
                if loop_tick is not None and lt != loop_tick:
                    raise MMLError("two channels put the loop point at "
                                   "different positions (%d and %d ticks); a "
                                   "score has one loop point"
                                   % (loop_tick, lt), None, None, self.source)
                loop_tick = lt

        # Tempo is a property of the SCORE, not of a channel, so the `t`
        # commands every channel emitted are reconciled here and the clock is
        # built from the result. This is done after the single parsing pass
        # rather than by a pre-scan: a pre-scan needs its own copy of the note
        # length arithmetic, and would have to re-implement patterns, repeat
        # blocks and the `l` default as well -- a second copy of the one piece
        # of arithmetic the whole representation depends on.
        tempo_at = {}
        for chan, events in self.score.channels.items():
            for ev in events:
                if ev.kind != "tempo":
                    continue
                prior = tempo_at.get(ev.frame)
                if prior is not None and prior[0] != ev.value:
                    raise MMLError(
                        "channels %s and %s set different tempos (%d and %d "
                        "BPM) at the same point; tempo belongs to the score"
                        % (prior[1], chan, prior[0], ev.value),
                        None, None, self.source)
                tempo_at[ev.frame] = (ev.value, chan)
        for tick in sorted(tempo_at):
            clock.set_tempo(tick, tempo_at[tick][0])

        # Resolve tick times to frames in one place.
        end_tick = 0
        for chan, events in self.score.channels.items():
            for ev in events:
                end = ev.frame + ev.duration        # still ticks at this point
                end_tick = max(end_tick, end)
        for chan, events in self.score.channels.items():
            for ev in events:
                start_tick = ev.frame
                ev.frame = clock.frame(start_tick)
                if ev.duration:
                    ev.duration = max(1, clock.frame(start_tick + ev.duration)
                                      - ev.frame)
        self.score.length_frames = clock.frame(end_tick)
        if loop_tick is not None:
            self.score.loop_frame = clock.frame(loop_tick)
        return self.score.validate()

    # ---------------------------------------------------------------- notes
    def _length(self, cur, state):
        """Return a tick count. `%N` is N ticks; `N` is a 1/N note; trailing
        dots each add half of the previous value. Absent, the channel default
        applies."""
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
        # A whole note is four beats, so a 1/denom note is 4*tpb/denom ticks.
        base = 4 * tpb
        if base % denom:
            raise cur.error(
                "a 1/%d note is %g ticks at %d ticks per beat, which is not a "
                "whole number; raise #TICKS_PER_BEAT to a multiple of %d"
                % (denom, base / denom, tpb, denom // 4 if denom % 4 == 0
                   else denom))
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

    def _channel(self, chan, chunks):
        state = _ChannelState(self.score.ticks_per_beat)
        events = []
        loop_tick = None
        beats_per_bar, beat_unit = (int(x) for x in
                                    self.score.time_signature.split("/"))
        bar_ticks = beats_per_bar * (4 * state.ticks_per_beat) // beat_unit

        def emit(ev):
            events.append(ev)

        def run(chunks, depth):
            nonlocal loop_tick
            if depth > 32:
                raise MMLError("pattern recursion deeper than 32 levels",
                               None, None, self.source)
            for lineno, col, text in chunks:
                cur = _Cursor(text, lineno, col, self.source)
                while not cur.eof():
                    ch = cur.peek()
                    # A pattern name may begin with a note letter -- `bassline`
                    # starts with `b`. Resolve by LONGEST MATCH against the
                    # declared pattern names before the note letters are
                    # considered, then rewind if it was not one. Taking the
                    # note branch first consumed `ba` as B natural and reported
                    # `ssline` as an unknown command, which names the symptom
                    # and not the cause. `_pattern` refuses a name that could
                    # be read as a note, so the two sets cannot collide.
                    if ch.isalpha() or ch == "_":
                        mark, mline, mcol = cur.i, cur.line, cur.col
                        name = cur.take_name()
                        if name in self.patterns:
                            run(self.patterns[name], depth + 1)
                            continue
                        cur.i, cur.line, cur.col = mark, mline, mcol
                    if ch.isspace():
                        cur.take()
                    elif ch in NOTE_SEMITONES:
                        self._emit_note(cur, state, chan, emit)
                    elif ch in "rp":
                        cur.take()
                        length = self._length(cur, state)
                        emit(ir.Event(frame=state.tick, kind="rest",
                                      duration=length))
                        state.tick += length
                    elif ch == "n":
                        cur.take()
                        pitch = cur.take_int()
                        if pitch is None:
                            raise cur.error("n needs a noise pitch 0..15")
                        if not (0 <= pitch <= 15):
                            raise cur.error("noise pitch %d is outside 0..15; "
                                            "the APU noise period register has "
                                            "four bits" % pitch)
                        length = self._length(cur, state)
                        emit(ir.Event(frame=state.tick, kind="note",
                                      note=pitch, duration=length,
                                      instrument=state.instrument))
                        state.tick += length
                    elif ch == "o":
                        cur.take()
                        value = cur.take_int()
                        if value is None or not (0 <= value <= 8):
                            raise cur.error("o needs an octave 0..8")
                        state.octave = value
                    elif ch == "<":
                        cur.take()
                        state.octave = max(0, state.octave - 1)
                    elif ch == ">":
                        cur.take()
                        state.octave = min(8, state.octave + 1)
                    elif ch == "l":
                        cur.take()
                        if cur.peek_in("%"):
                            raise cur.error("l takes a note denominator, not a "
                                            "tick count; write l8 not l%6")
                        value = cur.take_int()
                        if value is None:
                            raise cur.error("l needs a note denominator")
                        state.default_length = value
                    elif ch == "v":
                        cur.take()
                        value = cur.take_int()
                        if value is None or not (0 <= value <= 15):
                            raise cur.error("v needs a volume 0..15")
                        emit(ir.Event(frame=state.tick, kind="volume",
                                      value=value))
                    elif ch == "w":
                        cur.take()
                        value = cur.take_int()
                        if value is None or not (0 <= value <= 3):
                            raise cur.error("w needs a duty cycle 0..3")
                        emit(ir.Event(frame=state.tick, kind="duty",
                                      value=value))
                    elif ch == "t":
                        cur.take()
                        value = cur.take_int()
                        if value is None:
                            raise cur.error("t needs a tempo in BPM")
                        emit(ir.Event(frame=state.tick, kind="tempo",
                                      value=value))
                    elif ch == "~":
                        cur.take()
                        depth_v = cur.take_int()
                        if depth_v is None or cur.peek() != ",":
                            raise cur.error("vibrato is ~depth,speed")
                        cur.take()
                        speed_v = cur.take_int()
                        if speed_v is None:
                            raise cur.error("vibrato is ~depth,speed")
                        if not (0 <= depth_v <= 15) or not (0 <= speed_v <= 15):
                            raise cur.error("vibrato depth and speed are 0..15")
                        emit(ir.Event(frame=state.tick, kind="vibrato",
                                      depth=depth_v, speed=speed_v))
                    elif ch == "*":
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
                        emit(ir.Event(frame=state.tick, kind="arpeggio",
                                      offsets=offsets))
                    elif ch == "/":
                        cur.take()
                        if cur.peek() not in NOTE_SEMITONES:
                            raise cur.error("/ must be followed by the note to "
                                            "slide to")
                        target, length = self._read_pitch(cur, state)
                        emit(ir.Event(frame=state.tick, kind="slide",
                                      note=target, duration=length))
                        state.tick += length
                    elif ch == "@":
                        cur.take()
                        name = cur.take_name()
                        if not name:
                            raise cur.error("@ needs an instrument name")
                        known = [i.name for i in self.score.instruments]
                        if name not in known:
                            raise cur.error(
                                "no @instrument named %r; declared "
                                "instruments are %s"
                                % (name, ", ".join(known) or "(none)"))
                        state.instrument = name
                        emit(ir.Event(frame=state.tick, kind="instrument",
                                      instrument=name))
                    elif ch == "[":
                        cur.take()
                        depthc = 1
                        start = cur.i
                        while not cur.eof() and depthc:
                            c = cur.take()
                            if c == "[":
                                depthc += 1
                            elif c == "]":
                                depthc -= 1
                        if depthc:
                            raise cur.error("'[' was never closed with ']'")
                        body = cur.text[start:cur.i - 1]
                        if cur.peek() != "*":
                            raise cur.error("a [...] block needs a repeat "
                                            "count, e.g. [c d e]*2")
                        cur.take()
                        count = cur.take_int()
                        if count is None or count < 1:
                            raise cur.error("repeat count must be 1 or more")
                        for _ in range(count):
                            run([(lineno, col, body)], depth + 1)
                    elif ch == "$":
                        cur.take()
                        loop_tick = state.tick
                    elif ch == "|":
                        cur.take()
                        if bar_ticks and state.tick % bar_ticks:
                            raise cur.error(
                                "bar line falls %d ticks into a %d-tick bar; "
                                "the music before it does not add up to a "
                                "whole number of %s bars"
                                % (state.tick % bar_ticks, bar_ticks,
                                   self.score.time_signature))
                    elif ch.isalpha() or ch == "_":
                        name = cur.take_name()
                        if name not in self.patterns:
                            raise cur.error(
                                "unknown command or pattern %r; declared "
                                "patterns are %s"
                                % (name, ", ".join(sorted(self.patterns))
                                   or "(none)"))
                        run(self.patterns[name], depth + 1)
                    else:
                        raise cur.error("unexpected character %r" % ch)

        run(chunks, 0)
        events.sort(key=lambda e: e.frame)
        return events, loop_tick

    def _read_pitch(self, cur, state):
        ch = cur.take()
        semis = NOTE_SEMITONES[ch]
        while cur.peek_in("+#-"):
            semis += 1 if cur.take() in "+#" else -1
        length = self._length(cur, state)
        # MIDI note 60 is C4, so octave o4 maps C to 60.
        return (state.octave + 1) * 12 + semis, length

    def _emit_note(self, cur, state, chan, emit):
        note, length = self._read_pitch(cur, state)
        if not (0 <= note <= 127):
            raise cur.error("note is outside MIDI 0..127; check the octave")
        total = length
        while cur.peek_in("&"):
            cur.take()
            if cur.peek() in NOTE_SEMITONES:
                mark = cur.i
                tied, extra = self._read_pitch(cur, state)
                if tied != note:
                    cur.i = mark
                    raise cur.error("a tie joins the SAME pitch; to slide to "
                                    "another note use /")
                total += extra
            elif cur.peek_in("rp"):
                cur.take()
                total += self._length(cur, state)
            else:
                raise cur.error("'&' must be followed by the tied note")
        emit(ir.Event(frame=state.tick, kind="note", note=note,
                      duration=total, instrument=state.instrument))
        state.tick += total


def parse_file(path):
    path = pathlib.Path(path)
    return Parser(path.read_text(), source=str(path)).parse()


def parse_string(text, source="<string>"):
    return Parser(text, source=source).parse()
