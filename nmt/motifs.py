"""Motif identity and transformation recognition.

HMP-5.5 WP G. Whether a passage is a statement of a named theme, and if so what
was done to it.

THE REQUIREMENT THAT SHAPES EVERYTHING HERE is §G.3: "A four-note descending
contour alone is insufficient to establish thematic identity." That is not a
caution, it is a specification. Tonal melodies descend constantly; a matcher
built on contour would find the Watermill theme in every arrangement ever
written, and a soundtrack's thematic structure would become undiscussable.

So identity rests on the DIRECTED INTERVAL SEQUENCE -- how many semitones, in
which direction, in order -- and a candidate matches only under a NAMED
transformation that explains the difference. Contour is reported as context and
never as grounds. The controls prove the distinction: an unrelated descending
melody with the same contour and the same note count does not match.

RHYTHM IS EVIDENCE, NOT A GATE. §G.2 requires rhythmic augmentation and
diminution be recognised, so rhythm cannot be matched literally. It is compared
as PROPORTIONS -- the ratios between successive durations -- which are invariant
under augmentation, and it contributes to confidence rather than deciding the
match. A theme played at half speed is the same theme.

WHAT THE NUMBERS ARE NOT. §G.3 forbids representing heuristic similarity as
statistically validated probability. Nothing here produces a percentage
likelihood. `interval_similarity` is the proportion of interval positions that
agree exactly -- a count, defined in one line, reproducible by hand -- and
confidence is a three-valued judgement with its evidence attached. There is no
model, no training, and no score to tune.
"""
import dataclasses
import fractions

from . import findings as F
from . import harmony as H

# Transformations, from §G.2.
EXACT = "exact repetition"
TRANSPOSED = "transposition"
OCTAVE = "octave displacement"
AUGMENTED = "rhythmic augmentation"
DIMINISHED = "rhythmic diminution"
MODAL = "modal alteration"
FRAGMENT = "fragmentation"
ORNAMENTED = "ornamentation"
INVERTED = "inversion"
INTERRUPTED = "statement interrupted by rests"

TRANSFORMATIONS = (EXACT, TRANSPOSED, OCTAVE, AUGMENTED, DIMINISHED, MODAL,
                   FRAGMENT, ORNAMENTED, INVERTED, INTERRUPTED)

# The three forms recognised only under a relaxed search (§WP A). They are
# named here so a reader of a finding can tell at a glance that the claim
# rests on something weaker than a contiguous statement.
RELAXED = (FRAGMENT, ORNAMENTED, INTERRUPTED)

# HMP-5.5-R1 WP A. Fragmentation, rest-interruption, partial quotation and
# ornamentation are all forms of "the theme, but not all of it in a row", and
# they share one danger: each relaxation makes the matcher more permissive, and
# permissiveness is exactly what §G.3 forbids. A four-note descending contour
# is insufficient; a THREE-note fragment of it, or a statement with notes
# inserted between its own, is weaker evidence still.
#
# So every relaxation here is:
#   * OFF unless the motif declares it,
#   * BOUNDED by a constraint the composer can see and set,
#   * and CAPPED in confidence -- a fragment is never "high", whatever else
#     agrees, because a fragment is a smaller claim than a statement.
#
# The controls prove the bound holds: unrelated three-note runs and coincidental
# contours are not promoted to confirmed matches.


@dataclasses.dataclass(frozen=True)
class Constraints:
    """What a motif permits a candidate to differ by (§WP A)."""

    # A fragment is a CONTIGUOUS run of the motif's own degrees. Three of four
    # is the smallest that can mean anything, and even that is reported at low
    # confidence.
    min_fragment_notes: int = 3

    # How many notes may be inserted between two consecutive motif notes. One
    # is a passing or neighbouring note; more than two and the gesture is no
    # longer recognisable as the theme.
    max_inserted_per_gap: int = 1

    # Inserted notes must be STEPWISE -- that is what makes them passing or
    # neighbouring rather than a different melody sharing some pitches.
    ornament_max_step: int = 2

    # A rest between motif notes, in beats. A theme interrupted by a breath is
    # still the theme; one interrupted by two bars is a coincidence.
    max_rest_beats: float = 1.0

    # The candidate may not sprawl: its tick span against the motif's own.
    max_span_ratio: float = 2.5

    def to_dict(self):
        return dataclasses.asdict(self)

# Inversion is recognised only when a motif explicitly permits it (§G.2), since
# an inverted contour is a different melody to most ears and matching it by
# default would manufacture relationships.
#
# Fragmentation, ornamentation and rest-interruption are NOT in this list, by
# the same reasoning: each is a relaxation, and a relaxation a composer did not
# ask for is a false positive waiting to happen.
PERMITTED_BY_DEFAULT = (EXACT, TRANSPOSED, OCTAVE, AUGMENTED, DIMINISHED,
                        MODAL)

# A motif shorter than this cannot establish identity: three notes give two
# intervals, and two intervals coincide by accident constantly.
MINIMUM_NOTES = 4

# Interval matching is the FALLBACK, used only when no key is known. With a key,
# identity is read in SCALE DEGREES -- see `_identify` -- which is both the
# musically correct model and a far stronger discriminator.
#
# MEASURED: with interval matching alone and a tolerance of two semitones, a
# plain descending scale and an unrelated figure both matched the Watermill
# motif as "modal alteration", and Period I reported 21 statements of which 15
# were that. That is precisely the failure §G.3 forbids. Tightened to ONE
# differing interval, because one is a mode change and several is a coincidence
# being talked into a relationship.
MODAL_TOLERANCE = 1


class MotifError(Exception):
    pass


@dataclasses.dataclass
class Motif:
    """A named theme, as declared in a specification.

    `degrees` is the preferred statement of identity. The Watermill theme is
    "scale degrees 3, 2, 1, 6" and that is what survives its journey across the
    soundtrack: Period I and Period II state it in C major as E5 D5 C5 A4, and
    Period III states the SAME DEGREES in C minor as D#5 D5 C5 G#4. The
    interval sequences differ -- (-2,-2,-3) against (-1,-2,-4) -- so a matcher
    reading intervals would call the minor statement a near miss, while a
    matcher reading degrees calls it what it is: the theme, reinterpreted.
    """
    id: str
    degrees: tuple = ()
    intervals: tuple = ()
    rhythm: tuple = ()
    contour: str | None = None
    notes: int | None = None
    reference: str | None = None
    transformations: tuple = PERMITTED_BY_DEFAULT
    constraints: Constraints = dataclasses.field(default_factory=Constraints)

    @classmethod
    def from_spec(cls, data, tonic=None, mode="major"):
        intervals = tuple(data.get("intervals") or ())
        midi = tuple(data.get("notes_midi") or ())
        if not intervals and len(midi) >= 2:
            intervals = tuple(b - a for a, b in zip(midi, midi[1:]))
        degrees = tuple(data.get("degrees") or ())
        if not degrees and midi and tonic:
            found = [H.degree_of(m % 12, tonic, mode) for m in midi]
            if all(d is not None for d in found):
                degrees = tuple(found)
        permitted = data.get("transformations")
        limits = data.get("constraints") or {}
        known = {f.name for f in dataclasses.fields(Constraints)}
        unknown = sorted(set(limits) - known)
        if unknown:
            raise MotifError(
                "motif %r declares unknown constraint(s): %s. Known: %s"
                % (data.get("id"), ", ".join(unknown), ", ".join(sorted(known))))
        return cls(
            constraints=Constraints(**{k: v for k, v in limits.items()
                                       if k in known}),
            id=data["id"], degrees=degrees, intervals=intervals,
            rhythm=tuple(data.get("rhythm") or ()),
            contour=data.get("contour"),
            notes=data.get("notes") or (len(intervals) + 1 if intervals
                                        else None),
            reference=data.get("reference_composition"),
            transformations=tuple(permitted) if permitted
            else PERMITTED_BY_DEFAULT)

    @property
    def length(self):
        if self.degrees:
            return len(self.degrees)
        return len(self.intervals) + 1 if self.intervals else (self.notes or 0)

    def validate(self):
        if self.length < MINIMUM_NOTES:
            raise MotifError(
                "motif %r has %d note(s). A motif needs at least %d: three "
                "notes give two intervals, and two intervals coincide by "
                "accident constantly, so a shorter motif cannot establish "
                "identity." % (self.id, self.length, MINIMUM_NOTES))
        return self

    def to_dict(self):
        return {"id": self.id, "degrees": list(self.degrees),
                "constraints": self.constraints.to_dict(),
                "intervals": list(self.intervals),
                "rhythm": list(self.rhythm), "contour": self.contour,
                "notes": self.length, "reference_composition": self.reference,
                "permitted_transformations": list(self.transformations)}


@dataclasses.dataclass
class Match:
    """One place a motif was found, and what was done to it."""
    motif_id: str
    channel: str
    bar: int
    beat: float
    tick: int
    transformation: str
    interval_similarity: float
    rhythm_similarity: float | None
    confidence: str
    evidence: list = dataclasses.field(default_factory=list)
    transposition: int | None = None
    source_location: dict | None = None
    # Where the candidate ENDS, in authored ticks. A statement is a region,
    # not a point: navigation needs the region to play it back (WP B), and
    # `find_all` needs it to know which relaxed candidates a statement already
    # explains.
    end_tick: int | None = None

    def to_dict(self):
        return {"motif_id": self.motif_id, "channel": self.channel,
                "bar": self.bar, "beat": self.beat, "tick": self.tick,
                "end_tick": self.end_tick,
                "transformation": self.transformation,
                "transposition_semitones": self.transposition,
                "interval_similarity": round(self.interval_similarity, 3),
                "rhythm_similarity": (None if self.rhythm_similarity is None
                                      else round(self.rhythm_similarity, 3)),
                "confidence": self.confidence,
                "evidence": list(self.evidence),
                "source_location": self.source_location,
                "measurement_note": (
                    "interval_similarity is the proportion of interval "
                    "positions that agree exactly. It is a count, not a "
                    "probability, and no statistical claim is made of it.")}


def contour_of(intervals):
    """The shape, for context. Never grounds for identity."""
    if not intervals:
        return "static"
    ups = sum(1 for i in intervals if i > 0)
    downs = sum(1 for i in intervals if i < 0)
    if ups and not downs:
        return "ascending"
    if downs and not ups:
        return "descending"
    if not ups and not downs:
        return "static"
    first_half = intervals[:len(intervals) // 2 or 1]
    if sum(first_half) > 0 > sum(intervals[len(intervals) // 2:]):
        return "arch"
    if sum(first_half) < 0 < sum(intervals[len(intervals) // 2:]):
        return "inverted_arch"
    return "mixed"


def _proportions(durations):
    """Durations as ratios to the first, so augmentation is invariant."""
    if not durations or durations[0] == 0:
        return ()
    return tuple(fractions.Fraction(d, durations[0]) for d in durations)


def _similarity(a, b):
    if not a or not b or len(a) != len(b):
        return 0.0
    return sum(1 for x, y in zip(a, b) if x == y) / len(a)


def _identify(motif, intervals, durations, degrees=None):
    """Which transformation, if any, explains this candidate.

    DEGREES FIRST. When the motif declares scale degrees and the candidate's
    degrees are known, identity is read there: the same degrees are the same
    theme, and whether the intervals also agree says only which MODE it is in.
    That is what lets the Watermill theme be recognised in C minor without
    loosening anything, and it is why an unrelated descending figure -- whose
    degrees are different -- does not match at any tolerance.

    Intervals are the fallback for a motif declared without degrees, or a
    composition with no declared key. The order within each branch puts the most
    specific explanation first, so an exact repetition is never reported as a
    transposition of itself.
    """
    if motif.degrees and degrees and len(degrees) == len(motif.degrees) \
            and all(d is not None for d in degrees):
        if tuple(degrees) != tuple(motif.degrees):
            return None
        shared = ["the scale degrees are the motif's own: %s"
                  % list(motif.degrees)]
        if motif.intervals and len(intervals) == len(motif.intervals):
            if tuple(intervals) == tuple(motif.intervals):
                return EXACT, 0, shared + [
                    "and the intervals are identical: %s" % list(intervals)]
            if all((a - b) % 12 == 0
                   for a, b in zip(intervals, motif.intervals)):
                return OCTAVE, None, shared + [
                    "and every interval agrees modulo an octave, so a note is "
                    "octave-displaced: %s against %s"
                    % (list(intervals), list(motif.intervals))]
            return MODAL, None, shared + [
                "and the intervals differ: %s against the motif's %s, which is "
                "what changing mode does to the third, sixth and seventh"
                % (list(intervals), list(motif.intervals))]
        return EXACT, 0, shared

    if motif.degrees and degrees and any(d is None for d in degrees):
        # The motif's identity is declared in scale degrees and this candidate
        # contains a note outside the key, so its degrees cannot be read. The
        # honest answer is NO CLAIM. Falling through to interval matching here
        # would produce exactly the weak inference §G.3 warns against: a
        # one-semitone tolerance over three intervals, asserted about a passage
        # whose relationship to the key is unknown. A chromatically altered
        # statement of a theme is a real thing and this analyzer does not claim
        # to find it.
        return None

    if motif.degrees and not degrees:
        return None

    want = motif.intervals
    if not want or len(intervals) != len(want):
        return None

    if intervals == want:
        return EXACT, 0, ["the interval sequence is identical: %s"
                          % list(want)]

    if all((a - b) % 12 == 0 for a, b in zip(intervals, want)):
        moved = [i for i, (a, b) in enumerate(zip(intervals, want)) if a != b]
        return (OCTAVE, None,
                ["every interval agrees modulo an octave",
                 "interval %s is displaced: %+d where the motif has %+d"
                 % (moved[0] + 1, intervals[moved[0]], want[moved[0]]),
                 "the sequence is otherwise the motif's own"])

    differing = [(i, intervals[i] - want[i])
                 for i in range(len(want)) if intervals[i] != want[i]]
    if differing and len(differing) <= MODAL_TOLERANCE and \
            all(abs(delta) == 1 for _i, delta in differing):
        return (MODAL, None,
                ["%d interval(s) differ by one semitone, at position(s) %s"
                 % (len(differing), ", ".join(str(i + 1)
                                              for i, _d in differing)),
                 "which is what a change of mode does to the third, sixth or "
                 "seventh",
                 "observed %s against the motif's %s"
                 % (list(intervals), list(want)),
                 "NOTE: this reading comes from intervals alone, because no "
                 "key was available to read degrees in. It is the weaker "
                 "claim."])

    if INVERTED in motif.transformations and \
            all(a == -b for a, b in zip(intervals, want)):
        return (INVERTED, None,
                ["every interval is the motif's own, negated",
                 "observed %s against the motif's %s"
                 % (list(intervals), list(want)),
                 "the motif explicitly permits inversion"])
    return None


def find(analysis, motif, *, channels=None, tonic=None, mode=None):
    """Every statement of one motif in a composition.

    A window of the motif's own length slides along each pitched voice. Rests
    are not crossed: a motif is a continuous gesture, and allowing a window to
    span a rest matched fragments of unrelated phrases.
    """
    motif.validate()
    out = []
    length = motif.length
    tonic = tonic or _tonic_of(analysis)
    mode = mode or _mode_of(analysis)
    for channel in (channels or analysis.pitched_channels):
        chan = analysis.channels.get(channel)
        if chan is None:
            continue
        notes = chan.pitched
        for start in range(0, max(0, len(notes) - length + 1)):
            window = notes[start:start + length]
            if not _contiguous(window):
                continue
            intervals = tuple(b.midi - a.midi
                              for a, b in zip(window, window[1:]))
            durations = tuple(n.duration_ticks for n in window)
            degrees = None
            if tonic:
                degrees = tuple(H.degree_of(n.midi % 12, tonic, mode)
                                for n in window)
            identified = _identify(motif, intervals, durations, degrees)
            if identified is None:
                continue
            transformation, transposition, evidence = identified
            if transformation not in motif.transformations and \
                    transformation != EXACT:
                continue
            if transposition is None:
                transposition = window[0].midi - _reference_first(motif,
                                                                  window)
            rhythm_similarity = None
            if motif.rhythm:
                mine = _proportions(durations)
                theirs = _proportions(tuple(motif.rhythm))
                rhythm_similarity = _similarity(mine, theirs)
                if rhythm_similarity == 1.0 and durations != tuple(
                        motif.rhythm):
                    scale = fractions.Fraction(durations[0], motif.rhythm[0])
                    transformation = (AUGMENTED if scale > 1 else DIMINISHED) \
                        if scale != 1 else transformation
                    evidence = evidence + [
                        "the durations are the motif's own scaled by %s, so "
                        "the proportions are preserved" % scale]
                    if transformation in (AUGMENTED, DIMINISHED) and \
                            transformation not in motif.transformations:
                        continue
                elif rhythm_similarity < 1.0:
                    evidence = evidence + [
                        "the rhythm agrees at %.0f%% of positions; the motif's "
                        "proportions are %s and this reads %s"
                        % (rhythm_similarity * 100,
                           [str(x) for x in theirs], [str(x) for x in mine])]
            similarity = _similarity(intervals, motif.intervals) \
                if transformation == EXACT else _transformed_similarity(
                    intervals, motif.intervals)
            by_degree = bool(motif.degrees and degrees
                             and all(d is not None for d in degrees))
            confidence, reasons = _confidence(transformation, similarity,
                                              rhythm_similarity, length,
                                              by_degree)
            out.append(Match(
                motif_id=motif.id, channel=channel, bar=window[0].bar,
                beat=float(window[0].beat), tick=window[0].tick,
                end_tick=window[-1].end_tick,
                transformation=transformation,
                interval_similarity=similarity,
                rhythm_similarity=rhythm_similarity,
                confidence=confidence,
                transposition=transposition,
                evidence=evidence + reasons + [
                    "the candidate runs %s to %s"
                    % (window[0].where(), window[-1].where()),
                    "pitches %s" % ", ".join(H.midi_name(n.midi)
                                             for n in window),
                    "contour %s, which is CONTEXT and not grounds for identity"
                    % contour_of(intervals),
                ],
                source_location=window[0].site.to_dict()))
    return _dedupe(out)


def _tonic_of(analysis):
    key = (analysis.key or "").strip()
    if not key:
        return None
    token = key.split()[0]
    try:
        H.pitch_class(token)
    except H.HarmonyError:
        return None
    return token


def _mode_of(analysis):
    key = (analysis.key or "").lower()
    return "minor" if "minor" in key else "major"


def _contiguous(window):
    """No rest inside the window: a motif is one gesture."""
    for a, b in zip(window, window[1:]):
        if b.tick > a.end_tick:
            return False
    return True


def _reference_first(motif, window):
    return window[0].midi


def _transformed_similarity(intervals, want):
    if not want:
        return 0.0
    return sum(1 for a, b in zip(intervals, want)
               if (a - b) % 12 == 0) / len(want)


def _confidence(transformation, similarity, rhythm_similarity, length,
                by_degree=False):
    """Three values with reasons. Never a probability (§G.3)."""
    reasons = ["identity rests on the scale degrees the motif declares"
               if by_degree else
               "identity rests on the directed interval sequence, not the "
               "contour: §G.3 states a contour alone is insufficient"]
    if by_degree:
        reasons.append("the contour played no part in the match")
    if transformation == EXACT and (rhythm_similarity in (None, 1.0)):
        return "high", reasons + ["the intervals are identical and the rhythm "
                                  "agrees" if rhythm_similarity == 1.0 else
                                  "the intervals are identical"]
    if transformation in (TRANSPOSED, OCTAVE, AUGMENTED, DIMINISHED):
        if rhythm_similarity in (None, 1.0):
            return "high", reasons + [
                "the transformation accounts for every interval"]
        return "medium", reasons + [
            "the transformation accounts for the intervals and the rhythm "
            "differs"]
    if transformation == MODAL:
        if by_degree:
            # The degrees matched exactly and only the mode differs. That is a
            # strong claim, not a weak one: it is what a major-to-minor
            # reinterpretation of a theme looks like, and it is the
            # relationship the Watermill arrangements are built on.
            return "high", reasons + [
                "every scale degree is the motif's own and only the mode "
                "differs, which is a reinterpretation of the theme rather "
                "than a resemblance to it"]
        return ("medium" if length >= MINIMUM_NOTES + 1 else "low"), reasons + [
            "this reading rests on intervals alone, with no key to read "
            "degrees in, and is correspondingly weaker",
            "the motif is %d notes long" % length]
    if transformation == INVERTED:
        return "medium", reasons + [
            "inversion was explicitly permitted by the motif definition"]
    return "low", reasons + ["the transformation is the least specific that "
                             "fits"]


def _dedupe(matches):
    """One match per starting position: keep the most specific explanation."""
    order = {t: i for i, t in enumerate(
        (EXACT, TRANSPOSED, OCTAVE, AUGMENTED, DIMINISHED, MODAL, INVERTED,
         INTERRUPTED, ORNAMENTED, FRAGMENT))}
    best = {}
    for match in matches:
        key = (match.channel, match.tick)
        current = best.get(key)
        if current is None or order.get(match.transformation, 99) < \
                order.get(current.transformation, 99):
            best[key] = match
    return sorted(best.values(), key=lambda m: (m.channel, m.tick))



# ------------------------------------------------- WP A: relaxed statements
# The three relaxations share one shape: find the motif's own scale degrees, in
# order, in a passage that is not a contiguous window of exactly its length,
# and refuse the match unless every difference is inside a bound the composer
# declared. They share one rule as well: NONE of them may reach high
# confidence. A relaxed match is a weaker claim than a statement by
# construction, and letting one be reported with the same force would make the
# distinction decorative.
#
# All three read SCALE DEGREES and require a key. Relaxing the window while
# matching on intervals with no key to anchor them is the exact inference §G.3
# forbids -- a tolerance applied to a passage whose relationship to the key is
# unknown -- so a composition with no declared key gets no relaxed matches at
# all rather than weak ones.
_CONFIDENCE_ORDER = ("low", "medium", "high")


def _cap(confidence, ceiling):
    """Lower a confidence to a ceiling. Never raises one."""
    if _CONFIDENCE_ORDER.index(confidence) <= _CONFIDENCE_ORDER.index(ceiling):
        return confidence
    return ceiling


def _degrees_of(notes, tonic, mode):
    """The scale degrees of these notes, or None if any is chromatic."""
    found = tuple(H.degree_of(n.midi % 12, tonic, mode) for n in notes)
    return None if any(d is None for d in found) else found


def _gaps_within(notes, limit_ticks):
    """Every silence between consecutive candidate notes is short enough."""
    return all(b.tick - a.end_tick <= limit_ticks
               for a, b in zip(notes, notes[1:]))


def _largest_gap(notes):
    return max([b.tick - a.end_tick for a, b in zip(notes, notes[1:])] or [0])


def _span_within(notes, motif, ratio):
    """The candidate may not sprawl beyond the motif's own written span."""
    own = sum(motif.rhythm) if motif.rhythm else 0
    if own <= 0:
        return True, None
    span = notes[-1].end_tick - notes[0].tick
    return span <= own * ratio, span


def find_relaxed(analysis, motif, *, channels=None, tonic=None, mode=None):
    """Statements the contiguous search cannot see, under declared bounds.

    Returns matches whose transformation is one of `RELAXED`. Each form is
    attempted only if the motif permits it by name.
    """
    motif.validate()
    out = []
    tonic = tonic or _tonic_of(analysis)
    mode = mode or _mode_of(analysis)
    if not motif.degrees or not tonic:
        return out
    _num, den = analysis.meter
    ticks_per_beat = (4 * analysis.ticks_per_quarter) // den
    limits = motif.constraints
    for channel in (channels or analysis.pitched_channels):
        chan = analysis.channels.get(channel)
        if chan is None:
            continue
        notes = chan.pitched
        context = (notes, motif, channel, tonic, mode, limits, ticks_per_beat)
        if INTERRUPTED in motif.transformations:
            out.extend(_find_interrupted(*context))
        if ORNAMENTED in motif.transformations:
            out.extend(_find_ornamented(*context))
        if FRAGMENT in motif.transformations:
            out.extend(_find_fragments(*context))
    # The cap is applied HERE as well as at each site, so that no future form
    # can reach high confidence by forgetting to cap itself.
    for match in out:
        match.confidence = _cap(match.confidence, "medium")
    return sorted(out, key=lambda m: (m.channel, m.tick))


def _find_interrupted(notes, motif, channel, tonic, mode, limits,
                      ticks_per_beat):
    """The WHOLE motif, in order, with silence inside it.

    MUS-001-03 is the case this exists for: its header states "FRAGMENTATION
    ACROSS SILENCE. Bars 13-14 split the four-note motif in half and put a bar
    of nothing inside it: Eb5 D5, silence, then C5 Ab4." Every note of the
    theme is there, in order, at its own degrees. Only the contiguity rule hid
    it, and a rule that hides a statement the composer documented is a defect
    in the rule.
    """
    out = []
    length = motif.length
    limit = int(limits.max_rest_beats * ticks_per_beat)
    for start in range(0, max(0, len(notes) - length + 1)):
        window = notes[start:start + length]
        if _contiguous(window):
            continue                     # `find` already reports these
        degrees = _degrees_of(window, tonic, mode)
        if degrees != tuple(motif.degrees):
            continue
        if not _gaps_within(window, limit):
            continue
        ok, span = _span_within(window, motif, limits.max_span_ratio)
        if not ok:
            continue
        gap = _largest_gap(window)
        intervals = tuple(b.midi - a.midi for a, b in zip(window, window[1:]))
        similarity = _similarity(intervals, motif.intervals) \
            if motif.intervals else 1.0
        out.append(Match(
            motif_id=motif.id, channel=channel, bar=window[0].bar,
            beat=float(window[0].beat), tick=window[0].tick,
            end_tick=window[-1].end_tick,
            transformation=INTERRUPTED,
            interval_similarity=similarity, rhythm_similarity=None,
            confidence="medium", transposition=None,
            evidence=[
                "every one of the motif's %d scale degrees is present, in "
                "order: %s" % (length, list(motif.degrees)),
                "pitches %s" % ", ".join(H.midi_name(n.midi) for n in window),
                "the statement is broken by silence: the largest gap is %.3g "
                "beat(s), and the motif declares up to %.3g"
                % (gap / ticks_per_beat, limits.max_rest_beats),
                ("the candidate spans %d ticks against the motif's own %d, "
                 "within the declared ratio of %.3g"
                 % (span, sum(motif.rhythm), limits.max_span_ratio))
                if span is not None else
                "the motif declares no rhythm, so no span bound applies",
                "a statement with silence inside it is a WEAKER claim than a "
                "contiguous one and is capped at medium confidence",
                "the candidate runs %s to %s" % (window[0].where(),
                                                 window[-1].where()),
            ],
            source_location=window[0].site.to_dict()))
    return out


def _find_ornamented(notes, motif, channel, tonic, mode, limits,
                     ticks_per_beat):
    """The motif's degrees in order, with bounded stepwise insertions.

    A window is accepted only when it BEGINS and ENDS on a motif note, carries
    every motif degree in order, and the notes between them each move by at
    most `ornament_max_step` semitones from the note before. That last bound is
    the whole of the argument: a note a step away from its neighbour is a
    passing or neighbouring note decorating the theme, while a note a fifth
    away is a different melody that happens to contain the theme's pitches.
    """
    out = []
    wanted = tuple(motif.degrees)
    longest = len(wanted) + len(wanted) * limits.max_inserted_per_gap
    limit = int(limits.max_rest_beats * ticks_per_beat)
    for start in range(len(notes)):
        for end in range(start + len(wanted) + 1,
                         min(len(notes), start + longest) + 1):
            window = notes[start:end]
            degrees = _degrees_of(window, tonic, mode)
            if degrees is None:
                continue
            picked = _match_with_insertions(window, degrees, wanted, limits)
            if picked is None:
                continue
            if not _gaps_within(window, limit):
                continue
            ok, span = _span_within(window, motif, limits.max_span_ratio)
            if not ok:
                continue
            added = sorted(set(range(len(window))) - set(picked))
            out.append(Match(
                motif_id=motif.id, channel=channel, bar=window[0].bar,
                beat=float(window[0].beat), tick=window[0].tick,
                end_tick=window[-1].end_tick,
                transformation=ORNAMENTED,
                interval_similarity=float(len(wanted)) / len(window),
                rhythm_similarity=None,
                confidence="medium" if len(added) <= 1 else "low",
                transposition=None,
                evidence=[
                    "the motif's scale degrees %s appear in order, carried by "
                    "%s" % (list(wanted),
                            ", ".join(H.midi_name(window[i].midi)
                                      for i in picked)),
                    "with %d note(s) inserted between them: %s"
                    % (len(added), ", ".join(H.midi_name(window[i].midi)
                                             for i in added)),
                    "each inserted note moves by at most %d semitone(s) from "
                    "the note before it, which is what makes it passing or "
                    "neighbouring rather than a melody of its own"
                    % limits.ornament_max_step,
                    "at most %d note(s) are inserted between two consecutive "
                    "motif notes, as the motif declares"
                    % limits.max_inserted_per_gap,
                    "the candidate begins and ends on a motif note",
                    "ORNAMENTED is a weaker claim than a plain statement and "
                    "is capped at medium confidence, or low above one "
                    "insertion",
                    "the candidate runs %s to %s" % (window[0].where(),
                                                     window[-1].where()),
                ],
                source_location=window[0].site.to_dict()))
            break                        # the shortest window at this start
    return out


def _match_with_insertions(window, degrees, wanted, limits):
    """Which indices of the window carry the motif, or None.

    Bounded and greedy: each motif degree is taken at the next note carrying
    it, no more than `max_inserted_per_gap` notes may fall between two motif
    notes, every inserted note must move stepwise from the note before it, and
    the window must begin and end on a motif note.
    """
    if degrees[0] != wanted[0] or degrees[-1] != wanted[-1]:
        return None
    picked, w, since = [], 0, 0
    for i, degree in enumerate(degrees):
        if w < len(wanted) and degree == wanted[w]:
            picked.append(i)
            w += 1
            since = 0
            continue
        if not picked:
            return None                  # an insertion before the motif began
        since += 1
        if since > limits.max_inserted_per_gap:
            return None
        step = abs(window[i].midi - window[i - 1].midi)
        if step == 0 or step > limits.ornament_max_step:
            return None
    if w != len(wanted) or picked[-1] != len(window) - 1:
        return None
    return picked


def _find_fragments(notes, motif, channel, tonic, mode, limits,
                    ticks_per_beat):
    """A declared partial quotation: part of the motif, and not the whole.

    This is the most dangerous of the three and carries the most restraint. A
    fragment is a SHORTER figure, and §G.3's warning -- that a four-note
    descending contour is insufficient -- bites harder the shorter the figure
    gets. So a fragment is offered only when the motif declares fragmentation,
    only at `min_fragment_notes` or longer, only when the motif is longer than
    that (a four-note motif cannot be "quoted in part" by four notes), only
    from a contiguous run, and only ever at LOW confidence.
    """
    out = []
    wanted = tuple(motif.degrees)
    floor = max(2, limits.min_fragment_notes)
    if len(wanted) <= floor:
        return out
    limit = int(limits.max_rest_beats * ticks_per_beat)
    for length in range(len(wanted) - 1, floor - 1, -1):
        pieces = [(offset, wanted[offset:offset + length])
                  for offset in range(0, len(wanted) - length + 1)]
        for start in range(0, max(0, len(notes) - length + 1)):
            window = notes[start:start + length]
            if not _contiguous(window):
                continue
            degrees = _degrees_of(window, tonic, mode)
            if degrees is None:
                continue
            found = next((p for p in pieces if p[1] == degrees), None)
            if found is None:
                continue
            offset, piece = found
            if not _gaps_within(window, limit):
                continue
            out.append(Match(
                motif_id=motif.id, channel=channel, bar=window[0].bar,
                beat=float(window[0].beat), tick=window[0].tick,
                end_tick=window[-1].end_tick,
                transformation=FRAGMENT,
                interval_similarity=float(length) / len(wanted),
                rhythm_similarity=None, confidence="low", transposition=None,
                evidence=[
                    "scale degrees %s are %d of the motif's %d, taken in "
                    "order from its position %d" % (list(piece), length,
                                                    len(wanted), offset + 1),
                    "pitches %s" % ", ".join(H.midi_name(n.midi)
                                             for n in window),
                    "the motif declares fragmentation; without that "
                    "declaration no partial quotation is offered at all",
                    "a PARTIAL QUOTATION is a smaller claim than a statement "
                    "and is reported at low confidence whatever else agrees",
                    "it is NOT evidence that the theme is stated here",
                    "the candidate runs %s to %s" % (window[0].where(),
                                                     window[-1].where()),
                ],
                source_location=window[0].site.to_dict()))
    return _dedupe(out)


def find_all(analysis, motif, *, channels=None, tonic=None, mode=None):
    """Contiguous statements, then relaxed ones that do not overlap them.

    A passage already explained as a statement is not also reported as a
    fragment of itself. One occurrence becoming three findings would teach the
    reader to stop counting, and the longer explanation is the better one.
    """
    whole = find(analysis, motif, channels=channels, tonic=tonic, mode=mode)
    covered = [(m.channel, m.tick, m.end_tick or m.tick + 1) for m in whole]
    out = list(whole)
    for match in find_relaxed(analysis, motif, channels=channels, tonic=tonic,
                              mode=mode):
        if any(ch == match.channel and lo <= match.tick < hi
               for ch, lo, hi in covered):
            continue
        out.append(match)
        if match.transformation == INTERRUPTED:
            # An interrupted statement explains its whole region, so a
            # fragment inside it must not be reported as a second sighting of
            # the same four notes.
            covered.append((match.channel, match.tick,
                            match.end_tick or match.tick + 1))
    return sorted(out, key=lambda m: (m.channel, m.tick))

# ------------------------------------------------------------- reporting
def findings_for(analysis, motif, matches, *, intent=None):
    """Report what was found, and what a declaration expected."""
    out = []
    if not matches:
        out.append(F.Finding(
            "MOTIF-ABSENT-001", F.INCONCLUSIVE,
            "no statement of motif %r was identified" % motif.id,
            category="motifs", confidence="medium",
            evidence=[
                "the motif's interval sequence is %s" % list(motif.intervals),
                "no window of %d contiguous notes in any pitched voice matches "
                "it under a permitted transformation" % motif.length,
                "permitted transformations: %s"
                % ", ".join(motif.transformations),
                "absence of a match is not proof the theme is absent: a "
                "statement whose silences, insertions or extent fall outside "
                "the bounds this motif declares would not be found, and nor "
                "would a chromatically altered one",
            ]))
        return out

    for match in matches:
        relaxed = match.transformation in RELAXED
        out.append(F.Finding(
            "MOTIF-MATCH-002" if relaxed else "MOTIF-MATCH-001", F.PASS,
            "motif %s appears as %s%s" % (
                motif.id, match.transformation,
                " (a relaxed match, not a contiguous statement)"
                if relaxed else ""),
            category="motifs", channel=match.channel, bar=match.bar,
            beat=match.beat, tick=match.tick, confidence=match.confidence,
            observed=match.transformation,
            evidence=match.evidence + ([
                "RELAXED MATCH. This was found by a search the motif's own "
                "declaration permitted, under the bounds it set, and it is "
                "reported BELOW the confidence a contiguous statement would "
                "carry. Read it as a candidate for the composer to confirm, "
                "not as a settled fact about the music.",
            ] if relaxed else []),
            source_location=match.source_location))
    return out
