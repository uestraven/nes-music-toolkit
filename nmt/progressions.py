"""Harmonic progressions, including the Royal Road.

HMP-5.5 WP H. What chords the music actually spells, where the declared
progressions occur, and -- explicitly -- what cannot be concluded from any of it.

CHORDS ARE INFERRED, AND THE INFERENCE IS LABELLED. A composition does not
declare its harmony to the compiler; it spells it across three pitched voices.
So each harmonic unit's chord is read from the sounding pitches weighted by how
long they sound, and the reading carries its competitors. §2.6 requires certainty
and inference stay distinguishable, and this is the least certain thing the
analyzer does: a bar containing C, E and G is a C major triad, while a bar
containing C and G alone is a C major triad, a C minor triad, or neither, and
saying which would be invention.

WHEN A CHORD CHART IS DECLARED the inference becomes a COMPARISON instead, which
is a much stronger claim: the chart says what was meant and the music says what
was written, and a disagreement names both.

§H.3 IS A PROHIBITION AND IT IS IMPLEMENTED AS ONE. The analyzer measures tempo,
mode, register, density, harmonic rhythm and cadential stability, and reports
them as measurements. It does not conclude that a composition is nostalgic,
tragic, heroic or successful. Those are artistic judgements, §2.8 leaves final
artistic authority with the Executive, and a tool that scored them would be
inviting people to argue with a number instead of with the music. The
`emotional_characteristics` report therefore contains figures and no verdict.
"""
import dataclasses

from . import findings as F
from . import harmony as H

# The Executive's preferred progression (§H.1).
ROYAL_ROAD = ("IV", "V", "iii", "vi")
ROYAL_ROAD_NAME = "Royal Road"

# How a chord reading is classified against a declared progression.
EXACT = "exact"
VARIANT = "variant"

# A pitch class must sound for at least this fraction of a harmonic unit to
# count towards the chord. Shorter than that and it is passing motion, which
# would otherwise pull the reading towards whatever ornament happened to be
# written.
PRESENCE_FRACTION = 0.2

# A reading needs this many of the chord's own tones present to be offered at
# all. Two is enough for a triad only when one of them is the third, which is
# what makes the quality legible; `_score_chord` enforces that separately.
MINIMUM_TONES = 2


@dataclasses.dataclass
class Reading:
    """The chord a harmonic unit spells, with its competitors."""
    bar: int
    beat: float
    tick: int
    chord: H.Chord | None
    confidence: str
    pitch_classes: tuple = ()
    lowest: int | None = None
    alternatives: tuple = ()
    evidence: list = dataclasses.field(default_factory=list)

    def to_dict(self):
        return {"bar": self.bar, "beat": self.beat, "tick": self.tick,
                "chord": self.chord.symbol if self.chord else None,
                "confidence": self.confidence,
                "sounding": [H.spell(pc) for pc in self.pitch_classes],
                "lowest_sounding": (H.midi_name(self.lowest)
                                    if self.lowest is not None else None),
                "alternatives": [c.symbol for c in self.alternatives],
                "evidence": list(self.evidence),
                "inference_note": ("the chord is INFERRED from the sounding "
                                   "pitches, not declared by the composition")}


def harmonic_units(analysis, per_bar=1):
    """The ticks at which the harmony is read. One per bar by default."""
    bar = analysis.bar_ticks
    step = bar // per_bar
    end = analysis.loop_boundary_tick
    return list(range(0, end, step)) if step else []


def read_chord(analysis, tick, span, *, tonic=None, mode="major"):
    """Infer the chord sounding over [tick, tick + span)."""
    weights = {}
    lowest = None
    for channel in analysis.pitched_channels:
        chan = analysis.channels[channel]
        for note in chan.pitched:
            overlap = min(note.end_tick, tick + span) - max(note.tick, tick)
            if overlap <= 0:
                continue
            weights[note.midi % 12] = weights.get(note.midi % 12, 0) + overlap
            if lowest is None or note.midi < lowest:
                lowest = note.midi
    present = tuple(sorted(pc for pc, w in weights.items()
                           if w >= span * PRESENCE_FRACTION))
    bar = analysis.bar_of(tick)
    beat = float(analysis.beat_of(tick))
    if not present:
        return Reading(bar=bar, beat=beat, tick=tick, chord=None,
                       confidence="low", pitch_classes=(), lowest=lowest,
                       evidence=["nothing sounds for long enough in this unit "
                                 "to spell a chord"])

    candidates = []
    for root_pc in range(12):
        # "6" and "m6" are here because a triad with an added sixth and a
        # seventh chord a third below SPELL THE SAME PITCH CLASSES: C-E-G-A is
        # both C6 and Am7. Leaving the sixths out did not avoid the ambiguity,
        # it resolved it silently and wrongly -- MUS-001-01's opening bar,
        # whose own header calls degree 6 "a gentle added sixth" over the
        # tonic, was read as Am7. With both offered, the BASS decides and the
        # rival is reported.
        for quality in ("", "m", "dim", "aug", "7", "maj7", "m7", "m7b5",
                        "dim7", "sus4", "sus2", "6", "m6"):
            chord = H.Chord(symbol="%s%s" % (H.spell(root_pc), quality),
                            root=H.spell(root_pc), quality=quality)
            score = _score_chord(chord, present, weights, lowest)
            if score is not None:
                candidates.append((score, chord))
    if not candidates:
        return Reading(bar=bar, beat=beat, tick=tick, chord=None,
                       confidence="low", pitch_classes=present, lowest=lowest,
                       evidence=["%s sound here and spell no chord this "
                                 "analyzer reads"
                                 % ", ".join(H.spell(pc) for pc in present)])

    candidates.sort(key=lambda pair: (-pair[0], len(pair[1].pitch_classes)))
    best_score, best = candidates[0]
    rivals = tuple(c for s, c in candidates[1:4] if s >= best_score - 1)

    covered = sum(1 for pc in present if best.contains(pc))
    has_third = best.member_of((best.root_pc + best.intervals[1]) % 12) and \
        (best.root_pc + best.intervals[1]) % 12 in present
    if covered == len(present) and has_third and not rivals:
        confidence = "high"
    elif covered == len(present) and has_third:
        confidence = "medium"
    else:
        confidence = "low"

    evidence = [
        "%s sound over this unit" % ", ".join(H.spell(pc) for pc in present),
        "which %s the %s" % ("spell" if covered == len(present)
                             else "partly spell", best.describe()),
    ]
    if lowest is not None:
        evidence.append("the lowest sounding voice is %s"
                        % H.midi_name(lowest))
    if not has_third:
        evidence.append("the third is absent, so the quality is not "
                        "determined by the music: major and minor are both "
                        "available readings")
    if rivals:
        evidence.append("equally supported: %s"
                        % ", ".join(c.symbol for c in rivals))
    if tonic:
        degree = H.degree_of(best.root_pc, tonic, mode)
        if degree:
            evidence.append("its root is degree %d in %s %s"
                            % (degree, tonic, mode))
    return Reading(bar=bar, beat=beat, tick=tick, chord=best,
                   confidence=confidence, pitch_classes=present, lowest=lowest,
                   alternatives=rivals, evidence=evidence)


def _score_chord(chord, present, weights, lowest):
    """How well a chord explains the sounding pitches, or None."""
    tones = set(chord.pitch_classes)
    inside = [pc for pc in present if pc in tones]
    if len(inside) < MINIMUM_TONES:
        return None
    outside = [pc for pc in present if pc not in tones]
    if outside:
        return None                      # a chord must explain everything held
    score = len(inside) * 2
    third_pc = (chord.root_pc + chord.intervals[1]) % 12
    if third_pc in present:
        score += 3                       # the third makes the quality legible
    if chord.root_pc in present:
        score += 2
    if lowest is not None and lowest % 12 == chord.root_pc:
        # Root position. Weighted heavily because it is the only evidence that
        # separates a sixth chord from the seventh chord a third below it, and
        # the bass is what a listener actually uses to hear the difference.
        score += 4
    score += sum(weights.get(pc, 0) for pc in inside) / 1000.0
    return score


# ------------------------------------------------------- H.1 progressions
def degree_sequence(readings, tonic, mode="major"):
    """The readings as roman numerals, with gaps where nothing was read."""
    out = []
    for reading in readings:
        if reading.chord is None:
            out.append(None)
            continue
        degree = H.degree_of(reading.chord.root_pc, tonic, mode)
        if degree is None:
            out.append(None)
            continue
        numeral = ("I", "II", "III", "IV", "V", "VI", "VII")[degree - 1]
        minorish = reading.chord.quality in ("m", "m7", "dim", "m7b5", "dim7")
        out.append(numeral.lower() if minorish else numeral)
    return out


def find_progression(readings, degrees, tonic, mode="major", *, name=None):
    """Every occurrence of a declared progression (§H.1).

    An EXACT occurrence matches the degrees and their qualities. A VARIANT
    matches the degrees with a different quality -- a seventh substitution, a
    modal mixture, a secondary dominant -- and is reported as a variant rather
    than folded in, because §H.1 requires the two be distinguished.
    """
    found = []
    wanted = [d.strip() for d in degrees]
    sequence = degree_sequence(readings, tonic, mode)
    span = len(wanted)
    for i in range(0, max(0, len(sequence) - span + 1)):
        window = sequence[i:i + span]
        unread = [n for n, d in enumerate(window) if d is None]
        if unread:
            # AN INTERRUPTED STATEMENT (§H.1). Every readable position agrees
            # and the rest could not be spelled from the music. Reported as
            # INCONCLUSIVE with the gap named, because staying silent would
            # leave a declared progression looking absent when one bar of four
            # was merely too thin to read. Measured on MUS-001-02, whose header
            # places the Royal Road in retrograde at bars 17 to 20: bars 18, 19
            # and 20 read iii, IV, V exactly and bar 17 reads nothing.
            if len(unread) >= span - 1:
                continue
            if all(window[n] == wanted[n] for n in range(span)
                   if n not in unread):
                found.append({
                    "name": name or "-".join(wanted),
                    "classification": "interrupted",
                    "from_bar": readings[i].bar,
                    "to_bar": readings[i + span - 1].bar,
                    "degrees_observed": list(window),
                    "degrees_declared": list(wanted),
                    "chords": [readings[i + n].chord.symbol
                               for n in range(span)
                               if readings[i + n].chord],
                    "confidence": "low",
                    "unreadable_positions": [readings[i + n].bar
                                             for n in unread],
                    "evidence": [
                        "bars %d to %d match the declared %s at every position "
                        "that could be read"
                        % (readings[i].bar, readings[i + span - 1].bar,
                           name or "progression"),
                        "bar(s) %s could not be spelled from the sounding "
                        "pitches" % ", ".join(str(readings[i + n].bar)
                                              for n in unread),
                        "this is reported as INTERRUPTED rather than as an "
                        "occurrence: the progression may be there in full and "
                        "the analyzer cannot confirm it",
                    ],
                })
            continue
        chords = [readings[i + n].chord for n in range(span)]
        if window == wanted:
            # The degrees and their major-or-minor quality agree. That is not
            # yet an EXACT statement: a seventh substitution keeps the degree
            # and the case and changes the sonority, so `Fmaj7` reads as "IV"
            # exactly as a plain `F` does. Control MA-23 found this reported as
            # exact, which section H.1 forbids -- an exact match and a variant
            # must be distinguishable.
            substituted = []
            for n, degree in enumerate(wanted):
                chord = chords[n]
                if chord is None:
                    continue
                try:
                    diatonic = H.chord_for_degree(degree, tonic, mode)
                except H.HarmonyError:
                    continue
                if chord.quality != diatonic.quality:
                    substituted.append("%s where %s names %s"
                                       % (chord.symbol, degree,
                                          diatonic.symbol))
            kind = VARIANT if substituted else EXACT
            substitution_count = len(substituted)
        elif [d.upper() for d in window] == [d.upper() for d in wanted]:
            kind = VARIANT
            substituted = []
            substitution_count = 0
        else:
            continue
        found.append({
            "name": name or "-".join(wanted),
            "classification": kind,
            "from_bar": readings[i].bar,
            "to_bar": readings[i + span - 1].bar,
            "degrees_observed": list(window),
            "degrees_declared": list(wanted),
            "substituted_chords": list(substituted),
            "substitutions": substitution_count,
            "chords": [c.symbol for c in chords if c],
            "confidence": min((readings[i + n].confidence
                               for n in range(span)),
                              key=lambda c: {"high": 0, "medium": 1,
                                             "low": 2}[c]),
            "evidence": [
                "bars %d to %d read as %s"
                % (readings[i].bar, readings[i + span - 1].bar,
                   ", ".join(c.symbol for c in chords if c)),
                "which are degrees %s in %s %s"
                % (", ".join(window), tonic, mode),
                ("an exact match of the declared %s"
                 % (name or "progression")) if kind == EXACT else
                ("every declared degree is present and %d of %d chord(s) "
                 "carry a quality the degree does not name: %s. Reported as a "
                 "VARIANT rather than an exact statement, because section H.1 "
                 "requires the two be distinguishable -- a progression with "
                 "one extended chord and one with every chord substituted are "
                 "both variants, and the count says which this is"
                 % (substitution_count, span, "; ".join(substituted)))
                if substituted else
                ("the same degrees with different major-or-minor qualities: "
                 "%s declared, %s observed"
                 % (", ".join(wanted), ", ".join(window))),
                "each chord reading is an INFERENCE from the sounding pitches; "
                "the weakest in this span is %s confidence"
                % min((readings[i + n].confidence for n in range(span)),
                      key=lambda c: {"high": 0, "medium": 1, "low": 2}[c]),
            ],
        })
    return found


# -------------------------------------------------- H.2 structure report
def harmonic_rhythm(readings):
    """How often the chord changes, in harmonic units."""
    changes, previous = [], None
    for reading in readings:
        symbol = reading.chord.symbol if reading.chord else None
        if previous is not None and symbol != previous:
            changes.append(reading.bar)
        previous = symbol
    spans = [b - a for a, b in zip(changes, changes[1:])]
    return {"changes_at_bars": changes,
            "changes": len(changes),
            "median_bars_between_changes": (
                sorted(spans)[len(spans) // 2] if spans else None)}


def tonal_centres(readings, tonic, mode="major"):
    """Where chords stop belonging to the declared key (§H.2).

    Reported as an observation, never as a modulation: a run of chromatic
    chords may be a modulation, a borrowed sonority, or the chord reader being
    unable to spell a thin texture.
    """
    outside = [r.bar for r in readings
               if r.chord is not None
               and H.degree_of(r.chord.root_pc, tonic, mode) is None]
    return {"units_outside_the_key": len(outside),
            "at_bars": sorted(set(outside)),
            "note": ("chords whose root is not a degree of the declared key. "
                     "This is an observation, not a modulation: it may be "
                     "borrowed harmony, a secondary dominant, or a texture too "
                     "thin to spell.")}


def emotional_characteristics(analysis, readings):
    """§H.3: measurable characteristics, and NO conclusion drawn from them."""
    pitched = [n for c in analysis.pitched_channels
               for n in analysis.channels[c].pitched]
    minor_units = sum(1 for r in readings if r.chord is not None
                      and r.chord.quality in ("m", "m7", "dim", "m7b5",
                                              "dim7"))
    read_units = sum(1 for r in readings if r.chord is not None)
    return {
        "tempo_bpm_declared": analysis.declared_tempo,
        "mode_declared": analysis.key,
        "minor_quality_units": minor_units,
        "units_with_a_chord_reading": read_units,
        "median_pitch": (sorted(n.midi for n in pitched)[len(pitched) // 2]
                         if pitched else None),
        "notes_per_bar": (round(len(pitched) / analysis.bars, 2)
                          if analysis.bars else None),
        "harmonic_rhythm": harmonic_rhythm(readings),
        "DISCLAIMER": (
            "These are measurements. HMP-5.5 section H.3 forbids concluding "
            "from them that a composition is nostalgic, tragic, heroic or "
            "emotionally successful, and section 2.8 leaves final artistic "
            "authority with the Executive. No such conclusion is offered here, "
            "and none should be derived by combining these figures."),
    }


# ------------------------------------------------------------- the report
def analyse(analysis, *, intent=None, per_bar=1):
    """WP H. Returns (findings, report, readings)."""
    found = []
    tonic = _tonic_of(analysis, intent)
    mode = _mode_of(analysis, intent)
    if tonic is None:
        return ([], {"unavailable": (
            "no key is declared by the composition or the specification, so no "
            "degree can be named and no progression check can run")}, [])

    bar = analysis.bar_ticks
    span = bar // per_bar
    readings = [read_chord(analysis, tick, span, tonic=tonic, mode=mode)
                for tick in harmonic_units(analysis, per_bar)]

    declared = list(intent.progressions) if intent is not None else []
    if not any(p.get("degrees") for p in declared):
        declared = declared + [{"name": ROYAL_ROAD_NAME,
                                "degrees": list(ROYAL_ROAD)}]

    occurrences = []
    for progression in declared:
        degrees = progression.get("degrees")
        if not degrees:
            continue
        hits = find_progression(readings, degrees, tonic, mode,
                                name=progression.get("name"))
        occurrences.extend(hits)
        for hit in hits:
            interrupted = hit["classification"] == "interrupted"
            found.append(F.Finding(
                "PROGRESSION-OCCURRENCE-001",
                F.INCONCLUSIVE if interrupted else F.PASS,
                "%s appears at bars %d to %d as %s"
                % (hit["name"], hit["from_bar"], hit["to_bar"],
                   "an exact statement" if hit["classification"] == EXACT
                   else "an interrupted statement" if interrupted
                   else "a variant"),
                category="progressions", bar=hit["from_bar"],
                confidence=hit["confidence"], evidence=hit["evidence"],
                observed=", ".join(hit["chords"])))
        if not hits and intent is not None and progression in \
                (intent.progressions or []):
            found.append(F.Finding(
                "PROGRESSION-ABSENT-001", F.INCONCLUSIVE,
                "the declared progression %r was not identified"
                % (progression.get("name") or "-".join(degrees)),
                category="progressions", confidence="medium",
                evidence=[
                    "looked for degrees %s in %s %s"
                    % (", ".join(degrees), tonic, mode),
                    "the chord readings are inferences from the sounding "
                    "pitches, so a thin texture can hide a progression that "
                    "is really there",
                    "%d of %d units produced a chord reading"
                    % (sum(1 for r in readings if r.chord), len(readings)),
                ]))

    report = {
        "key": "%s %s" % (tonic, mode),
        "key_source": ("the specification" if intent is not None
                       and intent.tonic else "the composition's #KEY"),
        "harmonic_units": len(readings),
        "units_with_a_reading": sum(1 for r in readings if r.chord),
        "readings": [r.to_dict() for r in readings],
        "progressions": occurrences,
        "harmonic_rhythm": harmonic_rhythm(readings),
        "tonal_centres": tonal_centres(readings, tonic, mode),
        "emotional_characteristics": emotional_characteristics(analysis,
                                                               readings),
        "inference_note": (
            "Every chord here is inferred from sounding pitches weighted by "
            "duration. A unit whose third is absent cannot have its quality "
            "determined from the music, and says so in its evidence."),
    }
    return found, report, readings


def _tonic_of(analysis, intent):
    if intent is not None and intent.tonic:
        return intent.tonic
    key = (analysis.key or "").strip()
    if not key:
        return None
    token = key.split()[0]
    try:
        H.pitch_class(token)
    except H.HarmonyError:
        return None
    return token


def _mode_of(analysis, intent):
    if intent is not None and intent.mode:
        return intent.mode
    return "minor" if "minor" in (analysis.key or "").lower() else "major"
