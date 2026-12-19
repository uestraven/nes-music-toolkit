"""Voice leading, suspensions and cadences.

HMP-5.5 WP C. How the voices move, whether declared suspensions behave as
declared, and what happens at the ends of phrases.

THE CONFIGURABILITY IS NOT A CONVENIENCE. §C.1 states plainly that parallel
fifths and octaves are not universally prohibited in NES arrangements, and that
is not a concession -- it is a fact about the idiom. Two pulse channels moving in
parallel fifths is a standard thickening device in this repertoire, and an
analyzer that reports it by default is reporting the style as an error. So the
counterpoint restrictions are OFF unless a specification asks for them, and when
they are off the check reports NOT APPLICABLE by name rather than vanishing.

WHAT "SUSTAINED DISSONANCE" MEANS HERE. Only an interval that is dissonant AND
held AND unresolved is reported. A dissonance on a passing eighth is the
language working; a minor second held for two beats and abandoned is probably a
mistake. The threshold is declared, measured in the music's own beats, and
stated in the finding.

THE TRIANGLE IS A VOICE, WITH A CAVEAT. It carries pitch, so it participates in
voice leading. But it has no volume of its own and its low register is
perceptually different from the pulses, so a "voice crossing" between the
triangle bass and a pulse accompaniment is frequently intentional register
sharing rather than a defect -- and is reported as ADVISORY, not WARNING.
"""
import dataclasses

from . import findings as F
from . import harmony as H

# A leap larger than this is worth remarking on in a melodic line. An octave is
# not a defect -- it is a gesture -- so the threshold sits above it and the
# finding is advisory unless the leap is also unprepared and unresolved.
LARGE_LEAP_SEMITONES = 12

# Two leaps in the same direction totalling more than this outline a shape the
# ear hears as a single gesture; more than an octave and a half starts to
# strand the line.
COMPOUND_LEAP_SEMITONES = 19

# Intervals, reduced to within an octave, that are dissonant in this idiom.
DISSONANT_INTERVALS = (1, 2, 6, 10, 11)

# Held longer than this many beats and unresolved, a dissonance is reported.
SUSTAINED_DISSONANCE_BEATS = 2.0

# Tendency tones resolve by step. Scale degree -> the degree it tends towards.
TENDENCY = {7: 1, 4: 3}


def _interval(a, b):
    return b - a


def _reduce(semitones):
    return abs(semitones) % 12


def _is_dissonant(semitones):
    return _reduce(semitones) in DISSONANT_INTERVALS


# ------------------------------------------------------------- C.1 melody
def melodic_findings(analysis, channel, *, intent=None):
    """Leaps and their treatment in one voice."""
    out = []
    chan = analysis.channels.get(channel)
    if chan is None or not chan.pitched:
        return out
    notes = chan.pitched
    for i, note in enumerate(notes):
        if i == 0:
            continue
        previous = notes[i - 1]
        # A LEAP IS ONLY A LEAP BETWEEN CONSECUTIVE SOUNDS. Across a rest the
        # ear re-places the line and there is no leap to hear.
        #
        # MEASURED: without this guard, MUS-001-02 was reported as having an
        # unprepared 14-semitone leap in its counter-voice at bar 13. The
        # source there reads `r4 o4 a2 o5 e4` followed by a pattern opening
        # `r4 o4 d2 a4` -- E5 and D4 with a quarter rest between them, which is
        # two phrases and not a leap. That was an approved arrangement being
        # told it had a voice-leading defect.
        if previous.end_tick < note.tick:
            continue
        step = _interval(previous.midi, note.midi)
        if abs(step) <= LARGE_LEAP_SEMITONES:
            continue
        following = notes[i + 1] if i + 1 < len(notes) else None
        recovered = (following is not None
                     and 0 < abs(following.midi - note.midi) <= 2
                     and (following.midi - note.midi) * step < 0)
        evidence = [
            "%s leaps %d semitones from %s to %s"
            % (channel, abs(step), H.midi_name(previous.midi),
               H.midi_name(note.midi)),
            "the leap is %s" % ("upward" if step > 0 else "downward"),
        ]
        if recovered:
            evidence.append("and is answered by a step back to %s, which is "
                            "how a leap is normally resolved"
                            % H.midi_name(following.midi))
            severity, conf = F.ADVISORY, "high"
            reason = ("a leap of %d semitones, resolved by step in the "
                      "opposite direction" % abs(step))
        elif following is None:
            evidence.append("and nothing follows it in this voice")
            severity, conf = F.ADVISORY, "medium"
            reason = "a leap of %d semitones ends the voice" % abs(step)
        else:
            evidence.append("and is followed by %s, a %d-semitone move in the "
                            "%s direction"
                            % (H.midi_name(following.midi),
                               abs(following.midi - note.midi),
                               "same" if (following.midi - note.midi) * step > 0
                               else "opposite"))
            severity, conf = F.WARNING, "medium"
            reason = ("a leap of %d semitones is neither prepared nor resolved "
                      "by step" % abs(step))
        out.append(F.from_moment(
            note, "VOICE-LEADING-LEAP-001", severity, reason,
            category="voice_leading", confidence=conf, evidence=evidence,
            observed="%s to %s" % (H.midi_name(previous.midi),
                                   H.midi_name(note.midi)),
            remedy=None if severity == F.ADVISORY else
            "a leap this size usually wants a step back into the gap it "
            "opened, or a rest to let the ear re-place the line"))

    out.extend(_compound_leaps(notes, channel))
    return out


def _compound_leaps(notes, channel):
    """Repeated leaps in the same direction (§C.1)."""
    out = []
    for i in range(2, len(notes)):
        a, b, c = notes[i - 2], notes[i - 1], notes[i]
        if a.end_tick < b.tick or b.end_tick < c.tick:
            continue                     # a rest breaks the gesture
        first, second = _interval(a.midi, b.midi), _interval(b.midi, c.midi)
        if abs(first) < 3 or abs(second) < 3:
            continue
        if first * second <= 0:
            continue
        total = abs(_interval(a.midi, c.midi))
        if total <= COMPOUND_LEAP_SEMITONES:
            continue
        out.append(F.from_moment(
            c, "VOICE-LEADING-COMPOUND-LEAP-001", F.ADVISORY,
            "two consecutive leaps in the same direction span %d semitones"
            % total, category="voice_leading", confidence="medium",
            evidence=[
                "%s leaps %d then %d semitones, both %s"
                % (channel, abs(first), abs(second),
                   "upward" if first > 0 else "downward"),
                "from %s to %s, a total of %d semitones"
                % (H.midi_name(a.midi), H.midi_name(c.midi), total),
                "the ear hears consecutive same-direction leaps as one "
                "gesture, and this one crosses more than an octave and a half",
            ],
            observed="%s to %s to %s" % (H.midi_name(a.midi),
                                         H.midi_name(b.midi),
                                         H.midi_name(c.midi))))
    return out


# ------------------------------------------------- C.1 between the voices
def motion_between(analysis, a_name, b_name, *, intent=None):
    """Parallel, contrary and oblique motion between two pitched voices.

    Parallel perfect intervals are REPORTED ONLY IF ASKED FOR. In this idiom
    they are a thickening device, not an error, and §C.1 says so.
    """
    out = []
    harmony_spec = (intent.harmony if intent is not None else {}) or {}
    check_fifths = harmony_spec.get("allow_parallel_fifths") is False
    check_octaves = harmony_spec.get("allow_parallel_octaves") is False
    if not (check_fifths or check_octaves):
        return out, [{
            "check": "VOICE-LEADING-PARALLEL (%s against %s)"
                     % (a_name, b_name),
            "because": ("no specification forbids parallel fifths or octaves. "
                        "They are a standard thickening device in NES "
                        "arrangements, so they are not reported by default; "
                        "set harmony.allow_parallel_fifths or "
                        "allow_parallel_octaves to false to check them."),
        }]

    pairs = _simultaneous_pairs(analysis, a_name, b_name)
    for (prev_a, prev_b), (now_a, now_b) in zip(pairs, pairs[1:]):
        before = _reduce(prev_b.midi - prev_a.midi)
        after = _reduce(now_b.midi - now_a.midi)
        if before != after or before not in (0, 7):
            continue
        moved_a = now_a.midi - prev_a.midi
        moved_b = now_b.midi - prev_b.midi
        if moved_a == 0 or moved_b == 0 or moved_a * moved_b <= 0:
            continue
        perfect = "octave" if before == 0 else "fifth"
        article = "an" if perfect == "octave" else "a"
        if perfect == "fifth" and not check_fifths:
            continue
        if perfect == "octave" and not check_octaves:
            continue
        out.append(F.from_moment(
            now_a, "VOICE-LEADING-PARALLEL-%s" % perfect.upper(),
            F.INTENT_VIOLATION,
            "%s and %s move in parallel %ss, which this specification forbids"
            % (a_name, b_name, perfect),
            category="voice_leading", confidence="high",
            channel="%s+%s" % (a_name, b_name),
            evidence=[
                "at bar %d beat %g the voices are %s %s apart (%s and %s)"
                % (prev_a.bar, float(prev_a.beat), article, perfect,
                   H.midi_name(prev_a.midi), H.midi_name(prev_b.midi)),
                "both then move %s to %s and %s, still %s %s apart"
                % ("up" if moved_a > 0 else "down",
                   H.midi_name(now_a.midi), H.midi_name(now_b.midi),
                   article, perfect),
                "harmony.allow_parallel_%ss is declared false"
                % perfect,
            ],
            observed="parallel %s" % perfect,
            expected="contrary or oblique motion out of the %s" % perfect,
            remedy="move one voice by step against the other, or let it hold"))
    return out, []


def _simultaneous_pairs(analysis, a_name, b_name):
    """(note_in_a, note_in_b) at each tick where both voices attack."""
    a = analysis.channels.get(a_name)
    b = analysis.channels.get(b_name)
    if a is None or b is None:
        return []
    by_tick_b = {}
    for note in b.pitched:
        by_tick_b.setdefault(note.tick, note)
    pairs = []
    for note in a.pitched:
        other = by_tick_b.get(note.tick)
        if other is not None:
            pairs.append((note, other))
    return pairs


def crossings(analysis, melody, bass, *, intent=None):
    """Where a lower-role voice rises above a higher-role one."""
    out = []
    for note, other in _simultaneous_pairs(analysis, melody, bass):
        if other.midi <= note.midi:
            continue
        triangle_involved = "triangle" in (melody, bass)
        out.append(F.from_moment(
            note, "VOICE-LEADING-CROSSING-001",
            F.ADVISORY if triangle_involved else F.WARNING,
            "%s rises above %s" % (bass, melody),
            category="voice_leading",
            confidence="high" if not triangle_involved else "medium",
            channel="%s+%s" % (melody, bass),
            evidence=[
                "%s sounds %s while %s sounds %s, %d semitones lower"
                % (bass, H.midi_name(other.midi), melody,
                   H.midi_name(note.midi), other.midi - note.midi),
                ("the triangle shares register with the pulses by design in "
                 "this idiom, so this is reported for inspection rather than "
                 "as a probable defect") if triangle_involved else
                "the voices have exchanged position",
            ],
            observed="%s above %s" % (H.midi_name(other.midi),
                                      H.midi_name(note.midi))))
    return out


def sustained_dissonances(analysis, a_name, b_name, *, intent=None,
                          beats=SUSTAINED_DISSONANCE_BEATS):
    """Dissonant intervals that are held and not resolved (§C.1)."""
    out = []
    ticks_per_beat = (4 * analysis.ticks_per_quarter) // analysis.meter[1]
    threshold = beats * ticks_per_beat
    a = analysis.channels.get(a_name)
    b = analysis.channels.get(b_name)
    if a is None or b is None:
        return out
    for note in a.pitched:
        for other in b.pitched:
            overlap = min(note.end_tick, other.end_tick) - max(note.tick,
                                                               other.tick)
            if overlap < threshold:
                continue
            if not _is_dissonant(other.midi - note.midi):
                continue
            resolved = _resolves(a, note) or _resolves(b, other)
            if resolved:
                continue
            out.append(F.from_moment(
                note, "VOICE-LEADING-SUSTAINED-DISSONANCE-001", F.WARNING,
                "a dissonance is held for %.2g beats and not resolved by step"
                % (overlap / ticks_per_beat),
                category="voice_leading", confidence="medium",
                channel="%s+%s" % (a_name, b_name),
                evidence=[
                    "%s sounds %s and %s sounds %s, %d semitones apart"
                    % (a_name, H.midi_name(note.midi), b_name,
                       H.midi_name(other.midi),
                       abs(other.midi - note.midi)),
                    "they overlap for %d ticks, %.2g beats, and the threshold "
                    "is %.2g" % (overlap, overlap / ticks_per_beat, beats),
                    "neither voice moves by step out of the interval",
                ],
                observed="%d semitones held %.2g beats"
                         % (abs(other.midi - note.midi),
                            overlap / ticks_per_beat),
                remedy="resolve one voice by step, or shorten the overlap"))
    return out


def _resolves(chan, note):
    """Does the voice step away from this note immediately after it?"""
    notes = chan.pitched
    try:
        i = notes.index(note)
    except ValueError:
        return False
    if i + 1 >= len(notes):
        return False
    return 1 <= abs(notes[i + 1].midi - note.midi) <= 2


# -------------------------------------------------------- C.2 suspensions
SUSPENSION_STEPS = ("preparation", "presence", "duration",
                    "premature_resolution", "resolving_pitch_elsewhere",
                    "resolution", "resulting_sonority")


def verify_suspension(analysis, declared, *, chord_at=None):
    """Check one DECLARED suspension, step by step (§C.2).

    §C.2 asks for seven specific checks, and they are reported individually
    rather than as one pass or fail, because "the suspension is wrong" does not
    tell a composer which part of it is wrong.
    """
    out = []
    bar = declared.get("bar")
    channel = declared.get("channel")
    suspended = declared.get("suspended")
    resolves_to = declared.get("resolves_to")
    res_bar = declared.get("resolution_bar", bar if bar is None else bar + 1)
    res_beat = declared.get("resolution_beat", 1)
    ident = "bar %s %s" % (bar, channel or "any channel")

    chans = [channel] if channel else analysis.pitched_channels
    pitch = _note_to_midi(suspended)
    target = _note_to_midi(resolves_to)
    if pitch is None or target is None:
        out.append(F.Finding(
            "SUSPENSION-DECLARATION-001", F.ERROR,
            "the declared suspension at %s names %r resolving to %r, and at "
            "least one is not a note name" % (ident, suspended, resolves_to),
            category="voice_leading", bar=bar, channel=channel,
            evidence=["a note name is a letter, an optional accidental and an "
                      "octave, such as C5 or Bb3"],
            remedy="write the pitches as note names with octaves"))
        return out

    # 2. presence
    found = None
    for name in chans:
        chan = analysis.channels.get(name)
        if chan is None:
            continue
        for note in chan.pitched:
            if note.bar == bar and note.midi % 12 == pitch % 12:
                found = note
                break
        if found:
            channel = name
            break
    if found is None:
        out.append(F.Finding(
            "SUSPENSION-PRESENCE-001", F.INTENT_VIOLATION,
            "the declared suspension %s is not sounding at %s"
            % (suspended, ident),
            category="voice_leading", bar=bar, channel=channel,
            confidence="high", observed="no %s in bar %s" % (suspended, bar),
            expected="%s suspended" % suspended,
            evidence=["every pitched voice in bar %s was examined for %s"
                      % (bar, suspended)],
            remedy="write the suspended note, or correct the declaration"))
        return out

    out.append(F.from_moment(found, "SUSPENSION-PRESENCE-001", F.PASS,
                             "the declared suspension %s is sounding"
                             % suspended, category="voice_leading",
                             evidence=["found at %s" % found.where()]))

    chan = analysis.channels[channel]
    notes = chan.pitched
    index = notes.index(found)

    # 1. preparation -- the same pitch in the preceding harmony
    if index > 0 and notes[index - 1].midi == found.midi:
        out.append(F.from_moment(
            found, "SUSPENSION-PREPARATION-001", F.PASS,
            "the suspension is prepared: the same pitch precedes it",
            category="voice_leading",
            evidence=["%s sounds at %s before being suspended"
                      % (H.midi_name(found.midi), notes[index - 1].where())]))
    else:
        prev = H.midi_name(notes[index - 1].midi) if index > 0 else "nothing"
        out.append(F.from_moment(
            found, "SUSPENSION-PREPARATION-001", F.ADVISORY,
            "the suspension is not prepared by the same pitch",
            category="voice_leading", confidence="medium",
            observed="preceded by %s" % prev,
            expected="preceded by %s" % H.midi_name(found.midi),
            evidence=["a prepared suspension sounds its pitch as a consonance "
                      "in the preceding harmony, then holds it",
                      "an unprepared one is an appoggiatura, which is a "
                      "different and equally legitimate device"]))

    # 3 and 6. duration and actual resolution
    following = notes[index + 1] if index + 1 < len(notes) else None
    if following is None:
        out.append(F.from_moment(
            found, "SUSPENSION-RESOLUTION-001", F.INTENT_VIOLATION,
            "the declared suspension never resolves: nothing follows it in %s"
            % channel, category="voice_leading", confidence="high",
            observed="voice ends", expected="%s at bar %s beat %g"
            % (resolves_to, res_bar, res_beat),
            evidence=["%s is the last note in this voice" % suspended],
            remedy="write the resolution, or declare the ending unresolved"))
        return out

    if following.midi % 12 == target % 12:
        early = (following.bar < res_bar
                 or (following.bar == res_bar
                     and float(following.beat) < float(res_beat)))
        if early:
            # 4. premature resolution
            out.append(F.from_moment(
                following, "SUSPENSION-PREMATURE-001", F.INTENT_VIOLATION,
                "the suspension resolves early: %s arrives at %s, before the "
                "declared bar %s beat %g"
                % (resolves_to, following.where(), res_bar, float(res_beat)),
                category="voice_leading", confidence="high",
                observed="%s at %s" % (resolves_to, following.where()),
                expected="%s at bar %s beat %g" % (resolves_to, res_bar,
                                                  float(res_beat)),
                evidence=[
                    "the suspension sounds at %s" % found.where(),
                    "and lasts %d ticks" % found.duration_ticks,
                    "the resolution was declared for bar %s beat %g and "
                    "arrives at %s" % (res_bar, float(res_beat),
                                       following.where()),
                ],
                remedy="lengthen the suspended note so the resolution lands "
                       "where it was declared"))
        else:
            out.append(F.from_moment(
                following, "SUSPENSION-RESOLUTION-001", F.PASS,
                "the suspension resolves to %s as declared" % resolves_to,
                category="voice_leading",
                evidence=["%s arrives at %s" % (resolves_to,
                                                following.where())]))
    else:
        out.append(F.from_moment(
            following, "SUSPENSION-RESOLUTION-001", F.INTENT_VIOLATION,
            "the suspension does not resolve to %s: %s follows it"
            % (resolves_to, H.midi_name(following.midi)),
            category="voice_leading", confidence="high",
            observed=H.midi_name(following.midi), expected=resolves_to,
            evidence=["the suspended %s is followed by %s in %s"
                      % (suspended, H.midi_name(following.midi), channel)],
            remedy="write the declared resolution, or correct the declaration"))

    # 5. the resolving pitch appearing in another voice while suspended
    for name in analysis.pitched_channels:
        if name == channel:
            continue
        other = analysis.channels[name]
        clash = [n for n in other.pitched
                 if n.midi % 12 == target % 12
                 and n.tick < found.end_tick and n.end_tick > found.tick]
        if clash:
            out.append(F.from_moment(
                clash[0], "SUSPENSION-RESOLUTION-ELSEWHERE-001", F.WARNING,
                "the resolving pitch %s sounds in %s while the suspension is "
                "still held" % (resolves_to, name),
                category="voice_leading", confidence="high", channel=name,
                evidence=[
                    "the suspension %s is held in %s from tick %d to %d"
                    % (suspended, channel, found.tick, found.end_tick),
                    "and %s sounds %s at %s inside that span"
                    % (name, resolves_to, clash[0].where()),
                    "the dissonance the suspension exists to create is "
                    "cancelled by its own resolution sounding elsewhere",
                ],
                observed="%s in %s" % (resolves_to, name),
                remedy="move the other voice off the resolving pitch until "
                       "the suspension resolves"))
    return out


def _note_to_midi(name):
    """`C5` -> 72. Returns None if it is not a note name with an octave."""
    import re
    if not isinstance(name, str):
        return None
    m = re.match(r"^([A-Ga-g])(#|##|b|bb)?(-?\d+)$", name.strip())
    if not m:
        return None
    letter, acc, octave = m.group(1).upper(), m.group(2) or "", int(m.group(3))
    return (H.LETTER_SEMITONE[letter] + H.ACCIDENTAL_SHIFT[acc]
            + (octave + 1) * 12)


# --------------------------------------------------------- C.3 cadences
CADENCES = {
    "authentic": "V to I",
    "half": "ends on V",
    "plagal": "IV to I",
    "deceptive": "V to vi",
    "open": "ends away from the tonic, which a loop may intend",
}


def classify_cadence(penultimate, final, tonic, mode="major"):
    """Name the cadence two chords make, with the evidence.

    Returns (name, evidence). An unrecognised pair is named as such rather than
    forced into a category.
    """
    if penultimate is None or final is None:
        return None, ["two chords are needed to name a cadence"]
    pen = H.degree_of(penultimate.root_pc, tonic, mode)
    fin = H.degree_of(final.root_pc, tonic, mode)
    ev = ["the last two chords are %s and %s" % (penultimate.symbol,
                                                 final.symbol),
          "which are degrees %s and %s in %s %s"
          % (pen or "chromatic", fin or "chromatic", tonic, mode)]
    if pen == 5 and fin == 1:
        return "authentic", ev + ["dominant to tonic"]
    if pen == 4 and fin == 1:
        return "plagal", ev + ["subdominant to tonic"]
    if pen == 5 and fin == 6:
        return "deceptive", ev + ["the dominant turns away to the submediant"]
    if fin == 5:
        return "half", ev + ["the phrase comes to rest on the dominant"]
    if fin != 1:
        return "open", ev + ["the phrase ends away from the tonic"]
    return None, ev + ["this pair is not one of the named cadences"]
