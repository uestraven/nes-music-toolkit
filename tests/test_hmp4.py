#!/usr/bin/env python3
"""HMP-4 / HMP-4-R1 regression tests for FamiStudio interoperability.

Headquarters directed permanent regression coverage for all seven
interoperability defects found during this milestone. Each has a test below
named for it, and each would fail if the defect returned.

THE CLASSIFICATION BOUNDARY IS ITSELF TESTED. HMP-4-R1 §4 requires
FORMAT-VERIFIED and APPLICATION-VERIFIED to stay distinct, and §22 forbids
promoting a format-level round trip to application-level qualification. Tests
here assert that every report says `application_verified: false` and that no
tool claims otherwise, because that boundary is a claim about evidence and is
exactly the kind of thing that erodes quietly.

Class names beginning `Host` need no assembler and no emulator.
"""
import json
import pathlib
import re
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from nmt import (compare, emit_famistudio, emit_fstext, import_fstext, ir,
                 mml)                                            # noqa: E402

DEMOS = ["music/demo_village.nmt", "music/demo_overworld.nmt",
         "music/demo_battle.nmt", "music/demo_character.nmt",
         "music/demo_dungeon.nmt", "music/demo_wayfarer.nmt"]

# The upstream reader's own grammar, reproduced so a test can assert that an
# exported file would survive it.
NAME_RE = re.compile(r'^\s*([^"=\s]+)\s*(.*)\s*$')
ATTR_RE = re.compile(r'([^"=\s]+)\s*=\s*"((?:""|[^"])+)"')


def reader_rejects(text):
    """Lines the upstream reader's SplitLine would discard."""
    bad = []
    for n, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        match = NAME_RE.match(line)
        if not match or ATTR_RE.sub("", match.group(2)).strip():
            bad.append((n, line))
    return bad


def _total_data_bytes(score):
    """Assembled-size accounting for a score, via the production emitter."""
    emitter = emit_famistudio.FamiStudioEmitter(score)
    emitter.emit()
    return emitter.stats["total_data_bytes"]


def round_trip(source):
    score = mml.parse_file(ROOT / source)
    text = emit_fstext.emit(score)
    return score, text, import_fstext.import_text(text, source="rt.txt")


# ------------------------------------------- defect 1: the empty attribute
class HostEmptyAttributeDefect(unittest.TestCase):
    """The defect that made every exported file unrecognisable.

    `Copyright=""` -- the reader's AttributeRegex requires at least one
    character in a value, so the attribute never matches, `SplitLine` finds
    residue and discards the WHOLE LINE, and `LooksLikeFamiStudioText` tests
    exactly `SplitLine(lines[0]) == "Project"`. A file with an empty attribute
    on line 1 is therefore not recognised as FamiStudio Text at all.
    """

    def test_no_exported_line_is_rejected_by_the_readers_grammar(self):
        for source in DEMOS:
            text = emit_fstext.emit(mml.parse_file(ROOT / source))
            bad = reader_rejects(text)
            self.assertEqual(bad, [], "%s: %s" % (source, bad[:2]))

    def test_the_project_line_is_recognisable(self):
        """LooksLikeFamiStudioText's exact test."""
        for source in DEMOS:
            text = emit_fstext.emit(mml.parse_file(ROOT / source))
            first = text.splitlines()[0]
            match = NAME_RE.match(first)
            self.assertIsNotNone(match, source)
            self.assertEqual(match.group(1), "Project", source)
            self.assertEqual(ATTR_RE.sub("", match.group(2)).strip(), "",
                             "%s: residue after attributes" % source)

    def test_no_exported_attribute_has_an_empty_value(self):
        for source in DEMOS:
            text = emit_fstext.emit(mml.parse_file(ROOT / source))
            self.assertEqual(re.findall(r'[A-Za-z]+=""', text), [], source)

    def test_an_empty_attribute_would_still_be_caught(self):
        """The detector must stay able to see the defect return."""
        text = emit_fstext.emit(mml.parse_file(ROOT / DEMOS[0]))
        lines = text.splitlines()
        lines[0] += ' Copyright=""'
        self.assertTrue(reader_rejects("\n".join(lines)))


# ------------------------------------------------ defect 2: note releases
class HostNoteReleaseSurvivesRoundTrip(unittest.TestCase):
    """The exporter never wrote `Release`, so every note release was lost."""

    def test_a_release_is_exported(self):
        score = mml.parse_file(ROOT / "music/demo_character.nmt")
        released = [e for evs in score.flatten().values() for e in evs
                    if e.kind == "note" and e.release_at is not None]
        self.assertTrue(released, "the fixture must contain a note release")
        text = emit_fstext.emit(score)
        self.assertIn('Release="', text,
                      "the exporter must write note releases")

    def test_a_release_survives_export_and_reimport(self):
        score, _text, result = round_trip("music/demo_character.nmt")
        before = sorted(e.release_at for evs in score.flatten().values()
                        for e in evs
                        if e.kind == "note" and e.release_at is not None)
        after = sorted(e.release_at for evs in result.score.flatten().values()
                       for e in evs
                       if e.kind == "note" and e.release_at is not None)
        self.assertTrue(before)
        self.assertEqual(before, after)

    def test_dropping_releases_is_detected(self):
        score, text, _r = round_trip("music/demo_character.nmt")
        stripped = re.sub(r'\s*Release="\d+"', "", text)
        imported = import_fstext.import_text(stripped, source="x.txt")
        report = compare.compare(score.flat_score(), imported.score)
        self.assertTrue(report["material_differences"],
                        "a dropped release must be a material difference")


# ------------------------------------------------- defects 3-7: fidelity
class HostImportFidelity(unittest.TestCase):
    """Semantic checks for each remaining importer defect."""

    def test_instrument_waves_are_inferred_from_the_channel(self):
        """Defect 3: every instrument imported as `pulse`.

        The format does not state an instrument's wave; FamiStudio infers it
        from the channel the instrument is played on. A triangle bass and a
        noise drum both became pulse instruments, which the IR validator
        accepts and which changes what every one of them sounds like.
        """
        score, _text, result = round_trip("music/demo_village.nmt")
        before = {i.name: i.wave for i in score.instruments}
        after = {i.name: i.wave for i in result.score.instruments}
        for name, wave in before.items():
            self.assertEqual(after.get(name), wave, name)
        self.assertIn("triangle", after.values())
        self.assertIn("noise", after.values())

    def test_noise_pitch_uses_the_exporters_exact_inverse(self):
        """Defect 4: `midi % 16` instead of `midi - 24` turned index 2 into 10."""
        score, _text, result = round_trip("music/demo_village.nmt")
        before = [e.note for e in score.flatten().get("noise", [])
                  if e.kind == "note"]
        after = [e.note for e in result.score.flatten().get("noise", [])
                 if e.kind == "note"]
        self.assertTrue(before)
        self.assertEqual(before, after)
        for value in after:
            self.assertTrue(0 <= value <= 15, value)

    def test_a_stop_lasts_until_the_next_event(self):
        """Defect 5: a Stop got duration 1, making every rest one frame."""
        score, _text, result = round_trip("music/demo_overworld.nmt")
        rests = [e for evs in result.score.flatten().values() for e in evs
                 if e.kind == "rest"]
        self.assertTrue(rests)
        self.assertTrue(any(r.duration > 1 for r in rests),
                        "no rest lasted more than one frame")

    def test_rest_gaps_span_pattern_boundaries(self):
        """Defect 6: a gap computed inside one pattern clamped a rest that
        crossed a boundary to the frames left in its own pattern."""
        score, _text, result = round_trip("music/demo_overworld.nmt")
        report = compare.compare(score.flat_score(), result.score)
        offenders = [d for d in report["material_differences"]
                     if d["kind"] == "rest" and d["field"] == "duration"]
        self.assertEqual(offenders, [], offenders[:2])

    def test_a_pitch_slide_survives_a_valueless_line(self):
        """Defect 7: a slide at a frame of its own becomes a Note line with no
        Value, which was dropped entirely."""
        score, text, result = round_trip("music/demo_wayfarer.nmt")
        before = [e for evs in score.flatten().values() for e in evs
                  if e.kind == "slide"]
        self.assertTrue(before, "the fixture must contain a pitch slide")
        self.assertIn("SlideTarget=", text)
        after = [e for evs in result.score.flatten().values() for e in evs
                 if e.kind == "slide"]
        self.assertEqual(len(before), len(after))
        self.assertEqual(sorted(e.note for e in before),
                         sorted(e.note for e in after))


# ------------------------------------------------- the equivalence contract
class HostRoundTripEquivalence(unittest.TestCase):
    def test_every_demonstration_round_trips_without_material_difference(self):
        for source in DEMOS:
            score, _text, result = round_trip(source)
            report = compare.compare(score.flat_score(), result.score)
            self.assertEqual(
                report["material_differences"], [],
                "%s: %s" % (source, report["material_differences"][:2]))
            self.assertIn(report["equivalence"],
                          (compare.STRUCTURAL, compare.SEMANTIC), source)

    def test_the_comparison_never_claims_playback_equivalence(self):
        """PLAYBACK equivalence needs two built ROMs and is never claimed from
        the canonical representation alone."""
        score, _t, result = round_trip(DEMOS[0])
        report = compare.compare(score.flat_score(), result.score)
        self.assertNotEqual(report["equivalence"], compare.PLAYBACK)
        self.assertFalse(report["application_verified"])

    def test_the_flattening_storage_cost_is_paid_once(self):
        """WP H: the round trip costs storage, but only on the first trip.

        The exporter flattens each channel to one item, so phrase reuse is
        lost and the imported form is larger. That is structural. What must
        not happen is the cost compounding over repeated trips -- which would
        make the editing workflow progressively more expensive every time a
        composition went through FamiStudio.
        """
        for source in ("music/demo_character.nmt", "music/bench6_stress.nmt"):
            score = mml.parse_file(ROOT / source)
            sizes = [_total_data_bytes(score)]
            current = score
            for _ in range(3):
                text = emit_fstext.emit(current)
                current = import_fstext.import_text(
                    text, source="trip.txt").score
                sizes.append(_total_data_bytes(current))
            self.assertGreater(sizes[1], sizes[0],
                               "%s: flattening should cost something" % source)
            self.assertEqual(sizes[1:], [sizes[1]] * 3,
                             "%s: cost compounded: %s" % (source, sizes))

    def test_conversion_is_deterministic(self):
        for source in DEMOS[:3]:
            a = emit_fstext.emit(mml.parse_file(ROOT / source))
            b = emit_fstext.emit(mml.parse_file(ROOT / source))
            self.assertEqual(a, b, source)
            ia = import_fstext.import_text(a, source="x").score.to_json()
            ib = import_fstext.import_text(b, source="x").score.to_json()
            self.assertEqual(ia, ib, source)


# ------------------------------------------------ the classification boundary
class HostQualificationClassification(unittest.TestCase):
    """HMP-4-R1 §4: the categories must be visible and must stay distinct."""

    def test_the_four_categories_exist(self):
        for name in ("FORMAT_VERIFIED", "APPLICATION_VERIFIED", "UNSUPPORTED",
                     "BLOCKED"):
            self.assertTrue(hasattr(import_fstext, name), name)

    def test_an_import_reports_format_verified_and_not_application_verified(self):
        _score, _text, result = round_trip(DEMOS[0])
        report = result.report()
        self.assertEqual(report["classification"],
                         import_fstext.FORMAT_VERIFIED)
        self.assertFalse(report["application_verified"])
        self.assertIn("BLOCKED", report["application_qualification"])

    def test_nothing_in_the_toolkit_claims_application_verification(self):
        """No tool may assert APPLICATION-VERIFIED while WP A is blocked."""
        offenders = []
        for path in sorted((ROOT / "nmt").glob("*.py")) + \
                sorted((ROOT / "tools").glob("*.py")):
            text = path.read_text()
            if re.search(r'["\']APPLICATION-VERIFIED["\']', text) \
                    and "APPLICATION_VERIFIED =" not in text:
                offenders.append(path.name)
        self.assertEqual(offenders, [],
                         "these claim APPLICATION-VERIFIED: %s" % offenders)

    def test_the_compatibility_matrix_keeps_the_distinction(self):
        """WP J: the matrix is a deliverable, and it must not drift."""
        path = ROOT / "docs/FAMISTUDIO_COMPATIBILITY.md"
        self.assertTrue(path.exists(), "WP J matrix is missing")
        text = path.read_text()
        for category in ("FORMAT-VERIFIED", "APPLICATION-VERIFIED",
                         "UNSUPPORTED", "BLOCKED"):
            self.assertIn(category, text, category)
        # The per-feature rows must stay FORMAT-VERIFIED: one composition's
        # round trip through the application does not qualify each feature
        # individually, and §1 is a per-feature table.
        self.assertIn("no row in §1 does", text)
        self.assertIn("still never been run here", text)
        # Where a row IS promoted, the promotion must name its evidence.
        self.assertIn("APPLICATION-VERIFIED", text)
        self.assertIn("RETURNED_ARTIFACTS.md", text)

    def test_the_sfx_assessment_is_recorded_as_unsupported(self):
        """WP I: a bounded assessment, not an open investigation."""
        path = ROOT / "docs/FAMISTUDIO_SFX_INTEROP.md"
        self.assertTrue(path.exists(), "WP I assessment is missing")
        text = path.read_text()
        self.assertIn("UNSUPPORTED for bidirectional interchange", text)
        self.assertIn("NMT-SFX is retained", text)

    def test_the_blocker_evidence_is_preserved(self):
        path = ROOT / "docs/evidence/hmp4/WP_A_BLOCKED.json"
        self.assertTrue(path.exists())
        doc = json.loads(path.read_text())
        self.assertEqual(doc["status"], "BLOCKED")
        self.assertEqual(doc["host"]["glibc"], "2.26")
        self.assertGreaterEqual(len(doc["blockers"]), 3)
        self.assertGreaterEqual(len(doc["alternatives_investigated"]), 4)


class HostExternalQualificationPackage(unittest.TestCase):
    """The package is the only route to closing WP A, so its two mandated
    steps must not quietly disappear from the checklist."""

    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(ROOT / "tools"))
        import make_external_package
        cls.mod = make_external_package
        cls.manifest = make_external_package.build(
            out_name="build/test_external_qualification")
        cls.out = ROOT / "build/test_external_qualification"
        cls.readme = (cls.out / "README.md").read_text()

    def test_the_unmodified_export_is_requested_before_any_edit(self):
        """Without this baseline an edited export cannot be attributed: a
        difference could come from the edit or from the application."""
        unmodified = self.readme.find("WITHOUT changing anything")
        edited = self.readme.find("Now edit something")
        self.assertNotEqual(unmodified, -1, "no unmodified-export step")
        self.assertNotEqual(edited, -1, "no edit step")
        self.assertLess(unmodified, edited,
                        "the unmodified export must be requested first")
        self.assertIn("demo_village_unmodified.txt", self.readme)

    def test_a_famistudio_authored_composition_is_required(self):
        self.assertIn("REQUIRED: compose something", self.readme)
        self.assertIn("required, not optional", self.readme)
        entry = self.manifest["expected_return"][
            "return/famistudio_original.txt"]
        self.assertTrue(entry["required"])
        # And the consequence of not getting one must be stated, not implied.
        self.assertIn("UNQUALIFIED", entry["if_not_supplied"])

    def test_the_reverse_direction_records_its_condition(self):
        """It is no longer UNQUALIFIED -- a real authored piece came back and
        builds -- but it is conditional, and the condition must be stated."""
        matrix = (ROOT / "docs/FAMISTUDIO_COMPATIBILITY.md").read_text()
        self.assertIn("FamiStudio-authored first", matrix)
        self.assertIn("SUPPORTED UNDER CONDITIONS", matrix)
        # The condition, and the reason it is a refusal rather than a split.
        self.assertIn("wave-typed", matrix)
        self.assertIn("SAMPLED", matrix)

    def test_the_checksums_cover_the_instructions_too(self):
        """A package whose instructions are not hashed is not
        self-verifying."""
        checksums = (self.out / "CHECKSUMS.md").read_text()
        for name in ("README.md", "MANIFEST.json"):
            self.assertIn("  %s\n" % name, checksums, name)
        listed = re.findall(r"^([0-9a-f]{64})  (\S+)$", checksums,
                            re.MULTILINE)
        self.assertEqual(len(listed), 18, "expected 18 hashed members")
        for digest, rel in listed:
            path = self.out / rel
            self.assertTrue(path.exists(), rel)
            import hashlib
            self.assertEqual(
                hashlib.sha256(path.read_bytes()).hexdigest(), digest, rel)

    def test_the_package_never_claims_the_application_ran(self):
        self.assertIn("cannot run FamiStudio", self.readme)
        self.assertIn("not APPLICATION-VERIFIED", self.readme)


class HostVolumeSlideInterchange(unittest.TestCase):
    """HMP-5 WP K: bidirectional volume-slide interchange.

    Three defects sat on top of each other here, and the outermost hid the
    others: the exporter never wrote VolumeSlideTarget at all, because the
    attribute was missing from its output key list.
    """

    SOURCE = "music/bench7_expression.nmt"

    def setUp(self):
        self.score = mml.parse_file(ROOT / self.SOURCE)
        self.text = emit_fstext.emit(self.score)

    def test_the_target_attribute_is_actually_written(self):
        """Defect: VolumeSlideTarget was absent from the exporter's key order,
        so no exported file had ever contained one."""
        self.assertIn("VolumeSlideTarget", self.text)
        lines = [l for l in self.text.splitlines()
                 if "VolumeSlideTarget" in l]
        self.assertEqual(len(lines), 4, "bench7_expression has four slides")

    def test_start_and_target_differ(self):
        """Defect: both attributes were written as the target, giving
        `volumeDelta = Volume - VolumeSlideTarget` of zero -- a slide that did
        not slide."""
        import re
        for line in self.text.splitlines():
            if "VolumeSlideTarget" not in line:
                continue
            start = int(re.search(r'Volume="(\d+)"', line).group(1))
            target = int(re.search(r'VolumeSlideTarget="(\d+)"',
                                   line).group(1))
            self.assertNotEqual(start, target,
                                "zero-delta slide: %s" % line.strip())

    def test_the_start_volume_crosses_pattern_boundaries(self):
        """Defect: the running channel volume was reset per pattern, so a
        slide whose starting volume was set in an earlier 256-frame pattern
        exported from the wrong value. bench7_expression sets volume 8 at
        frame 240 and slides at frame 288 -- different patterns."""
        import re
        starts = sorted(int(re.search(r'Volume="(\d+)"', l).group(1))
                        for l in self.text.splitlines()
                        if "VolumeSlideTarget" in l)
        self.assertIn(8, starts,
                      "the volume set in the previous pattern was lost")

    def test_a_slide_survives_reimport_with_its_target(self):
        result = import_fstext.import_text(self.text, source="rt.txt")
        slides = [e for evs in result.score.flatten().values() for e in evs
                  if e.kind == "volume_slide"]
        self.assertEqual(len(slides), 4)
        self.assertEqual(sorted(e.value for e in slides), [4, 6, 15, 15])

    def test_only_the_slide_duration_is_lost_and_it_is_reported(self):
        """The irreducible limit. FamiStudio has no slide duration: it infers
        one from the distance to the next note
        (Channel.GetVolumeSlideDuration). So the target survives exactly and
        the duration cannot, and the comparison must say so rather than
        tolerate it -- a 12-frame fade and a 49-frame fade sound different.
        """
        result = import_fstext.import_text(self.text, source="rt.txt")
        report = compare.compare(self.score.flat_score(), result.score)
        fields = {d["field"] for d in report["material_differences"]}
        self.assertEqual(fields, {"duration"},
                         "only slide duration may remain material: %s"
                         % report["material_differences"])

    def test_pattern_padding_alone_is_not_material(self):
        """A channel control event makes no sound on its own, so its duration
        must not push out the end of the piece."""
        result = import_fstext.import_text(self.text, source="rt.txt")
        report = compare.compare(self.score.flat_score(), result.score)
        tolerated = {d["field"] for d in report["tolerated_differences"]}
        self.assertIn("length_frames", tolerated)


class HostMistakenFormatDiagnostics(unittest.TestCase):
    """A near-miss file must be named, not described by grammar.

    "The reader requires `Type Key=\"Value\"`" is true and answers a question
    nobody asked: what went wrong was the menu item, not the syntax. This
    mistake has now happened twice -- a returned qualification file in HMP-4
    and a composition delivery in HMP-5-R1 -- which is twice more than a
    guessable error message should allow.
    """

    CASES = (
        ("# FamiTracker text export 0.4.2\n\n# Song information\n",
         "FamiTracker text export", "FamiStudio Text"),
        ("NESM\x1a\x01binary", "NSF", "cannot be imported"),
        ("MThd\x00\x00\x00\x06", "MIDI", "does not read MIDI"),
        ('#FORMAT 3\n#TITLE "x"\n', "NMT-MML", "Import it as a .nmt"),
        ("[Module]\nSomething=1\n", "FamiTracker module", "Export the module"),
    )

    def test_each_near_miss_is_named_with_its_remedy(self):
        for text, expect_name, expect_remedy in self.CASES:
            with self.subTest(format=expect_name):
                with self.assertRaises(import_fstext.ImportError_) as caught:
                    import_fstext.import_text(text, source="probe.txt")
                message = str(caught.exception)
                self.assertIn(expect_name, message)
                self.assertIn(expect_remedy, message)
                self.assertNotIn("The reader requires", message,
                                 "the grammar was explained instead of the "
                                 "mistake being named")

    def test_the_famitracker_remedy_names_the_menu_item(self):
        with self.assertRaises(import_fstext.ImportError_) as caught:
            import_fstext.import_text("# FamiTracker text export 0.4.2\n",
                                      source="x.txt")
        self.assertIn("File > Export > FamiStudio Text", str(caught.exception))

    def test_a_genuine_famistudio_file_is_unaffected(self):
        score = mml.parse_file(ROOT / "music/demo_village.nmt")
        result = import_fstext.import_text(emit_fstext.emit(score),
                                           source="real.txt")
        self.assertEqual(result.score.length_frames, score.length_frames)

    def test_an_unrecognised_file_still_gets_the_grammar(self):
        """The fallback must remain for a file that is not a known near-miss:
        naming formats is an improvement on the generic message, not a
        replacement for it."""
        with self.assertRaises(import_fstext.ImportError_) as caught:
            import_fstext.import_text("totally unrelated content\n",
                                      source="odd.txt")
        self.assertIn("not a FamiStudio Text line", str(caught.exception))


class HostReturnedAudioAnalysis(unittest.TestCase):
    """The returned external artifacts were audio, not Text exports. The tool
    that reads them must not overstate what audio can establish."""

    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(ROOT / "tools"))
        import analyse_returned_audio
        cls.mod = analyse_returned_audio

    def _write_wav(self, path, samples, rate=44100):
        import array
        import wave
        with wave.open(str(path), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes(array.array("h", samples).tobytes())

    def test_the_duration_check_discriminates(self):
        """A tempo misread is the failure this is for, so it must fail on a
        wrong length and pass on a right one."""
        import math
        import tempfile
        score_path = ROOT / "build/gen/demo_village.json"
        if not score_path.exists():
            self.skipTest("run `make music` first")
        score = ir.Score.from_json(score_path.read_text())
        rate = 44100
        right = int(round(score.length_frames * rate / self.mod.NTSC_FPS))
        tmp = pathlib.Path(tempfile.mkdtemp())
        for name, count in (("right.wav", right),
                            ("wrong.wav", int(right * 1.5))):
            tone = [int(8000 * math.sin(2 * math.pi * 440 * i / rate))
                    for i in range(count)]
            self._write_wav(tmp / name, tone)
        ok = self.mod.analyse(tmp / "right.wav", score_path)
        bad = self.mod.analyse(tmp / "wrong.wav", score_path)
        duration = [c for c in ok["checks"] if "duration" in c["check"]][0]
        self.assertEqual(duration["result"], "PASS")
        duration = [c for c in bad["checks"] if "duration" in c["check"]][0]
        self.assertEqual(duration["result"], "FAIL")

    def test_a_render_never_claims_a_format_round_trip(self):
        import math
        import tempfile
        score_path = ROOT / "build/gen/demo_village.json"
        if not score_path.exists():
            self.skipTest("run `make music` first")
        score = ir.Score.from_json(score_path.read_text())
        rate = 44100
        count = int(round(score.length_frames * rate / self.mod.NTSC_FPS))
        tmp = pathlib.Path(tempfile.mkdtemp())
        self._write_wav(tmp / "a.wav",
                        [int(8000 * math.sin(2 * math.pi * 440 * i / rate))
                         for i in range(count)])
        report = self.mod.analyse(tmp / "a.wav", score_path)
        self.assertFalse(report["establishes_format_round_trip"])
        self.assertEqual(report["classification"],
                         "APPLICATION-RENDERED AUDIO")
        # The verdict must stay scoped to timing even when every check passes.
        self.assertIn("TEMPO AND LENGTH", report["verdict"])
        self.assertIn("Covers timing only", report["verdict_scope"])

    def test_diff_reports_a_file_as_identical_to_itself(self):
        import tempfile
        tmp = pathlib.Path(tempfile.mkdtemp())
        self._write_wav(tmp / "x.wav", [100, -100] * 5000)
        result = self.mod.diff(tmp / "x.wav", tmp / "x.wav")
        self.assertTrue(result["identical"])
        self.assertIsNone(result["first_differing_sample"])

    def test_the_returned_assessment_is_preserved(self):
        path = ROOT / "docs/evidence/hmp4/RETURNED_ARTIFACTS.md"
        self.assertTrue(path.exists(), "the assessment is a deliverable")
        text = path.read_text()
        # The findings that must not be softened later. Two defects, the
        # measured register result, and the one step still outstanding.
        self.assertIn("could not read ANY genuine FamiStudio export", text)
        self.assertIn("silent instrument mis-typing", text)
        self.assertIn("PLAYBACK-IDENTICAL", text)
        self.assertIn("FamiTracker", text)
        # Cycle timestamps are ignored on purpose; the reason must stay on the
        # record, because it looks like a bug until it is explained.
        self.assertIn("Cycle timestamps are ignored on purpose", text)


class HostRealApplicationExports(unittest.TestCase):
    """Defects 8 and 9: both found only when the real application wrote the
    file, and both invisible while the toolkit read only its own output."""

    RETURNED = ROOT / "handoff/return"

    # A minimal project shaped the way FamiStudio actually writes one: every
    # channel of the configuration present, DPCM last and empty.
    FIXTURE = '\n'.join([
        'Project Version="4.5.5" TempoMode="FamiStudio" Name="T" Author="A"',
        '\tInstrument Name="i1" Color="3eb3f9"',
        '\t\tEnvelope Type="Volume" Length="2" Values="15,0"',
        '\tSong Name="S" Length="1" LoopPoint="0" PatternLength="16"'
        ' BeatLength="4" NoteLength="1" Groove="1" GroovePaddingMode="Middle"',
        '\t\tChannel Type="Square1"',
        '\t\t\tPattern Name="P"',
        '\t\t\t\tNote Time="0" Value="C4" Duration="4" Instrument="i1"',
        '\t\t\tPatternInstance Time="0" Pattern="P"',
        '\t\tChannel Type="Square2"',
        '\t\tChannel Type="Triangle"',
        '\t\tChannel Type="Noise"',
        '\t\tChannel Type="DPCM"',
    ]) + '\n'

    def test_an_empty_dpcm_channel_is_accepted(self):
        """FamiStudio writes every channel of the configuration, empty or not
        -- `foreach (var channel in song.Channels)` with no emptiness test --
        so a 2A03 project always ends with a bare DPCM line. Refusing it made
        the importer unable to read ANY genuine export."""
        result = import_fstext.import_text(self.FIXTURE, source="f.txt")
        # Only Square1 carries notes in the fixture; the other declared-but-
        # empty channels, DPCM included, contribute nothing.
        self.assertEqual(sorted(result.score.channels), ["pulse1"])
        # Accepted, but not silently: it must be visible as a diagnostic.
        self.assertTrue(any("DPCM" in d.feature for d in result.diagnostics),
                        "the empty channel must still be reported")

    def test_a_dpcm_channel_with_content_is_still_refused(self):
        """The safety property must survive the fix."""
        text = self.FIXTURE.replace(
            '\t\tChannel Type="DPCM"\n',
            '\t\tChannel Type="DPCM"\n'
            '\t\t\tPattern Name="D"\n'
            '\t\t\t\tNote Time="0" Value="C4" Duration="4"\n'
            '\t\t\tPatternInstance Time="0" Pattern="D"\n')
        with self.assertRaises(import_fstext.ImportRefused) as caught:
            import_fstext.import_text(text, source="f.txt")
        self.assertIn("DPCM", caught.exception.diagnostic.feature)

    def test_one_instrument_across_waves_is_refused_not_mis_typed(self):
        """An NMT instrument is wave-typed; a FamiStudio one is not. Taking
        whichever channel came first silently mis-typed the instrument on
        every other channel."""
        text = self.FIXTURE.replace(
            '\t\tChannel Type="Triangle"\n',
            '\t\tChannel Type="Triangle"\n'
            '\t\t\tPattern Name="Q"\n'
            '\t\t\t\tNote Time="0" Value="C3" Duration="4" '
            'Instrument="i1"\n'
            '\t\t\tPatternInstance Time="0" Pattern="Q"\n')
        with self.assertRaises(import_fstext.ImportRefused) as caught:
            import_fstext.import_text(text, source="f.txt")
        diag = caught.exception.diagnostic
        self.assertIn("i1", diag.feature)
        # The diagnostic must name the channels and the remedy, not just fail.
        self.assertIn("pulse1", diag.reason)
        self.assertIn("triangle", diag.reason)
        self.assertIn("duplicate", diag.corrective_action)

    def test_an_envelope_free_instrument_may_span_waves(self):
        """A blank FamiStudio project's default instrument has NO envelopes,
        and a composer sketching on all four channels will use it on all four.
        Refusing that would make the most ordinary FamiStudio-first workflow
        impossible for no benefit: with no envelopes there is nothing whose
        meaning could differ between waves."""
        text = self.FIXTURE.replace(
            '\t\tEnvelope Type="Volume" Length="2" Values="15,0"\n', ''
        ).replace(
            '\t\tChannel Type="Triangle"\n',
            '\t\tChannel Type="Triangle"\n'
            '\t\t\tPattern Name="Q"\n'
            '\t\t\t\tNote Time="0" Value="C3" Duration="4" '
            'Instrument="i1"\n'
            '\t\t\tPatternInstance Time="0" Pattern="Q"\n')
        result = import_fstext.import_text(text, source="f.txt")
        self.assertEqual(result.losses, [], "strict import must accept it")
        # Accepted, but visibly: the span must still be reported.
        spans = [d for d in result.diagnostics if "across waves" in d.feature]
        self.assertEqual(len(spans), 1)
        self.assertIn("NO envelopes", spans[0].reason)

    def test_an_instrument_with_envelopes_still_may_not_span_waves(self):
        """The relaxation must not reopen defect 9. One envelope is enough to
        make the meaning wave-dependent."""
        text = self.FIXTURE.replace(
            '\t\tChannel Type="Triangle"\n',
            '\t\tChannel Type="Triangle"\n'
            '\t\t\tPattern Name="Q"\n'
            '\t\t\t\tNote Time="0" Value="C3" Duration="4" '
            'Instrument="i1"\n'
            '\t\t\tPatternInstance Time="0" Pattern="Q"\n')
        with self.assertRaises(import_fstext.ImportRefused) as caught:
            import_fstext.import_text(text, source="f.txt")
        # The refusal must name the envelope that makes it ambiguous.
        self.assertIn("volume", caught.exception.diagnostic.reason)

    def test_lossy_mode_records_the_wave_conflict_and_continues(self):
        text = self.FIXTURE.replace(
            '\t\tChannel Type="Triangle"\n',
            '\t\tChannel Type="Triangle"\n'
            '\t\t\tPattern Name="Q"\n'
            '\t\t\t\tNote Time="0" Value="C3" Duration="4" '
            'Instrument="i1"\n'
            '\t\t\tPatternInstance Time="0" Pattern="Q"\n')
        result = import_fstext.import_text(text, source="f.txt", lossy=True)
        self.assertEqual(len(result.losses), 1)
        self.assertIn("i1", result.losses[0].feature)

    def test_provenance_never_upgrades_the_conversion_claim(self):
        """Recording that the INPUT came from the application must not make
        the conversion itself application-verified."""
        result = import_fstext.import_text(
            self.FIXTURE, source="f.txt",
            application_source="FamiStudio 4.5.5")
        report = result.report()
        self.assertFalse(report["application_verified"])
        self.assertEqual(report["application_source"], "FamiStudio 4.5.5")
        self.assertIn("provenance is application-generated",
                      report["application_qualification"])
        self.assertIn("not claimed here",
                      report["application_qualification"])

    def test_an_all_default_envelope_equals_an_absent_one(self):
        """Measured, not argued: FamiStudio drops an all-default envelope on
        re-export, and the $400E value sequences were identical."""
        import dataclasses
        base = import_fstext.import_text(self.FIXTURE, source="f.txt").score
        with_duty = ir.Score.from_json(base.to_json())
        with_duty.instruments[0] = dataclasses.replace(
            with_duty.instruments[0],
            duty=ir.Envelope(values=[0]))
        report = compare.compare(base, with_duty)
        self.assertEqual(report["material_differences"], [],
                         "an all-default duty envelope is not a difference")
        # But a NON-default one is.
        with_duty.instruments[0] = dataclasses.replace(
            with_duty.instruments[0], duty=ir.Envelope(values=[1]))
        report = compare.compare(base, with_duty)
        self.assertTrue(report["material_differences"],
                        "a non-default envelope going missing is material")

    @unittest.skipUnless((ROOT / "handoff/return").is_dir(),
                         "returned artifacts not present")
    def test_the_returned_round_trips_are_equivalent(self):
        """The qualified results themselves, re-derived from the returned
        files. Both unmodified exports must stay materially equivalent to
        their sources; the register traces behind the claim are recorded in
        docs/evidence/hmp4/RETURNED_ARTIFACTS.md and need an emulator."""
        cases = [("demo_battle_unmodified.txt", "music/demo_battle.nmt", 263),
                 ("demo_village_unmodified.txt", "music/demo_village.nmt",
                  120)]
        checked = 0
        for name, source_path, expected_events in cases:
            path = self.RETURNED / name
            if not path.exists():
                continue
            returned = import_fstext.import_file(
                path, application_source="FamiStudio 4.5.5")
            source = mml.parse_file(ROOT / source_path)
            report = compare.compare(source.flat_score(), returned.score)
            self.assertEqual(report["material_differences"], [],
                             "%s: %s" % (name,
                                         report["material_differences"][:3]))
            self.assertEqual(report["events_compared"], expected_events, name)
            checked += 1
        if not checked:
            self.skipTest("no unmodified exports present")


# --------------------------------------------------- unsupported features
class HostUnsupportedFeatureRejection(unittest.TestCase):
    """HMP-4 §7: silent feature removal is forbidden; strict is the default."""

    def _project(self, extra_project="", body=""):
        return ('Project Version="4.5.5" TempoMode="FamiStudio" Name="P"%s\n'
                '\tInstrument Name="I"\n'
                '\tSong Name="S" Length="1" LoopPoint="0" PatternLength="16" '
                'BeatLength="4" NoteLength="1" Groove="1" '
                'GroovePaddingMode="Middle"\n'
                '\t\tChannel Type="Square1"\n'
                '\t\t\tPattern Name="p0"\n'
                '%s'
                '\t\t\tPatternInstance Time="0" Pattern="p0"\n'
                % (extra_project, body or
                   '\t\t\t\tNote Time="0" Value="C4" Duration="8" '
                   'Instrument="I"\n'))

    def test_a_valid_minimal_project_imports(self):
        result = import_fstext.import_text(self._project(), source="m.txt")
        self.assertEqual(len(result.score.instruments), 1)

    def test_expansion_audio_is_refused(self):
        with self.assertRaises(import_fstext.ImportRefused) as ctx:
            import_fstext.import_text(
                self._project(extra_project=' Expansion="Vrc6"'),
                source="m.txt")
        self.assertIn("expansion", str(ctx.exception).lower())

    def test_famitracker_tempo_is_refused(self):
        text = self._project().replace('TempoMode="FamiStudio"',
                                       'TempoMode="FamiTracker"')
        with self.assertRaises(import_fstext.ImportRefused):
            import_fstext.import_text(text, source="m.txt")

    def test_an_unsupported_note_effect_is_refused_by_name(self):
        body = ('\t\t\t\tNote Time="0" Value="C4" Duration="8" '
                'Instrument="I" FinePitch="3"\n')
        with self.assertRaises(import_fstext.ImportRefused) as ctx:
            import_fstext.import_text(self._project(body=body), source="m.txt")
        self.assertIn("FinePitch", str(ctx.exception))

    def test_a_refusal_names_where_and_what_to_do(self):
        body = ('\t\t\t\tNote Time="0" Value="C4" Duration="8" '
                'Instrument="I" NoteDelay="2"\n')
        try:
            import_fstext.import_text(self._project(body=body), source="m.txt")
            self.fail("expected a refusal")
        except import_fstext.ImportRefused as exc:
            diag = exc.diagnostic
            self.assertGreater(diag.line, 0)
            self.assertTrue(diag.reason)
            self.assertTrue(diag.corrective_action)
            self.assertEqual(diag.classification, import_fstext.UNSUPPORTED)
            self.assertEqual(diag.channel, "Square1")
            self.assertEqual(diag.pattern, "p0")

    def test_lossy_mode_records_instead_of_refusing_and_must_be_asked_for(self):
        body = ('\t\t\t\tNote Time="0" Value="C4" Duration="8" '
                'Instrument="I" FinePitch="3"\n')
        result = import_fstext.import_text(self._project(body=body),
                                           source="m.txt", lossy=True)
        self.assertTrue(result.losses)
        self.assertIn("FinePitch", str(result.losses[0]))

    def test_the_readers_groove_rule_is_enforced(self):
        text = self._project().replace('NoteLength="1" Groove="1"',
                                       'NoteLength="2" Groove="1"')
        with self.assertRaises(import_fstext.ImportError_) as ctx:
            import_fstext.import_text(text, source="m.txt")
        self.assertIn("min(Groove)", str(ctx.exception))

    def test_a_multi_song_project_is_refused_with_a_route(self):
        text = self._project() + (
            '\tSong Name="S2" Length="1" LoopPoint="0" PatternLength="16" '
            'BeatLength="4" NoteLength="1" Groove="1" '
            'GroovePaddingMode="Middle"\n'
            '\t\tChannel Type="Square1"\n')
        with self.assertRaises(import_fstext.ImportRefused) as ctx:
            import_fstext.import_text(text, source="m.txt")
        self.assertIn("collection", str(ctx.exception))

    def test_canonical_validation_failures_are_wrapped_as_diagnostics(self):
        """An importer must emit a diagnostic, not an internal IRError."""
        text = self._project().replace('LoopPoint="0"', 'LoopPoint="1"')
        try:
            import_fstext.import_text(text, source="m.txt")
        except import_fstext.ImportError_ as exc:
            self.assertIn("m.txt", str(exc))
        except ir.IRError:
            self.fail("an internal IRError escaped the importer")


# ------------------------------------------------------- negative controls
class HostInteropControls(unittest.TestCase):
    REPORT = ROOT / "build/gen/interop_controls.json"

    def test_the_control_set_covers_every_required_defect(self):
        import interop_controls
        required = {
            "malformed_empty_attribute", "note_pitch_changed",
            "note_duration_changed", "instrument_envelope_missing",
            "envelope_loop_point_changed", "loop_boundary_shifted",
            "tempo_changed", "channel_assignment_altered",
            "pitch_slide_dropped", "note_release_dropped",
            "noise_translation_wrong", "expansion_audio_declared",
        }
        missing = required - set(interop_controls.CONTROLS)
        self.assertEqual(missing, set(), "missing controls: %s"
                         % sorted(missing))

    def test_every_control_changes_the_file(self):
        import interop_controls
        for name, spec in sorted(interop_controls.CONTROLS.items()):
            _score, clean = interop_controls._export(spec["source"])
            self.assertNotEqual(spec["patch"](clean), clean,
                                "%s changed nothing" % name)

    def test_the_recorded_controls_all_discriminated(self):
        if not self.REPORT.exists():
            self.skipTest("run `make interop-controls` first")
        doc = json.loads(self.REPORT.read_text())
        self.assertEqual(doc["failing"], 0)
        self.assertFalse(doc["application_verified"])
        for control in doc["controls"]:
            self.assertEqual(control["status"], "DISCRIMINATING",
                             control["name"])


if __name__ == "__main__":
    unittest.main()
