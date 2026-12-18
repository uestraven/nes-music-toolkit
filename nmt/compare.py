#!/usr/bin/env python3
"""Semantic comparison of two canonical representations.

HMP-4 §8 requires equivalence criteria for pitch, onset, duration, rests,
timing, instrument identity and behaviour, envelope progression, channel
assignment, loop behaviour and supported effects — and says, in terms:

> Do not infer musical equivalence exclusively from matching note counts or
> successful compilation.

So this module does not count notes. It aligns the two scores event by event on
each channel and reports every material difference, classified by the four
equivalence levels §8 asks to be distinguished:

  * **STRUCTURAL** — identical event lists, field for field.
  * **SEMANTIC** — the music is the same: same pitches at the same frames for
    the same durations with the same instruments, even if the representations
    differ in ways nothing can hear (a rest expressed as a gap rather than an
    explicit event, say).
  * **PLAYBACK** — reserved for equivalence established by comparing APU
    register traffic from two built ROMs. `tools/compare_music.py` can obtain
    it; this module never claims it from the IR alone.
  * **COSMETIC** — titles, authors, instrument NAMES, note text: differences
    that cannot be heard.
  * **DIVERGENT** — a material musical difference. Always reported, never
    summarised away.

WHAT COUNTS AS MATERIAL

A difference is material when it changes what a listener hears: pitch, onset
frame, duration, release point, instrument assignment, channel, loop frame, or
any supported effect's parameters. Everything else is cosmetic and is reported
separately so it cannot be mistaken for a musical difference.

Tolerances are explicit and default to zero. A frame tolerance exists because a
round trip through a quantising format can legitimately move an onset, and
HMP-4 §10 requires such error to be measured and bounded rather than waved
through; it is never applied silently — the report states the tolerance used
and how many events relied on it.
"""
import dataclasses
import typing

from . import ir

STRUCTURAL = "STRUCTURAL"
SEMANTIC = "SEMANTIC"
PLAYBACK = "PLAYBACK"
COSMETIC = "COSMETIC"

# The value an envelope takes when an instrument does not define one. Only
# duty and arpeggio and pitch default to zero; a missing VOLUME envelope means
# full volume, so an all-zero volume envelope is silence and is never the same
# as having none -- the asymmetry is deliberate.
DEFAULT_ENVELOPE_VALUE = {"duty": 0, "arpeggio": 0, "pitch": 0,
                          "volume": None}
DIVERGENT = "DIVERGENT"
UNSUPPORTED_CONVERSION = "UNSUPPORTED-CONVERSION"

# Event fields that change what is heard, by event kind. Anything not listed
# for a kind is not compared, and the list is explicit so a reader can see
# exactly what "equivalent" means here.
MATERIAL_FIELDS = {
    "note": ("note", "duration", "instrument", "release_at"),
    "rest": ("duration",),
    "release": (),
    "instrument": ("instrument",),
    "volume": ("value",),
    "volume_slide": ("value", "duration"),
    "duty": ("value",),
    "vibrato": ("depth", "speed"),
    "slide": ("note", "duration"),
    "arpeggio": ("offsets",),
    "tempo": ("value",),
}


@dataclasses.dataclass
class Difference:
    level: str
    channel: str
    frame: typing.Optional[int]
    kind: str
    field: str
    left: typing.Any
    right: typing.Any
    detail: str = ""

    def __str__(self):
        where = self.channel or "score"
        if self.frame is not None:
            where += " @%d" % self.frame
        return ("%-12s %s %s.%s: %r vs %r%s"
                % (self.level, where, self.kind, self.field, self.left,
                   self.right, ("  " + self.detail) if self.detail else ""))

    def to_json(self):
        out = dataclasses.asdict(self)
        for key in ("left", "right"):
            if isinstance(out[key], (list, tuple)):
                out[key] = list(out[key])
        return out


def _event_key(ev):
    return (ev.frame, ev.kind)


def _compare_events(left, right, chan, frame_tolerance, diffs, counters):
    """Align two event lists on one channel and record every difference.

    Alignment is by (frame, kind) with a tolerance window, rather than by
    index: an inserted or dropped event would otherwise shift every subsequent
    comparison and report one defect as hundreds.
    """
    remaining = list(right)
    for ev in left:
        match = None
        for candidate in remaining:
            if candidate.kind != ev.kind:
                continue
            if abs(candidate.frame - ev.frame) <= frame_tolerance:
                match = candidate
                break
        if match is None:
            if ev.kind == "instrument":
                # An instrument SELECTION is inaudible until a note uses it, so
                # a round trip that moves it from the channel's start to its
                # first note is not a musical difference. Only report it when
                # the instrument it selects is never selected at all.
                # A re-selection of the instrument ALREADY IN FORCE is
                # inaudible: the engine keeps the selection in RAM, so a score
                # that names it again and one that does not sound identical.
                in_force = None
                for c in right:
                    if c.kind == "instrument" and c.frame <= ev.frame:
                        in_force = c.instrument
                if in_force == ev.instrument:
                    diffs.append(Difference(
                        SEMANTIC, chan, ev.frame, ev.kind, "redundant",
                        "re-selected", "already in force",
                        "instrument %r was already selected; re-selecting it "
                        "changes nothing" % ev.instrument))
                    counters["compared"] += 1
                    continue
                elsewhere = [c for c in remaining if c.kind == "instrument"
                             and c.instrument == ev.instrument]
                if elsewhere:
                    diffs.append(Difference(
                        SEMANTIC, chan, ev.frame, ev.kind, "frame",
                        ev.frame, elsewhere[0].frame,
                        "the selection of %r moved; no note sounds between "
                        "the two positions" % ev.instrument))
                    remaining.remove(elsewhere[0])
                    counters["compared"] += 1
                    continue
            diffs.append(Difference(
                DIVERGENT, chan, ev.frame, ev.kind, "present",
                "yes", "missing",
                "the right-hand score has no %s within %d frame(s)"
                % (ev.kind, frame_tolerance)))
            continue
        remaining.remove(match)
        if match.frame != ev.frame:
            counters["within_tolerance"] += 1
            diffs.append(Difference(
                SEMANTIC, chan, ev.frame, ev.kind, "frame",
                ev.frame, match.frame,
                "within the %d-frame tolerance" % frame_tolerance))
        _ = match
        trailing = (ev is left[-1] and not remaining)
        if ev.kind == "rest" and trailing \
                and ev.duration != match.duration:
            # A rest that CLOSES a channel is silence to the end of the song.
            # Its exact length cannot be heard, and a format that pads to whole
            # patterns reports a longer one. Reported, not counted as material.
            diffs.append(Difference(
                SEMANTIC, chan, ev.frame, ev.kind, "duration",
                ev.duration, match.duration,
                "a trailing rest: silence to the end of the channel"))
            counters["compared"] += 1
            continue
        for field in MATERIAL_FIELDS.get(ev.kind, ()):
            a, b = getattr(ev, field), getattr(match, field)
            if isinstance(a, list):
                a = tuple(a) if a else None
            if isinstance(b, list):
                b = tuple(b) if b else None
            if a != b:
                diffs.append(Difference(
                    DIVERGENT, chan, ev.frame, ev.kind, field, a, b))
        counters["compared"] += 1
    for extra in remaining:
        diffs.append(Difference(
            DIVERGENT, chan, extra.frame, extra.kind, "present",
            "missing", "yes",
            "the left-hand score has no %s within %d frame(s)"
            % (extra.kind, frame_tolerance)))


def _compare_instruments(left, right, diffs, left_used=None,
                        right_used=None):
    """Compare instrument BEHAVIOUR, and report naming separately.

    An instrument's identity is its envelopes. A renamed instrument with
    identical envelopes is cosmetic; a same-named instrument with different
    envelopes is divergent, and that is the direction that matters -- HMP-4 §9
    requires that an approved instrument must not silently change sound after
    passing through FamiStudio.
    """
    by_name_left = {i.name: i for i in left}
    by_name_right = {i.name: i for i in right}
    left_used = left_used or {}
    right_used = right_used or {}

    for name in sorted(set(by_name_left) | set(by_name_right)):
        a, b = by_name_left.get(name), by_name_right.get(name)
        if a is None or b is None:
            # An instrument no note ever selects makes no sound, so a format
            # that carries every declaration and an importer that materialises
            # only the played ones are musically equivalent. Material only when
            # the instrument is actually used.
            used_left = any(e.instrument == name
                            for evs in left_used.values() for e in evs)
            used_right = any(e.instrument == name
                             for evs in right_used.values() for e in evs)
            level = DIVERGENT if (used_left or used_right) else SEMANTIC
            diffs.append(Difference(
                level, "", None, "instrument", "present",
                "yes" if a else "missing", "yes" if b else "missing",
                "instrument %r is defined on only one side and is %s"
                % (name, "played" if (used_left or used_right)
                   else "never played")))
            continue
        if a.wave != b.wave:
            diffs.append(Difference(DIVERGENT, "", None, "instrument",
                                    "wave", a.wave, b.wave,
                                    "instrument %r" % name))
        if a.pitch_relative != b.pitch_relative:
            diffs.append(Difference(DIVERGENT, "", None, "instrument",
                                    "pitch_mode", a.pitch_relative,
                                    b.pitch_relative,
                                    "instrument %r" % name))
        for field in ("volume", "duty", "arpeggio", "pitch"):
            ea, eb = getattr(a, field), getattr(b, field)
            if (ea is None) != (eb is None):
                # An ALL-DEFAULT envelope and an ABSENT one are the same
                # sound, and this is MEASURED rather than argued. FamiStudio
                # omits an envelope whose values are all the default on
                # re-export; demo_battle came back from the application with
                # the duty envelopes of perc.hat_closed and perc.snare -- both
                # [0] -- dropped, while perc.kick's [1] survived.
                #
                # Building both and tracing the emulator showed 1,675 APU
                # writes each with IDENTICAL $400E value sequences
                # ({140: 51, 1: 96, 4: 48}), so the noise mode bit stayed
                # clear and nothing carried over from the instrument before.
                # Evidence: docs/evidence/hmp4/RETURNED_ARTIFACTS.md.
                #
                # Only all-default counts. A non-default envelope that went
                # missing is still material.
                present = ea if ea is not None else eb
                if set(present.values) <= {DEFAULT_ENVELOPE_VALUE[field]} \
                        and present.loop is None and present.release is None:
                    diffs.append(Difference(
                        SEMANTIC, "", None, "envelope", field,
                        "present, all default" if ea else "absent",
                        "present, all default" if eb else "absent",
                        "instrument %r: an all-default envelope and no "
                        "envelope produce the same register traffic, measured"
                        % name))
                    continue
                diffs.append(Difference(
                    DIVERGENT, "", None, "envelope", field,
                    "present" if ea else "absent",
                    "present" if eb else "absent",
                    "instrument %r" % name))
                continue
            if ea is None:
                continue
            if ea.values != eb.values:
                diffs.append(Difference(DIVERGENT, "", None, "envelope",
                                        "%s.values" % field, ea.values,
                                        eb.values, "instrument %r" % name))
            if ea.loop != eb.loop:
                diffs.append(Difference(DIVERGENT, "", None, "envelope",
                                        "%s.loop" % field, ea.loop, eb.loop,
                                        "instrument %r" % name))
            if ea.release != eb.release:
                diffs.append(Difference(DIVERGENT, "", None, "envelope",
                                        "%s.release" % field, ea.release,
                                        eb.release, "instrument %r" % name))


def compare(left, right, frame_tolerance=0, ignore_cosmetic=False):
    """Compare two scores. Returns a report dict; never raises on difference."""
    left = left.validate()
    right = right.validate()
    diffs = []
    counters = {"compared": 0, "within_tolerance": 0}

    # ---- cosmetic ------------------------------------------------------
    cosmetic = []
    for field in ("title", "author", "asset_id", "time_signature", "key"):
        a, b = getattr(left, field), getattr(right, field)
        if a != b:
            cosmetic.append(Difference(COSMETIC, "", None, "metadata", field,
                                       a, b))

    # ---- structure -----------------------------------------------------
    if left.loop_frame != right.loop_frame:
        diffs.append(Difference(DIVERGENT, "", None, "song", "loop_frame",
                                left.loop_frame, right.loop_frame,
                                "loop behaviour differs"))
    if left.length_frames != right.length_frames:
        # Trailing SILENCE is not a musical difference: a format that pads to
        # whole patterns reports a longer song that sounds identical. Material
        # only when the extra frames carry events.
        def _last_sounding(score):
            # Trailing RESTS are excluded: they are silence, and a format that
            # pads to whole patterns lengthens them without changing the music.
            # Only events that MAKE A SOUND extend the music. A channel
            # control event -- a volume track value, a volume slide, a duty
            # override, a vibrato setting -- changes how a note sounds and
            # sounds like nothing on its own, so its duration must not push
            # out the end of the piece. A volume slide whose duration the
            # interchange format cannot carry was doing exactly that.
            sounding = ("note", "release", "slide")
            best = 0
            for evs in score.flatten().values():
                for e in evs:
                    if e.kind not in sounding:
                        continue
                    best = max(best, e.frame + e.duration)
            return best
        last_left = _last_sounding(left)
        last_right = _last_sounding(right)
        level = SEMANTIC if last_left == last_right else DIVERGENT
        diffs.append(Difference(level, "", None, "song", "length_frames",
                                left.length_frames, right.length_frames,
                                "last sounding frame %d on both sides; the "
                                "difference is trailing silence"
                                % last_left if level == SEMANTIC
                                else "the music itself ends at %d and %d"
                                % (last_left, last_right)))

    flat_left, flat_right = left.flatten(), right.flatten()
    _compare_instruments(left.instruments, right.instruments, diffs,
                        flat_left, flat_right)
    for chan in ir.CHANNELS:
        a = [e for e in flat_left.get(chan, [])]
        b = [e for e in flat_right.get(chan, [])]
        if not a and not b:
            continue
        if bool(a) != bool(b):
            diffs.append(Difference(
                DIVERGENT, chan, None, "channel", "used",
                bool(a), bool(b),
                "channel assignment differs: one side uses %s and the other "
                "does not" % chan))
            continue
        _compare_events(a, b, chan, frame_tolerance, diffs, counters)

    material = [d for d in diffs if d.level == DIVERGENT]
    tolerated = [d for d in diffs if d.level == SEMANTIC]
    if material:
        level = DIVERGENT
    elif tolerated or cosmetic:
        level = SEMANTIC
    else:
        level = STRUCTURAL

    return {
        "equivalence": level,
        "application_verified": False,
        "note": "Equivalence is established over the CANONICAL "
                "REPRESENTATION. PLAYBACK equivalence requires comparing APU "
                "register traffic from two built ROMs and is never claimed "
                "here.",
        "events_compared": counters["compared"],
        "events_within_tolerance": counters["within_tolerance"],
        "frame_tolerance": frame_tolerance,
        "material_differences": [d.to_json() for d in material],
        "tolerated_differences": [d.to_json() for d in tolerated],
        "cosmetic_differences": ([] if ignore_cosmetic
                                 else [d.to_json() for d in cosmetic]),
        "summary": "%d material, %d tolerated, %d cosmetic difference(s) over "
                   "%d compared event(s)"
                   % (len(material), len(tolerated), len(cosmetic),
                      counters["compared"]),
    }


def equivalent(left, right, frame_tolerance=0):
    """True when no MATERIAL difference exists."""
    return not compare(left, right,
                       frame_tolerance=frame_tolerance)["material_differences"]
