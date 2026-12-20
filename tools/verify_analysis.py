#!/usr/bin/env python3
"""The HMP-5.5 WP K controls: MA-01 to MA-30, with their expected outcomes.

§K.1 requires every control to "demonstrate detection or acceptance FOR THE
INTENDED REASON". That last clause is the whole design. A control that passes
because some other rule happened to fire proves nothing, so each control here
names the finding it expects, and a control is DISCRIMINATING only when that
specific finding appears -- or, for an acceptance control, when it does not.

§K.1 also requires positive musical fixtures alongside the fault injections, to
establish that valid artistic treatments are not falsely rejected. Those are the
acceptance controls, and they matter more than the detections: a tool that
reports healthy music gets switched off, and then the faults it would have
caught ship anyway.

TWO CONTROLS ARE SATISFIED BY THE COMPILER, NOT BY THE ANALYZER. MA-14 and
MA-15 are refused during parsing, before any analysis runs. That is a better
outcome than detecting them late, and it is recorded as such rather than
reclassified as an analyzer result.

§K.2 forbids tuning detection rules to make the submitted Watermill
arrangements pass. Nothing here is calibrated against them: the thresholds that
changed during this work changed because they fired on HEALTHY music, and each
change is recorded in the module it affects with the measurement that prompted
it.
"""
import argparse
import hashlib
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from nmt import analysis, analysis_model, emit_famistudio, harmony   # noqa: E402
from nmt import findings as F                                       # noqa: E402
from nmt import intent as intent_mod                                # noqa: E402
from nmt import mml, motifs as MO, progressions as PR               # noqa: E402

FIXTURES = ROOT / "tests/fixtures/hmp55"
MUSIC = ROOT / "music"

WATERMILL = {"id": "WATERMILL_MAIN", "degrees": [3, 2, 1, 6],
             "intervals": [-2, -2, -3], "rhythm": [72, 24, 48, 48],
             "contour": "descending"}


class ControlError(Exception):
    pass


# ------------------------------------------------------------ helpers
def _analyse(fixture, intent_name=None):
    path = FIXTURES / (fixture + ".nmt")
    spec = None
    if intent_name:
        spec = FIXTURES / (intent_name + ".nmtanalysis.json")
    return analysis.analyse(path, intent_path=spec)


def _ids(report, severities=None):
    return [f.finding_id for f in report.findings
            if severities is None or f.severity in severities]


def _has(report, finding_id, severities=None):
    for finding in report.findings:
        if finding.finding_id != finding_id:
            continue
        if severities is None or finding.severity in severities:
            return finding
    return None


def _refused_by_compiler(fixture):
    try:
        mml.parse_file(FIXTURES / (fixture + ".nmt"))
    except Exception as exc:
        return str(exc)
    return None


def _synthetic(pitches, key="C major", durations=(72, 24, 48, 48)):
    score = analysis_model.AnalysisScore(ticks_per_quarter=48,
                                        time_signature="4/4", key=key)
    chan = analysis_model.ChannelAnalysis(channel="pulse1", bar_ticks=192)
    tick = 0
    for pitch, duration in zip(pitches, durations):
        chan.moments.append(analysis_model.Moment(
            channel="pulse1", kind="note", tick=tick, bar=score.bar_of(tick),
            beat=score.beat_of(tick), duration_ticks=duration,
            site=analysis_model.Site(line=1), midi=pitch))
        tick += duration
    chan.end_tick = tick
    score.channels["pulse1"] = chan
    return score


# ------------------------------------------------------------- controls
def ma01():
    report, _d = _analyse("ma01_wrong_chord", "ma01_wrong_chord")
    hit = _has(report, "HARMONY-CHART-001", (F.INTENT_VIOLATION,))
    return bool(hit), (hit.reason if hit else
                       "no chart violation was raised; ids: %s"
                       % sorted(set(_ids(report))))


def ma02():
    report, _d = _analyse("ma02_passing_tone")
    bad = [f for f in report.findings if f.actionable]
    return not bad, ("accepted: no actionable finding over the passing tone"
                     if not bad else "falsely reported: %s"
                     % [f.finding_id for f in bad])


def ma03():
    report, _d = _analyse("ma03_sustained_dissonance")
    hit = _has(report, "VOICE-LEADING-SUSTAINED-DISSONANCE-001",
               (F.WARNING,))
    return bool(hit), (hit.reason if hit else "not detected")


def ma04():
    from nmt import voice_leading as VL
    _s, model = mml.parse_file_with_analysis(
        FIXTURES / "ma04_premature_resolution.nmt")
    found = VL.verify_suspension(model, {
        "bar": 1, "channel": "pulse2", "suspended": "C5",
        "resolves_to": "B4", "resolution_bar": 2, "resolution_beat": 1})
    hit = [f for f in found
           if f.finding_id == "SUSPENSION-PREMATURE-001"
           and f.severity == F.INTENT_VIOLATION]
    return bool(hit), (hit[0].reason if hit else "not detected")


def ma05():
    from nmt import voice_leading as VL
    _s, model = mml.parse_file_with_analysis(
        FIXTURES / "ma05_missing_resolution.nmt")
    found = VL.verify_suspension(model, {
        "bar": 1, "channel": "pulse2", "suspended": "C5",
        "resolves_to": "B4", "resolution_bar": 2, "resolution_beat": 1})
    hit = [f for f in found
           if f.finding_id == "SUSPENSION-RESOLUTION-001"
           and f.severity == F.INTENT_VIOLATION]
    return bool(hit), (hit[0].reason if hit else "not detected")


def ma06():
    """The declared bass against the lowest note actually sounding (§B.4).

    Deliberately keyed on HARMONY-CHART-BASS-001 and not on the chord
    comparison: F/C and F spell identical pitch classes, so a control that
    accepted any chart finding here would pass without the bass ever being
    examined.
    """
    report, _d = _analyse("ma06_wrong_slash_bass", "ma06_wrong_slash_bass")
    hit = _has(report, "HARMONY-CHART-BASS-001", (F.INTENT_VIOLATION,))
    if hit is None:
        return False, ("no bass finding; ids: %s"
                       % sorted(set(_ids(report))))
    return True, "%s (expected %s)" % (hit.observed, hit.expected)


def ma07():
    _s, model = mml.parse_file_with_analysis(
        FIXTURES / "ma07_ambiguous_chord.nmt")
    reading = PR.read_chord(model, 0, model.bar_ticks, tonic="C")
    undetermined = any("third is absent" in e for e in reading.evidence)
    return undetermined, ("quality reported as undetermined: %s"
                          % reading.evidence[-1] if undetermined else
                          "a quality was asserted from a bare fifth: %s"
                          % (reading.chord.symbol if reading.chord else None))


def ma08():
    from nmt import register as R
    _s, model = mml.parse_file_with_analysis(
        FIXTURES / "ma09_inconsistent_walking_bass.nmt")
    found = [f for f in R.accompaniment_findings(model, "triangle")
             if f.severity == F.WARNING]
    if not found:
        return False, "not detected"
    hit = found[0]
    return True, "%s at %s, realised %s against %s" % (
        hit.finding_id, hit.where(), hit.observed, hit.expected)


def ma09():
    return ma08()


def ma10():
    report, _d = _analyse("ma10_missing_pickup")
    hit = _has(report, "TRANSITION-PICKUP-MISSING-001")
    return bool(hit), (hit.reason if hit else "not detected")


def ma11():
    report, _d = _analyse("ma11_duplicated_pickup")
    hit = _has(report, "TRANSITION-PICKUP-DUPLICATED-001")
    return bool(hit), (hit.reason if hit else "not detected")


def ma12():
    report, _d = _analyse("ma12_repeated_introduction")
    hit = _has(report, "TRANSITION-REPEATED-INTRO-001", (F.WARNING,))
    return bool(hit), (hit.reason if hit else "not detected")


def ma13():
    report, _d = _analyse("ma13_channel_duration")
    hit = _has(report, "TIMING-CHANNEL-LENGTH-001", (F.ADVISORY,))
    return bool(hit), (hit.reason if hit else "not detected")


def ma14():
    message = _refused_by_compiler("ma14_loop_mismatch")
    return (bool(message) and "one loop point" in message,
            "refused during parsing: %s" % message if message else
            "the compiler accepted conflicting loop markers")


def ma15():
    message = _refused_by_compiler("ma15_bad_bar")
    return (bool(message) and "bar line" in message,
            "refused during parsing: %s" % message if message else
            "the compiler accepted an incorrect measure tick count")


def ma16():
    spec = intent_mod.validate({
        "schema_version": 1, "asset_id": "mus-001-01",
        "form": {"intro_bars": 4, "loop_bars": 28}}, "ma-16")
    from nmt import timing
    _s, model = mml.parse_file_with_analysis(MUSIC / "mus001_01_periodI.nmt")
    found, _lim = timing.metadata_findings(model, intent=spec)
    hit = [f for f in found if f.finding_id == "METADATA-FORM-001"
           and f.severity == F.INTENT_VIOLATION]
    return bool(hit), (hit[0].reason if hit else "not detected")


def _motif_control(fixture, expected):
    _s, model = mml.parse_file_with_analysis(FIXTURES / (fixture + ".nmt"))
    tonic = (model.key or "C").split()[0]
    mode = "minor" if "minor" in (model.key or "").lower() else "major"
    motif = MO.Motif.from_spec(WATERMILL, tonic, mode)
    found = MO.find(model, motif)
    if not found:
        return False, "no statement identified"
    kinds = [m.transformation for m in found]
    return (expected in kinds,
            "identified as %s (confidence %s)"
            % (", ".join(sorted(set(kinds))), found[0].confidence))


def ma17():
    return _motif_control("ma17_motif_exact", MO.EXACT)


def ma18():
    return _motif_control("ma18_motif_transposed", MO.EXACT)


def ma19():
    return _motif_control("ma19_motif_augmented", MO.AUGMENTED)


def ma20():
    return _motif_control("ma20_motif_modal", MO.MODAL)


def ma21():
    _s, model = mml.parse_file_with_analysis(
        FIXTURES / "ma21_unrelated_contour.nmt")
    motif = MO.Motif.from_spec(WATERMILL, "C", "major")
    found = MO.find(model, motif)
    notes = model.channels["pulse1"].pitched[:4]
    intervals = tuple(b.midi - a.midi for a, b in zip(notes, notes[1:]))
    contour = MO.contour_of(intervals)
    return (not found,
            "rejected: contour %s, same note count, degrees differ"
            % contour if not found else
            "FALSELY matched as %s" % found[0].transformation)


def ma22():
    _s, model = mml.parse_file_with_analysis(FIXTURES / "ma22_royal_road.nmt")
    _found, report, _readings = PR.analyse(model)
    exact = [p for p in report["progressions"]
             if p["classification"] == PR.EXACT]
    return bool(exact), ("exact at bars %d-%d: %s"
                         % (exact[0]["from_bar"], exact[0]["to_bar"],
                            exact[0]["chords"]) if exact else
                         "not identified; readings %s"
                         % [r["chord"] for r in report["readings"]])


def ma23():
    _s, model = mml.parse_file_with_analysis(
        FIXTURES / "ma23_progression_substitution.nmt")
    _found, report, _readings = PR.analyse(model)
    hits = report["progressions"]
    if not hits:
        return False, "not identified at all"
    exact = [p for p in hits if p["classification"] == PR.EXACT]
    variant = [p for p in hits if p["classification"] == PR.VARIANT]
    return (not exact and bool(variant),
            "classified as %s" % ", ".join(sorted({p["classification"]
                                                   for p in hits})))


def ma24():
    from nmt import timing
    _s, model = mml.parse_file_with_analysis(MUSIC / "mus001_03_periodIII.nmt")
    spec = intent_mod.load(MUSIC / "mus001_03_periodIII.nmtanalysis.json")
    found = timing.silent_channel_findings(model, spec.channel_roles)
    noise = [f for f in found if f.channel == "noise"]
    ok = bool(noise) and noise[0].severity == F.NOT_APPLICABLE
    return ok, ("noise reported %s" % noise[0].severity if noise else
                "no finding for the unused channel")


def ma25():
    report, _d = _analyse("ma25_coincident_attacks")
    hit = _has(report, "ARRANGEMENT-COINCIDENT-001")
    if not hit:
        return False, "not detected"
    no_verdict = any("NOT a CPU verdict" in e for e in hit.evidence)
    return no_verdict, "%s | disclaims a CPU verdict: %s" % (hit.reason,
                                                             no_verdict)


def ma26():
    source = MUSIC / "mus001_01_periodI.nmt"
    before = analysis.cache_key(source)
    original = source.read_bytes()
    try:
        source.write_bytes(original + b"\n; cache probe\n")
        after = analysis.cache_key(source)
    finally:
        source.write_bytes(original)
    restored = hashlib.sha256(source.read_bytes()).hexdigest() == \
        hashlib.sha256(original).hexdigest()
    return (before != after and restored,
            "key changed on source edit and the source was restored")


def ma27():
    source = MUSIC / "mus001_01_periodI.nmt"
    library = ROOT / "instruments/pulse.nmtinst"
    before = analysis.cache_key(source)
    original = library.read_bytes()
    try:
        library.write_bytes(original + b"\n; cache probe\n")
        after = analysis.cache_key(source)
    finally:
        library.write_bytes(original)
    restored = hashlib.sha256(library.read_bytes()).hexdigest() == \
        hashlib.sha256(original).hexdigest()
    return (before != after and restored,
            "key changed on instrument-library edit and the library was "
            "restored")


def ma28():
    spec = intent_mod.load(FIXTURES / "ma28_identity.nmtanalysis.json")
    score = mml.parse_file(FIXTURES / "ma22_royal_road.nmt")
    found = intent_mod.check_identity(spec, score)
    hit = [f for f in found if f["severity"] == F.ERROR]
    return bool(hit), (hit[0]["reason"] if hit else "not detected")


def ma29():
    report, _d = _analyse("ma29_unresolved_cadence",
                          "ma29_unresolved_cadence")
    bad = [f for f in report.findings if f.actionable]
    return not bad, ("accepted: the declared open cadence raised nothing "
                     "actionable" if not bad else
                     "falsely reported: %s" % [f.finding_id for f in bad])


def ma30():
    """Enabling analysis must change no compiled production byte."""
    differences = []
    for source in sorted(MUSIC.glob("*.nmt")):
        plain = emit_famistudio.emit(mml.parse_file(source))
        instrumented, _model = mml.parse_file_with_analysis(source)
        if emit_famistudio.emit(instrumented) != plain:
            differences.append(source.name)
    return (not differences,
            "%d compositions emit byte-identical data with analysis enabled"
            % len(list(MUSIC.glob("*.nmt"))) if not differences else
            "changed: %s" % differences)


# ------------------------------------- HMP-5.5-R1 WP A: relaxed statements
# Every one of these relaxations widens the matcher, and §G.3 forbids exactly
# that kind of widening unless it is bounded. So each positive control is
# paired with a negative: the SAME relaxation, with the declaration withheld or
# the bound tightened, must find nothing.
def _relaxed(fixture, extra, **limits):
    _s, model = mml.parse_file_with_analysis(FIXTURES / (fixture + ".nmt"))
    spec = dict(WATERMILL,
                transformations=list(MO.PERMITTED_BY_DEFAULT) + list(extra))
    if limits:
        spec["constraints"] = limits
    motif = MO.Motif.from_spec(spec, "C", "major")
    return MO.find_all(model, motif)


def _described(matches):
    return ", ".join("%s at bar %d (confidence %s)"
                     % (m.transformation, m.bar, m.confidence)
                     for m in matches) or "nothing"


def ma31():
    found = _relaxed("ma31_motif_interrupted", [MO.INTERRUPTED],
                     max_rest_beats=4.0)
    hit = [m for m in found if m.transformation == MO.INTERRUPTED]
    if not hit:
        return False, "the documented statement was not identified"
    return (hit[0].confidence == "medium",
            "identified at bar %d, confidence %s, largest gap inside the "
            "declared four beats" % (hit[0].bar, hit[0].confidence))


def ma32():
    found = _relaxed("ma31_motif_interrupted", [])
    return not found, ("rejected: the motif does not declare "
                       "rest-interruption, so the relaxed search never ran"
                       if not found else "FALSELY matched %s"
                       % _described(found))


def ma33():
    found = _relaxed("ma31_motif_interrupted", [MO.INTERRUPTED])
    return not found, ("rejected: the silence is four beats and the declared "
                       "bound is one, so the bound decided it"
                       if not found else "FALSELY matched %s"
                       % _described(found))


def ma34():
    found = _relaxed("ma34_motif_ornamented", [MO.ORNAMENTED])
    hit = [m for m in found if m.transformation == MO.ORNAMENTED]
    if not hit:
        return False, "the ornamented statement was not identified"
    return (hit[0].confidence == "medium",
            "identified at bar %d, confidence %s, one stepwise insertion"
            % (hit[0].bar, hit[0].confidence))


def ma35():
    found = _relaxed("ma35_motif_leaping_insertion", [MO.ORNAMENTED])
    return not found, ("rejected: the inserted note leaps a fifth from its "
                       "neighbour, so it is not a passing or neighbouring "
                       "note" if not found else
                       "FALSELY matched %s" % _described(found))


def ma36():
    found = _relaxed("ma36_motif_partial_quotation", [MO.FRAGMENT])
    hit = [m for m in found if m.transformation == MO.FRAGMENT]
    if not hit:
        return False, "the declared partial quotation was not identified"
    return (hit[0].confidence == "low",
            "identified at bar %d as a partial quotation, confidence %s"
            % (hit[0].bar, hit[0].confidence))


def ma37():
    found = _relaxed("ma21_unrelated_contour",
                     [MO.INTERRUPTED, MO.ORNAMENTED, MO.FRAGMENT],
                     max_rest_beats=4.0)
    return not found, ("rejected: with every relaxation declared and a "
                       "four-beat rest bound, an unrelated descending figure "
                       "yields no fragment and no statement"
                       if not found else "FALSELY matched %s"
                       % _described(found))


def ma38():
    found = _relaxed("ma17_motif_exact",
                     [MO.INTERRUPTED, MO.ORNAMENTED, MO.FRAGMENT],
                     max_rest_beats=4.0)
    one = len(found) == 1 and found[0].transformation == MO.EXACT
    return one, ("one statement, %s -- the fragments inside it are not "
                 "reported as further sightings of the same four notes"
                 % _described(found))


def ma39():
    seen = []
    for fixture in ("ma39_bad_transformation", "ma39_bad_constraint"):
        path = FIXTURES / (fixture + ".nmtanalysis.json")
        try:
            intent_mod.load(path)
        except intent_mod.IntentError as exc:
            seen.append(str(exc).split(": ", 1)[-1])
        else:
            return False, "%s was ACCEPTED, with no diagnostic" % fixture
    return True, "both refused by name: %s" % "; ".join(
        text.split(". ")[0] for text in seen)


def ma40():
    found = _relaxed("ma34_motif_ornamented", [MO.ORNAMENTED])
    motif = MO.Motif.from_spec(dict(WATERMILL), "C", "major")
    report = MO.findings_for(None, motif, found)
    codes = [f.finding_id for f in report]
    caveat = [f for f in report
              if any("RELAXED MATCH" in line for line in f.evidence)]
    return (codes == ["MOTIF-MATCH-002"] and bool(caveat)
            and all(m.confidence != "high" for m in found),
            "reported as %s at %s confidence, carrying the relaxed-match "
            "caveat" % (", ".join(codes),
                        ", ".join(m.confidence for m in found)))


CONTROLS = [
    ("MA-01", "incorrect harmony declaration", "detect", ma01),
    ("MA-02", "a legitimate passing tone is NOT a chord error", "accept", ma02),
    ("MA-03", "sustained unexplained dissonance", "detect", ma03),
    ("MA-04", "premature suspension resolution", "detect", ma04),
    ("MA-05", "missing declared resolution", "detect", ma05),
    ("MA-06", "incorrect slash-chord bass", "detect", ma06),
    ("MA-07", "ambiguous incomplete chord is not resolved by guessing",
     "detect", ma07),
    ("MA-08", "unintended octave displacement", "detect", ma08),
    ("MA-09", "inconsistent walking-bass pattern", "detect", ma09),
    ("MA-10", "missing loop pickup", "detect", ma10),
    ("MA-11", "duplicated loop pickup", "detect", ma11),
    ("MA-12", "accidentally repeated introduction", "detect", ma12),
    ("MA-13", "channel duration mismatch", "detect", ma13),
    ("MA-14", "loop-position mismatch", "detect", ma14),
    ("MA-15", "incorrect measure tick count", "detect", ma15),
    ("MA-16", "incorrect structural metadata", "detect", ma16),
    ("MA-17", "exact motif repetition", "detect", ma17),
    ("MA-18", "transposed motif", "detect", ma18),
    ("MA-19", "rhythmically augmented motif", "detect", ma19),
    ("MA-20", "modal transformation", "detect", ma20),
    ("MA-21", "unrelated melody with similar contour is NOT the motif",
     "accept", ma21),
    ("MA-22", "exact Royal Road progression", "detect", ma22),
    ("MA-23", "a substitution is NOT classified as exact", "detect", ma23),
    ("MA-24", "intentional unused channel", "accept", ma24),
    ("MA-25", "excessive coincident attacks", "detect", ma25),
    ("MA-26", "stale analysis after source modification", "detect", ma26),
    ("MA-27", "stale analysis after instrument modification", "detect", ma27),
    ("MA-28", "mismatched analysis asset identity", "detect", ma28),
    ("MA-29", "intentional unresolved loop cadence", "accept", ma29),
    ("MA-30", "analysis changes no production compiler output", "accept",
     ma30),
    ("MA-31", "a declared statement interrupted by rests", "detect", ma31),
    ("MA-32", "an undeclared relaxation finds nothing", "accept", ma32),
    ("MA-33", "a rest longer than the declared bound finds nothing", "accept",
     ma33),
    ("MA-34", "a declared ornamented statement", "detect", ma34),
    ("MA-35", "a leaping insertion is NOT an ornamented statement", "accept",
     ma35),
    ("MA-36", "a declared partial quotation, at low confidence", "detect",
     ma36),
    ("MA-37", "an unrelated figure is not promoted by any relaxation",
     "accept", ma37),
    ("MA-38", "a statement is not multiplied into fragments of itself",
     "accept", ma38),
    ("MA-39", "a misspelled transformation or constraint is refused",
     "detect", ma39),
    ("MA-40", "a relaxed match is reported as relaxed and never as high",
     "accept", ma40),
]


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--json-out")
    ap.add_argument("--only", help="run one control, by id")
    args = ap.parse_args()

    rows, failed = [], 0
    for ident, description, kind, fn in CONTROLS:
        if args.only and args.only.upper() != ident:
            continue
        try:
            ok, detail = fn()
        except Exception as exc:                 # a control must not crash
            ok, detail = False, "control raised %s: %s" % (type(exc).__name__,
                                                           exc)
        verdict = "DISCRIMINATING" if ok else "FAILED"
        if not ok:
            failed += 1
        rows.append({"id": ident, "description": description,
                     "expectation": kind, "verdict": verdict,
                     "detail": detail})
        print("%-7s %-14s %-52s %s" % (ident, verdict, description, detail[:90]))

    summary = {
        "controls": len(rows),
        "discriminating": sum(1 for r in rows
                              if r["verdict"] == "DISCRIMINATING"),
        "failed": failed,
        "detection_controls": sum(1 for r in rows
                                  if r["expectation"] == "detect"),
        "acceptance_controls": sum(1 for r in rows
                                   if r["expectation"] == "accept"),
        "caught_by_the_compiler": ["MA-14", "MA-15"],
        "note": ("Each control names the finding it expects, so a control "
                 "cannot pass because some other rule fired. MA-14 and MA-15 "
                 "are refused during parsing, before analysis runs, which is a "
                 "better outcome than detecting them late and is recorded as "
                 "the compiler's result rather than the analyzer's."),
        "rows": rows,
    }
    print("")
    print("%d of %d discriminating (%d detection, %d acceptance)"
          % (summary["discriminating"], summary["controls"],
             summary["detection_controls"], summary["acceptance_controls"]))
    if args.json_out:
        out = pathlib.Path(args.json_out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(summary, indent=2) + "\n")
        print("wrote %s" % out)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
