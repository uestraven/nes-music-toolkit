#!/usr/bin/env python3
"""NMT-IR -- the canonical intermediate music representation.

One representation serves every consumer: the NES data emitters, the
FamiStudio text exporter, the APU renderer and the validators. HMP-0 §8 asks
whether a single canonical representation should serve all composition and
export formats; this module is the proposal, and everything else in the
toolkit is written against it rather than against the composition language.

Design rules, each of which exists because the alternative was tried or was
observed to go wrong in a comparable system:

  * **Absolute frame times, not durations.** Every event carries the NTSC frame
    on which it happens. A duration-chained representation makes a single
    mis-encoded length shift everything after it, and makes a diff between two
    revisions unreadable. Durations are derived where a consumer needs them.
  * **Frames are integers and the rounding is explicit.** A composition is
    authored in musical time (ticks per beat); the mapping onto the 60.0988 Hz
    NTSC frame clock is done once, here, with a rational accumulator so that
    error never accumulates past one frame. Every consumer then agrees on the
    frame number, because none of them does the arithmetic again.
  * **Pitch is a MIDI note number.** Not an NES period and not a channel-local
    index: a period is a channel-specific encoding of a pitch and belongs in
    the emitter, where the note table lives.
  * **Nothing is engine-specific.** No FamiStudio opcode, no custom bytecode
    and no period table appears in the IR.
  * **It round-trips as JSON.** The IR is the archival artifact; the
    composition source is the authoring artifact. Both are preserved.

Reference for the NTSC frame rate: the NES CPU runs at 1,789,773 Hz and an
NTSC frame is 29,780.5 CPU cycles, so the frame rate is 60.0988 Hz
(https://www.nesdev.org/wiki/Cycle_reference_chart, read 2026-12-16).
"""
import dataclasses
import json
import typing

IR_VERSION = 1

NTSC_CPU_HZ = 1789773
NTSC_CYCLES_PER_FRAME = 29780.5
NTSC_FRAME_HZ = NTSC_CPU_HZ / NTSC_CYCLES_PER_FRAME      # 60.0988...

# The five native channels. No expansion audio is authorised (HMP-0 §11), so
# this list is closed and a validator rejects anything else.
CHANNELS = ("pulse1", "pulse2", "triangle", "noise", "dpcm")
MELODIC_CHANNELS = ("pulse1", "pulse2", "triangle")

# Instrument wave families, one per channel kind.
WAVES = ("pulse", "triangle", "noise", "dpcm")


class IRError(Exception):
    """Raised when the IR itself is malformed. Author errors are reported by
    the composition-language front end instead, with source positions."""


@dataclasses.dataclass
class Envelope:
    """A per-frame envelope.

    `values` is one entry per frame from note attack onwards. `loop` is the
    index playback returns to when the end is reached, or None for a one-shot
    envelope whose last value is then held. `release` is the index the engine
    jumps to when a note is released, or None.

    The semantics are deliberately those of the established NES drivers rather
    than those of an ADSR synthesiser: an NES envelope is a table read one
    entry per frame, and pretending otherwise would make the IR lossy against
    every target.
    """
    values: typing.List[int]
    loop: typing.Optional[int] = None
    release: typing.Optional[int] = None

    def validate(self, name, lo, hi):
        if not self.values:
            raise IRError("%s envelope is empty" % name)
        for v in self.values:
            if not (lo <= v <= hi):
                raise IRError("%s envelope value %d outside %d..%d"
                              % (name, v, lo, hi))
        for label, idx in (("loop", self.loop), ("release", self.release)):
            if idx is not None and not (0 <= idx < len(self.values)):
                raise IRError("%s envelope %s index %d outside 0..%d"
                              % (name, label, idx, len(self.values) - 1))


@dataclasses.dataclass
class Instrument:
    """A reusable instrument definition.

    Envelope ranges follow the hardware:
      volume   0..15   (the 4-bit APU volume field)
      duty     0..3    (pulse duty select; ignored on triangle and noise)
      arpeggio -63..63 (semitone offset applied to the playing note)
      pitch    -63..63 (period offset; see `pitch_relative`)
    """
    name: str
    wave: str = "pulse"
    volume: typing.Optional[Envelope] = None
    duty: typing.Optional[Envelope] = None
    arpeggio: typing.Optional[Envelope] = None
    pitch: typing.Optional[Envelope] = None
    pitch_relative: bool = False

    def validate(self):
        if self.wave not in WAVES:
            raise IRError("instrument %r has unknown wave %r"
                          % (self.name, self.wave))
        if self.volume:
            self.volume.validate("%s volume" % self.name, 0, 15)
        if self.duty:
            self.duty.validate("%s duty" % self.name, 0, 3)
        if self.arpeggio:
            self.arpeggio.validate("%s arpeggio" % self.name, -63, 63)
        if self.pitch:
            self.pitch.validate("%s pitch" % self.name, -63, 63)


@dataclasses.dataclass
class Event:
    """One thing that happens on one channel on one frame.

    `kind` is one of:
      note        -- `note` (MIDI number) with `duration` frames
      rest        -- silence for `duration` frames; emitted explicitly so the
                     rhythm is visible in the IR rather than implied by gaps
      release     -- release the sounding note (envelope jumps to its release
                     point); no new attack
      instrument  -- select `instrument` for subsequent notes
      volume      -- channel volume track, 0..15
      duty        -- immediate duty override, 0..3
      vibrato     -- `depth` 0..15, `speed` 0..15; 0,0 turns it off
      slide       -- slide the sounding pitch to `note` over `duration` frames
      arpeggio    -- channel arpeggio override: `offsets`, a list of semitones
      tempo       -- advisory only; see `Score.tempo_changes`
      loop        -- the loop point marker
    """
    frame: int
    kind: str
    note: typing.Optional[int] = None
    duration: int = 0
    instrument: typing.Optional[str] = None
    value: typing.Optional[int] = None
    depth: typing.Optional[int] = None
    speed: typing.Optional[int] = None
    offsets: typing.Optional[typing.List[int]] = None


@dataclasses.dataclass
class Score:
    title: str = ""
    author: str = ""
    asset_id: str = ""
    source_revision: str = ""
    time_signature: str = "4/4"
    key: str = ""
    ticks_per_beat: int = 48
    tempo_bpm: float = 120.0
    length_frames: int = 0
    loop_frame: typing.Optional[int] = None
    instruments: typing.List[Instrument] = dataclasses.field(default_factory=list)
    channels: typing.Dict[str, typing.List[Event]] = \
        dataclasses.field(default_factory=dict)
    notes: typing.List[str] = dataclasses.field(default_factory=list)

    # ----------------------------------------------------------- validation
    def validate(self):
        names = set()
        for inst in self.instruments:
            if inst.name in names:
                raise IRError("duplicate instrument name %r" % inst.name)
            names.add(inst.name)
            inst.validate()
        for chan, events in self.channels.items():
            if chan not in CHANNELS:
                raise IRError("unknown channel %r; the five native channels "
                              "are %s" % (chan, ", ".join(CHANNELS)))
            last = -1
            for ev in events:
                if ev.frame < last:
                    raise IRError("channel %s events are not in frame order "
                                  "(%d after %d)" % (chan, ev.frame, last))
                last = ev.frame
                if ev.instrument is not None and ev.instrument not in names:
                    raise IRError("channel %s references unknown instrument %r"
                                  % (chan, ev.instrument))
                if ev.kind == "note":
                    if ev.note is None:
                        raise IRError("note event on %s has no pitch" % chan)
                    if not (0 <= ev.note <= 127):
                        raise IRError("note %d on %s is outside MIDI 0..127"
                                      % (ev.note, chan))
        if self.loop_frame is not None and self.loop_frame < 0:
            raise IRError("loop frame %d is negative" % self.loop_frame)
        return self

    # --------------------------------------------------------------- codecs
    def to_json(self, indent=2):
        def enc(obj):
            if dataclasses.is_dataclass(obj):
                return {k: v for k, v in dataclasses.asdict(obj).items()
                        if v is not None and v != [] and v != ""}
            raise TypeError(type(obj))
        doc = {
            "nmt_ir_version": IR_VERSION,
            "frame_rate_hz": round(NTSC_FRAME_HZ, 4),
            "title": self.title,
            "author": self.author,
            "asset_id": self.asset_id,
            "source_revision": self.source_revision,
            "time_signature": self.time_signature,
            "key": self.key,
            "ticks_per_beat": self.ticks_per_beat,
            "tempo_bpm": self.tempo_bpm,
            "length_frames": self.length_frames,
            "loop_frame": self.loop_frame,
            "notes": self.notes,
            "instruments": [enc(i) for i in self.instruments],
            "channels": {c: [enc(e) for e in evs]
                         for c, evs in self.channels.items()},
        }
        return json.dumps(doc, indent=indent, sort_keys=True)

    @classmethod
    def from_json(cls, text):
        doc = json.loads(text)
        if doc.get("nmt_ir_version") != IR_VERSION:
            raise IRError("IR version %r is not %d; migrate the file rather "
                          "than loading it" % (doc.get("nmt_ir_version"),
                                               IR_VERSION))

        def env(d):
            return Envelope(**d) if d else None

        score = cls(
            title=doc.get("title", ""),
            author=doc.get("author", ""),
            asset_id=doc.get("asset_id", ""),
            source_revision=doc.get("source_revision", ""),
            time_signature=doc.get("time_signature", "4/4"),
            key=doc.get("key", ""),
            ticks_per_beat=doc.get("ticks_per_beat", 48),
            tempo_bpm=doc.get("tempo_bpm", 120.0),
            length_frames=doc.get("length_frames", 0),
            loop_frame=doc.get("loop_frame"),
            notes=doc.get("notes", []),
        )
        for i in doc.get("instruments", []):
            score.instruments.append(Instrument(
                name=i["name"], wave=i.get("wave", "pulse"),
                volume=env(i.get("volume")), duty=env(i.get("duty")),
                arpeggio=env(i.get("arpeggio")), pitch=env(i.get("pitch")),
                pitch_relative=i.get("pitch_relative", False)))
        for chan, evs in doc.get("channels", {}).items():
            score.channels[chan] = [Event(**e) for e in evs]
        return score.validate()

    def instrument_index(self, name):
        for i, inst in enumerate(self.instruments):
            if inst.name == name:
                return i
        raise IRError("no instrument named %r" % name)


class FrameClock:
    """Maps musical ticks onto integer NTSC frames without accumulating error.

    A beat at `bpm` lasts `60/bpm` seconds, i.e. `60/bpm * 60.0988` frames.
    Converting each duration independently and rounding each one drifts; this
    converts the ABSOLUTE tick position and rounds that, so the error at any
    point is bounded by half a frame and never grows. The tempo may change,
    so the clock integrates piecewise.
    """

    def __init__(self, ticks_per_beat, tempo_bpm):
        self.ticks_per_beat = ticks_per_beat
        self._segments = [(0, float(tempo_bpm))]   # (start_tick, bpm)

    def set_tempo(self, tick, bpm):
        if self._segments and self._segments[-1][0] == tick:
            self._segments[-1] = (tick, float(bpm))
        else:
            self._segments.append((tick, float(bpm)))

    def seconds(self, tick):
        total = 0.0
        for i, (start, bpm) in enumerate(self._segments):
            if start >= tick:
                break
            end = self._segments[i + 1][0] if i + 1 < len(self._segments) \
                else tick
            end = min(end, tick)
            total += (end - start) / self.ticks_per_beat * (60.0 / bpm)
        return total

    def frame(self, tick):
        return int(round(self.seconds(tick) * NTSC_FRAME_HZ))
