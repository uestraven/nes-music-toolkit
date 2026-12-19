"""Register, accompaniment consistency, and what the NES timer can actually do.

HMP-5.5 WP D. Three questions:

  * WHERE does each voice sit, and does it stay there (§D.1)?
  * Does an accompaniment figure that establishes a behaviour KEEP it, or does
    one repetition quietly displace a note by an octave (§D.2)? That is the
    shape of an MML octave slip -- `o3 c` where `o2 c` was meant -- and it is
    invisible in a source diff that spans four similar patterns.
  * Is a pitch one the NES can render well (§D.3)?

§D.3 IS WHERE IT WOULD BE EASY TO BE WRONG. The assignment is explicit: use
actual timer calculations or established runtime measurements, and avoid
arbitrary universal pitch limits. So nothing here carries a hand-picked "too
high" threshold. The quantisation error of every note is COMPUTED from the
engine's own period formula -- the same one `nmt/emit_famistudio.py` uses, which
was itself verified entry-for-entry against the vendored note table -- and a
note is reported when its own realised pitch misses its intended pitch by more
than a stated number of cents. A high note on the NES is not bad because it is
high; it is bad when eleven bits of timer can no longer place it in tune, and
that is a measurable fact about each pitch rather than a rule about registers.

The triangle is assessed separately because it is physically different: it plays
an octave below its written pitch in this engine, it has no volume of its own,
and its lowest octave is more felt than heard.
"""
import dataclasses
import statistics

from . import findings as F
from . import harmony as H

# NTSC CPU clock, and the APU's divide-by-16 for the pulse channels. Both are
# hardware facts, not choices.
CPU_HZ = 1789773.0
PULSE_DIVIDER = 16.0
TRIANGLE_DIVIDER = 32.0

# The timer is eleven bits.
MAX_TIMER = 0x7FF

# How far a realised pitch may miss its intended pitch before it is worth
# saying so. Twenty-five cents is a quarter of a semitone -- clearly audible as
# mistuning against another voice, and comfortably above the few cents that
# ordinary rounding produces in the middle of the range.
CENTS_TOLERANCE = 25.0

# Reported, not enforced: a tessitura wider than this suggests one channel is
# carrying two roles, which is worth a composer's attention and is not a defect.
WIDE_TESSITURA_SEMITONES = 30


def _frequency(midi):
    return 440.0 * (2.0 ** ((midi - 69) / 12.0))


def timer_for(midi, channel="pulse1"):
    """The timer value the engine programs for a pitch, and what it realises.

    Returns (timer, realised_hz, cents_error). The triangle sounds an octave
    below its written pitch in this engine, which is why its divider differs.
    """
    divider = TRIANGLE_DIVIDER if channel == "triangle" else PULSE_DIVIDER
    intended = _frequency(midi)
    if intended <= 0:
        return None, None, None
    exact = CPU_HZ / (divider * intended)
    timer = int(round(exact)) - 1
    if timer < 0:
        timer = 0
    realised = CPU_HZ / (divider * (timer + 1))
    cents = 1200.0 * (realised / intended - 1.0) if intended else 0.0
    # Cents from a frequency ratio, properly: 1200*log2(ratio). The linear form
    # above is only accurate for tiny ratios, and these are not always tiny.
    import math
    cents = 1200.0 * math.log2(realised / intended)
    return timer, realised, cents


def playable(midi, channel="pulse1"):
    """Can the eleven-bit timer hold this pitch at all?"""
    timer, _realised, _cents = timer_for(midi, channel)
    return timer is not None and timer <= MAX_TIMER


# ------------------------------------------------------------ D.1 register
@dataclasses.dataclass
class RegisterProfile:
    channel: str
    lowest: int | None = None
    highest: int | None = None
    median: float | None = None
    tessitura: int = 0
    largest_leap: int = 0
    largest_leap_at: str | None = None
    interval_counts: dict = dataclasses.field(default_factory=dict)
    by_section: dict = dataclasses.field(default_factory=dict)
    notes: int = 0

    def to_dict(self):
        return {
            "channel": self.channel, "notes": self.notes,
            "lowest": H.midi_name(self.lowest) if self.lowest is not None
            else None,
            "highest": H.midi_name(self.highest) if self.highest is not None
            else None,
            "median_midi": self.median,
            "tessitura_semitones": self.tessitura,
            "largest_leap_semitones": self.largest_leap,
            "largest_leap_at": self.largest_leap_at,
            "interval_distribution": dict(sorted(self.interval_counts.items())),
            "by_section": dict(self.by_section),
        }


def profile(analysis, channel, sections=None):
    """Measure where a voice sits (§D.1). Measurement only, no judgement."""
    chan = analysis.channels.get(channel)
    prof = RegisterProfile(channel=channel)
    if chan is None or not chan.pitched:
        return prof
    notes = chan.pitched
    pitches = [n.midi for n in notes]
    prof.notes = len(pitches)
    prof.lowest, prof.highest = min(pitches), max(pitches)
    prof.median = statistics.median(pitches)
    prof.tessitura = prof.highest - prof.lowest
    for a, b in zip(notes, notes[1:]):
        step = abs(b.midi - a.midi)
        prof.interval_counts[step] = prof.interval_counts.get(step, 0) + 1
        if step > prof.largest_leap:
            prof.largest_leap = step
            prof.largest_leap_at = "%s (%s to %s)" % (
                b.where(), H.midi_name(a.midi), H.midi_name(b.midi))
    for name, lo, hi in (sections or []):
        inside = [n.midi for n in notes if lo <= n.bar <= hi]
        if inside:
            prof.by_section[name] = {
                "lowest": H.midi_name(min(inside)),
                "highest": H.midi_name(max(inside)),
                "median_midi": statistics.median(inside),
                "notes": len(inside)}
    return prof


def register_findings(analysis, channel, *, intent=None, sections=None):
    """Declared register bounds, and a tessitura worth remarking on."""
    out = []
    prof = profile(analysis, channel, sections)
    if prof.notes == 0:
        return out, prof

    declared = ((intent.registers if intent is not None else {}) or {}).get(
        channel) or {}
    low_name, high_name = declared.get("low"), declared.get("high")
    chan = analysis.channels[channel]
    for bound, name, compare in (("low", low_name, "below"),
                                 ("high", high_name, "above")):
        if not name:
            continue
        limit = _note_to_midi(name)
        if limit is None:
            out.append(F.Finding(
                "REGISTER-DECLARATION-001", F.ERROR,
                "registers.%s.%s is %r, which is not a note name"
                % (channel, bound, name), category="register",
                channel=channel,
                evidence=["a bound is a note name with an octave, such as C2"],
                remedy="write the bound as a note name with an octave"))
            continue
        offenders = [n for n in chan.pitched
                     if (n.midi < limit if bound == "low" else n.midi > limit)]
        if not offenders:
            out.append(F.Finding(
                "REGISTER-BOUND-001", F.PASS,
                "%s stays %s %s as declared"
                % (channel, "at or above" if bound == "low" else "at or below",
                   name), category="register", channel=channel,
                evidence=["%d notes, from %s to %s"
                          % (prof.notes, H.midi_name(prof.lowest),
                             H.midi_name(prof.highest))]))
            continue
        worst = min(offenders, key=lambda n: n.midi) if bound == "low" \
            else max(offenders, key=lambda n: n.midi)
        out.append(F.from_moment(
            worst, "REGISTER-BOUND-001", F.INTENT_VIOLATION,
            "%s sounds %s its declared %s bound of %s"
            % (channel, compare, bound, name),
            category="register", confidence="high",
            observed=H.midi_name(worst.midi), expected="%s %s" % (
                "at or above" if bound == "low" else "at or below", name),
            evidence=[
                "%d note(s) fall %s %s" % (len(offenders), compare, name),
                "the furthest is %s at %s" % (H.midi_name(worst.midi),
                                              worst.where()),
                "the channel's measured range is %s to %s"
                % (H.midi_name(prof.lowest), H.midi_name(prof.highest)),
            ],
            remedy="transpose the offending figure, or widen the declared "
                   "bound if the register is intended"))

    if prof.tessitura > WIDE_TESSITURA_SEMITONES:
        out.append(F.Finding(
            "REGISTER-TESSITURA-001", F.ADVISORY,
            "%s spans %d semitones, from %s to %s"
            % (channel, prof.tessitura, H.midi_name(prof.lowest),
               H.midi_name(prof.highest)),
            category="register", channel=channel, confidence="medium",
            evidence=["a span wider than %d semitones often means one channel "
                      "is carrying two roles" % WIDE_TESSITURA_SEMITONES,
                      "median pitch %s" % H.midi_name(int(prof.median))],
            observed="%d semitones" % prof.tessitura))
    return out, prof


# ---------------------------------------------------- D.2 accompaniment
def accompaniment_findings(analysis, channel):
    """Related accompaniment figures that stop behaving alike (§D.2).

    GROUPING IS BY PITCH-CLASS SHAPE, ACROSS PATTERN NAMES. Two figures are
    related when their steps agree modulo an octave, which is what makes a
    transposed repetition group with its original -- §D.2 requires transposed
    forms be recognised -- and, crucially, what keeps an octave-slipped figure
    in the same group as the figures it was meant to match. Grouping by the
    literal interval sequence cannot work: the slip is precisely a change to
    that sequence, so the slipped figure would form a group of one and be
    compared with nothing.

    DISTINGUISHING A SLIP FROM A RE-VOICING. An octave displacement and a
    deliberate inversion both move a note by twelve semitones, so the size of
    the difference cannot separate them. What separates them is HOW MANY notes
    moved: a slip displaces ONE note and leaves the rest in place, while a
    re-voicing or a range adjustment moves the figure as a whole. So each
    member is aligned to a reference by its opening note, and a finding is
    raised only when most positions agree exactly and a minority are off by a
    whole number of octaves. §D.2's "account for deliberate inversions and
    range adjustments" is implemented by that test, not by a list of
    exceptions.
    """
    out = []
    chan = analysis.channels.get(channel)
    if chan is None or not chan.invocations:
        return out

    figures = []
    for inv in chan.invocations:
        notes = [n for n in chan.pitched
                 if inv.start_tick <= n.tick < inv.end_tick]
        if len(notes) < 3:
            continue
        steps = tuple(b.midi - a.midi for a, b in zip(notes, notes[1:]))
        signature = tuple(step % 12 for step in steps)
        figures.append({"inv": inv, "notes": notes, "steps": steps,
                        "signature": signature})

    groups = {}
    for figure in figures:
        groups.setdefault(figure["signature"], []).append(figure)

    for signature, members in groups.items():
        if len(members) < 3:
            # Two figures disagreeing establish no behaviour to diverge FROM.
            continue
        literal = [m["steps"] for m in members]
        common = statistics.mode(literal)
        for member in members:
            if member["steps"] == common:
                continue
            deviation = _octave_deviation(member["steps"], common)
            if deviation is None:
                continue
            position, offset, isolated = deviation
            notes = member["notes"]
            at = notes[min(position + 1, len(notes) - 1)]
            established = sum(1 for m in members if m["steps"] == common)
            out.append(F.from_moment(
                at, "REGISTER-ACCOMPANIMENT-001",
                F.WARNING if isolated else F.ADVISORY,
                "this repetition displaces a note by %d octave(s) where %d "
                "related figures keep it in place"
                % (abs(offset) // 12, established),
                category="register", confidence="medium", channel=channel,
                evidence=[
                    "%d figures on %s share the step shape %s modulo an "
                    "octave, so they are the same accompaniment behaviour "
                    "transposed" % (len(members), channel, list(signature)),
                    "the established behaviour is the step sequence %s, in "
                    "%d of them" % (list(common), established),
                    "this one, from %s in pattern %s, is %s"
                    % (notes[0].where(), member["inv"].pattern,
                       list(member["steps"])),
                    "the divergence is at %s: the realised interval is %+d "
                    "semitones where the established figures use %+d, a "
                    "difference of %d octave(s)"
                    % (at.where(), member["steps"][position], common[position],
                       abs(offset) // 12),
                    ("the step into the note and the step out of it are "
                     "displaced by equal and opposite octaves, which is one "
                     "note moved and not a re-voicing") if isolated else
                    ("only the tail of the figure differs, so this may equally "
                     "be a deliberate re-voicing of the closing note rather "
                     "than a slip -- reported for inspection, not as a "
                     "probable defect"),
                ],
                observed="%+d semitones" % member["steps"][position],
                expected="%+d semitones" % common[position],
                remedy="check the octave directive immediately before this "
                       "note"))
    return out


def _octave_deviation(steps, reference):
    """(position, offset, isolated) when a note is displaced by octaves.

    `isolated` is the distinction that keeps this check usable. A note moved in
    the MIDDLE of a figure changes two things: the step into it and the step out
    of it, by equal and opposite octaves. That signature is a displaced note and
    nothing else, so it is reported as a WARNING.

    A SINGLE differing step means the change persists to the end of the figure,
    which is equally the shape of a deliberately re-voiced closing note. That is
    reported as an ADVISORY with the ambiguity stated, rather than as a probable
    defect.

    MEASURED, not assumed: without that distinction this check reported seven
    findings across the repertoire, and inspecting the sources showed that the
    ones resting on a single trailing step were figures voicing a fifth above
    the root instead of below -- ordinary arranging. Reporting those as octave
    slips would have been the third check in this project to fire on healthy
    music.
    """
    if len(steps) != len(reference):
        return None
    differing = [(i, steps[i] - reference[i])
                 for i in range(len(steps)) if steps[i] != reference[i]]
    if not differing or len(differing) > 2:
        return None
    for _i, offset in differing:
        if offset == 0 or offset % 12 != 0:
            return None
    if len(differing) == 2:
        if differing[1][0] - differing[0][0] != 1:
            return None
        if differing[0][1] != -differing[1][1]:
            return None
        return differing[0][0], differing[0][1], True
    return differing[0][0], differing[0][1], False


# --------------------------------------------------------- D.3 the hardware
def hardware_findings(analysis, channel, *, tolerance=CENTS_TOLERANCE):
    """What the NES timer does to these pitches (§D.3).

    No universal pitch limit. Every note's realised pitch is computed from the
    engine's own period formula and compared with its intended pitch; a note is
    reported only when the hardware cannot place it within `tolerance` cents,
    which is a fact about that pitch rather than a rule about registers.
    """
    out = []
    chan = analysis.channels.get(channel)
    if chan is None or not chan.pitched:
        return out

    worst = {}
    for note in chan.pitched:
        timer, realised, cents = timer_for(note.midi, channel)
        if timer is None:
            continue
        if timer > MAX_TIMER:
            out.append(F.from_moment(
                note, "REGISTER-UNPLAYABLE-001", F.ERROR,
                "%s needs timer %d and the APU's timer is eleven bits "
                "(maximum %d)" % (H.midi_name(note.midi), timer, MAX_TIMER),
                category="register", confidence="high",
                observed=H.midi_name(note.midi),
                evidence=["at %.2f Hz the %s channel needs a timer of %d"
                          % (_frequency(note.midi), channel, timer),
                          "the eleven-bit timer stops at %d" % MAX_TIMER],
                remedy="transpose this note up; the channel cannot sound it"))
            continue
        if abs(cents) > tolerance:
            key = note.midi
            if key not in worst or abs(cents) > abs(worst[key][1]):
                worst[key] = (note, cents, realised, timer)

    for note, cents, realised, timer in worst.values():
        intended = _frequency(note.midi)
        out.append(F.from_moment(
            note, "REGISTER-QUANTISATION-001", F.ADVISORY,
            "%s is realised %+.0f cents out: the timer cannot place it closer"
            % (H.midi_name(note.midi), cents),
            category="register", confidence="high", channel=channel,
            observed="%+.0f cents" % cents,
            expected="within %.0f cents" % tolerance,
            evidence=[
                "%s is %.2f Hz; the nearest timer value is %d, which sounds "
                "%.2f Hz" % (H.midi_name(note.midi), intended, timer, realised),
                "the error is %+.1f cents, past the %.0f-cent tolerance"
                % (cents, tolerance),
                "this is the hardware's own resolution at this pitch, not a "
                "composition defect: the timer's steps are wider than a "
                "semitone up here",
            ],
            remedy="if this note sounds against another voice, consider "
                   "placing it an octave lower where the timer is finer"))

    if channel == "triangle":
        out.extend(_triangle_findings(chan))
    return out


# The triangle's lowest octave is felt more than heard through small speakers,
# which is a perceptual fact about the channel rather than a pitch limit. MIDI
# 36 is C2; below that the fundamental is largely inaudible on typical
# reproduction and the note reads as a thud.
TRIANGLE_FELT_BELOW = 36


def _triangle_findings(chan):
    out = []
    low = [n for n in chan.pitched if n.midi < TRIANGLE_FELT_BELOW]
    if not low:
        return out
    deepest = min(low, key=lambda n: n.midi)
    out.append(F.from_moment(
        deepest, "REGISTER-TRIANGLE-DEPTH-001", F.ADVISORY,
        "the triangle sounds %s, below %s, where its fundamental is felt more "
        "than heard" % (H.midi_name(deepest.midi),
                        H.midi_name(TRIANGLE_FELT_BELOW)),
        category="register", confidence="medium", channel="triangle",
        observed=H.midi_name(deepest.midi),
        evidence=[
            "%d triangle note(s) sound below %s" % (len(low),
                                                    H.midi_name(
                                                        TRIANGLE_FELT_BELOW)),
            "the deepest is %s at %s" % (H.midi_name(deepest.midi),
                                         deepest.where()),
            "the triangle has no volume control, so a note whose fundamental "
            "is inaudible cannot be compensated for by playing it louder",
        ],
        remedy="if this line should be heard rather than felt, an octave up "
               "keeps the bass function and gains the fundamental"))
    return out


def _note_to_midi(name):
    import re
    if not isinstance(name, str):
        return None
    m = re.match(r"^([A-Ga-g])(#|##|b|bb)?(-?\d+)$", name.strip())
    if not m:
        return None
    letter, acc, octave = m.group(1).upper(), m.group(2) or "", int(m.group(3))
    return (H.LETTER_SEMITONE[letter] + H.ACCIDENTAL_SHIFT[acc]
            + (octave + 1) * 12)
