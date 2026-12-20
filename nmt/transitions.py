"""Loop seams and section transitions.

HMP-5.5 WP E, flagged high priority, and the reason is the use case: JRPG music
repeats for as long as the player stands in the village. A seam that is merely
slightly wrong is heard forty times an hour, and the listener cannot say why the
music is annoying -- which is worse than a defect they can name.

THE TRANSITION THAT IS ALWAYS FORGOTTEN. A composition with a four-bar
introduction and a 28-bar body has TWO transitions into bar 5, not one:

    bar 4  -> bar 5     once, on the way in from the introduction
    bar 32 -> bar 5     for ever, on every loop

They are different music arriving at the same place, and §E.1 requires both be
accounted for independently. The second is the one that matters and the one
nobody auditions, because reaching it means listening to the whole piece.

WHAT IS COMPARED. §E.2's four windows, from the narrowest to the widest: the
final note against the first, the final two beats against the first two, the
final bar against the first, and the final four bars against the first four.
Narrow windows catch articulation and overlap; wide ones catch phrase structure
and density. A composition shorter than a window is analysed on the windows that
fit and says which ones did not.

WHAT IS NOT A DEFECT. A contrasting transition is a legitimate musical device --
§E.3 says to preserve them -- so a change at a seam is reported with what
changed and how much, and only a change that contradicts a declaration or breaks
continuity the music itself established is raised above ADVISORY.
"""
import dataclasses
import statistics

from . import findings as F
from . import harmony as H

# §E.2's windows, in beats where the unit is a beat and bars where it is a bar.
WINDOW_BEATS = (2,)
WINDOW_BARS = (1, 4)

# A density change larger than this proportion between the window before a seam
# and the window after is worth remarking on. Not a defect: a texture change is
# often the point of a section boundary.
DENSITY_CHANGE = 0.5

# Two notes that overlap by more than this fraction of a beat across a seam are
# sounding together when the music probably did not intend it.
OVERLAP_BEATS = 0.25


@dataclasses.dataclass
class Seam:
    """One place the music moves from somewhere to somewhere else."""
    name: str
    kind: str                      # intro_to_body | loop | section
    from_tick: int
    to_tick: int
    from_bar: int
    to_bar: int
    once_only: bool = False

    def describe(self):
        return "%s: bar %d to bar %d" % (self.name, self.from_bar, self.to_bar)

    def to_dict(self):
        return {"name": self.name, "kind": self.kind,
                "from_bar": self.from_bar, "to_bar": self.to_bar,
                "from_tick": self.from_tick, "to_tick": self.to_tick,
                "once_only": self.once_only}


def seams(analysis, *, intent=None):
    """Every transition worth analysing (§E.1).

    The loop seam is derived from the music itself -- the loop marker and the
    end of the composition -- so it exists whether or not anything was declared.
    Declared sections add their own boundaries on top.
    """
    out = []
    bar_ticks = analysis.bar_ticks
    # The BARLINE the loop returns from, not the last onset. See
    # AnalysisScore.musical_end_tick for why the distinction is load-bearing.
    end = analysis.loop_boundary_tick
    loop = analysis.loop_tick

    if loop is not None and end > loop:
        # THE LOOP SEAM. Always present in a looping composition, and the one
        # that is heard most.
        out.append(Seam(
            name="end to loop target", kind="loop",
            from_tick=end, to_tick=loop,
            from_bar=max(1, analysis.bar_of(max(0, end - 1))),
            to_bar=analysis.bar_of(loop)))
        if loop > 0:
            # THE INTRODUCTION SEAM. Heard once. §E.1 requires it be analysed
            # independently of the loop seam, because different music arrives
            # at the same bar.
            out.append(Seam(
                name="introduction to body", kind="intro_to_body",
                from_tick=loop, to_tick=loop,
                from_bar=max(1, analysis.bar_of(max(0, loop - 1))),
                to_bar=analysis.bar_of(loop), once_only=True))

    for section in (intent.sections if intent is not None else []):
        name, lo = section.get("name"), section.get("from_bar")
        if not name or lo is None or lo <= 1:
            continue
        tick = (lo - 1) * bar_ticks
        if tick <= 0 or tick >= end:
            continue
        out.append(Seam(
            name="into section %s" % name, kind="section",
            from_tick=tick, to_tick=tick,
            from_bar=lo - 1, to_bar=lo))
    return out


# ---------------------------------------------------------------- windows
def window_before(chan, tick, ticks):
    return [n for n in chan.voices if tick - ticks <= n.tick < tick]


def window_after(chan, tick, ticks):
    return [n for n in chan.voices if tick <= n.tick < tick + ticks]


def _ticks_per_beat(analysis):
    return (4 * analysis.ticks_per_quarter) // analysis.meter[1]


def available_windows(analysis, seam):
    """Which of §E.2's windows the music is long enough for."""
    per_beat = _ticks_per_beat(analysis)
    bar = analysis.bar_ticks
    out, missing = [], []
    for beats in WINDOW_BEATS:
        span = beats * per_beat
        if seam.from_tick >= span \
                and analysis.loop_boundary_tick - seam.to_tick >= span:
            out.append(("final %d beats against first %d beats" % (beats, beats),
                        span))
        else:
            missing.append("final %d beats against first %d beats"
                           % (beats, beats))
    for bars in WINDOW_BARS:
        span = bars * bar
        if seam.from_tick >= span \
                and analysis.loop_boundary_tick - seam.to_tick >= span:
            out.append(("final %d bar(s) against first %d bar(s)"
                        % (bars, bars), span))
        else:
            missing.append("final %d bar(s) against first %d bar(s)"
                           % (bars, bars))
    return out, missing


# -------------------------------------------------------- E.3 continuity
def analyse_seam(analysis, seam, *, intent=None):
    """Every §E.3 check at one seam. Returns (findings, not_applicable)."""
    out, unavailable = [], []
    per_beat = _ticks_per_beat(analysis)
    windows, missing = available_windows(analysis, seam)
    for name in missing:
        unavailable.append({
            "check": "TRANSITION window %r at %s" % (name, seam.name),
            "because": "the composition is shorter than this window"})

    for channel in analysis.used_channels:
        chan = analysis.channels[channel]
        out.extend(_silence_and_overlap(analysis, chan, seam, per_beat))
        out.extend(_pickup(analysis, chan, seam, per_beat))
        out.extend(_density(analysis, chan, seam, windows))
        if channel in analysis.pitched_channels:
            out.extend(_bass_displacement(analysis, chan, seam))
    out.extend(_repeated_introduction(analysis, seam))
    return out, unavailable


def _last_before(chan, tick):
    before = [n for n in chan.voices if n.tick < tick]
    return before[-1] if before else None


def _first_after(chan, tick):
    after = [n for n in chan.voices if n.tick >= tick]
    return after[0] if after else None


def _silence_and_overlap(analysis, chan, seam, per_beat):
    """Unexpected silence, and notes still sounding across the seam."""
    out = []
    last = _last_before(chan, seam.from_tick)
    first = _first_after(chan, seam.to_tick)
    if last is None or first is None:
        return out

    # UNEXPECTED SILENCE, measured against the channel's OWN rests.
    #
    # The first version compared the gap with the channel's MEDIAN gap, which
    # is zero for any legato part, so `median * 3` was zero and every rest
    # longer than a beat was reported. On MUS-001-01 that accused bars 29 to 32
    # of unexpected silence in the melody -- where the arrangement's own header
    # says "THE TRANSITION INTO THE LOOP. The melody stops." The check was
    # reporting the composition's stated intention.
    #
    # A rest is only unexpected if it is long compared with the rests the
    # channel ACTUALLY TAKES. So the threshold comes from the distribution of
    # its non-zero gaps, and a channel that never rests elsewhere gives no
    # basis for calling one rest unexpected -- a part that stops once is
    # phrasing, not a defect.
    gap = first.tick - last.end_tick
    typical = _typical_gap(chan)
    threshold = None
    if typical is not None:
        threshold = max(analysis.bar_ticks, typical * 2)
    if gap > 0 and threshold is not None and gap > threshold:
        # A texture change is the POINT of a section boundary, so silence
        # there is informational; at a loop seam continuity is the whole
        # question, so it is a warning.
        severity = F.WARNING if seam.kind == "loop" else F.ADVISORY
        out.append(F.from_moment(
            first, "TRANSITION-SILENCE-001", severity,
            "%s is silent for %.2g beats across the %s, where its longer rests "
            "elsewhere run to %.2g beats"
            % (chan.channel, gap / per_beat, seam.name, typical / per_beat),
            category="transitions", confidence="medium",
            evidence=[
                "the last note before the seam ends at tick %d" % last.end_tick,
                "the first note after it attacks at tick %d (%s)"
                % (first.tick, first.where()),
                "a gap of %d ticks, %.2g beats" % (gap, gap / per_beat),
                "the channel's longer rests elsewhere reach %.2g beats, and "
                "the threshold is %.2g" % (typical / per_beat,
                                           threshold / per_beat),
                ("a texture change is often the point of a section boundary, "
                 "so this is reported for inspection")
                if seam.kind != "loop" else
                "at a loop seam the continuity of the music is the question",
            ],
            observed="%.2g beats of silence" % (gap / per_beat),
            remedy="if the breath is intended, nothing need change; if not, "
                   "extend the last note or bring the first one forward"))

    # Unintended overlap: on a LOOP the last note is still sounding when the
    # first one attacks, which a single pass never reveals.
    if seam.kind == "loop":
        overrun = last.end_tick - seam.from_tick
        if overrun > OVERLAP_BEATS * per_beat:
            out.append(F.from_moment(
                last, "TRANSITION-OVERLAP-001", F.WARNING,
                "%s's final note runs %.2g beats past the end of the "
                "composition, so it is still sounding when the loop restarts"
                % (chan.channel, overrun / per_beat),
                category="transitions", confidence="high",
                evidence=[
                    "the composition's final barline is at tick %d"
                    % seam.from_tick,
                    "%s's last note starts at %s and runs to tick %d"
                    % (chan.channel, last.where(), last.end_tick),
                    "an overrun of %d ticks, %.2g beats"
                    % (overrun, overrun / per_beat),
                    "a single pass never reveals this: it is only audible on "
                    "the second time round",
                ],
                observed="%.2g beats of overrun" % (overrun / per_beat),
                remedy="shorten the final note to end at the loop boundary"))
    return out


def _typical_gap(chan):
    """How long this channel's LONGER rests run, or None if it never rests.

    The ninetieth percentile of its non-zero gaps. Zero-length gaps are
    excluded because a legato part is mostly zeroes and including them makes
    every rest look exceptional.
    """
    gaps = sorted(b.tick - a.end_tick
                  for a, b in zip(chan.voices, chan.voices[1:])
                  if b.tick - a.end_tick > 0)
    if not gaps:
        return None
    index = min(len(gaps) - 1, int(round(0.9 * (len(gaps) - 1))))
    return gaps[index]


def _pickup(analysis, chan, seam, per_beat):
    """Missing or duplicated pickups into the loop target (§E.3)."""
    out = []
    if seam.kind != "loop" or analysis.loop_tick is None:
        return out
    loop = analysis.loop_tick
    if loop == 0:
        return out                      # no introduction, so no pickup to lose

    # A pickup is material in the bar BEFORE the loop target that leads into it.
    bar = analysis.bar_ticks
    intro_pickup = [n for n in chan.voices
                    if loop - bar <= n.tick < loop]
    tail_pickup = [n for n in chan.voices
                   if analysis.loop_boundary_tick - bar <= n.tick
                   < analysis.loop_boundary_tick]
    if intro_pickup and not tail_pickup:
        out.append(F.Finding(
            "TRANSITION-PICKUP-MISSING-001", F.ADVISORY,
            "%s leads into the loop target with %d note(s) on the way in from "
            "the introduction, and with none on the loop itself"
            % (chan.channel, len(intro_pickup)),
            category="transitions", channel=chan.channel, confidence="medium",
            bar=seam.from_bar,
            evidence=[
                "the bar before the loop target carries %d note(s) in the "
                "introduction" % len(intro_pickup),
                "the final bar of the loop carries none",
                "the loop therefore arrives at the body differently from the "
                "introduction, which may be intended",
            ],
            observed="no pickup on the loop pass",
            remedy="if the loop should arrive as the introduction does, the "
                   "final bar needs the same lead-in"))
    elif tail_pickup and intro_pickup and \
            len(tail_pickup) >= len(intro_pickup) * 2:
        out.append(F.Finding(
            "TRANSITION-PICKUP-DUPLICATED-001", F.ADVISORY,
            "%s's final bar carries %d note(s) against %d in the introduction's "
            "lead-in" % (chan.channel, len(tail_pickup), len(intro_pickup)),
            category="transitions", channel=chan.channel, confidence="low",
            bar=seam.from_bar,
            evidence=[
                "the final bar has %d note(s)" % len(tail_pickup),
                "the introduction's lead-in has %d" % len(intro_pickup),
                "a lead-in that is heard twice over can read as a stutter at "
                "the seam",
                "the comparison is at or above twice the introduction's "
                "count, because a lead-in duplicated EXACTLY is the case this "
                "looks for -- control MA-11 writes eight notes against four "
                "and a strictly-greater test missed it",
            ],
            observed="%d notes against %d" % (len(tail_pickup),
                                              len(intro_pickup))))
    return out


def _density(analysis, chan, seam, windows):
    """Unexpected density changes across the seam (§E.3)."""
    out = []
    for name, span in windows:
        before = window_before(chan, seam.from_tick, span)
        after = window_after(chan, seam.to_tick, span)
        if not before and not after:
            continue
        if not before or not after:
            continue
        ratio_change = abs(len(after) - len(before)) / max(len(before), 1)
        if ratio_change <= DENSITY_CHANGE:
            continue
        out.append(F.Finding(
            "TRANSITION-DENSITY-001", F.ADVISORY,
            "%s plays %d note(s) before the %s and %d after, measured over the "
            "%s" % (chan.channel, len(before), seam.name, len(after), name),
            category="transitions", channel=chan.channel, confidence="medium",
            bar=seam.to_bar,
            evidence=[
                "before: %d note(s); after: %d" % (len(before), len(after)),
                "a change of %.0f%%" % (ratio_change * 100),
                "a texture change is often the point of a section boundary, so "
                "this is reported for inspection and not as a defect",
            ],
            observed="%d against %d notes" % (len(after), len(before))))
    return out


def _bass_displacement(analysis, chan, seam):
    """Abrupt bass displacement at the seam (§E.3)."""
    out = []
    if chan.channel != "triangle":
        return out
    last = _last_before(chan, seam.from_tick)
    first = _first_after(chan, seam.to_tick)
    if last is None or first is None or last.midi is None or first.midi is None:
        return out
    step = first.midi - last.midi
    if abs(step) < 12:
        return out
    out.append(F.from_moment(
        first, "TRANSITION-BASS-001", F.WARNING,
        "the bass jumps %d semitones across the %s, from %s to %s"
        % (abs(step), seam.name, H.midi_name(last.midi),
           H.midi_name(first.midi)),
        category="transitions", confidence="medium", channel="triangle",
        evidence=[
            "the last bass note before the seam is %s at %s"
            % (H.midi_name(last.midi), last.where()),
            "the first after it is %s at %s" % (H.midi_name(first.midi),
                                                first.where()),
            "a displacement of %d semitones" % abs(step),
            "the bass is the voice the ear uses to locate the harmony, so a "
            "leap of an octave or more at a seam is heard as the floor moving",
        ],
        observed="%s to %s" % (H.midi_name(last.midi), H.midi_name(first.midi)),
        remedy="approach the loop target's bass note from nearer it, or accept "
               "the displacement if the drop is the gesture"))
    return out


def _repeated_introduction(analysis, seam):
    """An introduction that is accidentally inside the loop (§E.3).

    If the music before the loop marker also appears at the end of the loop,
    every pass replays the introduction -- which is almost never intended and
    is invisible on a single listen.
    """
    out = []
    if seam.kind != "loop" or not analysis.loop_tick:
        return out
    loop = analysis.loop_tick
    end = analysis.loop_boundary_tick
    if loop <= 0 or end - loop < loop:
        return out
    for channel in analysis.pitched_channels:
        chan = analysis.channels[channel]
        intro = [n.midi for n in chan.voices if n.tick < loop]
        tail = [n.midi for n in chan.voices if n.tick >= end - loop]
        if len(intro) < 4 or len(intro) != len(tail):
            continue
        if intro != tail:
            continue
        out.append(F.Finding(
            "TRANSITION-REPEATED-INTRO-001", F.WARNING,
            "%s's introduction material also closes the loop, so it is heard "
            "again on every pass" % channel,
            category="transitions", channel=channel, confidence="medium",
            bar=analysis.bar_of(end - loop),
            evidence=[
                "the %d note(s) before the loop marker are identical in pitch "
                "to the last %d note(s) of the composition"
                % (len(intro), len(tail)),
                "the introduction is therefore inside the repeating section as "
                "well as before it",
                "on a single listen this is inaudible; on the second pass the "
                "introduction arrives twice",
            ],
            observed="%d identical notes" % len(intro),
            remedy="move the loop marker, or vary the closing material"))
    return out


# ------------------------------------------------------- the whole picture
def analyse(analysis, *, intent=None):
    """Every seam in a composition (§E.1 to §E.3)."""
    found, unavailable = [], []
    places = seams(analysis, intent=intent)
    if not places:
        unavailable.append({
            "check": "TRANSITION analysis",
            "because": ("the composition declares no loop point and no "
                        "sections, so it has no seam to analyse")})
    for seam in places:
        more, missing = analyse_seam(analysis, seam, intent=intent)
        for finding in more:
            finding.section = finding.section or seam.name
        found.extend(more)
        unavailable.extend(missing)
    return found, unavailable, places
