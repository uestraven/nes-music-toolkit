"""Chords, and what a sounding note is doing against one.

HMP-5.5 WP B. Two jobs, kept apart on purpose:

  * READ A CHORD SYMBOL into spelled pitches. `F/C` is an F major triad with C
    in the bass; `Bm7b5` is a half-diminished seventh. Spelling is preserved,
    because F# and Gb are the same key on a piano and different things in a
    key -- §B.1 requires spelling kept where it carries functional meaning.
  * SAY WHAT A NOTE IS DOING against the harmony sounding at that moment: a
    chord tone, or one of the several well-named ways a note can be outside the
    chord and still be correct.

THE SECOND JOB IS THE WHOLE POINT. §B.3 is explicit: a B natural over F major
in C major must NOT automatically become a prohibited-harmony error. It is the
most ordinary passing tone in tonal music. An analyzer that flags it will be
switched off within a day, and rightly.

So every non-chord tone is classified by the evidence that distinguishes the
kinds -- how it was approached, how it was left, how long it lasts, where it
sits in the bar, what else is sounding -- and when the evidence supports more
than one reading, ALL the readings are reported with the evidence for each.
`UNEXPLAINED` is reserved for a note that none of the patterns fit, which is
the only case a composer should have to look at.

WHAT THIS MODULE WILL NOT DO. It does not decide whether music is good, and it
does not resolve an ambiguity by picking a favourite. §2.6 requires certainty
and inference to stay distinguishable: a chord tone is a fact about pitch
classes, a passing tone is an interpretation of context, and they are not
reported as the same kind of claim.
"""
import dataclasses
import re

# Spelled pitch classes. The index is the semitone; the names are what a
# musician would write. Both spellings are kept so a chord can be spelled the
# way its function requires.
SHARP_NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
FLAT_NAMES = ("C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B")

LETTER_SEMITONE = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
ACCIDENTAL_SHIFT = {"": 0, "#": 1, "##": 2, "b": -1, "bb": -2}

# Chord qualities, as intervals in semitones from the root. §B.1's minimum set,
# plus the suspensions and added tones it names.
QUALITIES = {
    "":        (0, 4, 7),            # major triad
    "m":       (0, 3, 7),            # minor triad
    "dim":     (0, 3, 6),
    "aug":     (0, 4, 8),
    "sus2":    (0, 2, 7),
    "sus4":    (0, 5, 7),
    "7":       (0, 4, 7, 10),        # dominant seventh
    "maj7":    (0, 4, 7, 11),
    "m7":      (0, 3, 7, 10),
    "m7b5":    (0, 3, 6, 10),        # half-diminished
    "dim7":    (0, 3, 6, 9),
    "mmaj7":   (0, 3, 7, 11),
    "6":       (0, 4, 7, 9),
    "m6":      (0, 3, 7, 9),
    "7sus4":   (0, 5, 7, 10),
    "add9":    (0, 4, 7, 14),
    "madd9":   (0, 3, 7, 14),
}

# How each quality is spoken about in a finding.
QUALITY_NAMES = {
    "": "major triad", "m": "minor triad", "dim": "diminished triad",
    "aug": "augmented triad", "sus2": "suspended second",
    "sus4": "suspended fourth", "7": "dominant seventh",
    "maj7": "major seventh", "m7": "minor seventh",
    "m7b5": "half-diminished seventh", "dim7": "diminished seventh",
    "mmaj7": "minor-major seventh", "6": "added sixth",
    "m6": "minor added sixth", "7sus4": "dominant seventh with suspended fourth",
    "add9": "added ninth", "madd9": "minor added ninth",
}

# Which chord member each interval is, for naming.
MEMBER_BY_INTERVAL = {
    0: "root", 2: "ninth", 3: "third", 4: "third", 5: "fourth", 6: "fifth",
    7: "fifth", 8: "fifth", 9: "sixth", 10: "seventh", 11: "seventh",
    14: "ninth",
}

# Non-chord-tone classifications, from §B.2.
ROOT = "root"
THIRD = "third"
FIFTH = "fifth"
SEVENTH = "seventh"
ADDED = "added tone"
PASSING = "passing tone"
NEIGHBOR = "neighbor tone"
SUSPENSION = "suspension"
ANTICIPATION = "anticipation"
APPOGGIATURA = "appoggiatura"
PEDAL = "pedal tone"
UNEXPLAINED = "unexplained non-chord tone"

CHORD_MEMBERS = (ROOT, THIRD, FIFTH, SEVENTH, ADDED)

_SYMBOL = re.compile(
    r"^(?P<root>[A-G](?:#|##|b|bb)?)"
    r"(?P<quality>[^/]*)"
    r"(?:/(?P<bass>[A-G](?:#|##|b|bb)?))?$")


class HarmonyError(Exception):
    pass


def pitch_class(name):
    """Semitone of a spelled note name, 0..11."""
    m = re.match(r"^([A-G])(#|##|b|bb)?$", name or "")
    if not m:
        raise HarmonyError(
            "%r is not a note name. Use a letter A-G with an optional "
            "accidental, such as C, F# or Bb." % (name,))
    letter, acc = m.group(1), m.group(2) or ""
    return (LETTER_SEMITONE[letter] + ACCIDENTAL_SHIFT[acc]) % 12


def spell(pc, prefer_flats=False):
    return (FLAT_NAMES if prefer_flats else SHARP_NAMES)[pc % 12]


def midi_name(midi, prefer_flats=False):
    return "%s%d" % (spell(midi % 12, prefer_flats), midi // 12 - 1)


@dataclasses.dataclass(frozen=True)
class Chord:
    """A chord symbol, read.

    `pitch_classes` is ordered root-first so a member can be named by its
    position. `bass_pc` is the DECLARED bass -- what a slash chord asks for --
    which is a different thing from the lowest note actually sounding. §B.4
    turns on keeping those apart.
    """
    symbol: str
    root: str
    quality: str
    bass: str | None = None

    @property
    def root_pc(self):
        return pitch_class(self.root)

    @property
    def intervals(self):
        return QUALITIES[self.quality]

    @property
    def pitch_classes(self):
        return tuple((self.root_pc + i) % 12 for i in self.intervals)

    @property
    def bass_pc(self):
        return pitch_class(self.bass) if self.bass else self.root_pc

    @property
    def prefers_flats(self):
        return "b" in self.root or self.quality in ("m", "dim", "m7", "m7b5")

    @property
    def is_inverted(self):
        return self.bass is not None and self.bass_pc != self.root_pc

    @property
    def quality_name(self):
        return QUALITY_NAMES.get(self.quality, self.quality)

    def member_of(self, pc):
        """Which chord member a pitch class is, or None."""
        for interval in self.intervals:
            if (self.root_pc + interval) % 12 == pc % 12:
                if interval == 0:
                    return ROOT
                name = MEMBER_BY_INTERVAL.get(interval)
                if name == "third":
                    return THIRD
                if name in ("fifth", "fourth"):
                    return FIFTH
                if name == "seventh":
                    return SEVENTH
                return ADDED
        return None

    def contains(self, pc):
        return pc % 12 in self.pitch_classes

    def describe(self):
        text = "%s %s" % (self.root, self.quality_name)
        if self.is_inverted:
            text += " with %s in the bass" % self.bass
        return text

    def spelled(self):
        flats = self.prefers_flats
        return [spell(pc, flats) for pc in self.pitch_classes]

    def to_dict(self):
        return {"symbol": self.symbol, "root": self.root,
                "quality": self.quality, "bass": self.bass,
                "pitch_classes": list(self.pitch_classes),
                "spelled": self.spelled(),
                "inverted": self.is_inverted,
                "description": self.describe()}


def parse_chord(symbol):
    """Read a chord symbol. Raises with a usable message if it cannot."""
    if not isinstance(symbol, str) or not symbol.strip():
        raise HarmonyError("an empty chord symbol")
    text = symbol.strip()
    m = _SYMBOL.match(text)
    if not m:
        raise HarmonyError(
            "%r is not a chord symbol this analyzer reads. Expected a root, an "
            "optional quality and an optional slash bass, such as C, Am, G7, "
            "Bm7b5 or F/C." % symbol)
    root = m.group("root")
    quality = _normalise_quality(m.group("quality"), symbol)
    bass = m.group("bass")
    pitch_class(root)
    if bass:
        pitch_class(bass)
    return Chord(symbol=text, root=root, quality=quality, bass=bass)


def _normalise_quality(raw, symbol):
    """Map the spellings composers actually write onto the quality table."""
    q = (raw or "").strip()
    aliases = {
        "": "", "M": "", "maj": "", "major": "",
        "m": "m", "min": "m", "minor": "m", "-": "m",
        "dim": "dim", "o": "dim", "°": "dim",
        "aug": "aug", "+": "aug",
        "sus": "sus4", "sus2": "sus2", "sus4": "sus4",
        "7": "7", "dom7": "7",
        "maj7": "maj7", "M7": "maj7", "Maj7": "maj7", "major7": "maj7",
        "m7": "m7", "min7": "m7", "-7": "m7",
        "m7b5": "m7b5", "min7b5": "m7b5", "ø": "m7b5", "ø7": "m7b5",
        "half-dim": "m7b5",
        "dim7": "dim7", "o7": "dim7", "°7": "dim7",
        "mmaj7": "mmaj7", "mM7": "mmaj7",
        "6": "6", "m6": "m6", "min6": "m6",
        "7sus4": "7sus4", "7sus": "7sus4",
        "add9": "add9", "madd9": "madd9", "m(add9)": "madd9",
        "add2": "add9",
    }
    if q in aliases:
        return aliases[q]
    raise HarmonyError(
        "%r contains a chord quality this analyzer does not read (%r). "
        "Supported qualities: %s. An added-tone chord must be declared "
        "explicitly." % (symbol, q, ", ".join(sorted(
            k for k in QUALITIES if k))))


# ------------------------------------------------------- degree arithmetic
ROMAN = {"I": 0, "II": 1, "III": 2, "IV": 3, "V": 4, "VI": 5, "VII": 6}
MAJOR_STEPS = (0, 2, 4, 5, 7, 9, 11)
MINOR_STEPS = (0, 2, 3, 5, 7, 8, 10)
MAJOR_QUALITIES = ("", "m", "m", "", "", "m", "dim")
MINOR_QUALITIES = ("m", "dim", "", "m", "m", "", "")


def chord_for_degree(degree, tonic, mode="major"):
    """The chord a roman numeral names in a key.

    Case carries meaning: `IV` is major, `iii` is minor, `vii` with a `o` is
    diminished. An explicit quality suffix overrides the diatonic default,
    which is how a secondary dominant is written.
    """
    m = re.match(r"^([b#]?)([ivIV]+)(.*)$", degree.strip())
    if not m:
        raise HarmonyError(
            "%r is not a roman numeral. Use I, ii, III, iv, V, vi or vii, with "
            "an optional accidental such as bVII." % degree)
    accidental, numeral, suffix = m.groups()
    index = ROMAN.get(numeral.upper())
    if index is None:
        raise HarmonyError("%r is not a roman numeral this analyzer reads"
                           % degree)
    steps = MAJOR_STEPS if mode == "major" else MINOR_STEPS
    defaults = MAJOR_QUALITIES if mode == "major" else MINOR_QUALITIES
    shift = {"": 0, "#": 1, "b": -1}[accidental]
    root_pc = (pitch_class(tonic) + steps[index] + shift) % 12
    quality = defaults[index]
    if suffix:
        quality = _normalise_quality(_suffix_to_quality(suffix, numeral),
                                     degree)
    elif numeral.isupper():
        quality = "" if defaults[index] == "m" else defaults[index]
    elif numeral.islower() and defaults[index] == "":
        quality = "m"
    flats = mode != "major" or shift < 0
    return Chord(symbol=degree.strip(), root=spell(root_pc, flats),
                 quality=quality)


def _suffix_to_quality(suffix, numeral):
    s = suffix.strip()
    if s in ("o", "°", "dim"):
        return "dim"
    if s in ("o7", "°7", "dim7"):
        return "dim7"
    if s in ("ø", "ø7", "m7b5"):
        return "m7b5"
    if s == "7" and numeral.islower():
        return "m7"
    return s


def degree_of(pc, tonic, mode="major"):
    """Which scale degree a pitch class is, as 1..7, or None if chromatic."""
    steps = MAJOR_STEPS if mode == "major" else MINOR_STEPS
    offset = (pc - pitch_class(tonic)) % 12
    if offset in steps:
        return steps.index(offset) + 1
    return None


# ------------------------------------------------- non-chord-tone reading
@dataclasses.dataclass
class Reading:
    """One interpretation of what a note is doing, with its evidence."""
    classification: str
    confidence: str                     # high | medium | low
    evidence: list = dataclasses.field(default_factory=list)

    def to_dict(self):
        return {"classification": self.classification,
                "confidence": self.confidence, "evidence": list(self.evidence)}


def classify(midi, chord, *, previous=None, following=None, beat=None,
             duration_ticks=None, ticks_per_beat=48, lowest_sounding=None,
             next_chord=None, held_from_previous_chord=False,
             previous_chord=None):
    """What is this note doing against this chord?

    Returns a list of `Reading`, best-supported first. More than one reading
    means the evidence genuinely supports more than one, which §B.3 requires be
    reported rather than resolved by preference.

    `previous` and `following` are the adjacent MIDI pitches in the same voice,
    or None at a boundary. Everything else is optional context; a reading that
    needed context it did not get says so in its evidence rather than guessing.
    """
    pc = midi % 12
    member = chord.member_of(pc)
    if member:
        evidence = ["%s is the %s of %s" % (midi_name(midi,
                                                      chord.prefers_flats),
                                            member, chord.symbol)]
        if lowest_sounding is not None and midi == lowest_sounding:
            evidence.append("and is the lowest sounding voice")
        return [Reading(member, "high", evidence)]

    readings = []
    name = midi_name(midi, chord.prefers_flats)
    strong_beat = beat is not None and float(beat) == int(float(beat))
    short = (duration_ticks is not None
             and duration_ticks <= ticks_per_beat // 2)
    step_in = previous is not None and 1 <= abs(midi - previous) <= 2
    step_out = following is not None and 1 <= abs(midi - following) <= 2
    leap_in = previous is not None and abs(midi - previous) > 2
    same_direction = (previous is not None and following is not None
                      and (midi - previous) * (following - midi) > 0)

    base = "%s is not a member of %s (%s)" % (
        name, chord.symbol, ", ".join(chord.spelled()))

    # Suspension: it was a chord tone in the previous harmony, is held or
    # repeated into this one, and resolves down by step.
    if held_from_previous_chord and previous_chord is not None \
            and previous_chord.contains(pc):
        ev = [base, "it was the %s of the preceding %s and is held into this "
                    "chord" % (previous_chord.member_of(pc),
                               previous_chord.symbol)]
        if following is not None and 1 <= midi - following <= 2:
            ev.append("and resolves down by step to %s"
                      % midi_name(following, chord.prefers_flats))
            readings.append(Reading(SUSPENSION, "high", ev))
        else:
            ev.append("but no downward step follows it here")
            readings.append(Reading(SUSPENSION, "medium", ev))

    # Passing tone: stepwise in, stepwise out, same direction.
    if step_in and step_out and same_direction:
        conf = "high" if (short or not strong_beat) else "medium"
        ev = [base,
              "approached by step from %s and left by step to %s in the same "
              "direction" % (midi_name(previous, chord.prefers_flats),
                             midi_name(following, chord.prefers_flats))]
        if short:
            ev.append("and is shorter than a beat")
        if strong_beat:
            ev.append("but it falls on a strong beat, which an accented "
                      "passing tone also does")
        readings.append(Reading(PASSING, conf, ev))

    # Neighbor tone: step away and step back to the same pitch.
    if step_in and following is not None and following == previous \
            and 1 <= abs(midi - previous) <= 2:
        readings.append(Reading(NEIGHBOR, "high", [
            base,
            "it steps away from %s and returns to it"
            % midi_name(previous, chord.prefers_flats)]))

    # Anticipation: it belongs to the NEXT chord and sits at the end of this one.
    if next_chord is not None and next_chord.contains(pc):
        ev = [base, "but it is the %s of the following %s"
              % (next_chord.member_of(pc), next_chord.symbol)]
        conf = "high" if short and not strong_beat else "medium"
        readings.append(Reading(ANTICIPATION, conf, ev))

    # Appoggiatura: leapt into, resolved by step.
    if leap_in and step_out:
        ev = [base,
              "approached by leap from %s and resolved by step to %s"
              % (midi_name(previous, chord.prefers_flats),
                 midi_name(following, chord.prefers_flats))]
        conf = "high" if strong_beat else "medium"
        if strong_beat:
            ev.append("on a strong beat, which is where an appoggiatura sits")
        readings.append(Reading(APPOGGIATURA, conf, ev))

    # Pedal: the same pitch persists across the chord change.
    if previous is not None and following is not None \
            and previous == midi == following:
        ev = [base, "the same pitch sounds before and after it"]
        if previous_chord is not None and previous_chord.contains(pc):
            ev.append("and it was a chord tone of the preceding %s"
                      % previous_chord.symbol)
            readings.append(Reading(PEDAL, "high", ev))
        else:
            readings.append(Reading(PEDAL, "medium", ev))

    if not readings:
        ev = [base]
        if previous is None and following is None:
            ev.append("with no adjacent notes in this voice, so no approach "
                      "or resolution can be read")
            return [Reading(UNEXPLAINED, "low", ev)]
        if previous is not None:
            ev.append("approached from %s by %d semitone(s)"
                      % (midi_name(previous, chord.prefers_flats),
                         abs(midi - previous)))
        else:
            ev.append("it opens the voice, so there is no approach to read")
        if following is not None:
            ev.append("and left to %s by %d semitone(s)"
                      % (midi_name(following, chord.prefers_flats),
                         abs(following - midi)))
        else:
            ev.append("and nothing follows it in this voice")
        if duration_ticks is not None:
            ev.append("lasting %d ticks" % duration_ticks)
        if strong_beat:
            ev.append("on a strong beat")
        conf = "high" if (strong_beat and not short) else "medium"
        return [Reading(UNEXPLAINED, conf, ev)]

    order = {"high": 0, "medium": 1, "low": 2}
    readings.sort(key=lambda r: order[r.confidence])
    return readings
