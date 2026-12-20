"""The orchestrator: run every analyzer over one composition.

HMP-5.5. The command line, NMT Studio and the case study all call this, so they
cannot disagree about what a composition's analysis says.

TWO RULES IT EXISTS TO HOLD.

  * A CHECK THAT DID NOT RUN IS NAMED. §5 requires analysis without an intent
    specification to remain useful "with unsupported intent-dependent checks
    clearly identified". A composer must be able to tell a clean result from an
    absent one, so every skipped check is recorded by name with the reason, and
    the totals exclude them (§4).

  * THE VERDICT IS NOT APPROVAL. §2.10 states that the absence of detected
    problems does not constitute artistic approval, and §2.1 keeps musical
    analysis separate from runtime qualification. A composition may be
    production-qualified and still need musical review, or the reverse. The
    report says which question it answered.

CACHING. §6 asks that repeated analysis reuse valid cached results and that
invalidation cover every relevant dependency. The key covers the composition,
every instrument library it imports, the intent specification, and the analyzer
modules themselves -- so editing a rule invalidates the cache, which is the case
that is easy to forget and embarrassing to ship.
"""
import hashlib
import json
import pathlib
import time

from . import analysis_model
from . import arrangement
from . import findings as F
from . import harmony as H
from . import intent as intent_mod
from . import mml
from . import motifs as motifs_mod
from . import progressions
from . import register
from . import timing
from . import transitions
from . import voice_leading

ANALYZER_VERSION = 1

# Every module whose behaviour could change a finding. Hashed into the cache
# key so that editing a rule invalidates cached analysis.
ANALYZER_MODULES = (
    "analysis_model.py", "arrangement.py", "findings.py", "harmony.py",
    "intent.py", "motifs.py", "progressions.py", "register.py", "timing.py",
    "transitions.py", "voice_leading.py", "analysis.py",
)


class AnalysisError(Exception):
    pass


def cache_key(source, intent_path=None):
    """What this analysis depends on (§6)."""
    digest = hashlib.sha256()
    here = pathlib.Path(__file__).resolve().parent
    source = pathlib.Path(source)
    digest.update(b"nmt-analysis-v%d\0" % ANALYZER_VERSION)
    for path in mml.source_files(source):
        # A dependency may be a DIRECTORY: `#IMPORT instruments` names a folder
        # of libraries, and every file in it can change what the composition
        # means. Hashed in sorted order so the key is stable.
        p = pathlib.Path(path)
        files = sorted(p.rglob("*.nmtinst")) if p.is_dir() else [p]
        for f in files:
            digest.update(f.name.encode() + b"\0")
            digest.update(f.read_bytes())
    if intent_path:
        p = pathlib.Path(intent_path)
        digest.update(b"intent\0" + p.read_bytes())
    for name in ANALYZER_MODULES:
        digest.update(name.encode() + b"\0")
        digest.update((here / name).read_bytes())
    return digest.hexdigest()


def analyse(source, *, intent_path=None, per_bar=1, motifs=(),
            cpu_report=None):
    """Run every analyzer over one composition. Returns (Report, details)."""
    source = pathlib.Path(source)
    started = time.time()
    score, model = mml.parse_file_with_analysis(source)

    spec, how = intent_mod.load_for(source, intent_path)
    report = F.Report(asset_id=model.asset_id or score.asset_id,
                      source=source.as_posix(),
                      source_revision=score.source_revision,
                      analyzer_version=ANALYZER_VERSION)
    details = {"intent": {"present": spec is not None, "source": how}}

    if spec is not None:
        report.extend(_specification_findings(spec, score))
        details["intent"]["declared"] = spec.to_dict()
    else:
        report.unavailable(
            "every intent-dependent check",
            "no analysis specification accompanies this composition. "
            "Everything that can be established from the music alone was "
            "analysed; declared chord charts, suspensions, register bounds, "
            "channel roles, progressions and motifs were not, because nothing "
            "declared them.")

    # --- WP F: time, alignment, metadata -------------------------------
    found, limitations = timing.analyse(model, intent=spec)
    report.extend(found)
    report.limitations.extend(limitations)

    # --- WP C: voice leading -------------------------------------------
    for channel in model.pitched_channels:
        report.extend(voice_leading.melodic_findings(model, channel,
                                                     intent=spec))
    pitched = model.pitched_channels
    for i, a in enumerate(pitched):
        for b in pitched[i + 1:]:
            found, unavailable = voice_leading.motion_between(model, a, b,
                                                              intent=spec)
            report.extend(found)
            for item in unavailable:
                report.unavailable(item["check"], item["because"])
            report.extend(voice_leading.sustained_dissonances(model, a, b,
                                                              intent=spec))
    roles = (spec.channel_roles if spec is not None else {}) or {}
    melody = next((c for c, r in roles.items() if r == "melody"), None)
    bass = next((c for c, r in roles.items() if r == "bass"), None)
    if melody and bass and melody in pitched and bass in pitched:
        report.extend(voice_leading.crossings(model, melody, bass,
                                              intent=spec))
    else:
        report.unavailable(
            "VOICE-LEADING-CROSSING",
            "no specification declares which channel is the melody and which "
            "is the bass, and a crossing is only meaningful between voices "
            "with known roles")

    if spec is not None and spec.suspensions:
        for declared in spec.suspensions:
            report.extend(voice_leading.verify_suspension(model, declared))
    elif spec is not None:
        report.unavailable("SUSPENSION verification",
                           "the specification declares no suspensions")

    # --- WP D: register and accompaniment ------------------------------
    profiles = {}
    for channel in model.pitched_channels:
        found, profile = register.register_findings(model, channel,
                                                    intent=spec)
        report.extend(found)
        profiles[channel] = profile.to_dict()
        report.extend(register.accompaniment_findings(model, channel))
        report.extend(register.hardware_findings(model, channel))
    details["register_profiles"] = profiles

    # --- WP E: transitions ----------------------------------------------
    found, unavailable, seams = transitions.analyse(model, intent=spec)
    report.extend(found)
    for item in unavailable:
        report.unavailable(item["check"], item["because"])
    details["seams"] = [s.to_dict() for s in seams]

    # --- WP H: progressions ----------------------------------------------
    found, harmonic, readings = progressions.analyse(model, intent=spec,
                                                     per_bar=per_bar)
    report.extend(found)
    details["harmony"] = harmonic
    if "unavailable" in harmonic:
        report.unavailable("PROGRESSION and chord-chart analysis",
                           harmonic["unavailable"])

    # --- WP B: the declared chord chart ----------------------------------
    if spec is not None and spec.chord_chart:
        report.extend(_chart_findings(model, spec, readings))
    elif spec is not None:
        report.unavailable("HARMONY chord-chart comparison",
                           "the specification declares no chord chart, so the "
                           "inferred harmony has nothing to be compared with")

    # --- WP G: motifs -----------------------------------------------------
    declared_motifs = list(motifs)
    if spec is not None:
        tonic = spec.tonic or _tonic_of(model)
        mode = spec.mode or _mode_of(model)
        for row in spec.motifs:
            declared_motifs.append(motifs_mod.Motif.from_spec(row, tonic,
                                                              mode))
    if declared_motifs:
        matches = {}
        for motif in declared_motifs:
            # HMP-5.5-R1 WP A: `find_all` adds the relaxed forms -- fragments,
            # statements broken by silence, ornamented statements -- but only
            # the ones this motif's own declaration permits, inside the bounds
            # it sets. A motif that declares nothing extra gets exactly what
            # `find` returned before.
            found_matches = motifs_mod.find_all(model, motif)
            matches[motif.id] = [m.to_dict() for m in found_matches]
            report.extend(motifs_mod.findings_for(model, motif, found_matches,
                                                  intent=spec))
        details["motifs"] = matches
    else:
        report.unavailable("MOTIF recognition",
                           "no motif is declared, and this analyzer does not "
                           "invent themes to look for")

    # --- WP I: arrangement -------------------------------------------------
    found, arrange = arrangement.analyse(model, intent=spec,
                                         cpu_report=cpu_report)
    report.extend(found)
    details["arrangement"] = arrange

    # --- documented exceptions (§4.2) --------------------------------------
    details["exceptions_applied"] = report.apply_exceptions(spec)

    # --- HMP-5.5-R1 WP B: a finding must be navigable -----------------------
    # A finding carries a bar and a beat because that is how a musician names a
    # place. Playing it back needs a FRAME, and only the parser's clock can
    # convert the two -- a tempo change makes any linear guess wrong. Most
    # findings are built from a bar alone, so the frame is filled in here,
    # once, from the model that knows the clock. The bar index is published
    # alongside so the interface can resolve a REGION, not just a point.
    # SECTION IS ONE THING OR IT IS USELESS AS A FILTER (WP E). A declared
    # form names the sections of the piece by bar range, so a finding with a
    # bar belongs to exactly one of them, and that is what the field carries
    # whenever a form is declared. The seam label a transition finding carried
    # before survives in its reason, where it describes the seam rather than
    # pretending to be a section of the music.
    declared_sections = spec.sections if spec is not None else []

    def section_of(bar):
        for row in declared_sections:
            start = row.get("from_bar")
            end = row.get("to_bar", start)
            if start is None:
                continue
            if start <= bar <= (end if end is not None else start):
                return row.get("name")
        return None

    for finding in report.findings:
        if finding.frame is None and finding.bar:
            finding.frame = model.frame_of_bar(finding.bar,
                                               finding.beat or 1.0)
        if finding.tick is None and finding.bar:
            finding.tick = model.tick_of(finding.bar, finding.beat or 1.0)
        if finding.bar:
            named = section_of(finding.bar)
            if named:
                finding.section = named
    details["bars"] = [{"bar": bar, "tick": model.tick_of(bar),
                        "frame": model.frame_of_bar(bar)}
                       for bar in range(1, model.bars + 2)]

    details["coverage"] = _coverage(report, details, model, spec)
    details["seconds"] = round(time.time() - started, 3)
    details["analysis_model"] = model.to_dict()
    details["scope"] = (
        "This is MUSICAL analysis. It is independent of runtime qualification "
        "(section 2.1): a composition may be production-qualified and still "
        "need musical review, or need none and not be qualified. The "
        "production verdict comes from tools/cpu_budget.py and the "
        "silent-channel gate, not from here.")
    return report, details


def _coverage(report, details, model, spec):
    """HOW MUCH OF THE MUSIC WAS ACTUALLY CLASSIFIED (HMP-5.5-R1 WP E).

    A report that lists eleven findings tells a reader what was found and
    nothing at all about what was looked at. "No problems detected" over a
    harmony the analyzer could read in ten of twenty-eight places is a much
    weaker statement than the same words over twenty-eight of twenty-eight,
    and the difference has to be on the page, with the DENOMINATOR, or the
    reader cannot tell the two apart.

    Nothing here is a score. Every figure is a count over a named total.
    """
    harmony = details.get("harmony") or {}
    units = harmony.get("harmonic_units") or 0
    read = harmony.get("units_with_a_reading") or 0
    sections = {}
    for row in (spec.sections if spec is not None else []):
        name = row.get("name")
        sections[name] = {"section": name, "from_bar": row.get("from_bar"),
                          "to_bar": row.get("to_bar"), "findings": 0,
                          "actionable": 0, "declared": True}
    for finding in report.findings:
        name = finding.section or "(no section declared)"
        row = sections.setdefault(name, {"section": name, "from_bar": None,
                                         "to_bar": None, "findings": 0,
                                         "actionable": 0, "declared": False})
        row["findings"] += 1
        if finding.severity in F.ACTIONABLE:
            row["actionable"] += 1
    categories = {}
    for category, group in report.by_category().items():
        categories[category] = {
            "findings": len(group),
            "actionable": sum(1 for f in group
                              if f.severity in F.ACTIONABLE),
            "pass": sum(1 for f in group if f.severity == F.PASS),
        }
    declared = spec.to_dict()["declared_fields"] if spec is not None else []
    status = spec.status if spec is not None else "absent"
    return {
        "harmonic": {
            "units": units,
            "classified": read,
            "unclassified": max(0, units - read),
            "percent_classified": (round(100.0 * read / units, 1)
                                   if units else None),
            "denominator_note": (
                "A harmonic unit is one place the harmony could change -- "
                "%d of them here, one per declared chord position or per bar "
                "where none is declared. %d could be read from the sounding "
                "pitches and %d could not, usually because the third is "
                "absent and the quality cannot be determined from the music."
                % (units, read, max(0, units - read))),
        },
        "bars": model.bars,
        "pitched_channels": list(model.pitched_channels),
        "sections": sorted(sections.values(),
                           key=lambda r: (r["from_bar"] is None,
                                          r["from_bar"] or 0, r["section"])),
        "categories": categories,
        "unavailable_categories": list(report.not_applicable),
        "specification": {
            "present": spec is not None,
            "status": status,
            "declared_fields": declared,
            "intentions": ("PROPOSED, awaiting confirmation"
                           if status == "proposed" else
                           "APPROVED" if status == "approved" else
                           "declared, but not stated to be approved"
                           if spec is not None else
                           "none declared"),
            "note": (spec.status_note() if spec is not None else
                     "No specification accompanies this composition, so every "
                     "intent-dependent check was skipped rather than guessed "
                     "at. Nothing below is a claim about what was intended."),
        },
        "note": ("Coverage is a count over a named total, never a score. A "
                 "check that did not run is listed by name above; a category "
                 "with no findings had nothing to report, which is not the "
                 "same as not having been examined."),
    }


def _specification_findings(spec, score):
    """Findings about the specification itself."""
    out = []
    for finding in intent_mod.check_identity(spec, score):
        out.append(F.Finding(
            finding["finding_id"], finding["severity"], finding["reason"],
            category="specification", confidence=finding["confidence"],
            observed=finding.get("observed"),
            expected=finding.get("expected"),
            evidence=["the specification and the composition each declare an "
                      "asset id, and they must name the same work"]))
    for contradiction in spec.contradictions:
        out.append(F.Finding(
            "INTENT-CONTRADICTION-001", F.ERROR,
            contradiction["problem"], category="specification",
            confidence="high",
            evidence=["fields: %s" % ", ".join(contradiction["fields"]),
                      contradiction["effect"]],
            remedy=contradiction["remedy"]))
    return out


def _chart_findings(model, spec, readings):
    """The declared chord chart against the inferred harmony (§B.4)."""
    out = []
    by_bar = {}
    for reading in readings:
        by_bar.setdefault(reading.bar, reading)
    for entry in spec.chord_chart:
        bar = entry["bar"]
        reading = by_bar.get(bar)
        try:
            declared = H.parse_chord(entry["chord"])
        except H.HarmonyError as exc:
            out.append(F.Finding(
                "HARMONY-CHART-SYNTAX-001", F.ERROR, str(exc),
                category="harmony", bar=bar,
                evidence=["the chart entry for bar %d could not be read" % bar],
                remedy="correct the chord symbol"))
            continue
        if reading is None or reading.chord is None:
            out.append(F.Finding(
                "HARMONY-CHART-001", F.INCONCLUSIVE,
                "the chart declares %s at bar %d and the music there is too "
                "thin to spell a chord" % (declared.symbol, bar),
                category="harmony", bar=bar, confidence="medium",
                expected=declared.symbol,
                evidence=["no chord could be inferred for this bar",
                          "that is not evidence the declared chord is absent"]))
            continue
        same_root = reading.chord.root_pc == declared.root_pc
        same_set = set(reading.chord.pitch_classes) == \
            set(declared.pitch_classes)

        # THE DECLARED BASS, against the lowest note actually sounding.
        # Section B.4 requires an F/C declaration to examine all pitched voices
        # and the actual lowest sounding note, and the pitch-class comparison
        # above cannot do it: F/C and F spell identical pitch classes and differ
        # only in which voice is underneath. Control MA-06 exists for this and
        # found it missing.
        if declared.is_inverted and reading.lowest is not None:
            if reading.lowest % 12 != declared.bass_pc:
                out.append(F.Finding(
                    "HARMONY-CHART-BASS-001", F.INTENT_VIOLATION,
                    "bar %d declares %s and the lowest sounding voice is %s"
                    % (bar, declared.symbol, H.midi_name(reading.lowest)),
                    category="harmony", bar=bar,
                    confidence=reading.confidence,
                    observed=H.midi_name(reading.lowest),
                    expected="%s in the bass" % declared.bass,
                    evidence=[
                        "the chart declares %s, which asks for %s underneath"
                        % (declared.symbol, declared.bass),
                        "the lowest note sounding across every pitched voice "
                        "is %s" % H.midi_name(reading.lowest),
                        "the chord's pitch classes are %s either way, so only "
                        "the bass distinguishes the declared voicing"
                        % ", ".join(declared.spelled()),
                    ],
                    remedy="move the declared bass note into the lowest voice, "
                           "or correct the inversion in the chart"))
            else:
                out.append(F.Finding(
                    "HARMONY-CHART-BASS-001", F.PASS,
                    "bar %d sounds %s in the bass as declared"
                    % (bar, declared.bass), category="harmony", bar=bar,
                    evidence=["the lowest sounding voice is %s"
                              % H.midi_name(reading.lowest)]))

        if same_root and same_set:
            out.append(F.Finding(
                "HARMONY-CHART-001", F.PASS,
                "bar %d spells %s as declared" % (bar, declared.symbol),
                category="harmony", bar=bar, confidence=reading.confidence,
                evidence=reading.evidence))
        elif same_root:
            out.append(F.Finding(
                "HARMONY-CHART-001", F.ADVISORY,
                "bar %d declares %s and spells %s: the same root with a "
                "different extension" % (bar, declared.symbol,
                                         reading.chord.symbol),
                category="harmony", bar=bar, confidence=reading.confidence,
                observed=reading.chord.symbol, expected=declared.symbol,
                evidence=reading.evidence + [
                    "a chart states FUNCTION and the music spells a SONORITY; "
                    "an added sixth or seventh over the declared root is "
                    "usually the arrangement, not a disagreement"]))
        else:
            out.append(F.Finding(
                "HARMONY-CHART-001", F.INTENT_VIOLATION,
                "bar %d declares %s and spells %s" % (bar, declared.symbol,
                                                      reading.chord.symbol),
                category="harmony", bar=bar, confidence=reading.confidence,
                observed=reading.chord.symbol, expected=declared.symbol,
                evidence=reading.evidence + [
                    "the roots differ: %s declared against %s observed"
                    % (declared.root, reading.chord.root)],
                remedy="correct the chart, or the music"))
    return out


def _tonic_of(model):
    key = (model.key or "").strip()
    if not key:
        return None
    token = key.split()[0]
    try:
        H.pitch_class(token)
    except H.HarmonyError:
        return None
    return token


def _mode_of(model):
    return "minor" if "minor" in (model.key or "").lower() else "major"


# ------------------------------------------------------------- series
def analyse_series(sources, *, intent_paths=None, motifs=()):
    """Several compositions, plus what they share (§L.3)."""
    intent_paths = intent_paths or {}
    reports = {}
    for source in sources:
        source = pathlib.Path(source)
        report, details = analyse(source,
                                  intent_path=intent_paths.get(str(source)),
                                  motifs=motifs)
        reports[source.as_posix()] = {"report": report, "details": details}
    return reports, _series_comparison(reports)


def _series_comparison(reports):
    """What the arrangements share and how they differ."""
    rows = []
    for source, entry in reports.items():
        model = entry["details"]["analysis_model"]
        harmonic = entry["details"].get("harmony") or {}
        arrange = (entry["details"].get("arrangement") or {}).get(
            "score_metrics") or {}
        motif_hits = entry["details"].get("motifs") or {}
        rows.append({
            "source": source,
            "asset_id": entry["report"].asset_id,
            "key": model.get("key"),
            "declared_tempo": model.get("declared_tempo"),
            "bars": model.get("bars"),
            "channels_used": sorted(
                c for c, v in (model.get("channels") or {}).items()
                if v.get("voices")),
            "notes_per_bar": {
                c: (arrange.get("channels", {}).get(c, {}) or {}).get(
                    "notes_per_bar")
                for c in ("pulse1", "pulse2", "triangle", "noise")},
            "progressions": [
                {"name": p["name"], "classification": p["classification"],
                 "from_bar": p["from_bar"], "to_bar": p["to_bar"]}
                for p in (harmonic.get("progressions") or [])],
            "motif_statements": {
                mid: [{"bar": m["bar"], "transformation": m["transformation"],
                       "confidence": m["confidence"]} for m in hits]
                for mid, hits in motif_hits.items()},
            "verdict": entry["report"].verdict,
        })
    return {
        "arrangements": rows,
        "note": ("A comparison of what was measured in each arrangement. It "
                 "draws no conclusion about which is better or whether any of "
                 "them realises its narrative intention: section H.3 forbids "
                 "the first and section 2.8 reserves the second to the "
                 "Executive."),
    }


# ------------------------------------------------------------- output
def to_json(report, details, *, indent=2):
    payload = dict(report.to_dict())
    payload["details"] = details
    return json.dumps(payload, indent=indent, default=str) + "\n"
