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
        # It must state plainly that nothing is application-verified. If a row
        # is ever promoted, this fails and the promotion has to be justified.
        self.assertIn("Nothing in this matrix carries this status", text)
        self.assertIn("has never been run", text)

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

    def test_the_reverse_direction_is_recorded_as_unqualified(self):
        matrix = (ROOT / "docs/FAMISTUDIO_COMPATIBILITY.md").read_text()
        self.assertIn("FamiStudio-authored first", matrix)
        self.assertIn("UNQUALIFIED", matrix)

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
        # The two conclusions that must not be softened later.
        self.assertIn("remains BLOCKED", text)
        self.assertIn("Nothing is promoted to APPLICATION-VERIFIED", text)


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
