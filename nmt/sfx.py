#!/usr/bin/env python3
"""NMT-SFX v1 -- the sound effect authoring language and compiler.

HMP-2 section 8 requires a human-readable front end for the FamiStudio Sound
Engine's effect-stream format, so that the Music Director never hand-authors
hexadecimal. This module is the language, the validator and the back end.

THE TARGET FORMAT, derived from the runtime that consumes it
============================================================

Read out of `famistudio_sfx_init`, `famistudio_sfx_play` and
`famistudio_sfx_update` in `third_party/famistudio/famistudio_ca65.s`
(read 2026-12-16):

  * the data begins with ONE WORD pointing at the effect pointer table. A PAL
    build would carry a second word, which is why the indirection exists;
  * `sfx_play` takes an effect number in A, doubles it, and reads a word from
    that table;
  * a stream is then a sequence of
        $80+n, v    write value v into output-buffer SLOT n
        1..127      hold the state established so far for that many frames
        $00         end of effect
  * the slots are the engine's own output buffer:
        0,1,2   pulse 1 volume, period low, period high
        3,4,5   pulse 2 volume, period low, period high
        6,7,8   triangle linear counter, period low, period high
        9,10    noise volume, noise period

HOW LONG A HOLD BYTE HOLDS, traced rather than assumed
=======================================================

This is the exact class of off-by-one that cost HMP-1 a defect in the MUSIC
stream, so it was traced in the runtime instead of being inferred by analogy.

`@store_repeat` writes the byte into `famistudio_sfx_repeat` and then mixes.
On each later frame `sfx_update` does `lda repeat / beq @no_repeat / dec
repeat / bne @update_buf`. So with a hold byte of N:

    frame F          the writes before it are applied, and mixed
    frames F+1..F+N-1  paused, state still mixed   (N-1 frames)
    frame F+N        the NEXT bytes are read

The state therefore stands for exactly N frames, and a hold of N means N
frames with no adjustment. Unlike the music stream's empty-row byte, there is
no +1 here, because the hold byte does not itself consume a row -- the writes
on frame F do. A test asserts the frame count a compiled effect occupies.

WHAT THE FORMAT CANNOT DO, and is therefore not offered
========================================================

  * **No hardware pitch sweep.** The output buffer has no slot for $4001 or
    $4005, so an effect stream cannot reach the APU's sweep units at all. A
    `glide` in this language expands into PER-FRAME PERIOD WRITES and says so;
    it is not the sweep unit and is not described as one. (The runtime does
    drive the sweep unit for smooth vibrato, which HMP-2 section 4 keeps
    disabled.)
  * **No $400F.** Slot 10 is `$400E` only, so an effect cannot reload the noise
    length counter. Every noise effect therefore sets the halt bit in its
    volume byte, which this compiler does unconditionally.
  * **No DPCM.** Not authorised, and the buffer has no slot for it.

ARBITRATION IS THE RUNTIME'S, UNCHANGED
=======================================

HMP-2 section 8 forbids introducing a new priority system. The runtime's model,
read off `@update_buf`, is:

  * on PULSE 1, PULSE 2 and NOISE the effect's volume nibble is compared with
    the music's and the effect wins when it is GREATER THAN OR EQUAL -- `bcc`
    branches away only when the effect is strictly quieter, so **ties go to the
    effect**;
  * on the TRIANGLE there is no comparison at all. The effect wins whenever its
    triangle slot is nonzero, because the triangle has no volume to compare;
  * streams are mixed in ascending order CH0, CH1, ..., each against the
    RUNNING output buffer, so a higher-numbered stream beats a lower-numbered
    one on a tie. Effective priority on pulse and noise is therefore
    (volume, stream index), lexicographically;
  * restoration is automatic and needs no mechanism: the music rewrites the
    whole output buffer every frame before any effect is mixed into it, so an
    effect that ends simply stops winning.

`loudness` in this format is a DOCUMENTED CLASS used to choose the volume an
effect is authored at, and `stream_class` is advice to the game integration
about which stream to play it on. Neither invents a runtime mechanism.
"""
import dataclasses
import pathlib
import re
import typing

from . import instrument as inst_mod

SFX_FORMAT = 1
SUPPORTED_FORMATS = (1,)

CPU_HZ = 1789773.0
MAX_HOLD = 127                  # a hold byte is 1..127; 0 is end-of-effect
MAX_EFFECTS = 128               # `sfx_play` takes 0..127

ID_RE = inst_mod.ID_RE

CATEGORIES = ("interface", "exploration", "battle", "system")

# Advice to the game integration, not a runtime mechanism. See the module
# docstring: the runtime arbitrates by volume and stream order and this
# compiler does not change that.
STREAM_CLASSES = ("ambient", "normal", "urgent")

# Authored volume bands, so that a library is loud where it should be and quiet
# where it should be, and so that the relative loudness of the set is a
# reviewable property rather than an accident of twenty separate decisions.
LOUDNESS = {"soft": 7, "medium": 11, "loud": 15}

# Output-buffer slots, from the runtime's own aliases.
SLOT = {
    "pulse1": {"vol": 0, "lo": 1, "hi": 2},
    "pulse2": {"vol": 3, "lo": 4, "hi": 5},
    "triangle": {"gate": 6, "lo": 7, "hi": 8},
    "noise": {"vol": 9, "period": 10},
}
CHANNELS = tuple(SLOT)

# The values `famistudio_sfx_clear_channel` writes, i.e. "this effect is not
# asking for this channel". Reproduced here so a compiled effect ends in the
# same state the runtime would clear it to.
SILENT = {"pulse1": 0x30, "pulse2": 0x30, "triangle": 0x00, "noise": 0x30}


class SfxError(Exception):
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


# ------------------------------------------------------------- the model
@dataclasses.dataclass
class Step:
    """One authored instruction, before it is laid out on frames."""
    kind: str                       # "set", "wait", "glide", "ramp", "off"
    line: int = 0
    channel: str = ""
    note: typing.Optional[int] = None
    volume: typing.Optional[int] = None
    duty: typing.Optional[int] = None
    mode: typing.Optional[int] = None
    period: typing.Optional[int] = None
    gate: typing.Optional[int] = None
    frames: int = 0
    to_note: typing.Optional[int] = None
    to_period: typing.Optional[int] = None
    to_volume: typing.Optional[int] = None


@dataclasses.dataclass
class SfxEffect:
    id: str
    name: str = ""
    category: str = ""
    role: str = ""
    description: str = ""
    loudness: str = "medium"
    stream_class: str = "normal"
    tags: typing.Tuple[str, ...] = ()
    steps: typing.List[Step] = dataclasses.field(default_factory=list)
    source: str = ""
    line: int = 0

    def validate(self):
        err = lambda m: SfxError(m, self.line, self.source)
        if not ID_RE.match(self.id):
            raise err("effect id %r is not of the form category.name, e.g. "
                      "ui.confirm or battle.sword" % self.id)
        if not self.name:
            raise err("effect %s has no display name" % self.id)
        if not self.category:
            raise err("effect %s declares no category; the categories are %s"
                      % (self.id, ", ".join(CATEGORIES)))
        if self.category not in CATEGORIES:
            raise err("effect %s has category %r; the categories are %s"
                      % (self.id, self.category, ", ".join(CATEGORIES)))
        if not self.role:
            raise err("effect %s has no documented role. HMP-2 section 9 "
                      "requires one for every effect" % self.id)
        if self.loudness not in LOUDNESS:
            raise err("effect %s has loudness %r; the bands are %s"
                      % (self.id, self.loudness, ", ".join(sorted(LOUDNESS))))
        if self.stream_class not in STREAM_CLASSES:
            raise err("effect %s has stream_class %r; the classes are %s"
                      % (self.id, self.stream_class,
                         ", ".join(STREAM_CLASSES)))
        if not self.steps:
            raise err("effect %s has no steps, so it would make no sound"
                      % self.id)
        if not any(s.kind in ("wait", "glide", "ramp") and s.frames
                   for s in self.steps):
            raise err(
                "effect %s never waits, so every write would land on one frame "
                "and the effect would end before anything was heard. Add a "
                "`wait` after the writes that should be audible" % self.id)
        return self

    # ---------------------------------------------------------- timeline
    def timeline(self):
        """Lay the steps out as `(frame, slot, value)` writes.

        This is the ONE place the authored language becomes register values,
        and it is kept separate from the byte encoder for the same reason the
        music emitter builds a per-frame lane first: converting straight from
        an instruction list to bytes interleaves two different kinds of
        mistake.
        """
        err = lambda m, ln: SfxError(m, ln, self.source)
        state = {}                   # slot -> last value WRITTEN
        chan_state = {c: {} for c in CHANNELS}
        writes = []
        frame = 0

        def put(slot, value, at):
            if state.get(slot) == value:
                return               # the buffer already holds it
            state[slot] = value
            # A later write to the same slot on the same FRAME replaces the
            # earlier one instead of being appended. Without this, `noise
            # period=2` immediately followed by `glide noise ...` emitted two
            # period bytes for frame 0, of which only the second could ever be
            # heard -- measured, two wasted bytes per glide and a stream that
            # claimed a value it never played.
            for i, (w_at, w_slot, _v) in enumerate(writes):
                if w_at == at and w_slot == slot:
                    writes[i] = (at, slot, value)
                    return
            writes.append((at, slot, value))

        def apply(chan, at, ln):
            """Write whatever the channel's current authored state implies."""
            cs = chan_state[chan]
            if chan in ("pulse1", "pulse2"):
                vol = cs.get("volume", 0)
                duty = cs.get("duty", 0)
                put(SLOT[chan]["vol"], (duty << 6) | 0x30 | (vol & 0x0F), at)
                if cs.get("note") is not None:
                    period = pulse_period(cs["note"], err, ln)
                    put(SLOT[chan]["lo"], period & 0xFF, at)
                    # Length-counter load index 1 in the high byte. The halt
                    # bit above means the counter never clocks, so the index is
                    # inert; it is written because $4003 is where the period's
                    # top three bits live and they have to go somewhere.
                    put(SLOT[chan]["hi"], ((period >> 8) & 0x07) | 0x08, at)
            elif chan == "triangle":
                gate = cs.get("gate", 0)
                # Nonzero plays, zero is silence, and the halt bit keeps the
                # linear counter from clocking down. There is no volume here --
                # see nmt/instrument.py for the full derivation.
                put(SLOT[chan]["gate"], 0x80 | 0x7F if gate else 0x00, at)
                if cs.get("note") is not None:
                    period = triangle_period(cs["note"], err, ln)
                    put(SLOT[chan]["lo"], period & 0xFF, at)
                    put(SLOT[chan]["hi"], ((period >> 8) & 0x07) | 0x08, at)
            else:
                vol = cs.get("volume", 0)
                put(SLOT[chan]["vol"], 0x30 | (vol & 0x0F), at)
                period = cs.get("period", 0)
                mode = cs.get("mode", 0)
                put(SLOT[chan]["period"], ((mode & 1) << 7) | (period & 0x0F),
                    at)

        for step in self.steps:
            if step.kind == "wait":
                frame += step.frames
                continue
            if step.kind == "off":
                chan_state[step.channel] = {}
                put(SLOT[step.channel][
                    "gate" if step.channel == "triangle" else "vol"],
                    SILENT[step.channel], frame)
                continue
            if step.kind == "set":
                cs = chan_state[step.channel]
                for field in ("note", "volume", "duty", "mode", "period",
                              "gate"):
                    value = getattr(step, field)
                    if value is not None:
                        cs[field] = value
                # Setting a note on the triangle opens the gate unless the step
                # closed it explicitly, so `triangle note=c3` sounds rather
                # than quietly doing nothing.
                if step.channel == "triangle" and step.note is not None \
                        and step.gate is None:
                    cs.setdefault("gate", 1)
                apply(step.channel, frame, step.line)
                continue
            if step.kind in ("glide", "ramp"):
                # Expanded into per-frame writes. The format has no hardware
                # sweep to reach -- see the module docstring -- so this is the
                # only mechanism, and naming it `glide` rather than `sweep`
                # keeps the distinction visible in the source.
                cs = chan_state[step.channel]
                n = step.frames
                # BOTH ENDPOINTS ARE CAPTURED ONCE, before the loop. Reading
                # the start value back out of the channel state on every
                # iteration made each step interpolate from the previous
                # result, which is a compounding ease-out and not the linear
                # sweep the language promises: a noise glide 2 -> 9 over six
                # frames produced 2, 3, 5, 7, 9, 9 instead of 2, 3, 5, 6, 8, 9,
                # and arrived a frame early.
                if step.kind == "glide" and step.channel == "noise":
                    p0, p1 = cs.get("period", 0), step.to_period
                elif step.kind == "glide":
                    origin = cs.get("note")
                    if origin is None:
                        raise err(
                            "effect %s glides on %s with no note sounding; set "
                            "a note before gliding"
                            % (self.id, step.channel), step.line)
                    # Interpolated in PERIOD space rather than in semitones: a
                    # linear period sweep is what the hardware does when it is
                    # driven a frame at a time, and it is what a listener hears
                    # as a smooth slide.
                    p0 = _period_of(step.channel, origin, err, step.line)
                    p1 = _period_of(step.channel, step.to_note, err, step.line)
                else:
                    p0, p1 = cs.get("volume", 0), step.to_volume

                for k in range(1, n + 1):
                    # INCLUSIVE interpolation: the first of the n frames
                    # carries the START value and the last carries the target,
                    # so a glide covers its whole range inside its own
                    # duration. Interpolating from k/n instead skipped the
                    # start value entirely.
                    t = (k - 1) / float(n - 1) if n > 1 else 1.0
                    value = int(round(p0 + (p1 - p0) * t))
                    if step.kind == "ramp":
                        cs["volume"] = value
                    elif step.channel == "noise":
                        cs["period"] = value
                    else:
                        cs["note"] = None
                        cs["_period_override"] = value
                    _apply_with_override(self, chan_state, step.channel,
                                         frame + k - 1, step.line, put, err)
                frame += n
                if step.kind == "glide" and step.channel != "noise":
                    cs["note"] = step.to_note
                    cs.pop("_period_override", None)
                continue
            raise err("unknown step kind %r" % step.kind, step.line)

        return sorted(writes), frame


def _apply_with_override(effect, chan_state, chan, at, ln, put, err):
    """Write a channel whose period has been overridden by a glide step."""
    cs = chan_state[chan]
    if chan in ("pulse1", "pulse2"):
        put(SLOT[chan]["vol"],
            (cs.get("duty", 0) << 6) | 0x30 | (cs.get("volume", 0) & 0x0F), at)
        period = cs.get("_period_override")
        if period is None and cs.get("note") is not None:
            period = pulse_period(cs["note"], err, ln)
        if period is not None:
            put(SLOT[chan]["lo"], period & 0xFF, at)
            put(SLOT[chan]["hi"], ((period >> 8) & 0x07) | 0x08, at)
    elif chan == "triangle":
        put(SLOT[chan]["gate"], 0x80 | 0x7F if cs.get("gate", 0) else 0x00, at)
        period = cs.get("_period_override")
        if period is None and cs.get("note") is not None:
            period = triangle_period(cs["note"], err, ln)
        if period is not None:
            put(SLOT[chan]["lo"], period & 0xFF, at)
            put(SLOT[chan]["hi"], ((period >> 8) & 0x07) | 0x08, at)
    else:
        put(SLOT[chan]["vol"], 0x30 | (cs.get("volume", 0) & 0x0F), at)
        put(SLOT[chan]["period"],
            ((cs.get("mode", 0) & 1) << 7) | (cs.get("period", 0) & 0x0F), at)


# ------------------------------------------------------------- periods
def pulse_period(midi, err, line):
    f = 440.0 * (2.0 ** ((midi - 69) / 12.0))
    p = int(round(CPU_HZ / (16.0 * f))) - 1
    if not (8 <= p <= 0x7FF):
        raise err(
            "%s needs a pulse period of %d and the APU accepts 8..2047 -- "
            "below 8 the channel is silenced by hardware and above 2047 the "
            "eleven-bit timer cannot hold it"
            % (inst_mod.note_name(midi), p), line)
    return p


def triangle_period(midi, err, line):
    f = 440.0 * (2.0 ** ((midi - 69) / 12.0))
    p = int(round(CPU_HZ / (32.0 * f))) - 1
    if not (2 <= p <= 0x7FF):
        raise err("%s needs a triangle period of %d, outside 2..2047"
                  % (inst_mod.note_name(midi), p), line)
    return p


def _period_of(chan, midi, err, line):
    return triangle_period(midi, err, line) if chan == "triangle" \
        else pulse_period(midi, err, line)


# -------------------------------------------------------------- encoding
def encode_effect(effect):
    """One effect's byte stream, plus the frames it occupies.

    Returns `(bytes, frames, writes)`. The frame count is derived from the
    SAME timeline the bytes are, so a duration reported in a catalogue and the
    duration a ROM plays cannot disagree.
    """
    writes, total_frames = effect.timeline()
    err = lambda m: SfxError(m, effect.line, effect.source)

    by_frame = {}
    for frame, slot, value in writes:
        by_frame.setdefault(frame, []).append((slot, value))

    out = []
    cursor = 0
    for frame in sorted(by_frame):
        gap = frame - cursor
        while gap > 0:
            take = min(MAX_HOLD, gap)
            out.append(take)
            gap -= take
            cursor += take
        for slot, value in by_frame[frame]:
            out.append(0x80 | slot)
            out.append(value & 0xFF)
    # Hold the final state for whatever remains, so the effect's authored
    # length is the length it actually occupies rather than ending early at the
    # last write.
    gap = total_frames - cursor
    while gap > 0:
        take = min(MAX_HOLD, gap)
        out.append(take)
        gap -= take
        cursor += take
    out.append(0x00)

    for b in out:
        if not (0 <= b <= 255):
            raise err("effect %s produced byte %r, which is not a byte"
                      % (effect.id, b))
    return out, total_frames, writes


def emit_library(effects, name="library", segment="SFXDATA"):
    """Every effect, as one ca65 source in the runtime's data layout."""
    if len(effects) > MAX_EFFECTS:
        raise SfxError(
            "%d effects; `famistudio_sfx_play` takes an index 0..127, so a "
            "single effect bank holds at most %d"
            % (len(effects), MAX_EFFECTS))

    lines = ["; Generated by the NES Music Toolkit from NMT-SFX v%d. "
             "Do not edit." % SFX_FORMAT,
             "; Target: FamiStudio Sound Engine effect streams, ca65, NTSC.",
             "; Effects are indexed in the order listed below; the index is "
             "what", "; `famistudio_sfx_play` takes in A.", ""]
    lines.append('.segment "%s"' % segment)
    lines.append("")
    lines.append(".export sfx_data_%s" % name)
    lines.append("sfx_data_%s:" % name)
    lines.append("\t.word sfx_table_%s\t; NTSC effect pointer table" % name)
    lines.append("")
    lines.append("sfx_table_%s:" % name)
    for i, effect in enumerate(effects):
        lines.append("\t.word %s\t; effect %d: %s"
                     % (_label(effect.id), i, effect.id))
    lines.append("")

    total = 0
    index = {}
    for i, effect in enumerate(effects):
        data, frames, _writes = encode_effect(effect)
        total += len(data)
        index[effect.id] = {"index": i, "bytes": len(data), "frames": frames}
        lines.append("; %s -- %s (%s). %d frames, %.2f s, %d bytes"
                     % (effect.id, effect.name, effect.category, frames,
                        frames / 60.0988, len(data)))
        lines.append("%s:" % _label(effect.id))
        row = []
        for b in data:
            row.append("$%02X" % b)
            if len(row) >= 16:
                lines.append("\t.byte " + ", ".join(row))
                row = []
        if row:
            lines.append("\t.byte " + ", ".join(row))
        lines.append("")

    lines.insert(5, "; %d effects, %d bytes of stream data plus %d bytes of "
                    "table" % (len(effects), total, 2 + 2 * len(effects)))
    return "\n".join(lines) + "\n", index


def _label(effect_id):
    return "sfx_%s" % re.sub(r"[^a-z0-9]", "_", effect_id)


# -------------------------------------------------------------- parsing
_SCALAR_FIELDS = ("name", "category", "role", "description", "loudness",
                  "stream_class")
_META_FIELDS = _SCALAR_FIELDS + ("tags",)


class _Parser:
    def __init__(self, text, source):
        # Comments are removed by the quote-aware stripper, so that a `;` in a
        # description is prose and not a comment marker.
        self.lines = [t for _n, t
                      in inst_mod.strip_comments(text.splitlines())]
        self.source = str(source)
        self.effects = []

    def err(self, message, line=None):
        return SfxError(message, line, self.source)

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
            if line.startswith("@effect"):
                block, i = self._gather(i)
                self.effects.append(self._effect(block))
                continue
            raise self.err("expected a directive, an @effect block or a "
                           "comment, found %r" % line[:32], lineno)
        seen = {}
        for e in self.effects:
            if e.id in seen:
                raise self.err("effect id %r is defined twice, at lines %d "
                               "and %d" % (e.id, seen[e.id], e.line), e.line)
            seen[e.id] = e.line
        return self.effects

    def _gather(self, i):
        block, start = [], i
        while i < len(self.lines):
            line = self.lines[i].rstrip()
            block.append((i + 1, line))
            if line.strip() == "end":
                return block, i + 1
            i += 1
        raise self.err("the @effect block opened here is never closed with "
                       "'end'", start + 1)

    def _directive(self, text, lineno):
        m = re.match(r"^#([A-Za-z_]+)\s*(.*)$", text)
        if not m:
            raise self.err("malformed directive %r" % text, lineno)
        name, value = m.group(1).upper(), m.group(2).strip()
        if name == "SFX_FORMAT":
            if int(value) not in SUPPORTED_FORMATS:
                raise self.err("#SFX_FORMAT %s; this toolkit speaks %s"
                               % (value, ", ".join(map(str,
                                                       SUPPORTED_FORMATS))),
                               lineno)
        elif name in ("LIBRARY", "NOTE"):
            pass
        else:
            raise self.err("unknown directive #%s in a sound effect library. "
                           "The directives are #SFX_FORMAT, #LIBRARY and "
                           "#NOTE" % name, lineno)

    def _effect(self, block):
        lineno, header = block[0][0], block[0][1].strip().split()
        if len(header) != 2:
            raise self.err("@effect takes exactly one id, e.g. "
                           "`@effect ui.confirm`", lineno)
        effect = SfxEffect(id=header[1], source=self.source, line=lineno)
        seen = set()
        # Multi-line prose is folded first, by the QUOTE rule, so that a
        # description is never mistaken for an instruction. See
        # `nmt.instrument.join_quoted_values` for why the obvious
        # alternatives do not work.
        body = inst_mod.join_quoted_values(block[1:-1], self.err)
        for ln, line in body:
            s = line.strip()
            if not s:
                continue
            m = re.match(r"^([a-z_]+)\s*=\s*(.*)$", s)
            if m and m.group(1) in _META_FIELDS:
                field, value = m.group(1), m.group(2).strip()
                if field in seen:
                    raise self.err("effect %s sets %s twice"
                                   % (effect.id, field), ln)
                seen.add(field)
                self._meta(effect, field, value, ln)
                continue
            effect.steps.extend(self._step(effect, s, ln))
        return effect.validate()

    def _meta(self, effect, field, value, ln):
        unquoted = value[1:-1] if len(value) >= 2 \
            and value[0] == value[-1] == '"' else value
        if field == "tags":
            effect.tags = tuple(value.replace(",", " ").split())
        else:
            setattr(effect, field, unquoted)

    # ------------------------------------------------------------- steps
    def _step(self, effect, text, ln):
        parts = text.split()
        head = parts[0]

        if head == "wait":
            if len(parts) != 2:
                raise self.err("`wait` takes a frame count, e.g. `wait 4`", ln)
            frames = self._int(parts[1], "wait", ln, 1, 1024)
            return [Step(kind="wait", frames=frames, line=ln)]

        if head == "off":
            if len(parts) != 2 or parts[1] not in CHANNELS:
                raise self.err(
                    "`off` takes a channel, e.g. `off pulse1`. The channels "
                    "are %s" % ", ".join(CHANNELS), ln)
            return [Step(kind="off", channel=parts[1], line=ln)]

        if head in ("glide", "ramp"):
            if len(parts) < 2 or parts[1] not in CHANNELS:
                raise self.err("`%s` takes a channel first, e.g. "
                               "`%s pulse1 to=c5 frames=8`" % (head, head), ln)
            step = Step(kind=head, channel=parts[1], line=ln)
            opts = self._options(parts[2:], ln)
            if "frames" not in opts:
                raise self.err("`%s` needs frames=, e.g. frames=8" % head, ln)
            step.frames = self._int(opts.pop("frames"), "frames", ln, 1, 1024)
            if head == "glide":
                if "to" not in opts:
                    raise self.err(
                        "`glide` needs to=, a note name on a pitched channel "
                        "or a period index on noise, e.g. `to=c5`", ln)
                target = opts.pop("to")
                if step.channel == "noise":
                    step.to_period = self._int(target, "to", ln, 0, 15)
                else:
                    step.to_note = inst_mod.parse_note(
                        target, lambda m: self.err(m, ln))
            else:
                if "to" not in opts:
                    raise self.err("`ramp` needs to=, a volume 0..15", ln)
                step.to_volume = self._int(opts.pop("to"), "to", ln, 0, 15)
            if opts:
                raise self.err("`%s` does not take %s"
                               % (head, ", ".join(sorted(opts))), ln)
            return [step]

        if head in CHANNELS:
            step = Step(kind="set", channel=head, line=ln)
            opts = self._options(parts[1:], ln)
            self._channel_options(step, opts, ln)
            return [step]

        raise self.err(
            "unknown instruction %r. An effect step is a channel name "
            "(%s) with settings, `wait N`, `glide <channel> to=.. frames=..`, "
            "`ramp <channel> to=.. frames=..` or `off <channel>`"
            % (head, ", ".join(CHANNELS)), ln)

    def _channel_options(self, step, opts, ln):
        chan = step.channel
        if chan == "noise":
            allowed = ("period", "volume", "mode")
        elif chan == "triangle":
            allowed = ("note", "gate")
        else:
            allowed = ("note", "volume", "duty")
        unknown = sorted(set(opts) - set(allowed))
        if unknown:
            raise self.err(
                "the %s channel does not take %s. It takes: %s. %s"
                % (chan, ", ".join(unknown), ", ".join(allowed),
                   self._why(chan, unknown)), ln)
        if "note" in opts:
            step.note = inst_mod.parse_note(opts["note"],
                                            lambda m: self.err(m, ln))
        if "volume" in opts:
            step.volume = self._int(opts["volume"], "volume", ln, 0, 15)
        if "duty" in opts:
            step.duty = self._int(opts["duty"], "duty", ln, 0, 3)
        if "mode" in opts:
            step.mode = self._int(opts["mode"], "mode", ln, 0, 1)
        if "period" in opts:
            step.period = self._int(opts["period"], "period", ln, 0, 15)
        if "gate" in opts:
            step.gate = self._int(opts["gate"], "gate", ln, 0, 1)
        if not opts:
            raise self.err("a `%s` step sets nothing. Give it at least one "
                           "setting, e.g. `%s note=a4 volume=15`"
                           % (chan, chan), ln)

    def _why(self, chan, unknown):
        notes = {
            ("triangle", "volume"): "The triangle has no volume control: the "
                                    "runtime writes the linear counter load "
                                    "register, so a triangle either sounds at "
                                    "full amplitude or is silent. Use gate=0 "
                                    "or gate=1.",
            ("triangle", "duty"): "Duty is inert on the triangle.",
            ("noise", "note"): "A noise sound has no pitch; it has a period "
                               "index 0..15. Use period=.",
            ("noise", "duty"): "On noise the equivalent is mode=, the noise "
                               "mode bit: 0 is broadband hiss, 1 is the short "
                               "periodic sequence and sounds pitched.",
            ("pulse1", "mode"): "mode= is the noise channel's mode bit. On a "
                                "pulse channel the timbre control is duty=.",
            ("pulse2", "mode"): "mode= is the noise channel's mode bit. On a "
                                "pulse channel the timbre control is duty=.",
            ("pulse1", "period"): "On a pulse channel write note= and the "
                                  "compiler computes the period.",
            ("pulse2", "period"): "On a pulse channel write note= and the "
                                  "compiler computes the period.",
        }
        out = [notes[(chan, u)] for u in unknown if (chan, u) in notes]
        return " ".join(out)

    def _options(self, tokens, ln):
        out = {}
        for tok in tokens:
            if "=" not in tok:
                raise self.err(
                    "expected name=value, found %r. An effect step's settings "
                    "are written as key=value pairs, e.g. "
                    "`pulse1 note=a4 volume=15`" % tok, ln)
            key, value = tok.split("=", 1)
            if key in out:
                raise self.err("%s is set twice in one step" % key, ln)
            out[key] = value
        return out

    def _int(self, text, label, ln, lo, hi):
        try:
            value = int(text, 0)
        except ValueError:
            raise self.err("%s must be a whole number, found %r"
                           % (label, text), ln)
        if not (lo <= value <= hi):
            raise self.err("%s is %d, outside %d..%d" % (label, value, lo, hi),
                           ln)
        return value


def parse_string(text, source="<string>"):
    return _Parser(text, source).parse()


def parse_file(path):
    path = pathlib.Path(path)
    return _Parser(path.read_text(), str(path)).parse()


# -------------------------------------------------------------- library
class SfxLibrary:
    """Every sound effect the project can play, in a stable index order.

    The INDEX is the contract with the game: `famistudio_sfx_play` takes it in
    A. It is assigned by sorted id so that adding an effect never silently
    renumbers the ones already approved -- which is the sound-effect version of
    the song-pointer hazard HMP-2 section 10 asks to be tested for.
    """

    def __init__(self):
        self.effects = {}
        self.files = []

    def add(self, effect):
        if effect.id in self.effects:
            prior = self.effects[effect.id]
            raise SfxError(
                "effect id %r is defined twice: %s line %d and %s line %d"
                % (effect.id, prior.source, prior.line, effect.source,
                   effect.line))
        self.effects[effect.id] = effect
        return self

    def add_file(self, path):
        path = pathlib.Path(path)
        for e in parse_file(path):
            self.add(e)
        self.files.append(path)
        return self

    @classmethod
    def load(cls, root):
        root = pathlib.Path(root)
        lib = cls()
        if root.is_file():
            return lib.add_file(root)
        if not root.is_dir():
            raise SfxError("sound effect library %s does not exist" % root)
        found = sorted(root.rglob("*.nmtsfx"))
        if not found:
            raise SfxError("sound effect library %s contains no .nmtsfx files"
                           % root)
        for path in found:
            lib.add_file(path)
        return lib

    def ordered(self):
        return [self.effects[k] for k in sorted(self.effects)]

    def __len__(self):
        return len(self.effects)

    def __iter__(self):
        return iter(sorted(self.effects))

    def __contains__(self, key):
        return key in self.effects

    def get(self, key):
        try:
            return self.effects[key]
        except KeyError:
            raise SfxError("no sound effect %r. Available: %s"
                           % (key, ", ".join(sorted(self.effects))))

    def emit(self, name="library", segment="SFXDATA"):
        return emit_library(self.ordered(), name=name, segment=segment)

    def catalog(self):
        source, index = self.emit()
        out = {
            "sfx_format": SFX_FORMAT,
            "count": len(self.effects),
            "files": [p.as_posix() for p in self.files],
            "total_stream_bytes": sum(v["bytes"] for v in index.values()),
            "table_bytes": 2 + 2 * len(self.effects),
            "arbitration": {
                "model": "the runtime's own, unchanged",
                "pulse_and_noise": "the effect wins when its volume nibble is "
                                   ">= the music's; ties go to the effect",
                "triangle": "no comparison; an effect with a nonzero triangle "
                            "slot always wins, because the triangle has no "
                            "volume to compare",
                "stream_order": "streams are mixed CH0, CH1, ... against the "
                                "running output buffer, so a higher-numbered "
                                "stream beats a lower-numbered one on a tie",
                "restoration": "automatic: the music rewrites the whole output "
                               "buffer every frame before any effect is mixed "
                               "in, so an effect that ends simply stops winning",
            },
            "effects": [],
        }
        for effect in self.ordered():
            meta = index[effect.id]
            out["effects"].append({
                "id": effect.id,
                "index": meta["index"],
                "name": effect.name,
                "category": effect.category,
                "role": effect.role,
                "description": effect.description,
                "loudness": effect.loudness,
                "stream_class": effect.stream_class,
                "tags": list(effect.tags),
                "frames": meta["frames"],
                "seconds": round(meta["frames"] / 60.0988, 3),
                "bytes": meta["bytes"],
                "channels": sorted({s.channel for s in effect.steps
                                    if s.channel}),
                "source": effect.source,
            })
        return out
