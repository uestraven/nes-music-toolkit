#!/usr/bin/env python3
"""HMP-5.5-R1 regression tests: the six engineering corrections.

Each correction here closed a gap between what the toolkit CLAIMED and what it
did. The claims were honest -- the limitations were written down -- but a
documented limitation is still a limitation, and these tests exist to stop the
corrections quietly regressing into documentation again.

The sharpest risk in this revision is WP A. Fragmentation, ornamentation and
rest-interruption all WIDEN the motif matcher, and §G.3 of the mission is
explicit that a widened matcher manufactures relationships. So nearly half of
these tests are negative: the relaxation withheld, the bound tightened, the
unrelated figure offered. A matcher that found the theme in bars 13-14 of
MUS-001-03 and also found it in a descending scale would be worse than the one
that found neither.
"""
import json
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from nmt import analysis, intent, mml, studio                      # noqa: E402
from nmt import motifs as MO                                       # noqa: E402

FIXTURES = ROOT / "tests/fixtures/hmp55"
MUSIC = ROOT / "music"
PERIOD_III = MUSIC / "mus001_03_periodIII.nmt"

WATERMILL = {"id": "WATERMILL_MAIN", "degrees": [3, 2, 1, 6],
             "intervals": [-2, -2, -3], "rhythm": [72, 24, 48, 48],
             "contour": "descending"}


def motif(extra=(), **limits):
    spec = dict(WATERMILL,
                transformations=list(MO.PERMITTED_BY_DEFAULT) + list(extra))
    if limits:
        spec["constraints"] = limits
    return spec


def analysed(path):
    _score, model = mml.parse_file_with_analysis(path)
    return model


# ----------------------------------------------------------------- WP A
class RelaxedMatchingIsOptIn(unittest.TestCase):
    """Every relaxation is off until a motif names it."""

    def test_the_relaxed_forms_are_not_permitted_by_default(self):
        for form in (MO.FRAGMENT, MO.ORNAMENTED, MO.INTERRUPTED):
            with self.subTest(form=form):
                self.assertNotIn(form, MO.PERMITTED_BY_DEFAULT)

    def test_a_motif_that_declares_nothing_gets_no_relaxed_match(self):
        model = analysed(FIXTURES / "ma31_motif_interrupted.nmt")
        declared = MO.Motif.from_spec(motif(), "C", "major")
        self.assertEqual(MO.find_relaxed(model, declared), [])
        self.assertEqual(MO.find(model, declared), [])

    def test_an_unknown_transformation_is_refused_by_name(self):
        with self.assertRaises(intent.IntentError) as caught:
            intent.validate({"schema_version": 1, "motifs": [
                {"id": "M", "degrees": [3, 2, 1, 6],
                 "transformations": ["fragmentation across silence"]}]})
        self.assertIn("fragmentation across silence", str(caught.exception))
        self.assertIn("Known transformations", str(caught.exception))

    def test_an_unknown_constraint_is_refused_by_name(self):
        with self.assertRaises(intent.IntentError) as caught:
            intent.validate({"schema_version": 1, "motifs": [
                {"id": "M", "degrees": [3, 2, 1, 6],
                 "constraints": {"max_rest_bars": 1}}]})
        self.assertIn("max_rest_bars", str(caught.exception))
        self.assertIn("max_rest_beats", str(caught.exception))

    def test_a_constraint_must_be_a_positive_number(self):
        for bad in ({"max_rest_beats": 0}, {"max_rest_beats": -1},
                    {"max_rest_beats": "four"}, {"min_fragment_notes": True}):
            with self.subTest(bad=bad):
                with self.assertRaises(intent.IntentError):
                    intent.validate({"schema_version": 1, "motifs": [
                        {"id": "M", "degrees": [3, 2, 1, 6],
                         "constraints": bad}]})

    def test_the_constraint_defaults_are_the_conservative_ones(self):
        limits = MO.Constraints()
        self.assertEqual(limits.min_fragment_notes, 3)
        self.assertEqual(limits.max_inserted_per_gap, 1)
        self.assertEqual(limits.ornament_max_step, 2)
        self.assertEqual(limits.max_rest_beats, 1.0)
        self.assertEqual(limits.max_span_ratio, 2.5)


class RelaxedMatchingIsBounded(unittest.TestCase):
    """A relaxation that is not bounded is a false positive generator."""

    def test_the_documented_fragmentation_across_silence_is_found(self):
        """MUS-001-03's own header, which the analyzer used to disclaim.

        "FRAGMENTATION ACROSS SILENCE. Bars 13-14 split the four-note motif in
        half and put a bar of nothing inside it: Eb5 D5, silence, then C5 Ab4."
        """
        model = analysed(PERIOD_III)
        declared = MO.Motif.from_spec(
            motif([MO.INTERRUPTED], max_rest_beats=4.0), "C", "minor")
        found = [m for m in MO.find_relaxed(model, declared)
                 if m.transformation == MO.INTERRUPTED]
        self.assertEqual(len(found), 1, [m.bar for m in found])
        self.assertEqual(found[0].bar, 13)
        self.assertEqual(found[0].channel, "pulse1")
        self.assertEqual(found[0].confidence, "medium")

    def test_the_rest_bound_is_what_decides_it(self):
        model = analysed(PERIOD_III)
        declared = MO.Motif.from_spec(motif([MO.INTERRUPTED]), "C", "minor")
        self.assertEqual(MO.find_relaxed(model, declared), [],
                         "a four-beat silence must not pass a one-beat bound")

    def test_an_ornament_must_step_rather_than_leap(self):
        stepwise = analysed(FIXTURES / "ma34_motif_ornamented.nmt")
        leaping = analysed(FIXTURES / "ma35_motif_leaping_insertion.nmt")
        declared = MO.Motif.from_spec(motif([MO.ORNAMENTED]), "C", "major")
        self.assertEqual(len(MO.find_relaxed(stepwise, declared)), 1)
        self.assertEqual(MO.find_relaxed(leaping, declared), [])

    def test_an_ornamented_statement_names_its_inserted_notes(self):
        model = analysed(FIXTURES / "ma34_motif_ornamented.nmt")
        declared = MO.Motif.from_spec(motif([MO.ORNAMENTED]), "C", "major")
        found = MO.find_relaxed(model, declared)[0]
        evidence = " ".join(found.evidence)
        self.assertIn("1 note(s) inserted", evidence)
        self.assertIn("B4", evidence)
        self.assertEqual(found.confidence, "medium")

    def test_a_fragment_needs_the_declared_minimum(self):
        model = analysed(FIXTURES / "ma36_motif_partial_quotation.nmt")
        declared = MO.Motif.from_spec(motif([MO.FRAGMENT]), "C", "major")
        self.assertEqual(len(MO.find_relaxed(model, declared)), 1)
        stricter = MO.Motif.from_spec(
            motif([MO.FRAGMENT], min_fragment_notes=4), "C", "major")
        self.assertEqual(MO.find_relaxed(model, stricter), [],
                         "a four-note motif cannot be quoted in part by four")

    def test_relaxed_matching_needs_a_key(self):
        """No key, no degrees, no relaxed claim."""
        model = analysed(FIXTURES / "ma31_motif_interrupted.nmt")
        model.key = ""
        declared = MO.Motif.from_spec(
            motif([MO.INTERRUPTED, MO.FRAGMENT, MO.ORNAMENTED],
                  max_rest_beats=4.0), "C", "major")
        self.assertEqual(MO.find_relaxed(model, declared, tonic=None), [])


class RelaxedMatchingIsConservative(unittest.TestCase):
    """The negative controls, as tests rather than as a tool run."""

    def test_an_unrelated_contour_survives_every_relaxation(self):
        model = analysed(FIXTURES / "ma21_unrelated_contour.nmt")
        declared = MO.Motif.from_spec(
            motif([MO.INTERRUPTED, MO.FRAGMENT, MO.ORNAMENTED],
                  max_rest_beats=4.0), "C", "major")
        self.assertEqual(MO.find_all(model, declared), [])

    def test_a_statement_is_not_multiplied_into_fragments_of_itself(self):
        model = analysed(FIXTURES / "ma17_motif_exact.nmt")
        declared = MO.Motif.from_spec(
            motif([MO.INTERRUPTED, MO.FRAGMENT, MO.ORNAMENTED],
                  max_rest_beats=4.0), "C", "major")
        found = MO.find_all(model, declared)
        self.assertEqual([m.transformation for m in found], [MO.EXACT])

    def test_no_relaxed_match_reaches_high_confidence(self):
        declared = MO.Motif.from_spec(
            motif([MO.INTERRUPTED, MO.FRAGMENT, MO.ORNAMENTED],
                  max_rest_beats=4.0), "C", "minor")
        found = MO.find_relaxed(analysed(PERIOD_III), declared)
        self.assertTrue(found, "the fixture must produce relaxed matches")
        for match in found:
            with self.subTest(bar=match.bar):
                self.assertIn(match.confidence, ("low", "medium"))

    def test_a_relaxed_match_is_reported_under_its_own_finding_id(self):
        declared = MO.Motif.from_spec(
            motif([MO.INTERRUPTED], max_rest_beats=4.0), "C", "minor")
        model = analysed(PERIOD_III)
        found = MO.find_relaxed(model, declared)
        report = MO.findings_for(model, declared, found)
        self.assertEqual([f.finding_id for f in report], ["MOTIF-MATCH-002"])
        self.assertTrue(any("RELAXED MATCH" in line
                            for line in report[0].evidence))

    def test_a_fragment_says_it_is_not_a_statement(self):
        model = analysed(FIXTURES / "ma36_motif_partial_quotation.nmt")
        declared = MO.Motif.from_spec(motif([MO.FRAGMENT]), "C", "major")
        found = MO.find_relaxed(model, declared)[0]
        self.assertEqual(found.confidence, "low")
        self.assertIn("NOT evidence that the theme is stated here",
                      " ".join(found.evidence))

    def test_the_absence_finding_no_longer_disclaims_what_is_implemented(self):
        declared = MO.Motif.from_spec(motif(), "C", "major")
        report = MO.findings_for(analysed(PERIOD_III), declared, [])
        evidence = " ".join(report[0].evidence)
        self.assertNotIn("statement broken by a rest", evidence)
        self.assertIn("bounds this motif declares", evidence)


class PeriodIIIReadsAsItsHeaderDoes(unittest.TestCase):
    """The repertoire result the correction was for."""

    def test_the_specification_declares_the_transformation_and_its_bound(self):
        spec = intent.load(PERIOD_III.with_suffix(".nmtanalysis.json"))
        declared = spec.motifs[0]
        self.assertIn(MO.INTERRUPTED, declared["transformations"])
        self.assertEqual(declared["constraints"]["max_rest_beats"], 4.0)

    def test_the_analysis_now_reports_bars_one_five_and_thirteen(self):
        report, _details = analysis.analyse(PERIOD_III)
        motif_findings = [(f.bar, f.finding_id, f.confidence)
                          for f in report.findings if f.category == "motifs"]
        self.assertEqual(motif_findings,
                         [(1, "MOTIF-MATCH-001", "high"),
                          (5, "MOTIF-MATCH-001", "high"),
                          (13, "MOTIF-MATCH-002", "medium")])

    def test_periods_one_and_two_are_unchanged_by_the_correction(self):
        """Neither declares a relaxation, so neither may gain a statement."""
        for name, expected in (("mus001_01_periodI", [1, 5, 9, 13, 23, 25]),
                               ("mus001_02_periodII", [1, 5, 9, 25])):
            with self.subTest(name=name):
                report, _d = analysis.analyse(MUSIC / (name + ".nmt"))
                bars = [f.bar for f in report.findings
                        if f.finding_id.startswith("MOTIF-MATCH")]
                self.assertEqual(bars, expected)
                self.assertTrue(all(f.finding_id == "MOTIF-MATCH-001"
                                    for f in report.findings
                                    if f.category == "motifs"))


# ----------------------------------------------------------------- WP B
class FindingsAreNavigable(unittest.TestCase):
    """A bar is where a musician points. A frame is where playback is."""

    def test_a_bar_and_beat_convert_through_the_parsers_own_clock(self):
        model = analysed(PERIOD_III)
        self.assertEqual(model.tick_of(1), 0)
        self.assertEqual(model.tick_of(17), 3072)
        self.assertEqual(model.tick_of(2, 3.0), 192 + 96)
        # 56 BPM, 4/4: one bar is 256 frames, and nothing here assumes it.
        self.assertEqual(model.frame_of_bar(1), 0)
        self.assertEqual(model.frame_of_bar(2), 256)
        self.assertEqual(model.frame_of_bar(17), 4096)

    def test_every_finding_with_a_bar_carries_a_frame_and_a_tick(self):
        for source in (PERIOD_III, MUSIC / "mus001_01_periodI.nmt",
                       MUSIC / "demo_village.nmt"):
            report, _details = analysis.analyse(source)
            with self.subTest(source=source.name):
                missing = [f.finding_id for f in report.findings
                           if f.bar and (f.frame is None or f.tick is None)]
                self.assertEqual(missing, [])

    def test_the_bar_index_covers_the_piece_and_one_bar_past_it(self):
        _report, details = analysis.analyse(PERIOD_III)
        bars = details["bars"]
        self.assertEqual(bars[0], {"bar": 1, "tick": 0, "frame": 0})
        self.assertEqual(len(bars), 17)
        frames = [row["frame"] for row in bars]
        self.assertEqual(frames, sorted(frames))
        self.assertEqual(len(set(frames)), len(frames))

    def test_the_studio_publishes_the_bar_index(self):
        payload = studio.musical_analysis("music/mus001_03_periodIII.nmt")
        self.assertTrue(payload["bars"])
        self.assertEqual(payload["bars"][0]["bar"], 1)

    def test_the_interface_navigates_rather_than_switching_tabs(self):
        """The control it replaced did `tab='arrange'; draw();` and no more."""
        page = studio.PAGE
        for element in ("function navigateTo(", "function auditionRegion(",
                        "function navRegion(", "data-nav=", "data-hear=",
                        "navcard", "classList.add('focus')",
                        "className='region'", "className='marker'",
                        "classList.add('hit')"):
            with self.subTest(element=element):
                self.assertIn(element, page)
        # The inert control was a button carrying `data-bar` whose handler
        # only switched tabs. HMP-5.6's harmonic grid uses `data-bar` on its
        # own cells, so the assertion names the DEAD HANDLER rather than an
        # attribute two features share.
        self.assertNotIn("b.onclick = () => { tab='arrange'; draw(); }", page,
                         "the inert inspect handler must be gone")
        self.assertNotIn(">Inspect location<", page)

    def test_the_audition_renders_from_the_beginning_and_only_listens_later(
            self):
        """Runtime state is not invented: the engine really runs from zero.

        HMP-5.5-R2 corrected the assertion from `audio.currentTime = from` to
        the seek the rewritten media session performs. The old string was an
        exact quotation of the defective implementation -- the seek it named
        ran on every `canplay`, which is what pinned the audition at bar 1 --
        so a test that required it was requiring the defect.
        """
        page = studio.PAGE
        self.assertIn("loops=1", page)
        self.assertIn("el.currentTime = opts.from", page)
        self.assertIn("The render starts at the beginning of the piece", page)


# ----------------------------------------------------------------- WP C
class ComparisonIsExposed(unittest.TestCase):
    """§J.3's delta was computed and never shown."""

    def setUp(self):
        self.delta = studio.compare_revisions(
            "music/mus001_02_periodII.nmt",
            "music/mus001_03_periodIII.nmt")["analysis"]

    def test_the_delta_carries_findings_and_musical_differences(self):
        for key in ("resolved", "introduced", "unchanged", "verdicts",
                    "structural", "harmonic", "thematic"):
            with self.subTest(key=key):
                self.assertIn(key, self.delta)

    def test_structural_differences_name_the_bars_and_the_form(self):
        rows = {r["field"]: r for r in self.delta["structural"]["rows"]}
        self.assertEqual(rows["bars"]["a"], 28)
        self.assertEqual(rows["bars"]["b"], 16)
        self.assertTrue(rows["bars"]["changed"])

    def test_harmonic_differences_name_the_key_and_the_changed_readings(self):
        rows = {r["field"]: r for r in self.delta["harmonic"]["rows"]}
        self.assertEqual(rows["key"]["a"], "C major")
        self.assertEqual(rows["key"]["b"], "C minor")
        self.assertGreater(self.delta["harmonic"]["changed_total"], 0)

    def test_thematic_differences_say_which_statements_moved(self):
        entry = self.delta["thematic"]["motifs"][0]
        self.assertEqual(entry["motif_id"], "WATERMILL_MAIN")
        self.assertIn("bar 13 (pulse1)", entry["gained"])
        self.assertIn("bar 1 (pulse1)", entry["kept"])
        self.assertTrue(entry["lost"])

    def test_the_comparison_is_rendered_and_navigable(self):
        page = studio.PAGE
        for element in ("function analysisCompare(", "Analysis comparison",
                        "Findings resolved in B", "Findings introduced in B",
                        "Findings unchanged", "Structural differences",
                        "Harmonic differences", "Thematic differences",
                        "data-cmpnav="):
            with self.subTest(element=element):
                self.assertIn(element, page)

    def test_a_finding_navigates_to_the_side_it_belongs_to(self):
        """A resolved finding exists only in A, and B's bar 13 is not A's."""
        page = studio.PAGE
        self.assertIn("{A: {src: c.a, list: a.resolved||[]},", page)
        self.assertIn("B: {src: c.b, list: a.introduced||[]},", page)
        self.assertIn("U: {src: c.b, list: a.unchanged||[]}};", page)


# ----------------------------------------------------------------- WP D
class SpecificationImport(unittest.TestCase):
    """A specification is a deliverable, and arrived by hand until now."""

    def test_the_two_part_extension_is_matched_literally(self):
        self.assertEqual(studio.import_kind("x.nmtanalysis.json"),
                         studio.SPECIFICATION_SUFFIX)
        self.assertEqual(studio.import_kind("X.NMTANALYSIS.JSON"),
                         studio.SPECIFICATION_SUFFIX)
        self.assertEqual(studio.import_kind("x.nmt"), ".nmt")
        self.assertIsNone(studio.import_kind("notes.json"),
                          "a bare .json must stay unimportable")
        self.assertIsNone(studio.import_kind("x.exe"))

    def test_a_malformed_specification_is_refused_before_anything_is_written(
            self):
        before = sorted(p.name for p in MUSIC.iterdir())
        for payload, expected in (
                (b'{"schema_version": 1,}', "not valid JSON"),
                (b'[1, 2]', "not an object"),
                (b'{"schema_version": 99}', "schema_version"),
                ('{"schema_version": 1, "key": {"tonic": "H"}}'.encode(),
                 "tonic")):
            with self.subTest(expected=expected):
                with self.assertRaises(studio.ImportRejected) as caught:
                    studio.import_files([("probe.nmtanalysis.json", payload)])
                self.assertIn(expected, caught.exception.reason)
                self.assertTrue(caught.exception.action)
        self.assertEqual(sorted(p.name for p in MUSIC.iterdir()), before)

    def test_the_security_checks_still_apply_to_a_specification(self):
        for name in ("../evil.nmtanalysis.json",
                     "music/evil.nmtanalysis.json",
                     "ev il*.nmtanalysis.json"):
            with self.subTest(name=name):
                with self.assertRaises(studio.ImportRejected):
                    studio.safe_target(name)
        with self.assertRaises(studio.ImportRejected):
            studio.import_files([("big.nmtanalysis.json",
                                  b"x" * (studio.MAX_UPLOAD_BYTES + 1))])

    def test_a_delivery_writes_libraries_then_compositions_then_specs(self):
        """The order the identity check depends on."""
        source = (MUSIC / "mus001_03_periodIII.nmt").read_bytes()
        spec = (MUSIC / "mus001_03_periodIII.nmtanalysis.json").read_bytes()
        written = []
        try:
            result = studio.import_files([
                ("hmp55r1_probe.nmtanalysis.json", spec),
                ("hmp55r1_probe.nmt", source)])
            written = [MUSIC / "hmp55r1_probe.nmt",
                       MUSIC / "hmp55r1_probe.nmtanalysis.json"]
            kinds = [row["what"] for row in result["imported"]]
            self.assertEqual(kinds, ["composition", "musical specification"])
            row = result["imported"][1]
            self.assertTrue(row["ok"])
            self.assertEqual(row["asset_id"], "mus-001-03")
            self.assertEqual(row["composition_asset_id"], "mus-001-03")
            self.assertIn("identity agrees", row["note"])
            self.assertEqual(row["declares"]["motifs"], 1)
        finally:
            for path in written:
                if path.exists():
                    path.unlink()

    def test_a_specification_naming_another_work_is_reported_not_hidden(self):
        source = (MUSIC / "mus001_03_periodIII.nmt").read_bytes()
        spec = json.loads(
            (MUSIC / "mus001_03_periodIII.nmtanalysis.json").read_text())
        spec["asset_id"] = "SOME-OTHER-WORK"
        written = [MUSIC / "hmp55r1_probe.nmt",
                   MUSIC / "hmp55r1_probe.nmtanalysis.json"]
        try:
            result = studio.import_files([
                ("hmp55r1_probe.nmt", source),
                ("hmp55r1_probe.nmtanalysis.json",
                 json.dumps(spec).encode())])
            row = result["imported"][1]
            self.assertFalse(row["ok"])
            self.assertIn("SOME-OTHER-WORK", row["error"])
            self.assertIn("mus-001-03", row["error"])
        finally:
            for path in written:
                if path.exists():
                    path.unlink()

    def test_a_specification_with_no_composition_says_so(self):
        spec = (MUSIC / "mus001_03_periodIII.nmtanalysis.json").read_bytes()
        target = MUSIC / "hmp55r1_orphan.nmtanalysis.json"
        try:
            result = studio.import_files([(target.name, spec)])
            row = result["imported"][0]
            self.assertTrue(row["ok"])
            self.assertTrue(row["orphan"])
            self.assertIn("no composition named", row["note"])
        finally:
            if target.exists():
                target.unlink()

    def test_the_interface_offers_and_explains_the_new_file_type(self):
        page = studio.PAGE
        self.assertIn(".nmtanalysis.json", page)
        self.assertIn("musical specification", page)
        self.assertIn("accept=\".nmt,.nmtinst,.txt,.json,.nmtanalysis.json\"",
                      page)


# ----------------------------------------------------------------- WP E
class CoverageAndFiltering(unittest.TestCase):
    """A verdict without a denominator invites the wrong reading."""

    def setUp(self):
        self.report, self.details = analysis.analyse(PERIOD_III)
        self.coverage = self.details["coverage"]

    def test_harmonic_coverage_carries_its_denominator(self):
        harmonic = self.coverage["harmonic"]
        self.assertEqual(harmonic["units"], 16)
        self.assertEqual(harmonic["classified"] + harmonic["unclassified"],
                         harmonic["units"])
        self.assertAlmostEqual(
            harmonic["percent_classified"],
            round(100.0 * harmonic["classified"] / harmonic["units"], 1))
        self.assertIn("could not", harmonic["denominator_note"])

    def test_sections_come_from_the_declared_form(self):
        rows = {row["section"]: row for row in self.coverage["sections"]}
        self.assertEqual(rows["A"]["from_bar"], 1)
        self.assertEqual(rows["A"]["to_bar"], 4)
        self.assertTrue(rows["A"]["declared"])
        self.assertTrue(rows["(no section declared)"]["findings"])

    def test_a_findings_section_is_the_section_its_bar_falls_in(self):
        sections = {f.section for f in self.report.findings if f.bar}
        self.assertTrue(sections <= {"A", "A'", "B", "A''"},
                        "a seam label is not a section of the music: %s"
                        % sections)

    def test_unclassified_units_are_counted_and_not_merely_absent(self):
        self.assertGreater(self.coverage["harmonic"]["unclassified"], 0)
        self.assertTrue(self.coverage["unavailable_categories"])
        for row in self.coverage["unavailable_categories"]:
            self.assertTrue(row["check"] and row["because"])

    def test_categories_report_what_was_examined(self):
        categories = self.coverage["categories"]
        self.assertIn("motifs", categories)
        self.assertEqual(
            sum(row["findings"] for row in categories.values()),
            len(self.report.findings))

    def test_proposed_intentions_are_identified_as_proposed(self):
        spec = self.coverage["specification"]
        self.assertEqual(spec["status"], "proposed")
        self.assertIn("PROPOSED", spec["intentions"])
        self.assertIn("NOT APPROVED", spec["note"])

    def test_the_three_statuses_are_distinguished(self):
        self.assertEqual(intent.validate({"schema_version": 1}).status,
                         "unstated")
        self.assertTrue(intent.validate({"schema_version": 1,
                                         "status": "proposed"}).proposed)
        self.assertTrue(intent.validate({"schema_version": 1,
                                         "status": "approved"}).confirmed)
        with self.assertRaises(intent.IntentError):
            intent.validate({"schema_version": 1, "status": "maybe"})

    def test_every_watermill_specification_states_its_status(self):
        for path in sorted(MUSIC.glob("*.nmtanalysis.json")):
            with self.subTest(path=path.name):
                self.assertNotEqual(intent.load(path).status, "unstated",
                                    "a specification in the repertoire must "
                                    "say whether its intentions are approved")

    def test_a_composition_with_no_specification_says_what_was_skipped(self):
        _report, details = analysis.analyse(MUSIC / "demo_village.nmt")
        spec = details["coverage"]["specification"]
        self.assertFalse(spec["present"])
        self.assertEqual(spec["status"], "absent")
        self.assertIn("skipped", spec["note"])

    def test_the_studio_publishes_coverage(self):
        payload = studio.musical_analysis("music/mus001_03_periodIII.nmt")
        self.assertEqual(payload["coverage"]["harmonic"]["units"], 16)

    def test_section_and_category_are_separate_filters(self):
        page = studio.PAGE
        self.assertIn("id=\"fsect\"", page)
        self.assertIn("any category", page)
        self.assertIn("f.section===analysisFilter.section", page)
        self.assertIn("category:'', section:''", page)

    def test_the_command_line_prints_coverage_with_its_denominator(self):
        from nmt import cli
        text = cli._coverage_text(self.coverage)
        self.assertIn("harmony classified", text)
        self.assertIn("10 of 16 unit(s)", text)
        self.assertIn("unclassified units      6", text)
        self.assertIn("PROPOSED", text)
        self.assertIn("bars 1-4", text)


class NothingWasWeakenedToMakeRoom(unittest.TestCase):
    """The corrections must not have cost anything that was already proved."""

    def test_the_thirty_mandatory_controls_are_still_first_and_intact(self):
        import verify_analysis
        ids = [c[0] for c in verify_analysis.CONTROLS]
        self.assertEqual(ids[:30], ["MA-%02d" % n for n in range(1, 31)])
        self.assertEqual(len(ids), 40)

    def test_the_analysis_still_changes_no_compiled_output(self):
        """MA-30, as a test: analysis is read-only with respect to the music."""
        from nmt import produce
        from nmt import emit_famistudio
        for name in ("mus001_03_periodIII.nmt", "demo_village.nmt"):
            with self.subTest(name=name):
                source = MUSIC / name
                plain = produce.load_score(source)
                emitter = emit_famistudio.FamiStudioEmitter(plain,
                                                            name="probe")
                first = emitter.emit()
                analysis.analyse(source)
                again = produce.load_score(source)
                emitter = emit_famistudio.FamiStudioEmitter(again,
                                                            name="probe")
                self.assertEqual(emitter.emit(), first)

    def test_the_page_still_loads_no_external_resource(self):
        for pattern in ("http://", "https://", "//cdn", "<script src"):
            with self.subTest(pattern=pattern):
                self.assertNotIn(pattern, studio.PAGE)


if __name__ == "__main__":
    unittest.main()
