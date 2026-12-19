#!/usr/bin/env python3
"""NMT-IR v2 -- the canonical intermediate music representation.

One representation serves every consumer: the NES data emitters, the
FamiStudio text exporter, the APU renderer, the CPU budget validator and the
playback oracles. Everything in the toolkit above the composition-language
front end is written against this module and knows nothing about the language.

WHAT CHANGED FROM v1, and why
=============================

v1 was a flat per-channel event list in absolute frames. It worked, and it
threw away the one thing both target playback engines can exploit: **pattern
structure**. Measured consequence at HMP-0: benchmark 3, built from three
reusable phrases, compiled to the LARGEST music data of any non-stress
scenario, because neither emitter could reach the engines' pattern-reference
opcodes. HMP-1 section 5 requires the structure survive, and this is that.

A v2 channel is a TIMELINE of items. An item is either a run of inline events
or a CALL to a named phrase with a repeat count. A phrase is a self-contained
event list in LOCAL frames. Absolute time is derived, not stored.

Design rules, each of which exists because the alternative was tried or was
observed to go wrong in a comparable system:

  * **Structure is stored; absolute time is derived.** `flatten()` is the one
    implementation of the derivation, so a consumer that does not care about
    structure sees exactly what v1 gave it and no consumer re-does the
    arithmetic.
  * **Frames are integers and the rounding happens once.** A composition is
    authored in musical time; the mapping onto the 60.0988 Hz NTSC frame clock
    is done once, by `FrameClock`, with a rational accumulator, so error never
    accumulates past one frame.
  * **Pitch is a MIDI note number.** A period is a channel-specific encoding of
    a pitch and belongs in the emitter, where the note table lives.
  * **A phrase is owned by exactly one channel.** HMP-1 section 5 requires
    explicit channel ownership, and it is not bureaucracy: a noise "pitch" is a
    period-register index and a pulse pitch is a MIDI note, so the same phrase
    placed on both channels means two different things. A phrase used on two
    channels is SPECIALISED into two entries at compile time.
  * **The loop point must fall on an item boundary.** Both engines implement a
    loop as a jump to an address in the channel stream, and jumping into the
    middle of a phrase reference would resume without the reference's own row
    counter being set. Validated, with a message that says so.
  * **Nothing is engine-specific.** No opcode, no period, no bank.
  * **It round-trips as JSON and refuses a foreign version.** The IR is the
    archival artifact; the composition source is the authoring artifact.

Reference for the NTSC frame rate: the NES CPU runs at 1,789,773 Hz and an
NTSC frame is 29,780.5 CPU cycles, so the frame rate is 60.0988 Hz
(https://www.nesdev.org/wiki/Cycle_reference_chart, read 2026-12-16).
"""
import dataclasses
import json
import typing

IR_VERSION = 2
SUPPORTED_VERSIONS = (1, 2)          # 1 is readable for migration only

NTSC_CPU_HZ = 1789773
NTSC_CYCLES_PER_FRAME = 29780.5
NTSC_FRAME_HZ = NTSC_CPU_HZ / NTSC_CYCLES_PER_FRAME      # 60.0988...

# The five native channels. No expansion audio is authorised (HMP-1 section 9),
# so this list is closed and the validator rejects anything else.
CHANNELS = ("pulse1", "pulse2", "triangle", "noise", "dpcm")
MELODIC_CHANNELS = ("pulse1", "pulse2", "triangle")
WAVES = ("pulse", "triangle", "noise", "dpcm")

# Event kinds, closed so that a typo is an error rather than a silently
# ignored event. Each emitter declares which of these it implements and MUST
# refuse the rest -- HMP-1 section 4: an unsupported effect produces an
# explicit error, never silence.
EVENT_KINDS = (
    "note",         # note (MIDI, or noise period index) held for `duration`
    "rest",         # explicit silence for `duration`
    "release",      # release the sounding note: envelopes jump to their
                    # release point. A standalone event, which is how both
                    # target engines model it
    "instrument",   # select `instrument` for subsequent notes
    "volume",       # channel volume track, `value` 0..15
    "volume_slide", # slide the channel volume to `value` over `duration`
    "duty",         # immediate duty override, `value` 0..3
    "vibrato",      # `depth` and `speed`, each 0..15; 0,0 turns it off
    "slide",        # slide the sounding pitch to `note` over `duration`
    "arpeggio",     # channel arpeggio override, `offsets` in semitones
    "tempo",        # tempo change in BPM, `value`
)

# Channels that accept each event kind. The noise channel has no pitch table,
# so a pitch slide on it is a different hardware operation and is not
# supported; the triangle has no volume control at all.
EVENT_CHANNEL_SUPPORT = {
    "note": CHANNELS,
    "rest": CHANNELS,
    "release": CHANNELS,
    "instrument": CHANNELS,
    "volume": ("pulse1", "pulse2", "noise"),
    "volume_slide": ("pulse1", "pulse2", "noise"),
    "duty": ("pulse1", "pulse2"),
    "vibrato": MELODIC_CHANNELS,
    "slide": MELODIC_CHANNELS,
    "arpeggio": MELODIC_CHANNELS + ("noise",),
    "tempo": CHANNELS,
}


class IRError(Exception):
    """The IR itself is malformed.

    Author errors are reported by the composition-language front end instead,
    with source positions. An IRError means a tool built something wrong.
    """


@dataclasses.dataclass
class Envelope:
    """A per-frame envelope: one entry per frame from note attack onwards.

    `loop` is the index playback returns to at the end, or None to hold the
    last value. `release` is the index playback jumps to when the note is
    released, or None.

    The semantics are deliberately those of the established NES drivers rather
    than those of an ADSR synthesiser: an NES envelope is a table read one
    entry per frame, and pretending otherwise would be lossy against every
    target.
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
        if self.release is not None and self.loop is None:
            raise IRError(
                "%s envelope has a release point but no loop point. The model "
                "is [attack][sustain loop][release tail]: the loop opens the "
                "sustain and the release closes it, so `loop` must come "
                "before `release`" % name)
        if self.release is not None and self.loop is not None \
                and self.release <= self.loop:
            raise IRError(
                "%s envelope has release index %d at or before loop index %d. "
                "The sustain loop must open before the release closes it"
                % (name, self.release, self.loop))


@dataclasses.dataclass
class Instrument:
    """A reusable instrument definition.

    Envelope ranges follow the hardware:
      volume   0..15   the 4-bit APU volume field
      duty     0..3    pulse duty select; ignored on triangle and noise
      arpeggio -63..63 semitone offset applied to the playing note
      pitch    -63..63 period offset; see `pitch_relative`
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
    """One thing that happens on one channel, at `frame` frames into whatever
    contains it -- a phrase or an inline item. Absolute time is derived."""
    frame: int
    kind: str
    note: typing.Optional[int] = None
    duration: int = 0
    instrument: typing.Optional[str] = None
    value: typing.Optional[int] = None
    depth: typing.Optional[int] = None
    speed: typing.Optional[int] = None
    offsets: typing.Optional[typing.List[int]] = None
    release_at: typing.Optional[int] = None   # frames into a note, if released

    def shifted(self, delta):
        out = dataclasses.replace(self)
        out.frame += delta
        return out


@dataclasses.dataclass
class Phrase:
    """A reusable phrase, owned by exactly one channel, in local frames."""
    name: str
    channel: str
    length_frames: int
    events: typing.List[Event] = dataclasses.field(default_factory=list)

    @property
    def key(self):
        return "%s@%s" % (self.name, self.channel)


@dataclasses.dataclass
class Item:
    """One entry in a channel timeline.

    `kind` is "events" for a run of inline events, or "call" for a phrase
    reference repeated `repeat` times. `length_frames` is how much time the
    item occupies -- for a call, that is `repeat` times the phrase's length,
    and it is stored rather than recomputed so that a malformed IR is caught
    by the validator instead of silently retiming the score.
    """
    kind: str
    length_frames: int
    events: typing.List[Event] = dataclasses.field(default_factory=list)
    phrase: typing.Optional[str] = None
    repeat: int = 1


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
    phrases: typing.Dict[str, Phrase] = dataclasses.field(default_factory=dict)
    channels: typing.Dict[str, typing.List[Item]] = \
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

        for key, phrase in sorted(self.phrases.items()):
            if key != phrase.key:
                raise IRError("phrase stored under %r but names itself %r"
                              % (key, phrase.key))
            if phrase.channel not in CHANNELS:
                raise IRError("phrase %r claims unknown channel %r"
                              % (phrase.name, phrase.channel))
            self._validate_events(phrase.events, phrase.channel, names,
                                  "phrase %r" % phrase.name,
                                  phrase.length_frames)

        for chan, items in sorted(self.channels.items()):
            if chan not in CHANNELS:
                raise IRError("unknown channel %r; the five native channels "
                              "are %s" % (chan, ", ".join(CHANNELS)))
            for n, item in enumerate(items):
                where = "channel %s item %d" % (chan, n)
                if item.kind == "events":
                    if item.phrase is not None:
                        raise IRError("%s is an events item but names a "
                                      "phrase" % where)
                    self._validate_events(item.events, chan, names, where,
                                          item.length_frames)
                elif item.kind == "call":
                    phrase = self.phrases.get("%s@%s" % (item.phrase, chan))
                    if phrase is None:
                        raise IRError(
                            "%s calls phrase %r, which is not defined for "
                            "channel %s. Declared phrases: %s"
                            % (where, item.phrase, chan,
                               ", ".join(sorted(self.phrases)) or "(none)"))
                    if item.repeat < 1:
                        raise IRError("%s has repeat count %d"
                                      % (where, item.repeat))
                    expected = phrase.length_frames * item.repeat
                    if item.length_frames != expected:
                        raise IRError(
                            "%s says it occupies %d frames but calling %r %d "
                            "time(s) occupies %d"
                            % (where, item.length_frames, item.phrase,
                               item.repeat, expected))
                else:
                    raise IRError("%s has unknown kind %r" % (where, item.kind))

        self._validate_loop()
        return self

    def _validate_events(self, events, chan, instrument_names, where, extent):
        last = -1
        for ev in events:
            if ev.kind not in EVENT_KINDS:
                raise IRError("%s: unknown event kind %r. Known kinds: %s"
                              % (where, ev.kind, ", ".join(EVENT_KINDS)))
            if chan not in EVENT_CHANNEL_SUPPORT[ev.kind]:
                raise IRError(
                    "%s: a %s event is not meaningful on the %s channel. That "
                    "event kind applies to: %s"
                    % (where, ev.kind, chan,
                       ", ".join(EVENT_CHANNEL_SUPPORT[ev.kind])))
            if ev.frame < last:
                raise IRError("%s: events are not in frame order (%d after %d)"
                              % (where, ev.frame, last))
            last = ev.frame
            if ev.frame < 0:
                raise IRError("%s: event at negative frame %d"
                              % (where, ev.frame))
            if extent and ev.frame > extent:
                raise IRError("%s: event at frame %d is past the item's own "
                              "extent of %d frames" % (where, ev.frame, extent))
            if ev.instrument is not None \
                    and ev.instrument not in instrument_names:
                raise IRError("%s references unknown instrument %r"
                              % (where, ev.instrument))
            if ev.kind == "note":
                if ev.note is None:
                    raise IRError("%s: note event has no pitch" % where)
                if chan == "noise":
                    if not (0 <= ev.note <= 15):
                        raise IRError(
                            "%s: noise period index %d outside 0..15; the APU "
                            "noise period register has four bits"
                            % (where, ev.note))
                elif not (0 <= ev.note <= 127):
                    raise IRError("%s: note %d outside MIDI 0..127"
                                  % (where, ev.note))
                if ev.duration < 1:
                    raise IRError("%s: note at frame %d has duration %d"
                                  % (where, ev.frame, ev.duration))
                if ev.release_at is not None \
                        and not (1 <= ev.release_at <= ev.duration):
                    raise IRError(
                        "%s: note at frame %d is released %d frames in, "
                        "outside 1..%d" % (where, ev.frame, ev.release_at,
                                           ev.duration))
            if ev.kind in ("volume", "volume_slide") \
                    and not (0 <= (ev.value or 0) <= 15):
                raise IRError("%s: volume %r outside 0..15"
                              % (where, ev.value))
            if ev.kind == "duty" and not (0 <= (ev.value or 0) <= 3):
                raise IRError("%s: duty %r outside 0..3" % (where, ev.value))
            if ev.kind == "vibrato":
                for label, v in (("depth", ev.depth), ("speed", ev.speed)):
                    if v is None or not (0 <= v <= 15):
                        raise IRError("%s: vibrato %s %r outside 0..15"
                                      % (where, label, v))
            if ev.kind in ("slide", "volume_slide") and ev.duration < 1:
                raise IRError("%s: a %s at frame %d needs a duration"
                              % (where, ev.kind, ev.frame))

    def _validate_loop(self):
        if self.loop_frame is None:
            return
        if self.loop_frame < 0:
            raise IRError("loop frame %d is negative" % self.loop_frame)
        for chan, items in sorted(self.channels.items()):
            if not items:
                continue
            boundaries = set()
            at = 0
            for item in items:
                boundaries.add(at)
                at += item.length_frames
            boundaries.add(at)
            if self.loop_frame not in boundaries:
                raise IRError(
                    "the loop point is at frame %d, which is not an item "
                    "boundary on channel %s (boundaries: %s). Both target "
                    "engines implement a loop as a jump into the channel "
                    "stream, and jumping into the middle of a phrase "
                    "reference resumes without the reference's own row "
                    "counter being set"
                    % (self.loop_frame, chan,
                       ", ".join(str(b) for b in sorted(boundaries))))

    # -------------------------------------------------------------- queries
    def instrument_index(self, name):
        for i, inst in enumerate(self.instruments):
            if inst.name == name:
                return i
        raise IRError("no instrument named %r" % name)

    def instrument(self, name):
        return self.instruments[self.instrument_index(name)]

    def channel_length(self, chan):
        return sum(item.length_frames for item in self.channels.get(chan, []))

    def item_boundaries(self, chan):
        """Absolute start frame of each item, plus the end, on one channel."""
        out, at = [], 0
        for item in self.channels.get(chan, []):
            out.append(at)
            at += item.length_frames
        out.append(at)
        return out

    def flatten(self):
        """Derive the v1 view: {channel: [Event]} in ABSOLUTE frames.

        This is the ONE implementation of the derivation. A consumer that does
        not care about structure -- the APU analysis, the text exporter, the
        report -- uses it and gets exactly what v1 gave it. A consumer that
        does care reads `channels` directly. Nothing re-does the arithmetic.
        """
        out = {}
        for chan, items in self.channels.items():
            events, at = [], 0
            for item in items:
                if item.kind == "events":
                    events.extend(ev.shifted(at) for ev in item.events)
                    at += item.length_frames
                else:
                    phrase = self.phrases["%s@%s" % (item.phrase, chan)]
                    for _ in range(item.repeat):
                        events.extend(ev.shifted(at) for ev in phrase.events)
                        at += phrase.length_frames
            events.sort(key=lambda e: e.frame)
            out[chan] = events
        return out

    def flat_score(self):
        """A copy of this score with every channel reduced to inline events.

        Used by consumers that want a Score but not the structure, and by the
        FamiStudio text exporter, whose own format has no equivalent of a
        phrase reference.

        THE ITEM IS SPLIT AT THE LOOP POINT. One item per channel leaves only
        two boundaries, 0 and the end, so `_validate_loop` rejects any score
        whose loop point falls anywhere else -- and a flattened score is still
        a Score, so it is still validated. Collapsing the structure must not
        destroy the one boundary the loop depends on.

        Found by HMP-5.5: the MUS-001-01 introduction restoration candidate
        loops at frame 576 and is the first composition in this repertoire with
        a non-zero loop point, so nothing had exercised this path. Comparing it
        with the approved arrangement raised "the loop point is at frame 576,
        which is not an item boundary on channel noise". The same split is
        already applied by the v1 loader below, for the same reason.
        """
        clone = dataclasses.replace(self, phrases={}, channels={})
        loop = self.loop_frame
        for chan, events in self.flatten().items():
            length = self.channel_length(chan)
            if not loop or loop >= length:
                clone.channels[chan] = [Item(
                    kind="events", length_frames=length,
                    events=list(events))]
                continue
            before = [e for e in events if e.frame < loop]
            after = [e.shifted(-loop) for e in events if e.frame >= loop]
            clone.channels[chan] = [
                Item(kind="events", length_frames=loop, events=before),
                Item(kind="events", length_frames=max(0, length - loop),
                     events=after),
            ]
        return clone

    # --------------------------------------------------------------- codecs
    def to_json(self, indent=2):
        def enc(obj):
            d = dataclasses.asdict(obj)
            return {k: v for k, v in d.items()
                    if v is not None and v != [] and v != ""}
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
            "phrases": {k: enc(p) for k, p in sorted(self.phrases.items())},
            "channels": {c: [enc(i) for i in items]
                         for c, items in sorted(self.channels.items())},
        }
        return json.dumps(doc, indent=indent, sort_keys=True)

    @classmethod
    def from_json(cls, text):
        doc = json.loads(text)
        version = doc.get("nmt_ir_version")
        if version == 1:
            return migrate_v1(doc)
        if version != IR_VERSION:
            raise IRError(
                "IR version %r is not %d and no migration exists. Supported "
                "versions: %s. Migrate the file rather than loading it"
                % (version, IR_VERSION,
                   ", ".join(str(v) for v in SUPPORTED_VERSIONS)))
        return _score_from_doc(cls, doc)


def _envelope(d):
    return Envelope(**d) if d else None


def _score_from_doc(cls, doc):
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
            volume=_envelope(i.get("volume")), duty=_envelope(i.get("duty")),
            arpeggio=_envelope(i.get("arpeggio")),
            pitch=_envelope(i.get("pitch")),
            pitch_relative=i.get("pitch_relative", False)))
    for key, p in doc.get("phrases", {}).items():
        score.phrases[key] = Phrase(
            name=p["name"], channel=p["channel"],
            length_frames=p.get("length_frames", 0),
            events=[Event(**e) for e in p.get("events", [])])
    for chan, items in doc.get("channels", {}).items():
        score.channels[chan] = [
            Item(kind=it["kind"], length_frames=it.get("length_frames", 0),
                 events=[Event(**e) for e in it.get("events", [])],
                 phrase=it.get("phrase"), repeat=it.get("repeat", 1))
            for it in items]
    return score.validate()


def migrate_v1(doc):
    """Load an NMT-IR v1 document as a v2 Score.

    v1 is a flat per-channel event list in absolute frames, so every channel
    becomes ONE inline events item and no phrases are recovered -- the
    structure was discarded when the v1 file was written and cannot be
    invented back. HMP-1 section 5 asks for a migration strategy; this is it,
    and the honest statement of its limit is that a v1 file recompiled from
    its own COMPOSITION SOURCE regains its pattern structure while a v1 file
    migrated from JSON does not.
    """
    score = Score(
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
        notes=list(doc.get("notes", [])),
    )
    score.notes.append(
        "Migrated from NMT-IR v1. Pattern structure was not present in the "
        "source document and has not been recovered; recompile from the "
        "composition source to regain it.")
    for i in doc.get("instruments", []):
        score.instruments.append(Instrument(
            name=i["name"], wave=i.get("wave", "pulse"),
            volume=_envelope(i.get("volume")), duty=_envelope(i.get("duty")),
            arpeggio=_envelope(i.get("arpeggio")),
            pitch=_envelope(i.get("pitch")),
            pitch_relative=i.get("pitch_relative", False)))
    for chan, evs in doc.get("channels", {}).items():
        events = []
        for e in evs:
            fields = {k: v for k, v in e.items()
                      if k in {f.name for f in dataclasses.fields(Event)}}
            events.append(Event(**fields))
        extent = max((e.frame + e.duration for e in events), default=0)
        score.channels[chan] = [Item(kind="events", length_frames=extent,
                                     events=events)]
    # A v1 loop point was an absolute frame with no notion of item boundaries.
    # One inline item per channel means the only boundaries are 0 and the end,
    # so a mid-score v1 loop would now fail validation. Splitting the item at
    # the loop point preserves the loop AND satisfies the boundary rule.
    if score.loop_frame:
        for chan, items in list(score.channels.items()):
            item = items[0]
            before = [e for e in item.events if e.frame < score.loop_frame]
            after = [e.shifted(-score.loop_frame) for e in item.events
                     if e.frame >= score.loop_frame]
            score.channels[chan] = [
                Item(kind="events", length_frames=score.loop_frame,
                     events=before),
                Item(kind="events",
                     length_frames=max(0, item.length_frames
                                       - score.loop_frame),
                     events=after),
            ]
    return score.validate()


class FrameClock:
    """Maps musical ticks onto integer NTSC frames without accumulating error.

    A beat at `bpm` lasts `60/bpm` seconds, i.e. `60/bpm * 60.0988` frames.
    Converting each duration independently and rounding each one drifts; this
    converts the ABSOLUTE tick position and rounds that, so the error at any
    point is bounded by half a frame and never grows. Tempo may change, so the
    clock integrates piecewise.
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
