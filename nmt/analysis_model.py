"""The host-side musical representation the analyzer reads.

WHY THIS EXISTS, and why it is not the canonical representation. NMT-IR v2 is
entirely FRAME-BASED: `Event.frame`, `Item.length_frames`, `Score.loop_frame`.
That is exactly right for a compiler whose output is a frame stream, and it is
the wrong input for musical analysis, because it has already thrown away the
three things a musical statement needs:

  * the AUTHORED TICK, which is exact. A frame number is the authored tick
    pushed through `FrameClock` and rounded to a whole NTSC frame, so recovering
    ticks from frames means dividing a rounded number and hoping. HMP-5.5 §F.1
    forbids that where the authored timing is still available -- and it is,
    inside the parser, which is where this collects it.
  * the SOURCE LOCATION. A finding that cannot say which line the author typed
    is a finding the author cannot act on.
  * the PHRASE ANCESTRY. A pattern is compiled once and referenced from several
    places, so one authored bar can sound at four different times. A finding
    must distinguish the one place to EDIT from the several places it is HEARD.

So the parser is instrumented -- optionally, inertly when unused -- and this
module turns what it records into bars, beats and voices. There is no second
MML parser, and nothing here is emitted into the NES music stream.

WHAT IS CERTAIN AND WHAT IS INFERRED. §2.6 requires the two be distinguishable,
so the distinction is structural rather than a convention:

  * `tick`, `bar`, `beat`, `line`, `pattern_path`, `duration_ticks` and `midi`
    are TRANSCRIBED from what the author wrote. They are certain.
  * anything this module derives -- a chord reading, a role, a contour -- is
    produced by the analyzer layers above and carries its own confidence.

This module therefore computes no musical judgements at all. It is the shared,
trustworthy substrate the judgements are made from.
"""
import dataclasses
import fractions


# A pitched voice is any channel whose notes carry a MIDI pitch. The noise
# channel's "note" is a period index and is NOT a pitch: comparing it with a
# tonic, calling it a chord tone, or measuring its interval against a melody
# would all be category errors, so it is held separately throughout.
PITCHED_CHANNELS = ("pulse1", "pulse2", "triangle")
PERCUSSIVE_CHANNELS = ("noise",)
ANALYSED_CHANNELS = PITCHED_CHANNELS + PERCUSSIVE_CHANNELS

# Events that place a sound in time, as opposed to events that set state.
VOICE_KINDS = ("note", "slide")


@dataclasses.dataclass(frozen=True)
class Site:
    """Where in the source an event was written, and what it was written in.

    `pattern_path` is the stack of pattern invocations containing the event,
    outermost first, and is empty for music written directly in a channel
    block. It is what lets a finding name the one place to edit.
    """
    line: int | None = None
    col: int | None = None
    pattern_path: tuple = ()

    @property
    def inside_pattern(self):
        return bool(self.pattern_path)

    @property
    def pattern(self):
        return self.pattern_path[-1] if self.pattern_path else None

    def describe(self):
        where = "line %s" % self.line if self.line is not None else "unlocated"
        if self.pattern_path:
            return "%s, in pattern %s" % (where, " > ".join(self.pattern_path))
        return where

    def to_dict(self):
        return {"line": self.line, "col": self.col,
                "pattern": self.pattern,
                "pattern_path": list(self.pattern_path)}


@dataclasses.dataclass
class Moment:
    """One authored event, in authored time.

    `tick` is absolute from the start of the channel. `bar` is one-based, the
    way a musician counts. `beat` is one-based within the bar and fractional:
    beat 2.5 is the second half of beat 2.
    """
    channel: str
    kind: str
    tick: int
    bar: int
    beat: fractions.Fraction
    duration_ticks: int
    site: Site
    midi: int | None = None
    frame: int | None = None
    release_ticks: int | None = None
    value: int | None = None
    instrument: str | None = None
    offsets: tuple = ()

    @property
    def end_tick(self):
        return self.tick + self.duration_ticks

    @property
    def is_pitched(self):
        return self.midi is not None and self.channel in PITCHED_CHANNELS

    @property
    def beat_float(self):
        return float(self.beat)


    def where(self):
        """A musician's coordinate, for a finding."""
        beat = self.beat
        if beat.denominator == 1:
            beat_text = str(beat.numerator)
        else:
            beat_text = "%.3g" % float(beat)
        return "bar %d beat %s" % (self.bar, beat_text)

    def to_dict(self):
        return {"channel": self.channel, "kind": self.kind, "tick": self.tick,
                "frame": self.frame,
                "bar": self.bar, "beat": float(self.beat),
                "duration_ticks": self.duration_ticks, "midi": self.midi,
                "instrument": self.instrument,
                "source_location": self.site.to_dict()}


@dataclasses.dataclass
class Invocation:
    """One place a pattern was invoked, in authored ticks."""
    pattern: str
    channel: str
    start_tick: int
    end_tick: int

    def to_dict(self):
        return {"pattern": self.pattern, "channel": self.channel,
                "start_tick": self.start_tick, "end_tick": self.end_tick}


@dataclasses.dataclass
class ChannelAnalysis:
    channel: str
    bar_ticks: int = 0
    end_tick: int = 0
    loop_tick: int | None = None
    moments: list = dataclasses.field(default_factory=list)
    invocations: list = dataclasses.field(default_factory=list)
    _raw: list = dataclasses.field(default_factory=list, repr=False)

    @property
    def voices(self):
        """The sounding events, in time order."""
        return [m for m in self.moments if m.kind in VOICE_KINDS]

    @property
    def pitched(self):
        return [m for m in self.voices if m.is_pitched]

    @property
    def used(self):
        return bool(self.moments)

    @property
    def bars(self):
        if not self.bar_ticks:
            return 0
        return -(-self.end_tick // self.bar_ticks) if self.end_tick else 0

    def at_bar(self, bar):
        return [m for m in self.moments if m.bar == bar]

    def sounding_at(self, tick):
        """Every pitched voice sounding at `tick`, by authored duration.

        A note sounds from its own tick up to but not including its end. This
        is the authored statement, not a rendered one: an envelope's release
        tail may still be audible after it, and that is a separate question
        asked of the rendered audio.
        """
        return [m for m in self.pitched if m.tick <= tick < m.end_tick]


@dataclasses.dataclass
class AnalysisScore:
    """A whole composition in authored time."""
    asset_id: str = ""
    title: str = ""
    source: str = ""
    source_revision: str = ""
    ticks_per_quarter: int = 48
    time_signature: str = "4/4"
    declared_tempo: float | None = None
    realised_tempo: float | None = None
    key: str = ""
    channels: dict = dataclasses.field(default_factory=dict)
    directives: dict = dataclasses.field(default_factory=dict)
    notes: list = dataclasses.field(default_factory=list)
    _frame_clock: object = None

    # --------------------------------------------------------------- meter
    @property
    def meter(self):
        num, den = (int(x) for x in self.time_signature.split("/"))
        return num, den

    @property
    def bar_ticks(self):
        """Ticks in one bar.

        CONFIRMED AGAINST THE PARSER, not assumed: `nmt/mml.py` computes
        `beats_per_bar * (4 * ticks_per_beat) // beat_unit`, so
        `#TICKS_PER_BEAT` is ticks per QUARTER NOTE however its name reads. At
        48 that gives 192 for 4/4, 144 for 3/4, 144 for 6/8 and 96 for 2/4,
        which is the table HMP-5.5 §F.1 states.
        """
        num, den = self.meter
        return num * (4 * self.ticks_per_quarter) // den

    def bar_of(self, tick):
        return tick // self.bar_ticks + 1

    def beat_of(self, tick):
        """One-based fractional beat within the bar."""
        _num, den = self.meter
        ticks_per_beat = (4 * self.ticks_per_quarter) // den
        return fractions.Fraction(tick % self.bar_ticks, ticks_per_beat) + 1

    # ------------------------------------------------------------- content
    @property
    def pitched_channels(self):
        return [c for c in PITCHED_CHANNELS
                if c in self.channels and self.channels[c].used]

    @property
    def used_channels(self):
        return [c for c in ANALYSED_CHANNELS
                if c in self.channels and self.channels[c].used]

    @property
    def end_tick(self):
        return max((c.end_tick for c in self.channels.values()), default=0)

    @property
    def musical_end_tick(self):
        """Where the music actually stops sounding.

        NOT `end_tick`, which is the last EVENT'S ONSET -- the parser records
        the tick an event begins at, so a final note that fills its bar ends
        after it. Measured on MUS-001-01: the last onset is 6120 and the music
        ends at 6144, which is exactly 32 bars. Comparing a note's end against
        `end_tick` reported that final note as overrunning the composition,
        which it does not; it fills the bar it is in. That false positive is
        why this property exists.
        """
        ends = [m.end_tick for chan in self.channels.values()
                for m in chan.voices]
        return max(ends) if ends else self.end_tick

    @property
    def loop_boundary_tick(self):
        """The barline a looping composition returns from.

        Bar-aligned, because a composition is written in whole bars and the
        loop happens at a barline. A note ending exactly here is filling its
        last bar, not overrunning.
        """
        end = self.musical_end_tick
        if not self.bar_ticks:
            return end
        return -(-end // self.bar_ticks) * self.bar_ticks

    @property
    def bars(self):
        return -(-self.musical_end_tick // self.bar_ticks) \
            if self.musical_end_tick else 0

    @property
    def loop_tick(self):
        """The loop point in authored ticks, or None.

        Taken from whichever channels declared one. §F.2 forbids requiring a
        redundant marker on every channel, so disagreement is REPORTED by the
        analyzer rather than resolved here.
        """
        marks = {c.loop_tick for c in self.channels.values()
                 if c.loop_tick is not None}
        if not marks:
            return None
        return min(marks)

    @property
    def loop_marks(self):
        return {name: c.loop_tick for name, c in self.channels.items()
                if c.used}

    def tick_of(self, bar, beat=1.0):
        """The authored tick at a one-based bar and beat."""
        _num, den = self.meter
        ticks_per_beat = (4 * self.ticks_per_quarter) // den
        return int((bar - 1) * self.bar_ticks
                   + (float(beat) - 1.0) * ticks_per_beat)

    def frame_of(self, tick):
        """The NTSC frame an authored tick falls on, or None without a clock.

        Uses the parser's own clock where one was supplied, so navigation
        agrees with the timeline the studio draws. Falls back to the nearest
        transcribed moment, which is exact at an event and approximate between
        events -- and says which by returning the moment it used.
        """
        if self._frame_clock is not None:
            return self._frame_clock.frame(tick)
        best = None
        for chan in self.channels.values():
            for moment in chan.moments:
                if moment.frame is None:
                    continue
                if best is None or abs(moment.tick - tick) < abs(best.tick
                                                                 - tick):
                    best = moment
        return best.frame if best is not None else None

    def frame_of_bar(self, bar, beat=1.0):
        return self.frame_of(self.tick_of(bar, beat))

    def sounding_at(self, tick, channels=None):
        """Every pitched voice sounding at `tick`, across channels."""
        out = []
        for name in (channels or self.pitched_channels):
            out.extend(self.channels[name].sounding_at(tick))
        return out

    def to_dict(self):
        return {
            "asset_id": self.asset_id, "title": self.title,
            "source": self.source, "source_revision": self.source_revision,
            "ticks_per_quarter": self.ticks_per_quarter,
            "time_signature": self.time_signature,
            "bar_ticks": self.bar_ticks,
            "declared_tempo": self.declared_tempo,
            "realised_tempo": self.realised_tempo,
            "key": self.key, "bars": self.bars, "end_tick": self.end_tick,
            "loop_tick": self.loop_tick, "loop_marks": self.loop_marks,
            "channels": {
                name: {"bar_ticks": c.bar_ticks, "end_tick": c.end_tick,
                       "loop_tick": c.loop_tick, "bars": c.bars,
                       "moments": len(c.moments), "voices": len(c.voices),
                       "pitched": len(c.pitched),
                       "invocations": [i.to_dict() for i in c.invocations]}
                for name, c in self.channels.items()},
        }


class Collector:
    """What the instrumented parser records into.

    Deliberately dumb: it transcribes, it does not interpret. Everything it
    stores is something the author wrote, which is what lets the layers above
    separate certainty from inference.
    """

    def __init__(self):
        self.channels = {}
        self._clock = None

    def set_clock(self, clock):
        """The parser's own frame clock, for tick-to-frame conversion.

        Navigation needs a frame to place a musical position in a timeline the
        rest of the studio draws in frames. A linear map from ticks would be
        right only while the tempo is constant, so the clock the compiler
        itself used is the one used here.
        """
        self._clock = clock

    def _channel(self, name):
        return self.channels.setdefault(name, ChannelAnalysis(channel=name))

    def record(self, channel, tick, event, bar_ticks, line, col,
               pattern_path):
        """Transcribe one event. Bar and beat are NOT computed here.

        Ticks to the beat depend on the meter's numerator, which a channel does
        not carry; computing it from `bar_ticks` alone would be right for 4/4
        and wrong for 6/8. So the tick is recorded exactly and `build` places it
        in a bar once the meter is known -- one piece of arithmetic, in one
        place, from the score's own meter.
        """
        chan = self._channel(channel)
        if bar_ticks and not chan.bar_ticks:
            chan.bar_ticks = bar_ticks
        chan._raw.append((channel, tick, event, Site(
            line=line, col=col, pattern_path=tuple(pattern_path))))

    def channel_summary(self, channel, bar_ticks, end_tick, loop_tick, marks):
        chan = self._channel(channel)
        chan.bar_ticks = bar_ticks
        chan.end_tick = end_tick
        chan.loop_tick = loop_tick
        for mark in marks:
            # `_Mark.repeats` is a list of (start_tick, end_tick, start_index,
            # end_index); one entry per repetition of the invocation.
            for start, end, _lo, _hi in mark.repeats:
                chan.invocations.append(Invocation(
                    pattern=mark.name, channel=channel,
                    start_tick=start, end_tick=end))

    # ---------------------------------------------------------------- build
    def build(self, score, source="", declared=None):
        """Combine what was transcribed with the score's own directives."""
        declared = declared or {}
        out = AnalysisScore(
            asset_id=score.asset_id, title=score.title, source=source,
            source_revision=score.source_revision,
            ticks_per_quarter=score.ticks_per_beat,
            time_signature=score.time_signature,
            declared_tempo=declared.get("tempo"),
            realised_tempo=score.tempo_bpm,
            key=score.key, channels=self.channels,
            directives=dict(declared), notes=list(score.notes),
            _frame_clock=self._clock)
        # Place every transcribed tick in a bar and a beat, using the score's
        # own meter. Done here and nowhere else.
        for chan in self.channels.values():
            chan.moments = [
                Moment(channel=channel, kind=event.kind, tick=tick,
                       bar=out.bar_of(tick), beat=out.beat_of(tick),
                       duration_ticks=event.duration_ticks or 0, site=site,
                       midi=(event.note if channel in PITCHED_CHANNELS
                             else None),
                       release_ticks=event.release_ticks, value=event.value,
                       instrument=event.instrument,
                       frame=(self._clock.frame(tick)
                              if self._clock is not None else None),
                       offsets=tuple(event.offsets) if event.offsets else ())
                for channel, tick, event, site in chan._raw]

        # The per-channel bar length must agree with the score's own meter, or
        # a bar number in a finding would not mean what a musician reads.
        for chan in self.channels.values():
            if chan.bar_ticks and chan.bar_ticks != out.bar_ticks:
                raise AnalysisModelError(
                    "channel %s was parsed with %d ticks to the bar and the "
                    "score's %s meter gives %d. A bar number in a finding "
                    "would be meaningless"
                    % (chan.channel, chan.bar_ticks, out.time_signature,
                       out.bar_ticks))
        return out


class AnalysisModelError(Exception):
    pass
