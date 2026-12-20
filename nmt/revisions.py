#!/usr/bin/env python3
"""Revision groups, musical alignment and localized musical differences.

HMP-5.6 WP A, WP C and WP E. The problem this module exists for is visible in
one measurement. The approved Period I arrangement and its restoration
candidate differ by a four-bar introduction, and nothing else of consequence.
Compared as the canonical representations they are -- frame by frame, which is
what HMP-4's equivalence work does and does correctly -- that reads:

    equivalence: DIVERGENT
    338 material, 0 tolerated, 2 cosmetic difference(s) over 573 events

Three hundred and thirty-eight differences, because every note after bar 4 sits
576 frames later than its counterpart. A reader cannot act on that. The same
pair aligned by MUSICAL POSITION reads:

    shift +4 bars: 28 of 32 bars identical

which is the whole truth about the pair: an introduction was added, the loop
target moved, and the body is the same music. §C.2 states the requirement
exactly -- "the relocation of an introductory passage should not automatically
cause every subsequent measure to be classified as musically rewritten".

WHAT ALIGNMENT MAY CLAIM. The shift is chosen by matching bar content and is
reported with the evidence behind it: how many bars agree at the chosen shift,
how many at the runner-up, and what the margin is. When the evidence is thin
the mode is reported as INCONCLUSIVE and manual anchors are asked for. §C.3 is
explicit: "never silently claim synchronization between unrelated passages."

WHAT A DIFFERENCE IS. A difference here is MUSICAL -- a pitch, a duration, an
instrument, a rest, a chord -- located at a bar and a channel, named in note
names a composer reads, and carried with the SOURCE SITE that produced it. The
site matters because one edit inside a reused pattern changes every bar that
pattern is played in: §E.4 requires the single source modification to be
identified and its occurrences listed, rather than reported as several
unrelated edits.

Nothing in this module writes, promotes, consolidates or judges. §A.4 and §9.
"""
import collections
import dataclasses
import hashlib
import pathlib
import typing

from . import harmony as H
from . import intent as intent_mod
from . import mml
from . import produce

# ---------------------------------------------------------------- alignment
ABSOLUTE = "absolute time"
MUSICAL = "musical position"
LOOP_RELATIVE = "loop-relative"
SECTION_RELATIVE = "section-relative"
MANUAL = "manual anchors"
INCONCLUSIVE = "inconclusive"
ALIGNMENT_MODES = (ABSOLUTE, MUSICAL, LOOP_RELATIVE, SECTION_RELATIVE, MANUAL)

# How far the search looks for a shift, in bars. Eight bars is two phrases of
# the length this repertoire is written in; a shift larger than that is not an
# introduction being inserted, it is a different piece of music, and widening
# the window would only make a coincidence easier to find.
MAX_SHIFT_BARS = 8

# A shift is CLAIMED only when it explains most of what can be explained and
# beats the runner-up by a clear margin. Both numbers are reported, so a
# reader can see how close the decision was rather than trusting the verdict.
MIN_AGREEMENT = 0.55
MIN_MARGIN = 0.20


# -------------------------------------------------------------- differences
ADDED_NOTE = "added note"
REMOVED_NOTE = "removed note"
CHANGED_PITCH = "changed pitch"
CHANGED_DURATION = "changed duration"
OCTAVE_CHANGE = "octave change"
INSTRUMENT_SUBSTITUTION = "instrument substitution"
ENVELOPE_CHANGE = "instrument envelope change"
MODIFIED_REST = "modified rest"
CHANGED_HARMONY = "altered harmony"
CHANGED_BASS = "changed bass movement"
PICKUP_CHANGE = "added or removed pickup"
LOOP_CHANGE = "changed loop position"
SECTION_CHANGE = "added, removed or relocated section"
TEMPO_CHANGE = "altered tempo"
METER_CHANGE = "changed meter"
RHYTHM_CHANGE = "changed rhythmic structure"

# §E.3: six independent classifications, so a reader can tell a renamed
# pattern from a note that moved. A difference carries exactly one.
SOURCE_CHANGE = "source"
STRUCTURAL_CHANGE = "structural"
EVENT_CHANGE = "musical event"
INSTRUMENT_CHANGE = "instrument"
PLAYBACK_CHANGE = "playback"
RESOURCE_CHANGE = "technical resource"


class RevisionError(Exception):
    pass


def _digest(path):
    return hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest()


@dataclasses.dataclass
class Revision:
    """One candidate arrangement, with everything that identifies it.

    A revision is NEVER modified by anything here. The source path is the
    authority (§2.1); what this object adds is identity -- of the source, of
    every instrument library it imports, and of the data the compiler emits --
    so that two candidates can be told apart by provenance rather than by
    filename.
    """

    source: str
    revision_id: str
    title: str = ""
    asset_id: str = ""
    group_id: str = ""
    label: str = ""
    notes: dict = dataclasses.field(default_factory=dict)
    _score: typing.Any = None
    _model: typing.Any = None
    _analysis: typing.Any = None

    # --------------------------------------------------------- construction
    @classmethod
    def load(cls, source, revision_id=None, label=None, group_id=None):
        path = pathlib.Path(source)
        if not path.exists():
            raise RevisionError("%s: no such composition" % source)
        score, model = mml.parse_file_with_analysis(path)
        revision = cls(
            source=path.as_posix(),
            revision_id=revision_id or path.stem,
            title=score.title or path.stem,
            asset_id=score.asset_id or "",
            group_id=group_id or "",
            label=label or "",
        )
        revision._score = score
        revision._model = model
        return revision

    # ---------------------------------------------------------- the music
    @property
    def score(self):
        if self._score is None:
            self._score, self._model = mml.parse_file_with_analysis(
                self.source)
        return self._score

    @property
    def model(self):
        if self._model is None:
            self._score, self._model = mml.parse_file_with_analysis(
                self.source)
        return self._model

    @property
    def analysis(self):
        """The HMP-5.5 analysis, on demand. §2.4 keeps it available here."""
        if self._analysis is None:
            from . import analysis as analysis_mod
            report, details = analysis_mod.analyse(self.source)
            self._analysis = (report, details)
        return self._analysis

    # ------------------------------------------------------- the identities
    def identities(self):
        """Source, dependencies and compiled data, each by SHA-256.

        §A.1 asks a revision to retain its canonical source identity, its
        instrument dependency identities and its compilation identity. They
        are separate deliberately: two candidates can share every instrument
        and differ in the music, or share the music and differ in an envelope,
        and a single combined hash could not tell those apart.
        """
        sources = {}
        for dependency in mml.source_files(pathlib.Path(self.source)):
            path = pathlib.Path(dependency)
            if path.is_dir():
                for found in sorted(path.rglob("*.nmtinst")):
                    sources[found.as_posix()] = _digest(found)
            elif path.exists():
                sources[path.as_posix()] = _digest(path)
        from . import emit_famistudio
        emitter = emit_famistudio.FamiStudioEmitter(self.score,
                                                    name="revision")
        emitted = emitter.emit()
        return {
            "source": self.source,
            "source_sha256": _digest(self.source),
            "dependencies": sources,
            "compiled_sha256": hashlib.sha256(
                emitted.encode() if isinstance(emitted, str) else emitted
            ).hexdigest(),
            "compiled_bytes": emitter.stats.get("total_data_bytes"),
            "asset_id": self.asset_id,
            "note": ("The source is authoritative. The compiled identity is "
                     "the data the production compiler emits for it, and is "
                     "what makes two candidates comparable at all."),
        }

    def specification(self):
        """The musical intent specification beside it, if there is one."""
        try:
            spec, how = intent_mod.load_for(self.source)
        except intent_mod.IntentError as exc:
            return {"present": False, "error": str(exc), "source": "invalid"}
        if spec is None:
            return {"present": False, "source": how}
        return {"present": True, "source": how, "status": spec.status,
                "asset_id": spec.asset_id,
                "sections": spec.sections,
                "channel_roles": spec.channel_roles}

    def qualification(self):
        """Technical status, from the qualification the toolkit already has.

        Reported, never recomputed here: a comparison must not become a
        second, disagreeing source of production verdicts.
        """
        from . import studio
        try:
            return studio.qualification(self.source)
        except Exception as exc:                       # noqa: BLE001
            return {"available": False, "why_not": str(exc)}

    def to_dict(self, deep=False):
        model = self.model
        out = {
            "revision_id": self.revision_id,
            "label": self.label or self.revision_id,
            "title": self.title,
            "asset_id": self.asset_id,
            "group_id": self.group_id,
            "source": self.source,
            "bars": model.bars,
            "ticks_per_quarter": model.ticks_per_quarter,
            "time_signature": model.time_signature,
            "key": model.key,
            "tempo_bpm": getattr(self.score, "tempo_bpm", None),
            "length_frames": self.score.length_frames,
            "loop_frame": self.score.loop_frame,
            "loop_bar": loop_bar_of(self),
            "channels": sorted(model.channels),
            "instruments": [i.name for i in self.score.instruments],
            "notes": self.notes,
        }
        if deep:
            out["identities"] = self.identities()
            out["specification"] = self.specification()
        return out


def loop_bar_of(revision):
    """Which bar the loop returns to, counted from 1.

    Frames are the runtime's unit and bars are the composer's; the clock the
    parser built is the only thing that can convert between them, so the
    conversion goes through the analysis model rather than through arithmetic
    on a tempo that a tempo change would invalidate.
    """
    model = revision.model
    frame = revision.score.loop_frame or 0
    if not frame:
        return 1
    best, best_distance = 1, None
    for bar in range(1, model.bars + 2):
        distance = abs(model.frame_of_bar(bar) - frame)
        if best_distance is None or distance < best_distance:
            best, best_distance = bar, distance
    return best


@dataclasses.dataclass
class RevisionGroup:
    """Several candidates of the same composition, held together.

    §A.1 asks for original, restored, experimental, corrective, consolidated
    and "additional future revisions" -- so the group holds a LIST and nothing
    in it is privileged. §A.3 asks for neutral labels: the label is whatever
    the caller passes or the revision id, and nothing here reads "fixed",
    "final" or "improved" out of a filename and concludes anything from it.
    """

    group_id: str
    title: str = ""
    revisions: list = dataclasses.field(default_factory=list)

    @classmethod
    def load(cls, sources, group_id=None, title=None, labels=None):
        labels = list(labels or [])
        revisions = []
        for index, source in enumerate(sources):
            label = labels[index] if index < len(labels) else None
            revisions.append(Revision.load(source, label=label))
        group = cls(group_id=group_id or _common_group(revisions),
                    title=title or (revisions[0].title if revisions else ""),
                    revisions=revisions)
        for revision in revisions:
            revision.group_id = group.group_id
        group.assign_labels()
        return group

    def assign_labels(self):
        """Neutral labels, in arrival order, for anything unlabelled.

        A filename is not an argument. "Candidate 2" says where it is in the
        list and nothing about whether it is better, which is the point.
        """
        for index, revision in enumerate(self.revisions):
            if not revision.label:
                revision.label = "Candidate %d" % (index + 1)

    def __len__(self):
        return len(self.revisions)

    def by_id(self, revision_id):
        for revision in self.revisions:
            if revision.revision_id == revision_id:
                return revision
        raise RevisionError(
            "no revision %r in this group; it holds %s"
            % (revision_id, ", ".join(r.revision_id for r in self.revisions)))

    def pair(self, first, second):
        """Two revisions, selected for comparison. Nothing is reloaded."""
        return self.by_id(first), self.by_id(second)

    def to_dict(self, deep=False):
        return {
            "group_id": self.group_id,
            "title": self.title,
            "revisions": [r.to_dict(deep=deep) for r in self.revisions],
            "note": ("Labels are positional and carry no judgement. Artistic "
                     "selection belongs to the Executive (§2.8)."),
        }


def _common_group(revisions):
    """A group id from what the candidates share, not from a filename."""
    assets = [r.asset_id for r in revisions if r.asset_id]
    if not assets:
        return "group"
    shortest = min(assets, key=len)
    for candidate in (shortest, shortest.rsplit("-", 1)[0]):
        if all(a.startswith(candidate) for a in assets):
            return candidate
    return shortest


# ------------------------------------------------------------- bar contents
def bar_contents(revision):
    """Every bar's notes, per channel, as (offset in bar, midi, duration).

    The offset is measured WITHIN the bar, so that a bar can be compared with
    a bar somewhere else in another arrangement -- which is the whole trick
    that makes an inserted introduction cost four bars of difference instead
    of three hundred.
    """
    model = revision.model
    bars = {}
    for name, channel in model.channels.items():
        for moment in channel.moments:
            if moment.kind != "note":
                continue
            bars.setdefault(moment.bar, {}).setdefault(name, []).append({
                "offset": moment.tick - (moment.bar - 1) * model.bar_ticks,
                "midi": moment.midi,
                "duration": moment.duration_ticks,
                "instrument": moment.instrument,
                "beat": float(moment.beat),
                "tick": moment.tick,
                "site": moment.site.to_dict() if moment.site else None,
            })
    for chans in bars.values():
        for notes in chans.values():
            notes.sort(key=lambda n: (n["offset"], n["midi"] or -1))
    return bars


def _fingerprint(notes):
    """What makes two bars the same bar of music, on one channel."""
    return tuple((n["offset"], n["midi"], n["duration"]) for n in notes)


def _bar_fingerprints(contents, channels):
    return {bar: tuple(_fingerprint(chans.get(channel, []))
                       for channel in channels)
            for bar, chans in contents.items()}


@dataclasses.dataclass
class Alignment:
    """How two revisions' bars correspond, and how sure that is."""

    mode: str
    shift_bars: int = 0
    confidence: str = "low"
    agreement: float = 0.0
    runner_up: float = 0.0
    identical_bars: int = 0
    pairs: list = dataclasses.field(default_factory=list)
    only_in_a: list = dataclasses.field(default_factory=list)
    only_in_b: list = dataclasses.field(default_factory=list)
    evidence: list = dataclasses.field(default_factory=list)
    anchors: list = dataclasses.field(default_factory=list)

    def bar_in_b(self, bar_a):
        for left, right in self.pairs:
            if left == bar_a:
                return right
        return None

    def to_dict(self):
        return {
            "mode": self.mode,
            "shift_bars": self.shift_bars,
            "confidence": self.confidence,
            "agreement": round(self.agreement, 3),
            "runner_up": round(self.runner_up, 3),
            "identical_bars": self.identical_bars,
            "pairs": [list(p) for p in self.pairs],
            "only_in_a": list(self.only_in_a),
            "only_in_b": list(self.only_in_b),
            "anchors": list(self.anchors),
            "evidence": list(self.evidence),
            "note": ("Agreement is the proportion of A's bars that match "
                     "exactly at this shift. It is a count over a named "
                     "total, not a probability, and the runner-up is shown "
                     "so the margin can be judged rather than trusted."),
        }


def align(a, b, mode=MUSICAL, anchors=None):
    """How the bars of two revisions correspond.

    `anchors` is a list of (bar in A, bar in B) the user has chosen. One
    anchor fixes the shift outright -- §C.1's manual mode -- and no search is
    performed, because a person who has named the correspondence has supplied
    better evidence than a fingerprint match can.
    """
    if mode not in ALIGNMENT_MODES:
        raise RevisionError("unknown alignment mode %r; use one of %s"
                            % (mode, ", ".join(ALIGNMENT_MODES)))
    contents_a, contents_b = bar_contents(a), bar_contents(b)
    channels = sorted(set(contents_a) and
                      set(c for chans in contents_a.values() for c in chans)
                      | set(c for chans in contents_b.values() for c in chans))
    prints_a = _bar_fingerprints(contents_a, channels)
    prints_b = _bar_fingerprints(contents_b, channels)

    if mode == ABSOLUTE:
        return _aligned_at(0, prints_a, prints_b, ABSOLUTE, [
            "bars are paired by elapsed position: bar n of A against bar n "
            "of B, with no search",
            "this is the mode to use when the two candidates are known to "
            "share a structure; it will mis-state an inserted introduction"])

    if mode == MANUAL or anchors:
        if not anchors:
            raise RevisionError(
                "manual alignment needs at least one anchor, as (bar in A, "
                "bar in B)")
        first = anchors[0]
        shift = int(first[1]) - int(first[0])
        alignment = _aligned_at(shift, prints_a, prints_b, MANUAL, [
            "the shift of %+d bar(s) was SET BY HAND from the anchor bar %s "
            "of A against bar %s of B" % (shift, first[0], first[1]),
            "no search was performed, and no evidence beyond the anchor is "
            "claimed",
        ])
        alignment.anchors = [list(pair) for pair in anchors]
        alignment.confidence = "declared"
        return alignment

    if mode == LOOP_RELATIVE:
        shift = loop_bar_of(b) - loop_bar_of(a)
        return _aligned_at(shift, prints_a, prints_b, LOOP_RELATIVE, [
            "the shift of %+d bar(s) is the difference between the loop "
            "targets: bar %d in A, bar %d in B"
            % (shift, loop_bar_of(a), loop_bar_of(b)),
            "this pairs equivalent positions WITHIN the repeating section, "
            "which is what a loop-seam comparison needs",
        ])

    if mode == SECTION_RELATIVE:
        shift, why = _section_shift(a, b)
        if shift is None:
            alignment = _aligned_at(0, prints_a, prints_b, INCONCLUSIVE, why)
            alignment.confidence = "none"
            return alignment
        return _aligned_at(shift, prints_a, prints_b, SECTION_RELATIVE, why)

    # MUSICAL: search for the shift that explains the most bars.
    scores = {}
    for shift in range(-MAX_SHIFT_BARS, MAX_SHIFT_BARS + 1):
        matched = sum(1 for bar, finger in prints_a.items()
                      if prints_b.get(bar + shift) == finger)
        scores[shift] = matched / max(1, len(prints_a))
    ordered = sorted(scores.items(), key=lambda kv: (-kv[1], abs(kv[0])))
    best_shift, best = ordered[0]
    runner_up = ordered[1][1] if len(ordered) > 1 else 0.0

    evidence = [
        "%d of %d bar(s) of A match exactly at a shift of %+d"
        % (round(best * len(prints_a)), len(prints_a), best_shift),
        "the next best shift is %+d, explaining %d bar(s)"
        % (ordered[1][0] if len(ordered) > 1 else 0,
           round(runner_up * len(prints_a))),
        "a bar matches when every pitched voice carries the same notes at "
        "the same offsets within the bar for the same durations",
    ]
    if best < MIN_AGREEMENT or (best - runner_up) < MIN_MARGIN:
        evidence.append(
            "THAT IS NOT ENOUGH. Agreement of %.0f%% with a margin of %.0f%% "
            "is below the thresholds this alignment claims at (%.0f%% and "
            "%.0f%%), so no correspondence is asserted and manual anchors "
            "are the honest next step."
            % (100 * best, 100 * (best - runner_up), 100 * MIN_AGREEMENT,
               100 * MIN_MARGIN))
        alignment = _aligned_at(0, prints_a, prints_b, INCONCLUSIVE, evidence)
        alignment.agreement = best
        alignment.runner_up = runner_up
        alignment.confidence = "none"
        return alignment

    alignment = _aligned_at(best_shift, prints_a, prints_b, MUSICAL, evidence)
    alignment.agreement = best
    alignment.runner_up = runner_up
    alignment.confidence = ("high" if best >= 0.8 and
                            (best - runner_up) >= 0.4 else "medium")
    if best_shift:
        alignment.evidence.append(
            "a shift of %+d bar(s) is what an inserted or removed passage of "
            "that length looks like; the bars it leaves unpaired are listed "
            "rather than called rewritten" % best_shift)
    return alignment


def _aligned_at(shift, prints_a, prints_b, mode, evidence):
    pairs = [(bar, bar + shift) for bar in sorted(prints_a)
             if (bar + shift) in prints_b]
    paired_b = {b for _a, b in pairs}
    identical = sum(1 for a_bar, b_bar in pairs
                    if prints_a[a_bar] == prints_b[b_bar])
    return Alignment(
        mode=mode, shift_bars=shift, pairs=pairs,
        only_in_a=[bar for bar in sorted(prints_a)
                   if (bar + shift) not in prints_b],
        only_in_b=[bar for bar in sorted(prints_b) if bar not in paired_b],
        evidence=list(evidence),
        identical_bars=identical,
        # Agreement is measured over ALL of A's bars, because that is what the
        # search maximises; `identical_bars` is the plain count over the bars
        # that were actually paired. Two numbers with two denominators, both
        # named, rather than one number that quietly means either.
        agreement=identical / max(1, len(prints_a)),
    )


def _section_shift(a, b):
    """A shift from the declared form, when both sides declare one."""
    spec_a, spec_b = a.specification(), b.specification()
    if not (spec_a.get("present") and spec_b.get("present")):
        return None, [
            "section-relative alignment needs a declared form on both sides; "
            "%s" % ("neither declares one" if not spec_a.get("present")
                    and not spec_b.get("present")
                    else "only one of the two declares one"),
            "nothing is inferred from bar counts here: a section boundary "
            "that was never declared is not evidence",
        ]
    names_a = {s.get("name"): s for s in spec_a.get("sections") or []}
    names_b = {s.get("name"): s for s in spec_b.get("sections") or []}
    shared = [n for n in names_a if n in names_b]
    if not shared:
        return None, ["the two declared forms share no section name"]
    shifts = collections.Counter(
        names_b[name].get("from_bar", 0) - names_a[name].get("from_bar", 0)
        for name in shared)
    shift, count = shifts.most_common(1)[0]
    return shift, [
        "%d of %d shared section name(s) agree on a shift of %+d bar(s)"
        % (count, len(shared), shift),
        "sections compared by NAME: %s" % ", ".join(sorted(shared)),
    ]


# ------------------------------------------------- WP E: what actually changed
@dataclasses.dataclass
class MusicalDifference:
    """One difference a composer could point at, where it is, in their terms."""

    category: str
    classification: str
    channel: str = ""
    bar_a: typing.Optional[int] = None
    bar_b: typing.Optional[int] = None
    beat: typing.Optional[float] = None
    left: str = ""
    right: str = ""
    detail: str = ""
    audible: bool = True
    evidence: list = dataclasses.field(default_factory=list)
    site_a: dict = None
    site_b: dict = None

    def where(self):
        if self.bar_a is not None and self.bar_b is not None \
                and self.bar_a != self.bar_b:
            place = "bar %d / %d" % (self.bar_a, self.bar_b)
        else:
            place = "bar %s" % (self.bar_a if self.bar_a is not None
                                else self.bar_b)
        if self.beat is not None:
            place += " beat %.3g" % self.beat
        return place

    def to_dict(self):
        out = dataclasses.asdict(self)
        out["where"] = self.where()
        return out


def _name(midi):
    return H.midi_name(midi) if midi is not None else "-"


def _ticks(value, model):
    """A duration, in the units a composer writes."""
    quarter = model.ticks_per_quarter
    if value % quarter == 0:
        count = value // quarter
        return "%d quarter%s" % (count, "" if count == 1 else "s")
    if quarter % max(1, value) == 0:
        return "1/%d note" % (4 * quarter // value)
    return "%d ticks" % value


def _role(revision, channel):
    """What the composition itself says this voice is for, if anything."""
    spec = revision.specification()
    roles = spec.get("channel_roles") or {}
    return roles.get(channel)


def differences(a, b, alignment=None, mode=MUSICAL, anchors=None):
    """Every musical difference between two revisions, bar by bar.

    Returns (list of MusicalDifference, report dict). The report carries the
    alignment the differences are stated against, the counts per
    classification (§E.3) and the source modifications behind them (§E.4) --
    because a reader who is told "sixteen differences" needs to know whether
    that is sixteen edits or one edit heard sixteen times.
    """
    alignment = alignment or align(a, b, mode=mode, anchors=anchors)
    contents_a, contents_b = bar_contents(a), bar_contents(b)
    model_a, model_b = a.model, b.model
    found = []

    # --- the score as a whole ------------------------------------------
    found.extend(_score_differences(a, b, alignment))

    # --- instruments ----------------------------------------------------
    found.extend(_instrument_differences(a, b))

    # --- bar by bar, voice by voice --------------------------------------
    channels = sorted(set(model_a.channels) | set(model_b.channels))
    for bar_a, bar_b in alignment.pairs:
        for channel in channels:
            notes_a = (contents_a.get(bar_a) or {}).get(channel, [])
            notes_b = (contents_b.get(bar_b) or {}).get(channel, [])
            if _fingerprint(notes_a) == _fingerprint(notes_b):
                if _instruments_in(notes_a) != _instruments_in(notes_b):
                    found.append(MusicalDifference(
                        category=INSTRUMENT_SUBSTITUTION,
                        classification=INSTRUMENT_CHANGE, channel=channel,
                        bar_a=bar_a, bar_b=bar_b,
                        left=", ".join(_instruments_in(notes_a)) or "-",
                        right=", ".join(_instruments_in(notes_b)) or "-",
                        detail="the same notes, played by a different "
                               "instrument",
                        evidence=["every pitch, offset and duration in this "
                                  "bar agrees; only the instrument differs"]))
                continue
            found.extend(_bar_differences(a, b, channel, bar_a, bar_b,
                                          notes_a, notes_b))

    # --- bars that exist on one side only --------------------------------
    for bar in alignment.only_in_a:
        found.extend(_unpaired_bar(a, b, bar, contents_a.get(bar) or {},
                                   side="a", alignment=alignment))
    for bar in alignment.only_in_b:
        found.extend(_unpaired_bar(a, b, bar, contents_b.get(bar) or {},
                                   side="b", alignment=alignment))

    # --- harmony ----------------------------------------------------------
    found.extend(_harmonic_differences(a, b, alignment))

    report = _summarise(a, b, alignment, found)
    return found, report


def _instruments_in(notes):
    return sorted({n["instrument"] for n in notes if n["instrument"]})


def _score_differences(a, b, alignment):
    """Tempo, meter, loop target, declared sections."""
    out = []
    tempo_a = getattr(a.score, "tempo_bpm", None)
    tempo_b = getattr(b.score, "tempo_bpm", None)
    if tempo_a is not None and tempo_b is not None and \
            abs(tempo_a - tempo_b) > 0.01:
        out.append(MusicalDifference(
            category=TEMPO_CHANGE, classification=STRUCTURAL_CHANGE,
            left="%.4g BPM" % tempo_a, right="%.4g BPM" % tempo_b,
            detail="the whole arrangement runs at a different speed",
            evidence=["declared in the source header, not inferred",
                      "NOTHING here time-stretches or pitch-shifts to "
                      "compare them (§C.4): the two are played as written "
                      "and aligned by musical position instead"]))
    if a.model.time_signature != b.model.time_signature:
        out.append(MusicalDifference(
            category=METER_CHANGE, classification=STRUCTURAL_CHANGE,
            left=a.model.time_signature, right=b.model.time_signature,
            detail="a bar is a different length in the two candidates",
            evidence=["bar-for-bar comparison still applies, but a bar of A "
                      "and a bar of B are not the same amount of music"]))
    loop_a, loop_b = loop_bar_of(a), loop_bar_of(b)
    if loop_a != loop_b:
        out.append(MusicalDifference(
            category=LOOP_CHANGE, classification=STRUCTURAL_CHANGE,
            bar_a=loop_a, bar_b=loop_b,
            left="returns to bar %d" % loop_a,
            right="returns to bar %d" % loop_b,
            detail="the repeating section begins somewhere else",
            evidence=["loop frame %d against %d, converted through each "
                      "composition's own clock"
                      % (a.score.loop_frame or 0, b.score.loop_frame or 0),
                      "everything before the loop target is heard once; "
                      "everything after it is heard on every pass"]))
    spec_a, spec_b = a.specification(), b.specification()
    # A SPECIFICATION THAT DOES NOT EXIST IS NOT A MUSICAL DIFFERENCE. When
    # one candidate has a declared form and the other has no specification at
    # all, every section of the first would otherwise be reported as "removed"
    # -- thirteen findings about a file that was never written. §E.3 forbids
    # exactly that: a representational difference reported as an audible one.
    if spec_a.get("present") != spec_b.get("present"):
        out.append(MusicalDifference(
            category=SECTION_CHANGE, classification=SOURCE_CHANGE,
            audible=False,
            left="specification present" if spec_a.get("present") else "none",
            right="specification present" if spec_b.get("present") else "none",
            detail="only one candidate has a musical intent specification, "
                   "so declared sections, roles and intentions can be "
                   "compared for one side only",
            evidence=["this is a difference in what was DECLARED, not in "
                      "what is heard",
                      "nothing is concluded about the undeclared side: an "
                      "absent specification is an absent statement, not a "
                      "statement of absence"]))
        names_a = names_b = {}
    else:
        names_a = {s.get("name"): s for s in (spec_a.get("sections") or [])}
        names_b = {s.get("name"): s for s in (spec_b.get("sections") or [])}
    for name in sorted(set(names_a) | set(names_b)):
        first, second = names_a.get(name), names_b.get(name)
        if first and second:
            if first.get("from_bar") != second.get("from_bar"):
                out.append(MusicalDifference(
                    category=SECTION_CHANGE,
                    classification=STRUCTURAL_CHANGE,
                    bar_a=first.get("from_bar"), bar_b=second.get("from_bar"),
                    left="section %s at bar %s" % (name, first.get("from_bar")),
                    right="section %s at bar %s" % (name,
                                                    second.get("from_bar")),
                    detail="a declared section begins at a different bar",
                    evidence=["both candidates declare a section of this "
                              "name; only its position differs"]))
        else:
            present, absent = ("A", "B") if first else ("B", "A")
            out.append(MusicalDifference(
                category=SECTION_CHANGE, classification=STRUCTURAL_CHANGE,
                bar_a=(first or {}).get("from_bar"),
                bar_b=(second or {}).get("from_bar"),
                left="section %s" % name if first else "-",
                right="section %s" % name if second else "-",
                detail="only %s declares a section called %s" % (present,
                                                                name),
                evidence=["declared in a specification, not inferred from "
                          "the music; %s declares no such section" % absent]))
    return out


def _instrument_differences(a, b):
    """Substituted instruments and changed envelopes.

    An envelope edit is an INSTRUMENT change, not a note change: every bar the
    instrument plays in sounds different while every note stays where it was,
    and reporting it once beside the instrument is the honest shape.
    """
    out = []
    left = {i.name: i for i in a.score.instruments}
    right = {i.name: i for i in b.score.instruments}
    for name in sorted(set(left) | set(right)):
        if name not in right or name not in left:
            where = "A" if name in left else "B"
            out.append(MusicalDifference(
                category=INSTRUMENT_SUBSTITUTION,
                classification=INSTRUMENT_CHANGE,
                left=name if name in left else "-",
                right=name if name in right else "-",
                detail="instrument %r exists only in %s" % (name, where),
                evidence=["an instrument present on one side only; whether "
                          "it is heard depends on whether a note uses it"]))
            continue
        for field in ("wave", "volume", "duty", "arpeggio", "pitch",
                      "volume_loop", "volume_release", "duty_loop",
                      "arpeggio_loop", "pitch_loop"):
            first = getattr(left[name], field, None)
            second = getattr(right[name], field, None)
            if first != second:
                out.append(MusicalDifference(
                    category=ENVELOPE_CHANGE,
                    classification=INSTRUMENT_CHANGE,
                    left="%s %s" % (name, _short(first)),
                    right="%s %s" % (name, _short(second)),
                    detail="instrument %r has a different %s envelope"
                           % (name, field),
                    evidence=["this changes every note that uses %r, in "
                              "both candidates' own terms" % name,
                              "no note moved: the difference is in the "
                              "instrument definition"]))
    return out


def _short(value):
    if isinstance(value, (list, tuple)):
        text = ",".join(str(v) for v in value)
        return "[%s]" % (text if len(text) <= 48 else text[:45] + "...")
    return str(value)


def _bar_differences(a, b, channel, bar_a, bar_b, notes_a, notes_b):
    """Within one bar of one voice: what moved, what changed, what went."""
    out = []
    by_offset_a = {n["offset"]: n for n in notes_a}
    by_offset_b = {n["offset"]: n for n in notes_b}
    role = _role(a, channel) or _role(b, channel)
    bass = role == "bass" or channel == "triangle"

    for offset in sorted(set(by_offset_a) | set(by_offset_b)):
        first, second = by_offset_a.get(offset), by_offset_b.get(offset)
        beat = (first or second)["beat"]
        if first and not second:
            out.append(MusicalDifference(
                category=REMOVED_NOTE, classification=EVENT_CHANGE,
                channel=channel, bar_a=bar_a, bar_b=bar_b, beat=beat,
                left=_name(first["midi"]), right="rest",
                detail="a note that sounded in A is not played in B",
                evidence=["%s for %s in A; nothing at this position in B"
                          % (_name(first["midi"]),
                             _ticks(first["duration"], a.model))],
                site_a=first["site"]))
            continue
        if second and not first:
            out.append(MusicalDifference(
                category=ADDED_NOTE, classification=EVENT_CHANGE,
                channel=channel, bar_a=bar_a, bar_b=bar_b, beat=beat,
                left="rest", right=_name(second["midi"]),
                detail="B plays a note here that A does not",
                evidence=["%s for %s in B; nothing at this position in A"
                          % (_name(second["midi"]),
                             _ticks(second["duration"], b.model))],
                site_b=second["site"]))
            continue
        if first["midi"] != second["midi"]:
            interval = (second["midi"] or 0) - (first["midi"] or 0)
            octave = interval % 12 == 0 and interval != 0
            out.append(MusicalDifference(
                category=OCTAVE_CHANGE if octave else CHANGED_PITCH,
                classification=EVENT_CHANGE, channel=channel,
                bar_a=bar_a, bar_b=bar_b, beat=beat,
                left=_name(first["midi"]), right=_name(second["midi"]),
                detail=("the same note an octave %s"
                        % ("up" if interval > 0 else "down")) if octave
                       else "a different pitch at the same position",
                evidence=["%+d semitone(s)" % interval]
                         + (["the pitch class is unchanged, so this is a "
                             "register decision rather than a new note"]
                            if octave else []),
                site_a=first["site"], site_b=second["site"]))
            if bass:
                out.append(MusicalDifference(
                    category=CHANGED_BASS, classification=EVENT_CHANGE,
                    channel=channel, bar_a=bar_a, bar_b=bar_b, beat=beat,
                    left=_name(first["midi"]), right=_name(second["midi"]),
                    detail="the bass moves differently here",
                    evidence=["%s is the %s voice"
                              % (channel, role or "lowest pitched"),
                              "a changed bass note can change which chord "
                              "the ear hears, even with the harmony above "
                              "it unchanged"],
                    site_a=first["site"], site_b=second["site"]))
        if first["duration"] != second["duration"]:
            out.append(MusicalDifference(
                category=CHANGED_DURATION, classification=EVENT_CHANGE,
                channel=channel, bar_a=bar_a, bar_b=bar_b, beat=beat,
                left="%s for %s" % (_name(first["midi"]),
                                    _ticks(first["duration"], a.model)),
                right="%s for %s" % (_name(second["midi"]),
                                     _ticks(second["duration"], b.model)),
                detail="the note is held for a different length",
                evidence=["%d ticks against %d" % (first["duration"],
                                                   second["duration"])]
                         + (["the shorter one leaves a rest where the longer "
                             "one sounds"] if first["duration"] !=
                            second["duration"] else []),
                site_a=first["site"], site_b=second["site"]))
        if first["instrument"] != second["instrument"]:
            out.append(MusicalDifference(
                category=INSTRUMENT_SUBSTITUTION,
                classification=INSTRUMENT_CHANGE, channel=channel,
                bar_a=bar_a, bar_b=bar_b, beat=beat,
                left=first["instrument"] or "-",
                right=second["instrument"] or "-",
                detail="the same note played by a different instrument",
                site_a=first["site"], site_b=second["site"]))

    # A bar whose pitches agree but whose rhythm does not is worth saying
    # once, as well as note by note: it is one musical decision.
    pitches_a = [n["midi"] for n in notes_a]
    pitches_b = [n["midi"] for n in notes_b]
    rhythm_a = [(n["offset"], n["duration"]) for n in notes_a]
    rhythm_b = [(n["offset"], n["duration"]) for n in notes_b]
    if pitches_a == pitches_b and rhythm_a != rhythm_b:
        out.append(MusicalDifference(
            category=RHYTHM_CHANGE, classification=EVENT_CHANGE,
            channel=channel, bar_a=bar_a, bar_b=bar_b,
            left=", ".join(_ticks(d, a.model) for _o, d in rhythm_a),
            right=", ".join(_ticks(d, b.model) for _o, d in rhythm_b),
            detail="the same pitches, in a different rhythm",
            evidence=["every pitch in this bar agrees, in order; the "
                      "placement or the lengths do not"]))
    return out


def _unpaired_bar(a, b, bar, chans, side, alignment):
    """A bar with no counterpart: introduced, removed, or beyond the end.

    This is the §C.2 case. The bars an inserted introduction leaves unpaired
    are reported as what they are -- a passage present on one side -- and not
    as every voice in them having been rewritten.
    """
    notes = sum(len(v) for v in chans.values())
    where = "A" if side == "a" else "B"
    other = "B" if side == "a" else "A"
    intro = (side == "b" and bar < loop_bar_of(b)) or \
            (side == "a" and bar < loop_bar_of(a))
    return [MusicalDifference(
        category=SECTION_CHANGE, classification=STRUCTURAL_CHANGE,
        bar_a=bar if side == "a" else None,
        bar_b=bar if side == "b" else None,
        left=("bar %d, %d note(s)" % (bar, notes)) if side == "a" else "-",
        right=("bar %d, %d note(s)" % (bar, notes)) if side == "b" else "-",
        detail=("bar %d of %s has no counterpart in %s%s"
                % (bar, where, other,
                   " and sits before its loop target, so it is heard once "
                   "as an introduction" if intro else "")),
        evidence=["the alignment pairs %d bar(s); this one is outside the "
                  "pairing at a shift of %+d"
                  % (len(alignment.pairs), alignment.shift_bars),
                  "its notes are not compared against anything, because "
                  "there is nothing to compare them with -- that is a "
                  "passage added or removed, not a passage rewritten"],
    )]


def _harmonic_differences(a, b, alignment):
    """Where the two candidates' harmony reads differently, bar by bar.

    Both readings are INFERRED from sounding pitches (HMP-5.5 §F), so a
    changed reading can mean the harmony changed or that a voice which
    disambiguated it moved. The finding says so rather than asserting a
    harmonic intention neither composition declared.
    """
    out = []
    try:
        _report_a, details_a = a.analysis
        _report_b, details_b = b.analysis
    except Exception as exc:                           # noqa: BLE001
        return [MusicalDifference(
            category=CHANGED_HARMONY, classification=STRUCTURAL_CHANGE,
            left="-", right="-", audible=False,
            detail="the harmonic comparison could not run: %s" % exc,
            evidence=["no chord reading is claimed for either side"])]

    def chords(details):
        found = {}
        for reading in (details.get("harmony") or {}).get("readings") or []:
            if reading.get("beat", 1.0) == 1.0:
                found[reading["bar"]] = reading
        return found

    left, right = chords(details_a), chords(details_b)
    for bar_a, bar_b in alignment.pairs:
        first, second = left.get(bar_a), right.get(bar_b)
        name_a = (first or {}).get("chord")
        name_b = (second or {}).get("chord")
        if name_a == name_b:
            continue
        out.append(MusicalDifference(
            category=CHANGED_HARMONY, classification=STRUCTURAL_CHANGE,
            bar_a=bar_a, bar_b=bar_b,
            left=name_a or "no reading", right=name_b or "no reading",
            detail="the harmony reads differently here",
            evidence=[
                "A sounds %s; B sounds %s"
                % (", ".join((first or {}).get("sounding") or []) or "nothing",
                   ", ".join((second or {}).get("sounding") or []) or "nothing"),
                "both readings are INFERRED from the sounding pitches, "
                "weighted by duration. A changed reading can mean the "
                "harmony changed, or that a voice which disambiguated it "
                "moved.",
                "confidence %s against %s"
                % ((first or {}).get("confidence", "-"),
                   (second or {}).get("confidence", "-")),
            ]))
    return out


def _summarise(a, b, alignment, found):
    """The report around the differences: classes, and the edits behind them.

    §E.4 is the part worth reading twice. A pattern played four times carries
    one edit and four audible occurrences, and a report that lists four
    independent differences invites a reader to think four decisions were
    made. Differences are therefore grouped by the SOURCE SITE that produced
    them -- the line of NMT-MML, inside the pattern it belongs to -- which the
    analysis model records for every event.
    """
    classes = collections.Counter(d.classification for d in found)
    categories = collections.Counter(d.category for d in found)
    edits = {}
    for difference in found:
        for site, side in ((difference.site_a, "a"), (difference.site_b, "b")):
            if not site or not site.get("line"):
                continue
            key = (side, site.get("pattern") or "(top level)",
                   site.get("line"))
            entry = edits.setdefault(key, {
                "side": side,
                "pattern": site.get("pattern") or "(top level)",
                "line": site.get("line"),
                "column": site.get("column"),
                "occurrences": [],
                "categories": set(),
            })
            where = difference.bar_a if side == "a" else difference.bar_b
            if where is not None and where not in entry["occurrences"]:
                entry["occurrences"].append(where)
            entry["categories"].add(difference.category)
    for entry in edits.values():
        entry["occurrences"].sort()
        entry["categories"] = sorted(entry["categories"])
        entry["heard_in_bars"] = len(entry["occurrences"])
    audible = [d for d in found if d.audible and
               d.classification in (EVENT_CHANGE, INSTRUMENT_CHANGE,
                                    STRUCTURAL_CHANGE)]
    return {
        "a": a.to_dict(),
        "b": b.to_dict(),
        "alignment": alignment.to_dict(),
        "differences": [d.to_dict() for d in found],
        "totals": {
            "differences": len(found),
            "audible": len(audible),
            "by_classification": dict(classes),
            "by_category": dict(categories),
            "bars_compared": len(alignment.pairs),
            "bars_identical": alignment.identical_bars,
        },
        "source_modifications": sorted(
            edits.values(), key=lambda e: (e["side"], e["pattern"],
                                           e["line"])),
        "note": (
            "Differences are stated at the alignment above. A count is not a "
            "verdict: one edit inside a reused pattern is heard in every bar "
            "that pattern plays, and the source modifications below say which "
            "edits produced these occurrences. Artistic selection belongs to "
            "the Executive."),
        "preservation": (
            "Nothing was written, promoted or combined. Both sources remain "
            "exactly as they were (§A.4)."),
    }


# ------------------------------------------------ WP D: the harmonic grid
DECLARED = "declared"
INFERRED = "inferred"
AMBIGUOUS = "ambiguous"
UNAVAILABLE = "unavailable"


def grid(revision, differences=(), side="a", alignment=None):
    """One cell per bar: what is there, and on whose authority.

    §D.2 is the rule that shapes this. A grid with a chord in every cell looks
    finished and lies: most bars of most NES arrangements are too thin to spell
    a chord, and the HMP-5.5 analyzer says so rather than guessing. So each
    cell carries WHERE ITS LABEL CAME FROM --

      declared     the specification states this chord for this bar
      inferred     the analyzer read it from the sounding pitches
      ambiguous    a reading exists but another is equally available
      unavailable  nothing sounded here that spells a chord

    -- and the coverage figures HMP-5.5 already produces travel with the grid,
    so "no problems detected" over a grid two-thirds empty cannot be mistaken
    for "no problems detected" over a full one.
    """
    model = revision.model
    report, details = revision.analysis
    harmony = details.get("harmony") or {}
    readings = {}
    for reading in harmony.get("readings") or []:
        if reading.get("beat", 1.0) == 1.0:
            readings[reading["bar"]] = reading
    spec = revision.specification()
    declared = {}
    if spec.get("present"):
        try:
            loaded, _how = intent_mod.load_for(revision.source)
            for entry in (loaded.chord_chart if loaded else []):
                if entry.get("beat", 1) in (1, 1.0):
                    declared[entry["bar"]] = entry.get("chord")
        except intent_mod.IntentError:
            declared = {}
    sections = {}
    for section in (spec.get("sections") or []):
        start = section.get("from_bar")
        end = section.get("to_bar", start)
        if start is None:
            continue
        for bar in range(start, (end if end is not None else start) + 1):
            sections[bar] = section.get("name")

    loop_bar = loop_bar_of(revision)
    changed = {}
    for difference in differences:
        bar = difference.bar_a if side == "a" else difference.bar_b
        if bar is None:
            continue
        entry = changed.setdefault(bar, {"audible": 0, "total": 0,
                                         "categories": set(),
                                         "channels": set()})
        entry["total"] += 1
        if difference.audible and difference.classification in (
                EVENT_CHANGE, INSTRUMENT_CHANGE):
            entry["audible"] += 1
        entry["categories"].add(difference.category)
        if difference.channel:
            entry["channels"].add(difference.channel)

    contents = bar_contents(revision)
    cells = []
    for bar in range(1, model.bars + 1):
        reading = readings.get(bar)
        if bar in declared and declared[bar]:
            chord, authority = declared[bar], DECLARED
        elif reading and reading.get("chord"):
            chord = reading["chord"]
            authority = (AMBIGUOUS if (reading.get("alternatives")
                                       or reading.get("confidence") == "low")
                         else INFERRED)
        else:
            chord, authority = None, UNAVAILABLE
        mark = changed.get(bar)
        paired = None
        if alignment is not None:
            paired = (alignment.bar_in_b(bar) if side == "a"
                      else next((x for x, y in alignment.pairs if y == bar),
                                None))
        cells.append({
            "bar": bar,
            "chord": chord,
            "authority": authority,
            "alternatives": list((reading or {}).get("alternatives") or []),
            "sounding": list((reading or {}).get("sounding") or []),
            "confidence": (reading or {}).get("confidence"),
            "section": sections.get(bar),
            "membership": "introduction" if bar < loop_bar else "loop",
            "first_frame": model.frame_of_bar(bar),
            "first_tick": model.tick_of(bar),
            "notes": sum(len(v) for v in (contents.get(bar) or {}).values()),
            "channels_sounding": sorted(contents.get(bar) or {}),
            "difference": bool(mark),
            "difference_audible": bool(mark and mark["audible"]),
            "difference_count": (mark or {}).get("total", 0),
            "difference_categories": sorted((mark or {}).get("categories",
                                                             [])),
            "difference_channels": sorted((mark or {}).get("channels", [])),
            "paired_bar": paired,
        })

    coverage = (details.get("coverage") or {}).get("harmonic") or {}
    return {
        "revision_id": revision.revision_id,
        "label": revision.label,
        "bars": model.bars,
        "loop_bar": loop_bar,
        "introduction_bars": max(0, loop_bar - 1),
        "time_signature": model.time_signature,
        "cells": cells,
        "authority_counts": collections.Counter(
            c["authority"] for c in cells),
        "coverage": coverage,
        "note": ("A cell with no chord means nothing sounding there spelled "
                 "one. No label is invented to fill the grid (§D.2), and the "
                 "authority of every label that is shown is stated."),
    }


def compare_pair(a, b, mode=MUSICAL, anchors=None, grids=True):
    """Everything the interface needs for one A/B comparison, in one call.

    Assembled server-side because the pieces have to agree: the grid's
    difference marks are the same differences the table lists, placed at the
    same alignment, and computing them twice would eventually let them
    disagree.
    """
    alignment = align(a, b, mode=mode, anchors=anchors)
    found, report = differences(a, b, alignment=alignment)
    out = dict(report)
    if grids:
        out["grid_a"] = grid(a, found, side="a", alignment=alignment)
        out["grid_b"] = grid(b, found, side="b", alignment=alignment)
    out["modes"] = list(ALIGNMENT_MODES)
    return out


# ----------------------------------------------- WP F: focused audition
# WHAT AN AUDITION RANGE IS. A pair of frames inside a render that already
# exists, never a new render starting at the chosen bar. §F.4 is explicit:
# "do not reconstruct an arbitrary musical state by starting the compiler at
# the selected measure." The engine is run from frame zero and the LISTENING
# starts later, which is the architecture HMP-5.5-R2 qualified -- so every
# envelope, instrument selection, sustained note, phrase position, loop state
# and pitch effect is whatever real playback made of it, because real playback
# is what produced the samples.
EVENT = "changed event"
MEASURE = "changed measure"
PHRASE = "changed phrase"
SELECTION = "selected measures"
WITH_PREVIOUS = "previous measure and the changed measure"
WITH_FOLLOWING = "changed measure and the following measure"
INTO_LOOP = "transition into the loop"
OUT_OF_INTRO = "transition out of the introduction"
LOOP_SEAM = "loop seam"
AUDITION_KINDS = (EVENT, MEASURE, PHRASE, SELECTION, WITH_PREVIOUS,
                  WITH_FOLLOWING, INTO_LOOP, OUT_OF_INTRO, LOOP_SEAM)

# Pre-roll and post-roll in beats, overridable per request (§F.1).
DEFAULT_PREROLL_BEATS = 2.0
DEFAULT_POSTROLL_BEATS = 2.0


def _frame_of(revision, bar, beat=1.0):
    return revision.model.frame_of_bar(max(1, bar), beat)


def _bar_frames(revision, bar):
    """Where a bar starts and ends, in frames, on the first pass."""
    start = _frame_of(revision, bar)
    end = (_frame_of(revision, bar + 1) if bar < revision.model.bars
           else revision.score.length_frames)
    return start, end


def audition_range(revision, kind=MEASURE, bar=None, to_bar=None,
                   preroll_beats=None, postroll_beats=None, loops=2):
    """Which frames to listen to, and the evidence for choosing them.

    Returns a dict with `start_frame`, `end_frame`, the seconds they
    correspond to, and an explanation a reader can check. Frames beyond
    `length_frames` are inside the rendered LOOP PASS, which is how a seam is
    auditioned without stitching anything together.
    """
    if kind not in AUDITION_KINDS:
        raise RevisionError("unknown audition kind %r; use one of %s"
                            % (kind, ", ".join(AUDITION_KINDS)))
    model = revision.model
    length = revision.score.length_frames
    loop_frame = revision.score.loop_frame or 0
    loop_bar = loop_bar_of(revision)
    _num, den = model.meter
    beats_per_bar = model.meter[0]
    seconds_per_beat = 60.0 / (getattr(revision.score, "tempo_bpm", None)
                               or 120.0) * (4.0 / den)
    frames_per_beat = seconds_per_beat * 60.0988
    pre = (DEFAULT_PREROLL_BEATS if preroll_beats is None
           else float(preroll_beats)) * frames_per_beat
    post = (DEFAULT_POSTROLL_BEATS if postroll_beats is None
            else float(postroll_beats)) * frames_per_beat
    evidence = []

    if kind == LOOP_SEAM or kind == INTO_LOOP:
        # THE REAL TRANSITION, NOT TWO PIECES GLUED TOGETHER (§F.5). The
        # render contains `loops` passes played by the engine itself, so the
        # seam is simply a region that spans the end of one pass and the
        # beginning of the next. Playback resumes at the LOOP TARGET, so a bar
        # on the second pass sits at `length + (its frame - loop frame)`.
        if loops < 2:
            raise RevisionError(
                "a loop-seam audition needs a render of at least two passes; "
                "this one has %d" % loops)
        bars_before = 2
        bars_after = 2
        first = max(loop_bar, model.bars - bars_before + 1)
        start = _frame_of(revision, first)
        after_bar = min(model.bars, loop_bar + bars_after)
        end = length + (_frame_of(revision, after_bar) - loop_frame)
        evidence = [
            "bars %d to %d are played, then the engine's own loop returns to "
            "bar %d and bars %d to %d are played again"
            % (first, model.bars, loop_bar, loop_bar, after_bar),
            "frames %d to %d of a %d-pass render: the region SPANS the seam, "
            "so the transition heard is the one the runtime performs"
            % (start, end, loops),
            "nothing is concatenated. A seam assembled from two separately "
            "rendered portions would sound like an edit and would not show "
            "what the engine does at the join (§F.5).",
            "the loop target is frame %d, which is bar %d" % (loop_frame,
                                                              loop_bar),
        ]
    elif kind == OUT_OF_INTRO:
        if loop_bar <= 1:
            raise RevisionError(
                "this composition has no introduction: its loop target is "
                "bar 1, so every bar is inside the repeating section")
        start = _frame_of(revision, max(1, loop_bar - 2))
        end = _frame_of(revision, min(model.bars, loop_bar + 2))
        evidence = [
            "bars %d to %d: the last of the introduction and the first of the "
            "repeating section" % (max(1, loop_bar - 2),
                                   min(model.bars, loop_bar + 2)),
            "the introduction is bars 1 to %d, heard once; the loop target is "
            "bar %d" % (loop_bar - 1, loop_bar),
        ]
    elif kind == SELECTION:
        first = max(1, int(bar or 1))
        last = max(first, int(to_bar or first))
        start, _s = _bar_frames(revision, first)
        _e, end = _bar_frames(revision, min(last, model.bars))
        evidence = ["bars %d to %d, as selected" % (first, last)]
    else:
        if bar is None:
            raise RevisionError("this audition needs a bar")
        bar = max(1, min(int(bar), model.bars))
        start, end = _bar_frames(revision, bar)
        if kind == WITH_PREVIOUS and bar > 1:
            start, _ = _bar_frames(revision, bar - 1)
            evidence.append("bar %d is played before bar %d, so the change is "
                            "heard in its approach" % (bar - 1, bar))
        if kind == WITH_FOLLOWING and bar < model.bars:
            _, end = _bar_frames(revision, bar + 1)
            evidence.append("bar %d is played after bar %d, so the change is "
                            "heard in what it leads to" % (bar + 1, bar))
        if kind == PHRASE:
            # A phrase, as the composition itself defines one: the pattern
            # invocation that covers this bar on any channel. Falls back to
            # four bars when nothing covers it.
            span = _phrase_span(revision, bar)
            if span:
                start, end, name = span
                evidence.append("the phrase is pattern %r, which this "
                                "composition plays over frames %d to %d"
                                % (name, start, end))
            else:
                start, _ = _bar_frames(revision, bar)
                _, end = _bar_frames(revision,
                                     min(model.bars, bar + 3))
                evidence.append("no pattern invocation covers bar %d, so four "
                                "bars are used instead" % bar)
        if kind == EVENT:
            evidence.append("the bar containing the changed event; a single "
                            "event is too short to recognise on its own, so "
                            "its bar is the smallest honest unit")
        if not evidence:
            evidence.append("bar %d" % bar)

    start = max(0, int(round(start - pre)))
    end = int(round(end + post))
    evidence.append(
        "%.3g beat(s) of pre-roll and %.3g of post-roll, which is %d and %d "
        "frame(s) at this tempo"
        % ((DEFAULT_PREROLL_BEATS if preroll_beats is None
            else float(preroll_beats)),
           (DEFAULT_POSTROLL_BEATS if postroll_beats is None
            else float(postroll_beats)), round(pre), round(post)))
    evidence.append(
        "THE RENDER STARTS AT FRAME ZERO. Only the listening starts here, so "
        "every envelope, instrument, sustained note and loop state is what "
        "real playback would have produced at this point (§F.4).")
    return {
        "kind": kind,
        "revision_id": revision.revision_id,
        "bar": bar,
        "to_bar": to_bar,
        "start_frame": start,
        "end_frame": end,
        "start_seconds": round(start / 60.0988, 4),
        "end_seconds": round(end / 60.0988, 4),
        "loops_required": 2 if kind in (LOOP_SEAM, INTO_LOOP) else 1,
        "crosses_the_seam": end > length,
        "length_frames": length,
        "loop_frame": loop_frame,
        "loop_bar": loop_bar,
        "evidence": evidence,
    }


def _phrase_span(revision, bar):
    """The pattern invocation covering this bar, in frames."""
    model = revision.model
    tick = model.tick_of(bar)
    best = None
    for invocation in getattr(model, "invocations", []) or []:
        if invocation.start_tick <= tick < invocation.end_tick:
            span = invocation.end_tick - invocation.start_tick
            if best is None or span < (best.end_tick - best.start_tick):
                best = invocation
    if best is None:
        return None
    start_bar = model.bar_of(best.start_tick)
    end_bar = model.bar_of(max(best.start_tick, best.end_tick - 1)) + 1
    start = _frame_of(revision, start_bar)
    end = (_frame_of(revision, end_bar) if end_bar <= model.bars
           else revision.score.length_frames)
    return start, end, best.pattern


def audition_plan(a, b, kind=MEASURE, bar=None, to_bar=None, alignment=None,
                  preroll_beats=None, postroll_beats=None, loops=2):
    """The same passage in both candidates, each in its own frames.

    The bar numbers differ between candidates when an introduction has moved,
    so the plan maps the bar through the alignment rather than assuming that
    bar 8 of A and bar 8 of B are the same music.
    """
    alignment = alignment or align(a, b)
    bar_a = bar
    bar_b = bar
    if bar is not None:
        mapped = alignment.bar_in_b(bar)
        if mapped is not None:
            bar_b = mapped
        else:
            source = next((x for x, y in alignment.pairs if y == bar), None)
            if source is not None:
                bar_a = source
    return {
        "kind": kind,
        "alignment": alignment.to_dict(),
        "a": audition_range(a, kind=kind, bar=bar_a, to_bar=to_bar,
                            preroll_beats=preroll_beats,
                            postroll_beats=postroll_beats, loops=loops),
        "b": audition_range(b, kind=kind, bar=bar_b, to_bar=to_bar,
                            preroll_beats=preroll_beats,
                            postroll_beats=postroll_beats, loops=loops),
        "note": ("Bar numbers are mapped through the alignment: the same "
                 "music can sit at different bars in two candidates, and "
                 "auditioning bar 8 of each would then compare different "
                 "passages."),
    }


def channel_roles(a, b):
    """What each voice is for, from the compositions' own metadata (§F.3)."""
    defaults = {"pulse1": "lead melody",
                "pulse2": "harmony or counter-melody",
                "triangle": "bass or other assigned role",
                "noise": "percussion"}
    out = {}
    for channel in ("pulse1", "pulse2", "triangle", "noise"):
        declared = {}
        for side, revision in (("a", a), ("b", b)):
            roles = (revision.specification().get("channel_roles") or {})
            if roles.get(channel):
                declared[side] = roles[channel]
        out[channel] = {
            "default": defaults[channel],
            "declared": declared,
            "shown": (declared.get("a") or declared.get("b")
                      or defaults[channel]),
            "declared_by": sorted(declared),
            "used_in": [side for side, revision in (("a", a), ("b", b))
                        if channel in revision.model.channels],
        }
    return out
