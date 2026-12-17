#!/usr/bin/env python3
"""NMT-INST v1 -- the reusable instrument definition standard.

HMP-2 section 5 asks for a versioned, human-readable instrument format that
supports the NATIVE instrument characteristics and that does not expose a
property the selected runtime cannot reproduce. The second half of that
sentence is what most of this module is about.

WHY A SEPARATE FORMAT AND FILE
==============================

An `@instrument` block inside a composition is owned by that composition. A
soundtrack wants the opposite: one definition of "the clear lead" that twenty
tracks reference, so that approving, rejecting or refining it is one edit and
not twenty. So an instrument library is its own artifact, with its own version
directive, and a composition IMPORTS from it.

The envelope syntax is deliberately IDENTICAL to the composition language's,
and the parser for it lives here and is called by `nmt/mml.py`, so the two
cannot drift apart.

WHAT THE RUNTIME CAN AND CANNOT DO, derived from the engine that runs
=====================================================================

Every restriction below was read out of `third_party/famistudio/famistudio_ca65.s`
(the vendored runtime, read 2026-12-16), from the `famistudio_update_channel_sound`
macro and the tables it indexes. These are not style rules; a definition that
breaks one of them would compile, play, and not do what it says.

  * **The triangle has no volume control.** For the triangle the macro writes
    `famistudio_volume_table[track | env] | $80` into `$4008`, the linear
    counter load register, with the control/halt bit SET. A nonzero reload
    sounds at full amplitude and a zero reload is silence; nothing in between
    is audible. A triangle volume envelope is therefore a GATE, and this module
    requires one to be written as a gate -- values 0 and 15 only -- rather than
    letting an author write a decay that cannot be heard. HMP-2 section 6:
    "Do not imply arbitrary hardware volume control."

  * **Duty is inert on the triangle.** The macro ORs `famistudio_duty_lookup`
    into the volume register only for channel indices 0, 1 and 3. Refused.

  * **On noise, "duty" is the noise MODE.** The noise branch computes
    `famistudio_duty_lookup[env] << 1 & $80` and ORs it into `$400E`, i.e. bit
    7, the mode bit. The lookup table is `$30, $70, $B0, $F0`, so the four duty
    values collapse onto mode 0, 1, 0, 1 -- only the low bit matters. The
    format exposes this as `mode` with values 0 and 1 and compiles it to the
    duty envelope, so an author is never asked to know that.

  * **Pitch envelopes are inert on noise.** The noise branch never calls
    `famistudio_get_note_pitch`, which is the only consumer of the pitch
    envelope. Refused.

  * **Arpeggio DOES work on noise.** The note offset is added before the
    `and #$0f`, so an arpeggio moves the noise period index modulo 16. Allowed,
    and it is the main way a noise instrument gets movement.

  * **The APU timer is eleven bits.** The runtime's shipped note table holds
    periods below the hardware floor and writes them without checking, so a
    too-low note plays about two octaves wrong. A declared range is checked
    against the real floor here, not against the table's extent.
"""
import dataclasses
import pathlib
import re
import typing

from . import ir

INSTRUMENT_FORMAT = 1
SUPPORTED_FORMATS = (1,)

# An id is dotted lowercase: a namespace and a name. Dotted rather than flat so
# that a library reads as a catalogue -- `lead.clear`, `bass.walking`,
# `perc.kick` -- and so that a whole family can be selected by prefix in the
# audition tooling.
ID_RE = re.compile(r"^[a-z][a-z0-9]*(\.[a-z0-9][a-z0-9_]*)+$")

ARTICULATIONS = ("sustained", "plucked", "percussive", "gated", "swelled")

# The channels an instrument may declare, and the wave each implies. An
# instrument is single-wave by construction: a pulse envelope set means nothing
# on the noise channel, so "compatible with pulse1 and noise" is not a thing
# the hardware offers.
CHANNEL_WAVE = {
    "pulse1": "pulse",
    "pulse2": "pulse",
    "triangle": "triangle",
    "noise": "noise",
}

TRIANGLE_GATE_VALUES = (0, 15)


class InstrumentError(Exception):
    def __init__(self, message, line=None, source=None):
        self.message = message
        self.line = line
        self.source = source
        where = ""
        if source:
            where += "%s:" % source
        if line is not None:
            where += "%d:" % line
        super().__init__("%s %s" % (where, message) if where else message)


# ------------------------------------------------------ line continuation
QUOTED_OPEN_RE = re.compile(r'^([a-z_]+)\s*=\s*"(.*)$')


def strip_comments(lines):
    """Remove `;` comments WITHOUT cutting into a quoted value.

    A plain `line.split(";")[0]` is wrong here and was wrong in practice: the
    description "Rising reads as acceptance; Cancel is the same interval
    falling." lost everything from the semicolon onwards, so the value's
    closing quote vanished and the parser reported an unterminated string
    pointing at the line that opened it. Quote state is carried ACROSS lines,
    because a value may span several.

    Returns a list of `(lineno, text)` with comments removed.
    """
    out = []
    in_quote = False
    for n, line in enumerate(lines, start=1):
        kept = []
        for ch in line:
            if ch == '"':
                in_quote = not in_quote
            elif ch == ";" and not in_quote:
                break
            kept.append(ch)
        out.append((n, "".join(kept).rstrip()))
    return out


def join_quoted_values(block, error):
    """Join a `field = "text ... text"` value that spans several lines.

    Prose worth reading does not fit in 78 columns, so descriptions wrap. The
    rule is deliberately the QUOTE and not the indentation, and not "a line
    that does not look like a field":

    the unquoted-continuation rule was tried first and is unsound. A
    description containing the sentence "the triangle has no volume control"
    begins with a channel name, so the sound-effect parser read it as an
    instruction and reported `expected name=value, found 'has'` -- a diagnostic
    pointing at line 48 of a file whose line 48 is prose. An opening quote with
    no closing quote is unambiguous, and an unterminated one is an error that
    names itself.

    `block` is a list of `(lineno, text)`; the result is the same shape with
    continuations folded into the line that opened them.
    """
    out = []
    pending_text = None
    pending_line = 0
    for lineno, line in block:
        s = line.strip()
        if pending_text is not None:
            pending_text += " " + s
            if s.endswith('"'):
                out.append((pending_line, pending_text))
                pending_text = None
            continue
        m = QUOTED_OPEN_RE.match(s)
        if m and not m.group(2).endswith('"'):
            pending_text, pending_line = s, lineno
            continue
        out.append((lineno, line))
    if pending_text is not None:
        raise error(
            'a quoted value opened on line %d is never closed. A value that '
            'spans several lines opens with " and closes with " on the last '
            'of them' % pending_line, pending_line)
    return out


# --------------------------------------------------------------- envelopes
def parse_envelope(value, error):
    """`1 2 3 | loop 2 | release 4` -> ir.Envelope.

    `error(message)` builds the exception the caller wants, so that this one
    implementation serves both the instrument format and the composition
    language and a diagnostic still names the right file and line.

    Bars separate the value list from its markers, and the markers are NAMED
    rather than positional because a bare trailing number is exactly the kind
    of thing both a human and a generating agent get wrong.
    """
    parts = [p.strip() for p in str(value).split("|")]
    try:
        values = [int(tok) for tok in parts[0].split()]
    except ValueError:
        raise error("envelope values must be integers: %r" % parts[0])
    if not values:
        raise error("envelope has no values")
    env = ir.Envelope(values=values)
    seen = set()
    for extra in parts[1:]:
        if not extra:
            continue
        bits = extra.split()
        if len(bits) != 2 or bits[0] not in ("loop", "release"):
            raise error("expected 'loop N' or 'release N', found %r" % extra)
        if bits[0] in seen:
            raise error("envelope names %s twice" % bits[0])
        seen.add(bits[0])
        try:
            setattr(env, bits[0], int(bits[1]))
        except ValueError:
            raise error("%s index must be an integer, found %r"
                        % (bits[0], bits[1]))
    return env


def format_envelope(env):
    """The inverse of `parse_envelope`, for catalogues and round-trip tests."""
    if env is None:
        return ""
    out = " ".join(str(v) for v in env.values)
    if env.loop is not None:
        out += " | loop %d" % env.loop
    if env.release is not None:
        out += " | release %d" % env.release
    return out


# ------------------------------------------------------------- definitions
@dataclasses.dataclass
class InstrumentDef:
    """One reusable instrument.

    `channels` is the compatibility declaration and is checked against the
    envelopes: an instrument that sets `duty` is not compatible with the
    triangle, because duty is inert there, and saying otherwise would be the
    exact failure HMP-2 section 5 prohibits.
    """
    id: str
    name: str = ""
    role: str = ""
    description: str = ""
    channels: typing.Tuple[str, ...] = ()
    volume: typing.Optional[ir.Envelope] = None
    duty: typing.Optional[ir.Envelope] = None
    arpeggio: typing.Optional[ir.Envelope] = None
    pitch: typing.Optional[ir.Envelope] = None
    pitch_relative: bool = False
    range_lo: typing.Optional[int] = None
    range_hi: typing.Optional[int] = None
    articulation: str = "sustained"
    tags: typing.Tuple[str, ...] = ()
    source: str = ""
    line: int = 0

    @property
    def wave(self):
        if not self.channels:
            return "pulse"
        return CHANNEL_WAVE[self.channels[0]]

    @property
    def is_percussive(self):
        return self.wave == "noise"

    def to_ir(self, name=None):
        """The `ir.Instrument` a score embeds.

        The library's own id is the default IR name, so a compiled score names
        the instrument it was built from and a catalogue can be joined to a
        compiled artifact by id alone.
        """
        return ir.Instrument(
            name=name or self.id,
            wave=self.wave,
            volume=_copy_env(self.volume),
            duty=_copy_env(self.duty),
            arpeggio=_copy_env(self.arpeggio),
            pitch=_copy_env(self.pitch),
            pitch_relative=self.pitch_relative)

    # ------------------------------------------------------------ validate
    def validate(self):
        err = lambda msg: InstrumentError(msg, self.line, self.source)

        if not ID_RE.match(self.id):
            raise err(
                "instrument id %r is not of the form namespace.name: lowercase "
                "letters, digits and underscores, with at least one dot, e.g. "
                "lead.clear or perc.kick" % self.id)
        if not self.name:
            raise err("instrument %s has no display name; the Executive "
                      "reviews these by name" % self.id)
        if not self.role:
            raise err("instrument %s has no documented role. HMP-2 section 6 "
                      "requires one for every instrument" % self.id)
        if not self.channels:
            raise err("instrument %s declares no compatible channel" % self.id)

        waves = set()
        for chan in self.channels:
            if chan not in CHANNEL_WAVE:
                raise err(
                    "instrument %s claims channel %r; the channels an "
                    "instrument may target are %s (no DPCM and no expansion "
                    "audio are authorised)"
                    % (self.id, chan, ", ".join(sorted(CHANNEL_WAVE))))
            waves.add(CHANNEL_WAVE[chan])
        if len(waves) > 1:
            raise err(
                "instrument %s claims channels of different kinds (%s). An "
                "instrument is defined by its envelopes and a pulse envelope "
                "set means nothing on the noise channel, so one instrument "
                "targets one kind of channel"
                % (self.id, ", ".join(sorted(self.channels))))
        if len(set(self.channels)) != len(self.channels):
            raise err("instrument %s lists a channel twice" % self.id)

        if self.articulation not in ARTICULATIONS:
            raise err("instrument %s has articulation %r; the articulations "
                      "are %s" % (self.id, self.articulation,
                                  ", ".join(ARTICULATIONS)))

        self._validate_envelopes(err)
        self._validate_range(err)
        return self

    def _validate_envelopes(self, err):
        wave = self.wave
        if self.volume is not None:
            self._env_validate(self.volume, "volume", 0, 15, err)
            if wave == "triangle":
                bad = sorted({v for v in self.volume.values
                              if v not in TRIANGLE_GATE_VALUES})
                if bad:
                    raise err(
                        "instrument %s is a TRIANGLE instrument and its volume "
                        "envelope uses %s. The triangle has no volume control: "
                        "the runtime writes the value into $4008, the linear "
                        "counter load register, with the halt bit set, so any "
                        "nonzero value sounds at full amplitude and only zero "
                        "is silence. Write the envelope as a GATE using 0 and "
                        "15 -- for example `15 15 15 0` for a note that stops "
                        "after three frames -- so the definition says what is "
                        "actually heard"
                        % (self.id, ", ".join(str(v) for v in bad)))
        if self.duty is not None:
            if wave == "triangle":
                raise err(
                    "instrument %s is a TRIANGLE instrument and sets a duty "
                    "envelope. The runtime ORs the duty lookup into the volume "
                    "register for the pulse and noise channels only, so duty "
                    "is inert on the triangle and the envelope would be "
                    "silently ignored" % self.id)
            if wave == "noise":
                # Reached only through `mode`, which is translated to a duty
                # envelope; a hand-written `duty` on noise is refused in the
                # parser with a message that names `mode`.
                self._env_validate(self.duty, "mode", 0, 1, err)
            else:
                self._env_validate(self.duty, "duty", 0, 3, err)
        if self.arpeggio is not None:
            self._env_validate(self.arpeggio, "arpeggio", -63, 63, err)
        if self.pitch is not None:
            if wave == "noise":
                raise err(
                    "instrument %s is a NOISE instrument and sets a pitch "
                    "envelope. The runtime's noise path never calls "
                    "famistudio_get_note_pitch, which is the only consumer of "
                    "the pitch envelope, so it would have no effect at all. "
                    "Use `arpeggio` to move a noise instrument's period index"
                    % self.id)
            self._env_validate(self.pitch, "pitch", -63, 63, err)

    def _env_validate(self, env, label, lo, hi, err):
        if not env.values:
            raise err("instrument %s has an empty %s envelope"
                      % (self.id, label))
        for v in env.values:
            if not (lo <= v <= hi):
                raise err("instrument %s: %s envelope value %d is outside "
                          "%d..%d" % (self.id, label, v, lo, hi))
        n = len(env.values)
        for marker, idx in (("loop", env.loop), ("release", env.release)):
            if idx is None:
                continue
            if not (0 <= idx < n):
                raise err(
                    "instrument %s: %s envelope %s index %d is outside "
                    "0..%d. The index addresses the value list, so it counts "
                    "from zero" % (self.id, label, marker, idx, n - 1))
        if env.release is not None and env.loop is None:
            raise err(
                "instrument %s: the %s envelope has a release point but no "
                "loop point. The model is [attack][sustain loop][release "
                "tail]: the loop opens the sustain and the release closes it"
                % (self.id, label))
        if env.release is not None and env.loop is not None \
                and env.release <= env.loop:
            raise err(
                "instrument %s: the %s envelope releases at index %d, at or "
                "before its loop at index %d. The sustain loop must open "
                "before the release closes it"
                % (self.id, label, env.release, env.loop))

    def _validate_range(self, err):
        lo, hi = self.range_lo, self.range_hi
        if lo is None and hi is None:
            return
        if lo is None or hi is None:
            raise err("instrument %s declares half a range; give both the "
                      "lowest and the highest note" % self.id)
        if self.wave == "noise":
            for label, v in (("low", lo), ("high", hi)):
                if not (0 <= v <= 15):
                    raise err(
                        "instrument %s is a noise instrument, so its range is "
                        "in PERIOD INDICES 0..15 and the %s end is %d. The APU "
                        "noise period register has four bits"
                        % (self.id, label, v))
            if lo > hi:
                raise err("instrument %s has range %d..%d, which is inverted"
                          % (self.id, lo, hi))
            return
        for label, v in (("low", lo), ("high", hi)):
            if not (0 <= v <= 127):
                raise err("instrument %s: the %s end of its range is MIDI %d, "
                          "outside 0..127" % (self.id, label, v))
        if lo > hi:
            raise err(
                "instrument %s has range %s..%s, which is inverted"
                % (self.id, note_name(lo), note_name(hi)))
        floor = lowest_playable(self.wave)
        if lo < floor:
            raise err(
                "instrument %s declares its range from %s (MIDI %d) and the "
                "lowest note the %s channel can actually play is %s (MIDI %d). "
                "Below that the APU's eleven-bit timer cannot hold the period "
                "and the runtime writes the low byte only, playing roughly two "
                "octaves wrong"
                % (self.id, note_name(lo), lo, self.wave, note_name(floor),
                   floor))
        ceiling = highest_playable(self.wave)
        if hi > ceiling:
            raise err(
                "instrument %s declares its range up to %s (MIDI %d) and the "
                "runtime's note table ends at %s (MIDI %d) on the %s channel"
                % (self.id, note_name(hi), hi, note_name(ceiling), ceiling,
                   self.wave))

    def covers(self, note):
        """True when `note` is inside the declared range (or none is declared)."""
        if self.range_lo is None:
            return True
        return self.range_lo <= note <= self.range_hi


def _copy_env(env):
    if env is None:
        return None
    return ir.Envelope(values=list(env.values), loop=env.loop,
                       release=env.release)


# ----------------------------------------------------------- note helpers
NOTE_SEMITONES = {"c": 0, "d": 2, "e": 4, "f": 5, "g": 7, "a": 9, "b": 11}
NOTE_NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
NOTE_RE = re.compile(r"^([a-gA-G])([+#\-]*)(-?\d+)$")


def parse_note(text, error):
    """`c4`, `f#3`, `bb2` -> MIDI. Octave 4 holds middle C = MIDI 60.

    A note NAME, unlike a note in the composition language, always carries its
    octave: there is no cursor state here, and a range written `c3 c6` must
    mean the same thing in every file that contains it.
    """
    m = NOTE_RE.match(str(text).strip())
    if not m:
        raise error(
            "%r is not a note name. A note name is a letter, optional "
            "accidentals (+ or # to raise, - to lower) and an octave number, "
            "e.g. c4, f#3, b-2. Middle C is c4" % text)
    letter, accidentals, octave = m.group(1).lower(), m.group(2), int(m.group(3))
    semis = NOTE_SEMITONES[letter]
    for ch in accidentals:
        semis += 1 if ch in "+#" else -1
    midi = (octave + 1) * 12 + semis
    if not (0 <= midi <= 127):
        raise error("note %r is MIDI %d, outside 0..127" % (text, midi))
    return midi


def note_name(midi):
    return "%s%d" % (NOTE_NAMES[midi % 12], midi // 12 - 1)


def _period_for(midi, wave):
    """The APU timer value the runtime would program for `midi`."""
    divisor = 32.0 if wave == "triangle" else 16.0
    f = 440.0 * (2.0 ** ((midi - 69) / 12.0))
    return int(round(1789773.0 / (divisor * f))) - 1


def lowest_playable(wave):
    """The lowest MIDI note whose period fits the eleven-bit APU timer."""
    for midi in range(0, 128):
        if _period_for(midi, wave) <= 0x7FF:
            return midi
    raise InstrumentError("no note fits the APU timer on %s" % wave)


def highest_playable(wave):
    """The highest MIDI note the runtime's 96-entry note table reaches.

    Index 1 of the table is MIDI 24 (C1) on a pulse channel; the triangle is
    fed the same table one octave lower, so its table top is an octave down.
    Derived from `emit_famistudio.NOTE_INDEX_FOR_MIDI_0` rather than restated,
    so the two cannot disagree.
    """
    from . import emit_famistudio as fs
    top = fs.NOTE_TABLE_LAST - fs.NOTE_INDEX_FOR_MIDI_0
    if wave == "triangle":
        top -= fs.TRIANGLE_SEMITONE_OFFSET
    return min(127, top)


# -------------------------------------------------------------- the parser
_SCALAR_FIELDS = ("name", "role", "description", "articulation")


class _Parser:
    def __init__(self, text, source):
        self.lines = [t for _n, t in strip_comments(text.splitlines())]
        self.source = str(source)
        self.format = INSTRUMENT_FORMAT
        self.library = ""
        self.defs = []

    def err(self, message, line=None):
        return InstrumentError(message, line, self.source)

    def parse(self):
        i = 0
        while i < len(self.lines):
            raw = self.lines[i]
            lineno = i + 1
            line = raw.strip()
            if not line:
                i += 1
                continue
            if line.startswith("#"):
                self._directive(line, lineno)
                i += 1
                continue
            if line.startswith("@instrument"):
                block, i = self._gather(i)
                self.defs.append(self._instrument(block))
                continue
            raise self.err(
                "expected a directive, an @instrument block or a comment, "
                "found %r" % line[:32], lineno)
        ids = {}
        for d in self.defs:
            if d.id in ids:
                raise self.err(
                    "instrument id %r is defined twice in this file, at lines "
                    "%d and %d" % (d.id, ids[d.id], d.line), d.line)
            ids[d.id] = d.line
        return self.defs

    def _gather(self, i):
        block = []
        start = i
        while i < len(self.lines):
            line = self.lines[i].rstrip()
            block.append((i + 1, line))
            if line.strip() == "end":
                return block, i + 1
            i += 1
        raise self.err("the @instrument block opened here is never closed with "
                       "'end'", start + 1)

    def _directive(self, text, lineno):
        m = re.match(r"^#([A-Za-z_]+)\s*(.*)$", text)
        if not m:
            raise self.err("malformed directive %r" % text, lineno)
        name, value = m.group(1).upper(), m.group(2).strip()
        quoted = value[1:-1] if len(value) >= 2 and value[0] == value[-1] == '"' \
            else value
        if name == "INSTRUMENT_FORMAT":
            try:
                version = int(value)
            except ValueError:
                raise self.err("#INSTRUMENT_FORMAT takes a version number",
                               lineno)
            if version not in SUPPORTED_FORMATS:
                raise self.err(
                    "#INSTRUMENT_FORMAT %d; this toolkit speaks %s"
                    % (version, ", ".join(str(v) for v in SUPPORTED_FORMATS)),
                    lineno)
            self.format = version
        elif name == "LIBRARY":
            self.library = quoted
        elif name == "NOTE":
            pass                      # free-text commentary, kept out of data
        else:
            raise self.err(
                "unknown directive #%s in an instrument library. The "
                "directives are #INSTRUMENT_FORMAT, #LIBRARY and #NOTE" % name,
                lineno)

    def _instrument(self, block):
        lineno, header = block[0][0], block[0][1].strip().split()
        if len(header) != 2:
            raise self.err("@instrument takes exactly one id, e.g. "
                           "`@instrument lead.clear`", lineno)
        inst = InstrumentDef(id=header[1], source=self.source, line=lineno)
        seen = set()
        body = join_quoted_values(block[1:-1], self.err)
        for ln, line in body:
            s = line.strip()
            if not s:
                continue
            m = re.match(r"^([a-z_]+)\s*=\s*(.*)$", s)
            if not m:
                raise self.err(
                    "expected 'field = value' inside @instrument %s, found %r"
                    % (inst.id, s[:32]), ln)
            field, value = m.group(1), m.group(2).strip()
            if field in seen:
                raise self.err("instrument %s sets %s twice"
                               % (inst.id, field), ln)
            seen.add(field)
            self._field(inst, field, value, ln)
        return inst.validate()

    def _field(self, inst, field, value, ln):
        err = lambda msg: self.err(msg, ln)
        unquoted = value[1:-1] if len(value) >= 2 \
            and value[0] == value[-1] == '"' else value

        if field in _SCALAR_FIELDS:
            setattr(inst, field, unquoted)
        elif field == "channels":
            inst.channels = tuple(value.split())
        elif field in ("volume", "duty", "arpeggio", "pitch"):
            if field == "duty" and "noise" in inst.channels:
                raise err(
                    "instrument %s targets the noise channel, where the duty "
                    "envelope is really the noise MODE bit. Write `mode = 0` "
                    "or `mode = 1` instead, so the definition says what the "
                    "hardware does" % inst.id)
            setattr(inst, field, parse_envelope(value, err))
        elif field == "mode":
            if "noise" not in inst.channels:
                raise err(
                    "instrument %s sets `mode`, which is the NOISE channel's "
                    "mode bit, and it does not target the noise channel. On a "
                    "pulse channel the equivalent field is `duty`" % inst.id)
            env = parse_envelope(value, err)
            # Stored as the duty envelope because that is the envelope slot the
            # runtime reads it from; the format hides that and the validator
            # range-checks it as a mode.
            inst.duty = env
        elif field == "pitch_mode":
            if value not in ("absolute", "relative"):
                raise err("pitch_mode is absolute or relative, not %r" % value)
            inst.pitch_relative = (value == "relative")
        elif field == "range":
            bits = value.split()
            if len(bits) != 2:
                raise err(
                    "range takes two values, the lowest and the highest, e.g. "
                    "`range = c3 c6`, or two period indices on the noise "
                    "channel, e.g. `range = 0 15`")
            if "noise" in inst.channels:
                try:
                    inst.range_lo, inst.range_hi = (int(b) for b in bits)
                except ValueError:
                    raise err("a noise instrument's range is two period "
                              "indices 0..15, e.g. `range = 2 12`")
            else:
                inst.range_lo = parse_note(bits[0], err)
                inst.range_hi = parse_note(bits[1], err)
        elif field == "tags":
            inst.tags = tuple(value.replace(",", " ").split())
        else:
            raise err(
                "unknown instrument field %r. The fields are: name, role, "
                "description, channels, volume, duty, mode, arpeggio, pitch, "
                "pitch_mode, range, articulation, tags" % field)


def parse_string(text, source="<string>"):
    return _Parser(text, source).parse()


def parse_file(path):
    path = pathlib.Path(path)
    return _Parser(path.read_text(), str(path)).parse()


# ------------------------------------------------------------- the library
class Library:
    """Every instrument the project can reference, resolved by id.

    A library is built from a DIRECTORY of `.nmtinst` files rather than from
    one file, so that the catalogue can be organised by family without any
    composition knowing which file an instrument lives in. Duplicate ids across
    files are an error naming both files, because the alternative -- last one
    wins -- silently changes what every importing composition sounds like.
    """

    def __init__(self):
        self.instruments = {}
        self.files = []

    # ------------------------------------------------------------ loading
    def add_file(self, path):
        path = pathlib.Path(path)
        for d in parse_file(path):
            self.add(d)
        self.files.append(path)
        return self

    def add(self, definition):
        """Add one definition, refusing a CONFLICTING redefinition.

        Adding the IDENTICAL definition again is a no-op, not an error. That
        distinction is load-bearing: a composition compiled against a
        pre-loaded library still runs its own `#IMPORT`, so the same file is
        legitimately read twice and every instrument arrives twice. Treating
        that as a duplicate reported `instrument id 'arp.mystery' is defined
        twice: pulse.nmtinst line 182 and pulse.nmtinst line 182` -- the same
        file, the same line -- which is a self-contradiction and told the
        author nothing about what to do.

        A definition that DIFFERS under an id already present is still an
        error, because that is the case where one of the two compositions
        importing it would silently sound different. `InstrumentDef` is a
        dataclass, so equality compares every field including the source path
        and line, which is exactly the right test: the same definition from the
        same place is the same instrument.
        """
        existing = self.instruments.get(definition.id)
        if existing is not None:
            if existing == definition:
                return self                 # the same file read twice
            raise InstrumentError(
                "instrument id %r is defined twice with DIFFERENT "
                "definitions: %s line %d and %s line %d. Two definitions of "
                "one id would silently change what every composition "
                "importing it sounds like"
                % (definition.id, existing.source, existing.line,
                   definition.source, definition.line))
        self.instruments[definition.id] = definition
        return self

    @classmethod
    def load(cls, root):
        """Load every `.nmtinst` file under `root`, in sorted path order."""
        root = pathlib.Path(root)
        lib = cls()
        if root.is_file():
            return lib.add_file(root)
        if not root.is_dir():
            raise InstrumentError(
                "instrument library %s does not exist. HMP-2 section 6 places "
                "the shared library under instruments/" % root)
        found = sorted(root.rglob("*.nmtinst"))
        if not found:
            raise InstrumentError(
                "instrument library %s contains no .nmtinst files" % root)
        for path in found:
            lib.add_file(path)
        return lib

    # ------------------------------------------------------------ queries
    def __len__(self):
        return len(self.instruments)

    def __contains__(self, key):
        return key in self.instruments

    def __iter__(self):
        return iter(sorted(self.instruments))

    def get(self, instrument_id):
        try:
            return self.instruments[instrument_id]
        except KeyError:
            raise InstrumentError(
                "no instrument %r in the library. %s"
                % (instrument_id, self._suggest(instrument_id)))

    def _suggest(self, wanted):
        """Name the near misses, because a typo in an id is the common error."""
        if not self.instruments:
            return "The library is empty."
        prefix = wanted.split(".")[0]
        near = [k for k in sorted(self.instruments) if k.startswith(prefix)]
        if not near:
            import difflib
            near = difflib.get_close_matches(wanted,
                                             sorted(self.instruments), 5, 0.5)
        if near:
            return "Did you mean: %s?" % ", ".join(near)
        return "Available: %s" % ", ".join(sorted(self.instruments))

    def by_channel(self, channel):
        return [self.instruments[k] for k in sorted(self.instruments)
                if channel in self.instruments[k].channels]

    def by_wave(self, wave):
        return [self.instruments[k] for k in sorted(self.instruments)
                if self.instruments[k].wave == wave]

    def namespaces(self):
        out = {}
        for key in sorted(self.instruments):
            out.setdefault(key.split(".")[0], []).append(self.instruments[key])
        return out

    def catalog(self):
        """A machine-readable catalogue of the whole library."""
        return {
            "instrument_format": INSTRUMENT_FORMAT,
            "count": len(self.instruments),
            "files": [p.as_posix() for p in self.files],
            "instruments": [
                {
                    "id": d.id,
                    "name": d.name,
                    "role": d.role,
                    "description": d.description,
                    "wave": d.wave,
                    "channels": list(d.channels),
                    "articulation": d.articulation,
                    "tags": list(d.tags),
                    "range": ([d.range_lo, d.range_hi]
                              if d.range_lo is not None else None),
                    "range_names": (
                        [note_name(d.range_lo), note_name(d.range_hi)]
                        if d.range_lo is not None and d.wave != "noise"
                        else None),
                    "envelopes": {
                        field: format_envelope(getattr(d, field))
                        for field in ("volume", "duty", "arpeggio", "pitch")
                        if getattr(d, field) is not None
                    },
                    "pitch_mode": ("relative" if d.pitch_relative
                                   else "absolute"),
                    "source": d.source,
                }
                for d in (self.instruments[k] for k in sorted(self.instruments))
            ],
        }
