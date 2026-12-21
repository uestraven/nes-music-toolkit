#!/usr/bin/env python3
"""HMP-5.6 regression tests: revision comparison.

WHAT THESE PROTECT. The comparison system can fail in two directions and the
second is worse: it can miss a difference, or it can MANUFACTURE one. The
frame-level comparison reports the Period I restoration as 338 material
differences, every one true and none useful, and the whole of this milestone is
the difference between that and ten.

So the tests here are weighted towards what must NOT be reported: a renamed
pattern, a reused phrase, a relocated introduction, an absent specification, an
unrelated pair of compositions. The discriminating-control tool covers the same
ground from the other side; these run in the protected suite so that a
regression fails in a second rather than waiting for a gate.

Behaviour that only a browser can establish -- switching, the cursor, offline
packages -- is verified in `tools/browser_controls.py` and is not simulated
here.
"""
import hashlib
import json
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from nmt import package as package_mod                            # noqa: E402
from nmt import review as review_mod                              # noqa: E402
from nmt import revisions as R                                    # noqa: E402
from nmt import studio                                            # noqa: E402

FIXTURES = ROOT / "tests/fixtures/hmp56"
MUSIC = ROOT / "music"
ORIGINAL = MUSIC / "mus001_01_periodI.nmt"
RESTORATION = MUSIC / "mus001_01_periodI_intro_candidate.nmt"


def load(name, directory=None):
    return R.Revision.load(((directory or FIXTURES) / (name + ".nmt"))
                           .as_posix(), revision_id=name)


class RevisionIdentity(unittest.TestCase):
    """WP A. A candidate is identified by provenance, not by filename."""

    def test_source_dependency_and_compiled_identities_are_separate(self):
        """Three hashes, because one could not tell the cases apart.

        Two candidates can share every instrument and differ in the music, or
        share the music and differ only in an envelope.
        """
        first = load("rc06_a").identities()
        second = load("rc06_b").identities()
        self.assertNotEqual(first["source_sha256"], second["source_sha256"])
        self.assertNotEqual(first["dependencies"], second["dependencies"])
        self.assertNotEqual(first["compiled_sha256"],
                            second["compiled_sha256"])
        # the music is the same: same notes, same frames
        found, _report = R.differences(load("rc06_a"), load("rc06_b"),
                                       mode=R.ABSOLUTE)
        events = [d for d in found if d.classification == R.EVENT_CHANGE]
        self.assertEqual(events, [])

    def test_labels_are_positional_and_never_read_from_a_filename(self):
        group = R.RevisionGroup.load([
            RESTORATION.as_posix(), ORIGINAL.as_posix()])
        self.assertEqual([r.label for r in group.revisions],
                         ["Candidate 1", "Candidate 2"])
        for revision in group.revisions:
            self.assertNotIn("fixed", revision.label.lower())
            self.assertNotIn("original", revision.label.lower())

    def test_a_group_holds_any_number_with_nothing_privileged(self):
        group = R.RevisionGroup.load([ORIGINAL.as_posix(),
                                      RESTORATION.as_posix()],
                                     labels=["One", "Two"])
        self.assertEqual(group.group_id, "mus-001-01")
        self.assertEqual(len(group), 2)
        a, b = group.pair("mus001_01_periodI",
                          "mus001_01_periodI_intro_candidate")
        self.assertIsNot(a, b)
        with self.assertRaises(R.RevisionError):
            group.by_id("not-in-this-group")

    def test_the_loop_frame_is_converted_through_the_parsers_clock(self):
        self.assertEqual(R.loop_bar_of(load("rc_base")), 1)
        self.assertEqual(R.loop_bar_of(load("rc10_loop")), 2)
        restoration = R.Revision.load(RESTORATION.as_posix())
        self.assertEqual(restoration.score.loop_frame, 576)
        self.assertEqual(R.loop_bar_of(restoration), 5)


class Alignment(unittest.TestCase):
    """WP C. The measurement this milestone exists for."""

    def test_the_restoration_aligns_at_four_bars_with_high_confidence(self):
        a = R.Revision.load(ORIGINAL.as_posix())
        b = R.Revision.load(RESTORATION.as_posix())
        alignment = R.align(a, b)
        self.assertEqual(alignment.mode, R.MUSICAL)
        self.assertEqual(alignment.shift_bars, 4)
        self.assertEqual(alignment.confidence, "high")
        self.assertEqual(alignment.identical_bars, 28)
        self.assertEqual(len(alignment.pairs), 28)
        self.assertEqual(alignment.only_in_a, [29, 30, 31, 32])
        self.assertEqual(alignment.only_in_b, [1, 2, 3, 4])

    def test_an_unrelated_pair_is_refused_and_says_why(self):
        alignment = R.align(load("rc_base"), load("rc11_unrelated"))
        self.assertEqual(alignment.mode, R.INCONCLUSIVE)
        self.assertEqual(alignment.confidence, "none")
        self.assertTrue(any("NOT ENOUGH" in line
                            for line in alignment.evidence))

    def test_a_manual_anchor_performs_no_search_and_says_so(self):
        alignment = R.align(load("rc_base"), load("rc11_unrelated"),
                            mode=R.MANUAL, anchors=[(2, 5)])
        self.assertEqual(alignment.mode, R.MANUAL)
        self.assertEqual(alignment.shift_bars, 3)
        self.assertEqual(alignment.confidence, "declared")
        self.assertTrue(any("no search was performed" in line
                            for line in alignment.evidence))
        with self.assertRaises(R.RevisionError):
            R.align(load("rc_base"), load("rc11_unrelated"), mode=R.MANUAL)

    def test_loop_relative_alignment_comes_from_the_two_loop_targets(self):
        alignment = R.align(load("rc_base"), load("rc10_loop"),
                            mode=R.LOOP_RELATIVE)
        self.assertEqual(alignment.shift_bars, 1)
        self.assertTrue(any("loop targets" in line
                            for line in alignment.evidence))

    def test_absolute_alignment_searches_nothing(self):
        alignment = R.align(R.Revision.load(ORIGINAL.as_posix()),
                            R.Revision.load(RESTORATION.as_posix()),
                            mode=R.ABSOLUTE)
        self.assertEqual(alignment.shift_bars, 0)
        self.assertTrue(any("no search" in line
                            for line in alignment.evidence))

    def test_an_unknown_mode_is_refused(self):
        with self.assertRaises(R.RevisionError):
            R.align(load("rc_base"), load("rc_base"), mode="by vibes")


class MusicalDifferences(unittest.TestCase):
    """WP E. What is reported, and what must not be."""

    def test_the_restoration_reports_ten_differences_not_three_hundred(self):
        a = R.Revision.load(ORIGINAL.as_posix())
        b = R.Revision.load(RESTORATION.as_posix())
        found, report = R.differences(a, b)
        self.assertEqual(report["totals"]["differences"], 10)
        self.assertEqual(report["totals"]["bars_identical"], 28)
        categories = {d.category for d in found}
        self.assertIn(R.LOOP_CHANGE, categories)
        self.assertEqual({d.classification for d in found},
                         {R.STRUCTURAL_CHANGE, R.SOURCE_CHANGE})
        self.assertEqual([d for d in found
                          if d.classification == R.EVENT_CHANGE], [])

    def test_equivalent_notation_reports_nothing_audible(self):
        found, _report = R.differences(load("rc_base"), load("rc07_equivalent"),
                                       mode=R.ABSOLUTE)
        self.assertEqual([d for d in found if d.audible], [])

    def test_a_missing_specification_is_a_source_difference(self):
        """Not thirteen removed sections: a finding about a file nobody wrote."""
        a = R.Revision.load(ORIGINAL.as_posix())
        b = R.Revision.load(RESTORATION.as_posix())
        found, _report = R.differences(a, b)
        spec = [d for d in found if d.classification == R.SOURCE_CHANGE]
        self.assertEqual(len(spec), 1)
        self.assertFalse(spec[0].audible)
        self.assertIn("absent statement", " ".join(spec[0].evidence))

    def test_one_edit_in_a_reused_pattern_is_reported_once(self):
        _found, report = R.differences(load("rc_base"), load("rc08_repeated"),
                                       mode=R.ABSOLUTE)
        edits = [e for e in report["source_modifications"]
                 if e["heard_in_bars"] > 1]
        self.assertTrue(edits)
        self.assertEqual(edits[0]["pattern"], "phrase")
        self.assertEqual(edits[0]["occurrences"], [1, 2])

    def test_an_octave_change_is_not_reported_as_a_new_pitch(self):
        found, _report = R.differences(load("rc_base"), load("rc04_octave"),
                                       mode=R.ABSOLUTE)
        self.assertTrue([d for d in found if d.category == R.OCTAVE_CHANGE])
        self.assertEqual([d for d in found
                          if d.category == R.CHANGED_PITCH], [])

    def test_the_five_watermill_revisions_are_found_where_they_are(self):
        """Scenario 2, from the sources, with nothing hardcoded."""
        fixed = MUSIC / "the_watermill_village_period_1_intro_fixed.nmt"
        if not fixed.exists():
            self.skipTest("Restoration B is the Music Composition Agent's "
                          "and is not present")
        a = R.Revision.load(RESTORATION.as_posix())
        b = R.Revision.load(fixed.as_posix())
        found, report = R.differences(a, b)
        self.assertEqual(report["alignment"]["shift_bars"], 0)
        places = {(d.bar_b, d.channel, d.category) for d in found
                  if d.audible}
        self.assertIn((3, "triangle", R.CHANGED_PITCH), places)
        self.assertIn((8, "pulse1", R.CHANGED_PITCH), places)
        self.assertIn((16, "pulse1", R.CHANGED_PITCH), places)
        self.assertIn((23, "triangle", R.OCTAVE_CHANGE), places)
        self.assertIn((32, "pulse1", R.ADDED_NOTE), places)

    def test_a_tempo_difference_is_reported_and_nothing_is_stretched(self):
        found, _report = R.differences(load("rc_base"), load("rc12_tempo"))
        tempo = [d for d in found if d.category == R.TEMPO_CHANGE]
        self.assertTrue(tempo)
        self.assertIn("time-stretch", " ".join(tempo[0].evidence))
        page = (ROOT / "nmt/studio.py").read_text()
        for forbidden in ("playbackRate", "detune", "preservesPitch"):
            self.assertNotIn(forbidden, page)


class HarmonicGrid(unittest.TestCase):
    """WP D. A cell with no chord is a real answer."""

    def test_no_label_is_invented_to_fill_the_grid(self):
        fixed = MUSIC / "the_watermill_village_period_1_intro_fixed.nmt"
        source = fixed if fixed.exists() else RESTORATION
        grid = R.grid(R.Revision.load(source.as_posix()))
        self.assertEqual(len(grid["cells"]), 32)
        self.assertIn(R.UNAVAILABLE, grid["authority_counts"])
        for cell in grid["cells"]:
            if cell["authority"] == R.UNAVAILABLE:
                self.assertIsNone(cell["chord"])
            else:
                self.assertTrue(cell["chord"])

    def test_membership_follows_the_loop_target(self):
        grid = R.grid(R.Revision.load(RESTORATION.as_posix()))
        self.assertEqual(grid["loop_bar"], 5)
        self.assertEqual(grid["introduction_bars"], 4)
        self.assertEqual([c["bar"] for c in grid["cells"]
                          if c["membership"] == "introduction"],
                         [1, 2, 3, 4])

    def test_the_grid_carries_the_coverage_it_rests_on(self):
        grid = R.grid(R.Revision.load(RESTORATION.as_posix()))
        self.assertIn("units", grid["coverage"])
        self.assertLessEqual(grid["coverage"]["classified"],
                             grid["coverage"]["units"])

    def test_difference_marks_come_from_the_same_comparison(self):
        a = R.Revision.load(ORIGINAL.as_posix())
        b = R.Revision.load(RESTORATION.as_posix())
        payload = R.compare_pair(a, b)
        marked = {c["bar"] for c in payload["grid_b"]["cells"]
                  if c["difference"]}
        reported = {d["bar_b"] for d in payload["differences"]
                    if d["bar_b"] is not None}
        self.assertTrue(marked)
        self.assertTrue(marked <= reported)


class FocusedAudition(unittest.TestCase):
    """WP F. A region of a render, never a render that starts late."""

    def test_a_region_begins_before_the_bar_it_is_about(self):
        revision = R.Revision.load(RESTORATION.as_posix())
        plan = R.audition_range(revision, kind=R.MEASURE, bar=8)
        self.assertLess(plan["start_frame"], revision.model.frame_of_bar(8))
        self.assertIn("FRAME ZERO", " ".join(plan["evidence"]))

    def test_the_loop_seam_spans_the_pass_boundary(self):
        revision = R.Revision.load(RESTORATION.as_posix())
        plan = R.audition_range(revision, kind=R.LOOP_SEAM, loops=2)
        self.assertTrue(plan["crosses_the_seam"])
        self.assertGreater(plan["end_frame"], revision.score.length_frames)
        self.assertIn("nothing is concatenated", " ".join(plan["evidence"]))

    def test_a_one_pass_render_cannot_audition_a_seam(self):
        revision = R.Revision.load(RESTORATION.as_posix())
        with self.assertRaises(R.RevisionError):
            R.audition_range(revision, kind=R.LOOP_SEAM, loops=1)

    def test_a_composition_without_an_introduction_says_so(self):
        with self.assertRaises(R.RevisionError):
            R.audition_range(R.Revision.load(ORIGINAL.as_posix()),
                             kind=R.OUT_OF_INTRO)

    def test_a_plan_maps_the_bar_through_the_alignment(self):
        a = R.Revision.load(ORIGINAL.as_posix())
        b = R.Revision.load(RESTORATION.as_posix())
        plan = R.audition_plan(a, b, kind=R.MEASURE, bar=8)
        self.assertEqual(plan["a"]["bar"], 8)
        self.assertEqual(plan["b"]["bar"], 12)

    def test_channel_roles_come_from_the_composition(self):
        roles = R.channel_roles(R.Revision.load(ORIGINAL.as_posix()),
                                R.Revision.load(RESTORATION.as_posix()))
        self.assertEqual(roles["pulse1"]["shown"], "melody")
        self.assertEqual(roles["triangle"]["shown"], "bass")
        self.assertEqual(set(roles), {"pulse1", "pulse2", "triangle", "noise"})


class RevisionNotes(unittest.TestCase):
    """WP G. Intention is not implementation."""

    def setUp(self):
        self.notes = review_mod.load(
            FIXTURES / "rc08_repeated.nmtreview.json")

    def test_the_schema_is_validated_field_by_field(self):
        for bad, expected in (
                ({"schema_version": 1}, "revision_id"),
                ({"schema_version": 1, "revision_id": "x",
                  "status": "excellent"}, "status"),
                ({"schema_version": 1, "revision_id": "x",
                  "changes": [{"description": "no bar"}]}, "bar"),
                ({"schema_version": 1, "revision_id": "x",
                  "changes": [{"bar": 1}]}, "description"),
                ({"schema_version": 1, "revision_id": "x",
                  "changes": [{"bar": 1, "channel": "pulse9",
                               "description": "x"}]}, "channel"),
                ({"schema_version": 99, "revision_id": "x"},
                 "schema_version"),
                ({"schema_version": 1, "revision_id": "x",
                  "source_sha256": "nope"}, "source_sha256")):
            with self.subTest(expected=expected):
                with self.assertRaises(review_mod.ReviewError) as caught:
                    review_mod.validate(bad)
                self.assertIn(expected, str(caught.exception))

    def test_approval_is_not_a_word_this_toolkit_sets(self):
        self.assertIn("approved", review_mod.STATUSES)
        self.assertEqual(self.notes.status, "candidate")
        message = ""
        try:
            review_mod.validate({"schema_version": 1, "revision_id": "x",
                                 "status": "great"})
        except review_mod.ReviewError as exc:
            message = str(exc)
        self.assertIn("the Executive's word", message)

    def test_freshness_distinguishes_current_outdated_and_unverifiable(self):
        source = FIXTURES / "rc08_repeated.nmt"
        self.assertEqual(review_mod.freshness(self.notes, source)["state"],
                         "current")
        stale = review_mod.validate(dict(self.notes.data,
                                         source_sha256="0" * 64))
        self.assertEqual(review_mod.freshness(stale, source)["state"],
                         "outdated")
        silent = dict(self.notes.data)
        silent.pop("source_sha256")
        self.assertEqual(
            review_mod.freshness(review_mod.validate(silent), source)["state"],
            "unverifiable")

    def test_notes_naming_another_work_are_reported(self):
        wrong = review_mod.validate(dict(self.notes.data,
                                         asset_id="SOMETHING-ELSE"))
        state = review_mod.freshness(wrong, FIXTURES / "rc08_repeated.nmt")
        self.assertFalse(state["identity_matches"])
        self.assertIn("ANOTHER WORK", state["identity_note"])

    def test_reconciliation_keeps_three_buckets_and_suppresses_nothing(self):
        found, _report = R.differences(load("rc_base"), load("rc08_repeated"),
                                       mode=R.ABSOLUTE)
        reconciled = review_mod.reconcile(self.notes, found, side="b")
        self.assertEqual([c["bar"] for c in reconciled["corroborated"]], [1])
        self.assertEqual([c["bar"] for c in reconciled["undetected"]], [3])
        self.assertIn(2, [d["bar_b"] for d in reconciled["unexplained"]])
        self.assertIn("not proof of implementation", reconciled["note"])

    def test_a_review_record_carries_no_consequence(self):
        record = review_mod.review_record(
            "MUS-001-01", entries=[], decision="prefer_b",
            preferred="music/b.nmt")
        self.assertEqual(record["decision"], "prefer_b")
        self.assertIn("NOT an objective quality score",
                      record["note"])
        self.assertIn("EXECUTIVE REVIEW RECORD",
                      review_mod.record_to_text(record))
        with self.assertRaises(review_mod.ReviewError):
            review_mod.review_record("g", entries=[], decision="best one")

    def test_undecided_is_a_real_answer(self):
        self.assertIn("undecided", review_mod.DECISIONS)
        self.assertIn("no_preference", review_mod.DECISIONS)


class PortablePackage(unittest.TestCase):
    """WP I. One file, and nothing outside it."""

    @classmethod
    def setUpClass(cls):
        cls.data = package_mod.build(
            [(FIXTURES / "rc_base.nmt").as_posix(),
             (FIXTURES / "rc08_repeated.nmt").as_posix()],
            profile=package_mod.STANDARD, loops=1,
            labels=["Candidate 1", "Candidate 2"], title="Suite package")
        cls.html = package_mod.render_html(cls.data)

    def test_the_document_references_nothing_outside_itself(self):
        for token in ("http://", "https://", "//cdn", "<script src",
                      "<link ", "<img ", "<iframe", "@import", "fetch(",
                      "XMLHttpRequest", "WebSocket", "EventSource"):
            with self.subTest(token=token):
                self.assertNotIn(token, self.html)

    def test_nothing_is_ever_written_as_html(self):
        """The only route from embedded data to the document is textContent."""
        self.assertNotIn(".innerHTML", self.html)
        self.assertNotIn("document.write", self.html)
        self.assertNotIn("eval(", self.html)
        self.assertGreater(self.html.count("textContent"), 5)

    def test_the_payload_block_cannot_be_closed_early(self):
        hostile = package_mod.render_html(
            dict(self.data, title="</script><img src=x onerror=alert(1)>"))
        self.assertNotIn("</script><img", hostile)

    def test_no_path_from_this_machine_appears(self):
        for leak in (str(ROOT), str(pathlib.Path.home()), "/local/home"):
            with self.subTest(leak=leak):
                self.assertNotIn(leak, self.html)

    def test_the_embedded_audio_belongs_to_its_own_revision(self):
        digests = [row["audio"]["mix"]["sha256"]
                   for row in self.data["revisions"]]
        self.assertEqual(len(set(digests)), 2)
        for row in self.data["revisions"]:
            asset = row["audio"]["mix"]
            self.assertTrue(asset["data"])
            self.assertIn(asset["mime"], ("audio/mpeg", "audio/wav"))

    def test_a_refused_build_names_what_was_wrong(self):
        for sources, profile in (
                ([(FIXTURES / "rc_base.nmt").as_posix()], "standard"),
                ([(FIXTURES / "rc_base.nmt").as_posix()] * 9, "standard"),
                ([(FIXTURES / "rc_base.nmt").as_posix(),
                  (FIXTURES / "rc08_repeated.nmt").as_posix()], "gilded")):
            with self.subTest(profile=profile, count=len(sources)):
                with self.assertRaises(package_mod.PackageError):
                    package_mod.build(sources, profile=profile, loops=1)

    def test_every_disclosure_travels_with_the_package(self):
        for phrase in ("non-linear", "HMP-AUDIO-002", "Nothing is synthesised"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, json.dumps(self.data))


class StudioIntegration(unittest.TestCase):
    """The endpoints and the page the interface is built from."""

    def test_the_two_comparisons_keep_their_own_names(self):
        """One compares representations, the other compares music.

        An earlier draft gave both the name `compare_revisions`, which
        silently replaced the HMP-4 equivalence answer with the HMP-5.6 one
        and broke three test classes that depend on it.
        """
        canonical = studio.compare_revisions(
            "music/mus001_01_periodI.nmt",
            "music/mus001_01_periodI_intro_candidate.nmt")
        self.assertIn("equivalence", canonical)
        self.assertIn("analysis", canonical)
        musical = studio.revision_comparison(
            "music/mus001_01_periodI.nmt",
            "music/mus001_01_periodI_intro_candidate.nmt")
        self.assertIn("alignment", musical)
        self.assertNotIn("equivalence", musical)

    def test_the_comparison_endpoint_assembles_one_agreeing_payload(self):
        payload = studio.revision_comparison(
            "music/mus001_01_periodI.nmt",
            "music/mus001_01_periodI_intro_candidate.nmt")
        for key in ("alignment", "differences", "grid_a", "grid_b", "audio",
                    "notes_a", "notes_b", "totals", "source_modifications"):
            with self.subTest(key=key):
                self.assertIn(key, payload)
        self.assertEqual(payload["alignment"]["shift_bars"], 4)

    def test_the_audition_endpoint_maps_the_bar(self):
        plan = studio.audition_plan(
            "music/mus001_01_periodI.nmt",
            "music/mus001_01_periodI_intro_candidate.nmt",
            kind=R.MEASURE, bar="8")
        self.assertEqual(plan["a"]["bar"], 8)
        self.assertEqual(plan["b"]["bar"], 12)
        self.assertIn("channel_roles", plan)

    def test_revision_notes_are_importable_and_validated_before_writing(self):
        self.assertEqual(studio.import_kind("x.nmtreview.json"),
                         studio.REVIEW_SUFFIX)
        self.assertIsNone(studio.import_kind("x.json"))
        before = sorted(p.name for p in MUSIC.iterdir())
        with self.assertRaises(studio.ImportRejected):
            studio.import_files([("probe.nmtreview.json",
                                  b'{"schema_version": 1}')])
        self.assertEqual(sorted(p.name for p in MUSIC.iterdir()), before)

    def test_the_transport_is_one_clock_with_two_gains(self):
        page = studio.PAGE
        for element in ("function cmpPrepare(", "function cmpStart(",
                        "function cmpSwitch(", "source.start(when, cmp.offset)",
                        "linearRampToValueAtTime", "window.nmtCompare",
                        "function cmpAudition(", "function blindStart("):
            with self.subTest(element=element):
                self.assertIn(element, page)
        self.assertNotIn("new Audio(", page.split("function cmpPrepare(")[1]
                         .split("function drawCompare(")[0])

    def test_blind_mode_hides_the_identifying_panels(self):
        page = studio.PAGE
        blind = page[page.index("function cmpRender(){"):]
        blind = blind[:blind.index("function cmpWireGrid()")]
        self.assertIn("if(blind){", blind)
        self.assertIn("blindPanel()", blind)
        self.assertIn("return;", blind)


class Preservation(unittest.TestCase):
    """Nothing in this milestone may touch the music."""

    def test_comparing_leaves_every_source_byte_identical(self):
        watched = [ORIGINAL, RESTORATION, FIXTURES / "rc_base.nmt"]
        before = {p: hashlib.sha256(p.read_bytes()).hexdigest()
                  for p in watched}
        a = R.Revision.load(ORIGINAL.as_posix())
        b = R.Revision.load(RESTORATION.as_posix())
        R.compare_pair(a, b)
        R.audition_plan(a, b, kind=R.MEASURE, bar=8)
        a.identities()
        after = {p: hashlib.sha256(p.read_bytes()).hexdigest()
                 for p in watched}
        self.assertEqual(before, after)

    def test_the_comparison_adds_no_nes_resource(self):
        from nmt import emit_famistudio, produce
        before = {}
        for source in (ORIGINAL, RESTORATION):
            score = produce.load_score(source)
            emitter = emit_famistudio.FamiStudioEmitter(score, name="probe")
            before[source] = (emitter.emit(),
                              emitter.stats.get("total_data_bytes"))
        R.compare_pair(R.Revision.load(ORIGINAL.as_posix()),
                       R.Revision.load(RESTORATION.as_posix()))
        for source in (ORIGINAL, RESTORATION):
            score = produce.load_score(source)
            emitter = emit_famistudio.FamiStudioEmitter(score, name="probe")
            with self.subTest(source=source.name):
                self.assertEqual(emitter.emit(), before[source][0])
                self.assertEqual(emitter.stats.get("total_data_bytes"),
                                 before[source][1])

    def test_nothing_in_the_comparison_writes_to_music(self):
        source = (ROOT / "nmt/revisions.py").read_text()
        for forbidden in ("write_text(", "write_bytes(", ".unlink(",
                          ".rename(", "shutil.copy", "os.remove"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, source)


class ControlSets(unittest.TestCase):
    """The controls are part of the protected suite, not a separate promise."""

    def test_every_mandatory_comparison_control_exists(self):
        import verify_revisions
        ids = [c[0] for c in verify_revisions.CONTROLS]
        mandatory = ["RC-%02d" % n for n in range(1, 31)]
        covered = set(ids) | set(verify_revisions.PENDING)
        missing = [name for name in mandatory if name not in covered]
        self.assertEqual(missing, [],
                         "every RC control must either run here or be named "
                         "against the control that establishes it")
        self.assertEqual(len(ids), len(set(ids)))

    def test_the_browser_controls_cover_the_comparison(self):
        import browser_controls
        ids = [c[0] for c in browser_controls.CONTROLS]
        self.assertEqual(ids[:20], ["BR-%02d" % n for n in range(1, 21)],
                         "the HMP-5.5 browser controls stay first and intact")
        # A prefix again, for the reason HMP-5.5-R2 learned: a correction may
        # add controls but may not drop one. BR-41 onward cover the corrected
        # package -- every pairing, the roll, the navigation, the isolation.
        self.assertEqual(ids[20:40], ["BR-%02d" % n for n in range(21, 41)])
        self.assertEqual(ids[40:], ["BR-%02d" % n for n in range(41, 45)])
        self.assertEqual(len(ids), len(set(ids)))


if __name__ == "__main__":
    unittest.main()
