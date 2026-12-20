#!/usr/bin/env python3
"""HMP-5.5 regression tests: musical structure analysis.

The analyzer's job is to tell a composer something true about their music. The
failure that matters most is not a missed finding -- it is a CONFIDENT WRONG
FINDING, because a tool that reports correct music as broken gets switched off,
and then it protects nothing. HMP-5-R2.1 shipped two checks that did exactly
that before they were caught.

So these tests pay particular attention to what must NOT be reported: a B
natural over F major, a legitimate passing tone, intentional silence, a note
whose instrument moves its own pitch.
"""
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from nmt import analysis_model, emit_famistudio, harmony, intent, mml  # noqa: E402
from nmt import findings as F                                       # noqa: E402
from nmt import register as R                                       # noqa: E402
from nmt import arrangement as AR                                   # noqa: E402
from nmt import motifs as MO                                        # noqa: E402
from nmt import progressions as PR                                  # noqa: E402
from nmt import timing                                              # noqa: E402
from nmt import transitions as T                                    # noqa: E402
from nmt import voice_leading as VL                                 # noqa: E402

FIXTURES = ROOT / "tests/fixtures/hmp55"

REPERTOIRE = sorted((ROOT / "music").glob("*.nmt"))


class DataAnalysisRepresentation(unittest.TestCase):
    """WP A foundation: authored time, preserved rather than reconstructed."""

    def test_the_ir_alone_cannot_support_musical_analysis(self):
        """The finding that justifies the whole representation.

        If this ever fails because the IR grew tick fields, the collector can
        be retired -- which is a result worth being told about.
        """
        from nmt import ir
        import dataclasses
        fields = {f.name for f in dataclasses.fields(ir.Event)}
        self.assertIn("frame", fields)
        self.assertNotIn("tick", fields,
                         "the canonical representation is frame-based; if it "
                         "now carries ticks, nmt/analysis_model.py's reason "
                         "for existing has changed")

    def test_bar_arithmetic_matches_the_parser(self):
        """§F.1's table, against the parser's own formula.

        `#TICKS_PER_BEAT` means ticks per QUARTER NOTE however it reads, so a
        meter's bar length is numerator x 4 x tpq / denominator.
        """
        for meter, expected in (("4/4", 192), ("3/4", 144), ("6/8", 144),
                                ("2/4", 96)):
            a = analysis_model.AnalysisScore(ticks_per_quarter=48,
                                             time_signature=meter)
            self.assertEqual(a.bar_ticks, expected, meter)

    def test_bars_and_beats_are_one_based(self):
        a = analysis_model.AnalysisScore(ticks_per_quarter=48,
                                        time_signature="4/4")
        self.assertEqual(a.bar_of(0), 1, "musicians count bars from one")
        self.assertEqual(a.beat_of(0), 1)
        self.assertEqual(a.bar_of(192), 2)
        self.assertEqual(float(a.beat_of(192 + 48)), 2.0)
        self.assertEqual(float(a.beat_of(192 + 72)), 2.5,
                         "beat 2.5 is the second half of beat 2")

    def test_the_declared_tempo_is_not_the_realised_tempo(self):
        """§F.3 must compare what was declared, not what was quantised."""
        _score, a = mml.parse_file_with_analysis(
            ROOT / "music/mus001_01_periodI.nmt")
        self.assertEqual(a.declared_tempo, 100.0)
        self.assertNotEqual(round(a.realised_tempo, 4), 100.0,
                            "#FRAME_GRID moves the realised tempo, which is "
                            "why the declared value is captured separately")

    def test_the_motif_transcribes_as_documented(self):
        """Against the composition's own documentation, not a fixture.

        MUS-001-01's header states the approved motif as E5 D5 C5 A4, dotted
        quarter, eighth, quarter, quarter.
        """
        _score, a = mml.parse_file_with_analysis(
            ROOT / "music/mus001_01_periodI.nmt")
        notes = a.channels["pulse1"].pitched[:4]
        self.assertEqual([n.midi for n in notes], [76, 74, 72, 69],
                         "E5 D5 C5 A4")
        self.assertEqual([n.duration_ticks for n in notes], [72, 24, 48, 48],
                         "dotted quarter, eighth, quarter, quarter")
        for n in notes:
            self.assertIsNotNone(n.site.line,
                                 "a finding must be able to name the line")
            self.assertEqual(n.site.pattern, "mel_a1")

    def test_the_noise_channel_carries_no_pitch(self):
        """Its note is a period index. Treating it as a pitch is a category
        error that would put percussion in a chord analysis."""
        _score, a = mml.parse_file_with_analysis(
            ROOT / "music/mus001_01_periodI.nmt")
        self.assertTrue(a.channels["noise"].voices)
        self.assertEqual(a.channels["noise"].pitched, [])
        self.assertNotIn("noise", a.pitched_channels)

    def test_phrase_ancestry_distinguishes_editing_from_hearing(self):
        """A pattern is written once and heard many times."""
        _score, a = mml.parse_file_with_analysis(
            ROOT / "music/mus001_01_periodI.nmt")
        invocations = a.channels["pulse1"].invocations
        self.assertGreater(len(invocations), 1)
        patterns = {m.site.pattern for m in a.channels["pulse1"].pitched}
        self.assertTrue(patterns - {None},
                        "notes must carry the pattern they were written in")


class DataAnalysisChangesNoOutput(unittest.TestCase):
    """§6 and §2.2: analysis consumes no cartridge resource and changes no byte."""

    def test_enabling_analysis_emits_identical_data(self):
        for source in REPERTOIRE:
            with self.subTest(source=source.name):
                plain = mml.parse_file(source)
                instrumented, _a = mml.parse_file_with_analysis(source)
                self.assertEqual(
                    emit_famistudio.emit(plain),
                    emit_famistudio.emit(instrumented),
                    "collecting analysis metadata changed the compiled music")

    def test_the_collector_is_inert_by_default(self):
        parser = mml.Parser("#FORMAT 3\n#TITLE \"x\"\nPULSE1:\n  c4 d4 e4 f4 |\n")
        self.assertIsNone(parser.analysis,
                          "analysis must be off unless asked for, or every "
                          "production parse pays for it")


class DataIntentSpecification(unittest.TestCase):
    """WP A: the specification, its partiality and its refusals."""

    def test_a_partial_specification_is_accepted(self):
        spec = intent.validate({"schema_version": 1,
                                "key": {"tonic": "C", "mode": "major"}})
        self.assertTrue(spec.declared("key", "tonic"))
        self.assertFalse(spec.declared("meter"),
                         "an undeclared field must read as undeclared, not as "
                         "a default, or a default becomes an intent violation")

    def test_declared_is_distinguishable_from_absent(self):
        spec = intent.validate({"schema_version": 1, "tempo": 100})
        self.assertTrue(spec.declared("tempo"))
        self.assertFalse(spec.declared("key"))
        self.assertIsNone(spec.get("key", "tonic"))

    def test_contradictions_are_reported_not_raised(self):
        """They are findings about the specification, not unreadable files."""
        spec = intent.validate({
            "schema_version": 1,
            "harmony": {"triadic_style": True, "allow_seventh_chords": True},
            "form": {"intro_bars": 4, "loop_bars": 28, "total_bars": 30},
            "channels": {"pulse1": "melody", "pulse2": "melody"}})
        problems = [c["problem"] for c in spec.contradictions]
        self.assertEqual(len(problems), 3, problems)
        self.assertTrue(any("seventh" in p for p in problems))
        self.assertTrue(any("not the 30" in p for p in problems))
        self.assertTrue(any("melody" in p for p in problems))

    def test_every_refusal_names_a_remedy(self):
        bad = [
            ({"key": {"tonic": "C"}}, "schema_version"),
            ({"schema_version": 1, "key": {"tonic": "H"}}, "key.tonic"),
            ({"schema_version": 99}, "schema_version"),
            ({"schema_version": 1, "channels": {"dpcm": "melody"}}, "dpcm"),
            ({"schema_version": 1,
              "exceptions": [{"rule": "*", "reason": "x"}]}, "scope"),
            ({"schema_version": 1, "exceptions": [{"rule": "R"}]}, "reason"),
            ({"schema_version": 1, "progressions": [{"degrees": ["I"]}]},
             "two chords"),
        ]
        for data, expected in bad:
            with self.subTest(expected=expected):
                with self.assertRaises(intent.IntentError) as caught:
                    intent.validate(data, "fixture.json")
                message = str(caught.exception)
                self.assertIn(expected, message)
                self.assertIn("fixture.json", message,
                              "a diagnostic must name the file")
                self.assertGreater(
                    len(message.split(". ")), 1,
                    "a diagnostic must carry a remedy, not just a complaint")

    def test_a_blanket_exception_is_refused(self):
        """§4.2: no suppression of unrelated findings."""
        with self.assertRaises(intent.IntentError):
            intent.validate({"schema_version": 1,
                             "exceptions": [{"rule": "*", "reason": "all"}]})
        scoped = intent.validate({
            "schema_version": 1,
            "exceptions": [{"rule": "VOICE-LEADING-PARALLEL-FIFTHS",
                            "scope": {"from_bar": 17, "to_bar": 20,
                                      "channel": "pulse2"},
                            "reason": "the Royal Road answer is parallel here "
                                      "by design"}]})
        self.assertIsNotNone(scoped.exception_for(
            "VOICE-LEADING-PARALLEL-FIFTHS", bar=18, channel="pulse2"))
        self.assertIsNone(scoped.exception_for(
            "VOICE-LEADING-PARALLEL-FIFTHS", bar=4, channel="pulse2"),
            "an exception must not reach outside its declared bars")
        self.assertIsNone(scoped.exception_for("HARMONY-UNEXPLAINED-TONE",
                                               bar=18, channel="pulse2"),
                          "an exception must not reach another rule")

    def test_a_mismatched_asset_identity_is_an_error(self):
        spec = intent.validate({"schema_version": 1, "asset_id": "MUS-999"})
        score = mml.parse_file(ROOT / "music/mus001_01_periodI.nmt")
        findings = intent.check_identity(spec, score)
        self.assertEqual([f["severity"] for f in findings], [intent.ERROR])
        self.assertIn("wrong file", findings[0]["reason"])

    def test_a_matching_identity_produces_no_finding(self):
        spec = intent.validate({"schema_version": 1, "asset_id": "mus-001-01"})
        score = mml.parse_file(ROOT / "music/mus001_01_periodI.nmt")
        self.assertEqual(intent.check_identity(spec, score), [])

    def test_a_composition_without_a_specification_is_supported(self):
        spec, how = intent.load_for(ROOT / "music/demo_village.nmt")
        self.assertIsNone(spec)
        self.assertEqual(how, "absent")


class DataChordReading(unittest.TestCase):
    """WP B.1: chord symbols, spelling and inversion."""

    def test_the_required_qualities_are_read(self):
        expected = {
            "C": ["C", "E", "G"], "Am": ["A", "C", "E"],
            "Bdim": ["B", "D", "F"], "Caug": ["C", "E", "G#"],
            "Csus2": ["C", "D", "G"], "Csus4": ["C", "F", "G"],
            "G7": ["G", "B", "D", "F"], "Cmaj7": ["C", "E", "G", "B"],
            "Am7": ["A", "C", "E", "G"], "Bm7b5": ["B", "D", "F", "A"],
            "Bdim7": ["B", "D", "F", "G#"],
        }
        for symbol, spelled in expected.items():
            with self.subTest(symbol=symbol):
                self.assertEqual(harmony.parse_chord(symbol).spelled(), spelled)

    def test_a_slash_chord_keeps_its_declared_bass(self):
        chord = harmony.parse_chord("F/C")
        self.assertEqual(chord.root, "F")
        self.assertTrue(chord.is_inverted)
        self.assertEqual(chord.bass_pc, harmony.pitch_class("C"))
        self.assertIn("C in the bass", chord.describe())

    def test_spelling_is_preserved(self):
        """F# and Gb are the same key and different things in a key."""
        self.assertEqual(harmony.parse_chord("F#").root, "F#")
        self.assertEqual(harmony.parse_chord("Gb").root, "Gb")
        self.assertEqual(harmony.parse_chord("F#").root_pc,
                         harmony.parse_chord("Gb").root_pc)

    def test_an_unreadable_symbol_says_what_is_supported(self):
        with self.assertRaises(harmony.HarmonyError) as caught:
            harmony.parse_chord("Cwobble")
        self.assertIn("Supported qualities", str(caught.exception))

    def test_the_royal_road_resolves_in_a_key(self):
        """§H.1: IV V iii vi is F G Em Am in C major."""
        got = [harmony.chord_for_degree(d, "C", "major")
               for d in ("IV", "V", "iii", "vi")]
        self.assertEqual([c.root for c in got], ["F", "G", "E", "A"])
        self.assertEqual([c.quality for c in got], ["", "", "m", "m"])


class DataChordToneClassification(unittest.TestCase):
    """WP B.2 and B.3: what a note is doing, and what must not be an error."""

    def test_chord_members_are_named(self):
        chord = harmony.parse_chord("G7")
        for midi, member in ((67, harmony.ROOT), (71, harmony.THIRD),
                             (74, harmony.FIFTH), (77, harmony.SEVENTH)):
            got = harmony.classify(midi, chord)
            self.assertEqual(got[0].classification, member)
            self.assertEqual(got[0].confidence, "high",
                             "a chord tone is a fact about pitch classes")

    def test_b_natural_over_f_major_is_not_an_error(self):
        """§B.3, stated as an assertion.

        The most ordinary passing tone in tonal music. An analyzer that calls
        it a prohibited harmony will be switched off.
        """
        readings = harmony.classify(71, harmony.parse_chord("F"),
                                    previous=69, following=72, beat=2.5,
                                    duration_ticks=24)
        self.assertEqual(readings[0].classification, harmony.PASSING)
        self.assertEqual(readings[0].confidence, "high")
        self.assertNotIn(harmony.UNEXPLAINED,
                         [r.classification for r in readings])

    def test_a_neighbor_tone_is_recognised(self):
        readings = harmony.classify(68, harmony.parse_chord("Cm"),
                                    previous=67, following=67, beat=3,
                                    duration_ticks=24)
        self.assertEqual(readings[0].classification, harmony.NEIGHBOR)

    def test_a_suspension_is_recognised_from_its_preparation(self):
        readings = harmony.classify(
            72, harmony.parse_chord("G7"), previous=72, following=71,
            beat=1, duration_ticks=48, held_from_previous_chord=True,
            previous_chord=harmony.parse_chord("C"))
        kinds = [r.classification for r in readings]
        self.assertIn(harmony.SUSPENSION, kinds)
        best = readings[0]
        self.assertEqual(best.classification, harmony.SUSPENSION)
        self.assertTrue(any("resolves down by step" in e
                            for e in best.evidence))

    def test_an_anticipation_is_recognised(self):
        readings = harmony.classify(
            72, harmony.parse_chord("G7"), previous=74, following=72,
            beat=4.5, duration_ticks=12,
            next_chord=harmony.parse_chord("C"))
        self.assertIn(harmony.ANTICIPATION,
                      [r.classification for r in readings])

    def test_an_unexplained_tone_reports_its_evidence(self):
        """The one case a composer should have to look at."""
        readings = harmony.classify(73, harmony.parse_chord("C"),
                                    previous=60, following=84, beat=1,
                                    duration_ticks=96)
        self.assertEqual(readings[0].classification, harmony.UNEXPLAINED)
        self.assertTrue(len(readings[0].evidence) >= 3,
                        "an unexplained tone must show the approach, the "
                        "departure and the metric position it was judged on")

    def test_every_reading_carries_evidence(self):
        """§2.5: every finding identifies its musical evidence."""
        cases = [
            (71, "F", dict(previous=69, following=72)),
            (67, "C", {}),
            (73, "C", dict(previous=60, following=84)),
        ]
        for midi, symbol, kw in cases:
            for reading in harmony.classify(midi, harmony.parse_chord(symbol),
                                            **kw):
                self.assertTrue(reading.evidence,
                                "%s over %s produced a reading with no "
                                "evidence" % (midi, symbol))
                self.assertIn(reading.confidence, ("high", "medium", "low"))


if __name__ == "__main__":
    unittest.main(verbosity=2)


class DataFindingStructure(unittest.TestCase):
    """§4.1 and §4.2: the shape every analyzer reports through."""

    def test_an_actionable_finding_must_carry_evidence(self):
        """§2.5. An accusation without evidence is not a finding."""
        with self.assertRaises(F.FindingError) as caught:
            F.Finding("X-1", F.WARNING, "something is wrong")
        self.assertIn("evidence", str(caught.exception))
        F.Finding("X-1", F.ADVISORY, "a remark")          # no evidence needed

    def test_a_remedy_is_not_a_finding(self):
        """§J.2 keeps suggestions separate from observations."""
        finding = F.Finding("X-2", F.WARNING, "r", evidence=["e"],
                            remedy="try this")
        self.assertEqual(finding.to_dict()["remedy"], "try this")
        self.assertNotIn("try this", finding.reason)

    def test_an_excepted_finding_stays_visible(self):
        """§4.2 forbids silent suppression."""
        report = F.Report(asset_id="x")
        report.add(F.Finding("RULE-1", F.WARNING, "r", bar=18,
                             channel="pulse2", evidence=["e"]))
        spec = intent.validate({
            "schema_version": 1,
            "exceptions": [{"rule": "RULE-1",
                            "scope": {"from_bar": 17, "to_bar": 20},
                            "reason": "intended here"}]})
        self.assertEqual(report.apply_exceptions(spec), 1)
        only = report.findings[0]
        self.assertEqual(only.severity, F.NOT_APPLICABLE)
        self.assertIsNotNone(only.exception)
        self.assertTrue(any("documented exception" in e
                            for e in only.evidence),
                        "the report must still show it was excepted")

    def test_totals_exclude_not_applicable_and_are_never_a_score(self):
        report = F.Report()
        report.add(F.Finding("A", F.WARNING, "r", evidence=["e"]))
        report.add(F.Finding("B", F.NOT_APPLICABLE, "r"))
        totals = report.totals()
        self.assertEqual(totals["applicable"], 1)
        self.assertEqual(totals["actionable"], 1)
        self.assertNotIn("score", totals)

    def test_a_clean_verdict_is_not_approval(self):
        """§2.10."""
        report = F.Report()
        self.assertEqual(report.verdict, "NO PROBLEMS DETECTED")
        self.assertIn("not artistic approval", report.to_text())
        self.assertIn("not artistic approval",
                      report.to_dict()["verdict_meaning"])

    def test_revision_comparison_does_not_reward_fewer_warnings(self):
        """§J.3."""
        before, after = F.Report(), F.Report()
        before.add(F.Finding("A", F.WARNING, "r", bar=1, evidence=["e"]))
        before.add(F.Finding("B", F.WARNING, "r", bar=2, evidence=["e"]))
        after.add(F.Finding("C", F.ERROR, "r", bar=3, evidence=["e"]))
        diff = F.compare(before, after)
        self.assertEqual(len(diff["resolved"]), 2)
        self.assertEqual(len(diff["introduced"]), 1)
        # The property that matters: the comparison yields no aggregate at all.
        # A revision resolving two findings and introducing an ERROR must not
        # come out ahead on arithmetic, so there is no arithmetic.
        self.assertEqual(set(diff) - {"note"},
                         {"resolved", "introduced", "unchanged"})
        for value in diff.values():
            self.assertNotIsInstance(value, (int, float),
                                     "a score would invite ranking")
        self.assertIn("not a better score", diff["note"])


class DataVoiceLeading(unittest.TestCase):
    """WP C: how the voices move, and what must not be reported."""

    def test_the_approved_melody_produces_no_leap_findings(self):
        """False-positive behaviour on real approved material (§K.2)."""
        _s, a = mml.parse_file_with_analysis(
            ROOT / "music/mus001_01_periodI.nmt")
        for channel in a.pitched_channels:
            with self.subTest(channel=channel):
                actionable = [f for f in VL.melodic_findings(a, channel)
                              if f.actionable]
                self.assertEqual(
                    actionable, [],
                    "the approved arrangement must not be reported as having "
                    "voice-leading defects")

    def test_parallel_perfects_are_not_reported_by_default(self):
        """§C.1: they are a thickening device in this idiom, not an error."""
        _s, a = mml.parse_file_with_analysis(
            ROOT / "music/mus001_02_periodII.nmt")
        out, unavailable = VL.motion_between(a, "pulse1", "pulse2")
        self.assertEqual(out, [])
        self.assertEqual(len(unavailable), 1)
        self.assertIn("thickening device", unavailable[0]["because"],
                      "the check must say WHY it did not run, by name")

    def test_parallel_perfects_are_reported_when_declared_forbidden(self):
        """And the check is not vacuous: it has material to work on."""
        _s, a = mml.parse_file_with_analysis(
            ROOT / "music/mus001_02_periodII.nmt")
        self.assertGreater(len(VL._simultaneous_pairs(a, "pulse1", "pulse2")),
                           0, "no simultaneous attacks would make the check "
                              "pass for the wrong reason")
        spec = intent.validate({"schema_version": 1,
                                "harmony": {"allow_parallel_octaves": False}})
        out, unavailable = VL.motion_between(a, "pulse1", "pulse2",
                                             intent=spec)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0].severity, F.INTENT_VIOLATION)
        self.assertEqual(out[0].bar, 11)
        self.assertIn("an octave apart", out[0].evidence[0],
                      "the evidence must name both positions")
        self.assertIsNotNone(out[0].edited_at())

    def test_a_triangle_crossing_is_advisory_not_a_warning(self):
        """The triangle shares register with the pulses by design."""
        _s, a = mml.parse_file_with_analysis(
            ROOT / "music/mus001_01_periodI.nmt")
        for f in VL.crossings(a, "pulse1", "triangle"):
            self.assertEqual(f.severity, F.ADVISORY)


class DataSuspensionVerification(unittest.TestCase):
    """WP C.2: seven checks, reported individually."""

    DECLARED = {"bar": 1, "channel": "pulse2", "suspended": "C5",
                "resolves_to": "B4", "resolution_bar": 2,
                "resolution_beat": 1}

    def verify(self, fixture, declared=None):
        _s, a = mml.parse_file_with_analysis(FIXTURES / (fixture + ".nmt"))
        return VL.verify_suspension(a, declared or self.DECLARED)

    def test_ma04_premature_resolution_is_caught(self):
        out = self.verify("ma04_premature_resolution")
        violations = [f for f in out if f.severity == F.INTENT_VIOLATION]
        self.assertEqual([f.finding_id for f in violations],
                         ["SUSPENSION-PREMATURE-001"])
        self.assertIn("before the declared", violations[0].reason)

    def test_ma05_missing_resolution_is_caught(self):
        out = self.verify("ma05_missing_resolution")
        violations = [f for f in out if f.severity == F.INTENT_VIOLATION]
        self.assertEqual([f.finding_id for f in violations],
                         ["SUSPENSION-RESOLUTION-001"])
        self.assertEqual(violations[0].expected, "B4")

    def test_a_correct_suspension_produces_no_violation(self):
        """The positive control. A valid treatment rejected is worse than one
        missed."""
        out = self.verify("ma_positive_suspension",
                          {"bar": 2, "channel": "pulse2", "suspended": "C5",
                           "resolves_to": "B4", "resolution_bar": 3,
                           "resolution_beat": 1})
        self.assertEqual([f for f in out if f.actionable], [])
        self.assertEqual({f.severity for f in out}, {F.PASS})

    def test_each_step_is_reported_separately(self):
        """§C.2 asks for seven checks, not one verdict."""
        out = self.verify("ma04_premature_resolution")
        ids = {f.finding_id for f in out}
        self.assertIn("SUSPENSION-PRESENCE-001", ids)
        self.assertIn("SUSPENSION-PREPARATION-001", ids)
        self.assertGreaterEqual(len(ids), 3,
                                "a composer must be told WHICH part is wrong")

    def test_an_absent_suspension_is_an_intent_violation(self):
        out = self.verify("ma_positive_suspension",
                          {"bar": 1, "channel": "pulse1", "suspended": "F#5",
                           "resolves_to": "E5", "resolution_bar": 2})
        self.assertEqual(out[0].finding_id, "SUSPENSION-PRESENCE-001")
        self.assertEqual(out[0].severity, F.INTENT_VIOLATION)


class DataCadences(unittest.TestCase):
    """WP C.3."""

    def test_the_named_cadences_are_identified(self):
        for pen, fin, expected in (("G", "C", "authentic"),
                                   ("F", "C", "plagal"),
                                   ("G", "Am", "deceptive"),
                                   ("C", "G", "half")):
            with self.subTest(cadence=expected):
                name, evidence = VL.classify_cadence(
                    harmony.parse_chord(pen), harmony.parse_chord(fin),
                    "C", "major")
                self.assertEqual(name, expected)
                self.assertTrue(evidence)

    def test_an_unnamed_pair_is_not_forced_into_a_category(self):
        name, evidence = VL.classify_cadence(
            harmony.parse_chord("Dm"), harmony.parse_chord("C"), "C", "major")
        self.assertIsNone(name)
        self.assertIn("not one of the named cadences", evidence[-1])


class DataRegisterAndHardware(unittest.TestCase):
    """WP D: where the voices sit, and what the timer can place."""

    def test_the_timer_math_is_the_engines_own(self):
        """§D.3 demands actual timer calculations, not invented limits."""
        from nmt import emit_famistudio as E
        mismatches = []
        for midi in range(24, 108):
            idx = midi + E.NOTE_INDEX_FOR_MIDI_0
            if not 1 <= idx <= E.NOTE_TABLE_LAST:
                continue
            mine, _hz, _cents = R.timer_for(midi, "pulse1")
            if mine != E._famistudio_period(idx):
                mismatches.append(midi)
        self.assertEqual(mismatches, [],
                         "the register analysis must compute the same timer "
                         "the production compiler programs")

    def test_quantisation_error_is_measured_not_assumed(self):
        """It is small low down and large high up, which is the whole point:
        a high note is not bad because it is high."""
        _t, _hz, low = R.timer_for(60, "pulse1")
        _t, _hz, high = R.timer_for(103, "pulse1")
        self.assertLess(abs(low), 5.0)
        self.assertGreater(abs(high), R.CENTS_TOLERANCE / 2,
                           "the timer's steps are wider than a semitone up "
                           "there, and the analysis should see it")

    def test_no_universal_pitch_limit_is_applied(self):
        """A pitch is reported for its own measured error, not its register."""
        source = pathlib.Path(R.__file__).read_text()
        self.assertIn("arbitrary universal pitch limits", source)
        self.assertTrue(R.playable(96, "pulse1"),
                        "C7 is playable; it is merely imprecise")

    def test_the_approved_arrangements_have_no_register_defects(self):
        for name in ("mus001_01_periodI", "mus001_02_periodII",
                     "mus001_03_periodIII"):
            _s, a = mml.parse_file_with_analysis(
                ROOT / ("music/%s.nmt" % name))
            for channel in a.pitched_channels:
                with self.subTest(composition=name, channel=channel):
                    found, _profile = R.register_findings(a, channel)
                    self.assertEqual([f for f in found if f.actionable], [])
                    self.assertEqual(
                        [f for f in R.hardware_findings(a, channel)
                         if f.actionable], [])

    def test_a_declared_register_bound_is_checked(self):
        _s, a = mml.parse_file_with_analysis(
            ROOT / "music/mus001_01_periodI.nmt")
        spec = intent.validate({"schema_version": 1,
                                "registers": {"triangle": {"low": "C3",
                                                           "high": "C4"}}})
        found, profile = R.register_findings(a, "triangle", intent=spec)
        violations = [f for f in found if f.severity == F.INTENT_VIOLATION]
        self.assertTrue(violations,
                        "the triangle sounds below C3 in this arrangement, so "
                        "a C3 bound must be reported")
        self.assertIn("below", violations[0].reason)
        self.assertIsNotNone(profile.lowest)

    def test_a_profile_measures_without_judging(self):
        _s, a = mml.parse_file_with_analysis(
            ROOT / "music/mus001_01_periodI.nmt")
        profile = R.profile(a, "pulse1")
        self.assertEqual(profile.notes, 108)
        self.assertLess(profile.lowest, profile.highest)
        self.assertGreater(profile.largest_leap, 0)
        self.assertIsNotNone(profile.largest_leap_at)


class DataAccompanimentConsistency(unittest.TestCase):
    """WP D.2: a slip, against a re-voicing."""

    def analyse(self, fixture):
        _s, a = mml.parse_file_with_analysis(FIXTURES / (fixture + ".nmt"))
        return R.accompaniment_findings(a, "triangle")

    def test_ma09_an_octave_slip_is_located(self):
        out = [f for f in self.analyse("ma09_inconsistent_walking_bass")
               if f.severity == F.WARNING]
        self.assertEqual(len(out), 1)
        finding = out[0]
        self.assertEqual((finding.bar, finding.beat), (3, 3.0),
                         "§D.2 requires the absolute bar and beat")
        self.assertIn("walk_d_slipped", " ".join(finding.evidence))
        self.assertIn("-7 semitones", finding.observed)
        self.assertEqual(finding.expected, "+5 semitones")
        self.assertIsNotNone(finding.edited_at())

    def test_a_deliberate_revoicing_is_not_reported(self):
        """§D.2: account for deliberate inversions and range adjustments."""
        self.assertEqual(self.analyse("ma_positive_walking_bass"), [])

    def test_transposed_figures_are_recognised_as_related(self):
        """Grouping is by pitch-class shape, so transpositions group."""
        _s, a = mml.parse_file_with_analysis(
            FIXTURES / "ma_positive_walking_bass.nmt")
        chan = a.channels["triangle"]
        shapes = set()
        for inv in chan.invocations:
            notes = [n for n in chan.pitched
                     if inv.start_tick <= n.tick < inv.end_tick]
            shapes.add(tuple((b.midi - x.midi) % 12
                             for x, b in zip(notes, notes[1:])))
        self.assertEqual(len(shapes), 1,
                         "three transpositions and one inversion of one figure "
                         "must share a single pitch-class shape")

    def test_the_approved_arrangements_report_no_slips(self):
        for name in ("mus001_01_periodI", "mus001_02_periodII",
                     "mus001_03_periodIII"):
            _s, a = mml.parse_file_with_analysis(
                ROOT / ("music/%s.nmt" % name))
            for channel in a.pitched_channels:
                with self.subTest(composition=name, channel=channel):
                    self.assertEqual(
                        [f for f in R.accompaniment_findings(a, channel)
                         if f.actionable], [])


class DataLoopTransitions(unittest.TestCase):
    """WP E: the seams, and the one that is always forgotten."""

    def test_both_transitions_into_the_loop_target_are_found(self):
        """§E.1's worked example, on the real restoration candidate.

        A four-bar introduction with a 28-bar body arrives at bar 5 twice:
        once from bar 4 on the way in, and for ever from bar 32.
        """
        _s, a = mml.parse_file_with_analysis(
            ROOT / "music/mus001_01_periodI_intro_candidate.nmt")
        places = {(s.kind, s.from_bar, s.to_bar) for s in T.seams(a)}
        self.assertIn(("intro_to_body", 4, 5), places,
                      "the introduction seam is heard once")
        self.assertIn(("loop", 32, 5), places,
                      "the loop seam is heard on every pass, and is the one "
                      "nobody auditions")
        once = {s.kind: s.once_only for s in T.seams(a)}
        self.assertTrue(once["intro_to_body"])
        self.assertFalse(once["loop"])

    def test_a_loop_at_frame_zero_has_one_seam(self):
        _s, a = mml.parse_file_with_analysis(
            ROOT / "music/mus001_01_periodI.nmt")
        kinds = [s.kind for s in T.seams(a)]
        self.assertEqual(kinds, ["loop"],
                         "with no introduction there is no introduction seam")

    def test_the_musical_end_is_not_the_last_onset(self):
        """The method fault this model exists to avoid.

        The parser records an event's ONSET, so a final note that fills its bar
        ends after the last onset. Comparing against the onset reported the
        approved arrangement's final note as overrunning the composition.
        """
        _s, a = mml.parse_file_with_analysis(
            ROOT / "music/mus001_01_periodI.nmt")
        self.assertEqual(a.end_tick, 6120, "the last onset")
        self.assertEqual(a.musical_end_tick, 6144, "where sound stops")
        self.assertEqual(a.loop_boundary_tick, 6144, "the final barline")
        self.assertEqual(a.bars, 32)

    def test_the_approved_arrangements_have_clean_seams(self):
        """False-positive behaviour at the seam, on approved material."""
        for name in ("mus001_01_periodI", "mus001_02_periodII",
                     "mus001_03_periodIII",
                     "mus001_01_periodI_intro_candidate"):
            with self.subTest(composition=name):
                _s, a = mml.parse_file_with_analysis(
                    ROOT / ("music/%s.nmt" % name))
                found, _na, _places = T.analyse(a)
                self.assertEqual([f for f in found if f.actionable], [])

    def test_ma12_a_repeated_introduction_is_caught(self):
        _s, a = mml.parse_file_with_analysis(
            FIXTURES / "ma12_repeated_introduction.nmt")
        found, _na, places = T.analyse(a)
        self.assertEqual(len(places), 2)
        caught = [f for f in found
                  if f.finding_id == "TRANSITION-REPEATED-INTRO-001"]
        self.assertTrue(caught)
        self.assertEqual(caught[0].severity, F.WARNING)
        self.assertIn("heard again on every pass", caught[0].reason)

    def test_a_contrasting_seam_is_preserved(self):
        """§E.3: legitimate contrasting transitions must not be reported."""
        _s, a = mml.parse_file_with_analysis(
            FIXTURES / "ma_positive_loop_seam.nmt")
        found, _na, _places = T.analyse(a)
        self.assertEqual([f for f in found if f.actionable], [])

    def test_short_compositions_report_the_windows_they_lack(self):
        """§E.2 must handle music shorter than a window, and say so."""
        # Three bars: the four-bar window does not fit. A FOUR-bar loop fits
        # it exactly, which is why this uses a shorter fixture.
        _s, a = mml.parse_file_with_analysis(
            FIXTURES / "ma_positive_suspension.nmt")
        self.assertEqual(a.bars, 3)
        _found, unavailable, _places = T.analyse(a)
        self.assertTrue(unavailable,
                        "a three-bar loop cannot fill the four-bar window, and "
                        "the report must name the window it could not use")
        self.assertTrue(any("4 bar" in u["check"] for u in unavailable))
        for item in unavailable:
            self.assertIn("shorter than", item["because"])

    def test_a_composition_without_a_loop_says_so(self):
        analysis = analysis_model.AnalysisScore(ticks_per_quarter=48,
                                               time_signature="4/4")
        _found, unavailable, places = T.analyse(analysis)
        self.assertEqual(places, [])
        self.assertEqual(len(unavailable), 1)
        self.assertIn("no seam to analyse", unavailable[0]["because"])


WATERMILL = {"id": "WATERMILL_MAIN", "degrees": [3, 2, 1, 6],
             "intervals": [-2, -2, -3], "rhythm": [72, 24, 48, 48],
             "contour": "descending"}


class DataTiming(unittest.TestCase):
    """WP F: musical time, channel alignment and metadata."""

    def test_the_tick_convention_matches_the_parser(self):
        """§F.1 says to confirm it before implementing, so it is checked."""
        import re
        source = pathlib.Path(mml.__file__).read_text()
        self.assertIn("beats_per_bar * (4 * state.ticks_per_beat) // beat_unit",
                      source,
                      "the analyzer's bar arithmetic is copied from this line; "
                      "if the parser changed, the analyzer must too")

    def test_the_approved_arrangements_have_no_timing_defects(self):
        for name in ("mus001_01_periodI", "mus001_02_periodII",
                     "mus001_03_periodIII"):
            with self.subTest(composition=name):
                _s, a = mml.parse_file_with_analysis(
                    ROOT / ("music/%s.nmt" % name))
                found, _limitations = timing.analyse(a)
                self.assertEqual([f for f in found if f.actionable], [])

    def test_an_inherited_loop_marker_is_not_a_defect(self):
        """§F.2 forbids requiring a redundant marker on every channel."""
        _s, a = mml.parse_file_with_analysis(
            ROOT / "music/mus001_01_periodI.nmt")
        declared = [c for c, t in a.loop_marks.items() if t is not None]
        self.assertEqual(len(declared), 1,
                         "this arrangement declares the loop once, which is "
                         "the shape the check must accept")
        marker = [f for f in timing.alignment_findings(a)
                  if f.finding_id == "TIMING-LOOP-MARKER-001"]
        self.assertEqual(marker[0].severity, F.PASS)
        self.assertIn("inherit", " ".join(marker[0].evidence))

    def test_an_unused_channel_is_not_applicable_not_empty(self):
        _s, a = mml.parse_file_with_analysis(
            ROOT / "music/mus001_03_periodIII.nmt")
        found = timing.silent_channel_findings(a)
        noise = [f for f in found if f.channel == "noise"]
        self.assertEqual(noise[0].severity, F.NOT_APPLICABLE,
                         "Period III has no noise channel by composition")

    def test_a_declared_role_on_an_empty_channel_is_a_violation(self):
        _s, a = mml.parse_file_with_analysis(
            ROOT / "music/mus001_03_periodIII.nmt")
        found = timing.silent_channel_findings(a, {"noise": "percussion"})
        noise = [f for f in found if f.channel == "noise"]
        self.assertEqual(noise[0].severity, F.INTENT_VIOLATION)

    def test_the_declared_tempo_is_compared_not_the_realised_one(self):
        _s, a = mml.parse_file_with_analysis(
            ROOT / "music/mus001_01_periodI.nmt")
        found, _lim = timing.metadata_findings(a)
        tempo = [f for f in found if f.finding_id == "METADATA-TEMPO-001"]
        self.assertEqual(tempo[0].severity, F.PASS,
                         "#TEMPO 100 against a realised 100.16 is the frame "
                         "grid working, not a defect")

    def test_a_declared_form_is_checked_against_the_music(self):
        _s, a = mml.parse_file_with_analysis(
            ROOT / "music/mus001_01_periodI_intro_candidate.nmt")
        spec = intent.validate({"schema_version": 1,
                                "form": {"intro_bars": 4, "loop_bars": 28}})
        found, _lim = timing.metadata_findings(a, intent=spec)
        form = {f.finding_id: f for f in found
                if f.finding_id.startswith("METADATA-FORM")}
        self.assertEqual(form["METADATA-FORM-001"].severity, F.PASS,
                         "the candidate's introduction is four bars")
        self.assertEqual(form["METADATA-FORM-002"].severity, F.PASS,
                         "and its loop is 28")

    def test_a_wrong_declared_form_is_an_intent_violation(self):
        _s, a = mml.parse_file_with_analysis(
            ROOT / "music/mus001_01_periodI.nmt")
        spec = intent.validate({"schema_version": 1,
                                "form": {"intro_bars": 4}})
        found, _lim = timing.metadata_findings(a, intent=spec)
        form = [f for f in found if f.finding_id == "METADATA-FORM-001"]
        self.assertEqual(form[0].severity, F.INTENT_VIOLATION,
                         "the approved arrangement loops from bar 1, so a "
                         "declared four-bar introduction contradicts it")

    def test_prose_is_reported_as_a_limitation_not_a_rule(self):
        """§A.2: prose never becomes a requirement."""
        _s, a = mml.parse_file_with_analysis(
            ROOT / "music/mus001_01_periodI.nmt")
        _found, limitations = timing.metadata_findings(a)
        self.assertTrue(limitations)
        self.assertIn("NOT interpreted", limitations[0])


class DataMotifIdentity(unittest.TestCase):
    """WP G: identity, transformation, and what must NOT match."""

    def motif(self):
        return MO.Motif.from_spec(WATERMILL)

    def analyse(self, name):
        _s, a = mml.parse_file_with_analysis(ROOT / ("music/%s.nmt" % name))
        return a, MO.find(a, self.motif())

    def test_a_short_motif_is_refused(self):
        """Two intervals coincide by accident constantly."""
        with self.assertRaises(MO.MotifError) as caught:
            MO.Motif.from_spec({"id": "TOO_SHORT",
                                "intervals": [-2, -2]}).validate()
        self.assertIn("at least", str(caught.exception))

    def test_period_one_statements_match_the_documentation(self):
        """The arrangement's own header states bars 1, 5, 9, 13, 23 and 25."""
        _a, found = self.analyse("mus001_01_periodI")
        self.assertEqual([m.bar for m in found], [1, 5, 9, 13, 23, 25])
        self.assertTrue(all(m.transformation == MO.EXACT for m in found))
        self.assertTrue(all(m.confidence == "high" for m in found))
        self.assertTrue(all(m.channel == "pulse1" for m in found))

    def test_period_two_statements_match_the_documentation(self):
        """Its header states bars 1, 5, 9, 25 -- and says the CONTOUR returns
        at 7 and 23, which must not be reported as statements."""
        _a, found = self.analyse("mus001_02_periodII")
        self.assertEqual([m.bar for m in found], [1, 5, 9, 25])
        self.assertNotIn(7, [m.bar for m in found],
                         "bar 7 is a contour return, and a contour is not "
                         "identity")
        self.assertNotIn(23, [m.bar for m in found])

    def test_period_three_is_recognised_as_a_reinterpretation(self):
        """Degrees 3-2-1-6 in C minor, stated at double length."""
        _a, found = self.analyse("mus001_03_periodIII")
        kinds = {m.bar: m.transformation for m in found}
        self.assertEqual(kinds.get(1), MO.AUGMENTED,
                         "bars 1-4 state the motif at double length")
        self.assertEqual(kinds.get(5), MO.MODAL,
                         "bars 5-8 state it at its own rhythm in minor")
        self.assertTrue(all(m.confidence == "high" for m in found),
                        "a degree-confirmed reinterpretation is a strong "
                        "claim, not a resemblance")

    def test_unrelated_descending_melodies_do_not_match(self):
        """§G.3's explicit requirement, as a discriminating control."""
        cases = {
            "descending scale": [79, 77, 76, 74],
            "descending thirds": [81, 77, 74, 71],
            "same contour, other degrees": [72, 71, 69, 65],
            "sequence within the key": [81, 79, 77, 74],
        }
        for label, pitches in cases.items():
            with self.subTest(melody=label):
                score = _synthetic(pitches)
                self.assertEqual(
                    MO.find(score, self.motif()), [],
                    "%s has the same descending contour and the same note "
                    "count as the motif, and is not the motif" % label)

    def test_a_contour_alone_never_grounds_a_match(self):
        for pitches in ([79, 77, 76, 74], [72, 71, 69, 65]):
            score = _synthetic(pitches)
            notes = score.channels["pulse1"].pitched
            intervals = tuple(b.midi - a.midi for a, b in zip(notes,
                                                              notes[1:]))
            self.assertEqual(MO.contour_of(intervals), "descending")
            self.assertEqual(MO.find(score, self.motif()), [])

    def test_a_chromatic_candidate_is_not_claimed(self):
        """Degrees unreadable means no claim, not a weak one."""
        score = _synthetic([76, 74, 72, 70])          # Bb4 is chromatic in C
        self.assertEqual(MO.find(score, self.motif()), [])

    def test_an_absent_motif_is_inconclusive_not_a_denial(self):
        score = _synthetic([60, 62, 64, 65])
        found = MO.findings_for(score, self.motif(), [])
        self.assertEqual(found[0].severity, F.INCONCLUSIVE)
        self.assertTrue(any("not proof" in e for e in found[0].evidence),
                        "absence of a match is not proof of absence")

    def test_no_similarity_is_presented_as_a_probability(self):
        """§G.3 forbids it."""
        _a, found = self.analyse("mus001_01_periodI")
        row = found[0].to_dict()
        self.assertIn("measurement_note", row)
        self.assertIn("not a probability", row["measurement_note"])
        self.assertLessEqual(row["interval_similarity"], 1.0)

    def test_every_match_carries_its_location_and_evidence(self):
        _a, found = self.analyse("mus001_01_periodI")
        for match in found:
            self.assertIsNotNone(match.source_location)
            self.assertIsNotNone(match.source_location.get("line"))
            self.assertTrue(match.evidence)


def _synthetic(pitches, key="C major", durations=(72, 24, 48, 48)):
    """A four-note melody with no composition behind it, for controls."""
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


class DataProgressions(unittest.TestCase):
    """WP H: inferred harmony, the Royal Road, and what may not be concluded."""

    def analyse(self, name, **kw):
        _s, a = mml.parse_file_with_analysis(ROOT / ("music/%s.nmt" % name))
        return (a,) + PR.analyse(a, **kw)

    def test_the_royal_road_is_found_where_it_is_documented(self):
        """Period I's header: "17 F 18 G 19 Em 20 Am <- ROYAL ROAD"."""
        _a, _found, report, _readings = self.analyse("mus001_01_periodI")
        royal = [p for p in report["progressions"]
                 if p["name"] == PR.ROYAL_ROAD_NAME]
        self.assertTrue(royal)
        self.assertEqual((royal[0]["from_bar"], royal[0]["to_bar"]), (17, 20))
        self.assertEqual(royal[0]["chords"][1:], ["G", "Em", "Am"])
        # A VARIANT, not an exact statement: the music spells Fmaj7 at bar 17
        # where the documented chart names F. The count distinguishes this from
        # a wholesale substitution -- control MA-23 injects four of four.
        self.assertEqual(royal[0]["classification"], PR.VARIANT)
        self.assertEqual(royal[0]["substitutions"], 1)
        self.assertEqual(len(royal[0]["degrees_declared"]), 4)

    def test_a_minor_mode_statement_is_a_variant_not_an_exact_match(self):
        """§H.1 requires exact matches and variants be distinguished."""
        _a, _found, report, _readings = self.analyse("mus001_03_periodIII")
        royal = [p for p in report["progressions"]
                 if p["name"] == PR.ROYAL_ROAD_NAME]
        self.assertTrue(royal)
        self.assertEqual(royal[0]["classification"], PR.VARIANT)
        # A variant by MODE, not by substitution: the minor-key qualities are
        # the ones C minor's degrees name, so nothing is substituted. The
        # evidence must say which kind of variant this is.
        self.assertEqual(royal[0]["substitutions"], 0)
        self.assertTrue(any("major-or-minor qualities" in e
                            for e in royal[0]["evidence"]),
                        royal[0]["evidence"])

    def test_a_sixth_chord_is_not_read_as_the_seventh_below_it(self):
        """C-E-G-A is both C6 and Am7; the bass decides.

        MUS-001-01's own header calls degree 6 "a gentle added sixth" over the
        tonic, and the triangle plays C. Reading bar 1 as Am7 was wrong.
        """
        _a, _found, report, readings = self.analyse("mus001_01_periodI")
        self.assertEqual(readings[0].chord.symbol, "C6")
        self.assertEqual(readings[0].chord.root, "C")

    def test_every_reading_declares_itself_an_inference(self):
        """§2.6: certainty and inference must stay distinguishable."""
        _a, _found, report, readings = self.analyse("mus001_01_periodI")
        for reading in readings[:8]:
            row = reading.to_dict()
            self.assertIn("inference_note", row)
            self.assertIn("INFERRED", row["inference_note"])
        self.assertIn("inference_note", report)

    def test_a_thin_texture_produces_no_chord_rather_than_a_guess(self):
        _a, _found, report, readings = self.analyse("mus001_01_periodI")
        unread = [r for r in readings if r.chord is None]
        self.assertTrue(unread, "some bars are too thin to spell a chord")
        for reading in unread:
            self.assertEqual(reading.confidence, "low")
            self.assertTrue(reading.evidence)

    def test_a_missing_third_is_reported_as_undetermined_quality(self):
        a = analysis_model.AnalysisScore(ticks_per_quarter=48,
                                        time_signature="4/4", key="C major")
        chan = analysis_model.ChannelAnalysis(channel="pulse1", bar_ticks=192)
        for tick, midi in ((0, 60), (0, 67)):
            chan.moments.append(analysis_model.Moment(
                channel="pulse1", kind="note", tick=tick, bar=1,
                beat=a.beat_of(tick), duration_ticks=192,
                site=analysis_model.Site(line=1), midi=midi))
        chan.end_tick = 192
        a.channels["pulse1"] = chan
        reading = PR.read_chord(a, 0, 192, tonic="C")
        self.assertTrue(any("third is absent" in e for e in reading.evidence),
                        "a bare fifth cannot determine major or minor, and the "
                        "analyzer must say so rather than choose")

    def test_no_emotional_conclusion_is_offered(self):
        """§H.3 is a prohibition and is implemented as one."""
        _a, _found, report, _readings = self.analyse("mus001_03_periodIII")
        characteristics = report["emotional_characteristics"]
        self.assertIn("DISCLAIMER", characteristics)
        self.assertIn("forbids concluding", characteristics["DISCLAIMER"])
        for key in characteristics:
            self.assertNotIn(key.lower(), ("nostalgic", "tragic", "heroic",
                                           "successful", "mood", "emotion"))

    def test_without_a_key_no_progression_check_runs(self):
        a = analysis_model.AnalysisScore(ticks_per_quarter=48,
                                        time_signature="4/4")
        _found, report, readings = PR.analyse(a)
        self.assertIn("unavailable", report)
        self.assertEqual(readings, [])


class DataArrangementBalance(unittest.TestCase):
    """WP I: how four channels share the music."""

    def metrics(self, name):
        _s, a = mml.parse_file_with_analysis(ROOT / ("music/%s.nmt" % name))
        return a, AR.score_metrics(a)

    def test_the_measurements_separate_dense_from_sparse(self):
        _a, dense = self.metrics("mus001_01_periodI")
        _b, sparse = self.metrics("mus001_03_periodIII")
        self.assertGreater(dense["channels"]["pulse1"]["notes_per_bar"],
                           sparse["channels"]["pulse1"]["notes_per_bar"])
        self.assertEqual(sparse["channels"]["noise"]["notes"], 0,
                         "Period III has no noise channel")

    def test_noise_rest_fraction_matches_the_documented_intent(self):
        """Period I's header: "two ghost strokes a bar"."""
        _a, metrics = self.metrics("mus001_01_periodI")
        self.assertGreater(metrics["channels"]["noise"]["rest_fraction"], 0.7)

    def test_coincident_attacks_are_located_not_judged(self):
        a, metrics = self.metrics("mus001_01_periodI")
        heavy = metrics["coincident_attacks"]
        self.assertGreater(heavy["count"], 0)
        found = AR.score_findings(a, metrics)
        coincident = [f for f in found
                      if f.finding_id == "ARRANGEMENT-COINCIDENT-001"]
        self.assertEqual(coincident[0].severity, F.ADVISORY)
        self.assertTrue(any("NOT a CPU verdict" in e
                            for e in coincident[0].evidence))

    def test_cpu_correlation_explains_a_measured_figure(self):
        """§I.3: associate, never compute."""
        import json
        rows = json.loads((ROOT / "docs/evidence/hmp5r2"
                           / "cpu_hmp5r2_primary.json").read_text())
        row = next(r for r in rows
                   if (r.get("name") or r.get("asset_id")) == "mus-001-01")
        _s, a = mml.parse_file_with_analysis(
            ROOT / "music/mus001_01_periodI.nmt")
        correlation = AR.correlate_cpu(a, row)
        self.assertEqual(correlation["measured_worst_frame"],
                         row["measured"]["worst_frame"])
        self.assertEqual(correlation["musical_location"]["bar"], 17,
                         "bar 17 is where this arrangement's section B begins")
        self.assertIn("forbids computing", correlation["note"])
        self.assertNotIn("estimated_cycles", correlation)

    def test_cpu_correlation_refuses_without_evidence(self):
        _s, a = mml.parse_file_with_analysis(
            ROOT / "music/mus001_01_periodI.nmt")
        self.assertIn("unavailable", AR.correlate_cpu(a, None))

    def test_score_metrics_say_what_they_cannot_answer(self):
        _a, metrics = self.metrics("mus001_01_periodI")
        self.assertIn("measurement_note", metrics)
        self.assertIn("AUDIBLE", metrics["measurement_note"])


class DataOrchestration(unittest.TestCase):
    """WP J and §5: one analysis, reached from the CLI and the Studio."""

    def test_a_composition_without_a_specification_is_still_analysed(self):
        """§5: useful without an intent file, with the gaps named."""
        from nmt import analysis
        report, details = analysis.analyse(ROOT / "music/demo_village.nmt")
        self.assertFalse(details["intent"]["present"])
        self.assertTrue(report.findings, "music-only checks must still run")
        self.assertTrue(any("no analysis specification" in n["because"]
                            for n in report.not_applicable),
                        "and the absent checks must be named")

    def test_every_skipped_check_names_itself_and_a_reason(self):
        from nmt import analysis
        report, _details = analysis.analyse(ROOT / "music/demo_village.nmt")
        for item in report.not_applicable:
            self.assertTrue(item["check"])
            self.assertTrue(item["because"])

    def test_the_cache_key_covers_the_analyzer_itself(self):
        """§6: invalidation must include every relevant dependency.

        Editing a RULE must invalidate cached analysis. That is the dependency
        everyone forgets.
        """
        from nmt import analysis
        source = ROOT / "music/demo_village.nmt"
        before = analysis.cache_key(source)
        module = ROOT / "nmt/voice_leading.py"
        original = module.read_bytes()
        self.addCleanup(module.write_bytes, original)
        module.write_bytes(original + b"\n# cache probe\n")
        self.assertNotEqual(analysis.cache_key(source), before,
                            "editing an analyzer module must change the key")

    def test_the_cache_key_covers_the_specification(self):
        from nmt import analysis
        source = ROOT / "music/mus001_01_periodI.nmt"
        spec = ROOT / "music/mus001_01_periodI.nmtanalysis.json"
        self.assertNotEqual(analysis.cache_key(source),
                            analysis.cache_key(source, intent_path=spec))

    def test_host_performance_is_inside_the_target(self):
        """§6: ordinary score-only analysis within one second where practical."""
        import time
        from nmt import analysis
        started = time.time()
        analysis.analyse(ROOT / "music/mus001_01_periodI.nmt")
        self.assertLess(time.time() - started, 1.0)

    def test_the_studio_endpoint_is_read_only(self):
        """§J.4 and §2.3: no automatic correction, nothing written."""
        from nmt import studio
        import hashlib
        source = ROOT / "music/mus001_01_periodI.nmt"
        before = hashlib.sha256(source.read_bytes()).hexdigest()
        payload = studio.musical_analysis("music/mus001_01_periodI.nmt")
        self.assertTrue(payload["read_only"])
        self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(),
                         before, "analysis must not touch the composition")

    def test_the_interface_offers_no_correction_button(self):
        from nmt import studio
        page = studio.PAGE.lower()
        for forbidden in ("autofix", "auto-fix", "apply fix", "correct it",
                          "fix all"):
            self.assertNotIn(forbidden, page,
                             "§J.4 authorises no automatic correction button")
        self.assertIn("analysis", page)

    def test_the_analysis_tab_exists_beside_the_others(self):
        from nmt import studio
        self.assertIn("'arrange','instruments','analysis','qualification'",
                      studio.PAGE.replace(" ", ""))

    def test_the_studio_separates_suggestions_from_findings(self):
        from nmt import studio
        self.assertIn("SUGGESTION, not a finding", studio.PAGE)

    def test_revision_comparison_carries_the_analysis_delta(self):
        """§J.3."""
        from nmt import studio
        payload = studio.compare_revisions("music/mus001_01_periodI.nmt",
                                           "music/mus001_01_periodI_"
                                           "intro_candidate.nmt")
        self.assertIn("analysis", payload)
        delta = payload["analysis"]
        self.assertIn("resolved", delta)
        self.assertIn("introduced", delta)
        self.assertIn("not a better score", delta["note"])


class DataWatermillCaseStudy(unittest.TestCase):
    """WP L: the three arrangements, against their own documentation."""

    SERIES = ("mus001_01_periodI", "mus001_02_periodII", "mus001_03_periodIII")

    def test_each_arrangement_has_a_specification(self):
        from nmt import intent as intent_mod
        for name in self.SERIES:
            with self.subTest(composition=name):
                spec, how = intent_mod.load_for(
                    ROOT / ("music/%s.nmt" % name))
                self.assertIsNotNone(spec)
                self.assertEqual(how, "companion")
                self.assertEqual(spec.contradictions, [])

    def test_the_specifications_are_marked_as_proposed(self):
        """§2.8 and §L.4: engineering does not approve artistic material."""
        from nmt import intent as intent_mod
        for name in self.SERIES:
            spec, _how = intent_mod.load_for(ROOT / ("music/%s.nmt" % name))
            notes = " ".join(spec.get("notes") or [])
            self.assertIn("PROPOSED, NOT APPROVED", notes)

    def test_no_arrangement_reports_an_error_or_violation(self):
        from nmt import analysis
        for name in self.SERIES:
            with self.subTest(composition=name):
                report, _details = analysis.analyse(
                    ROOT / ("music/%s.nmt" % name))
                counts = report.totals()["by_severity"]
                self.assertEqual(counts["ERROR"], 0)
                self.assertEqual(counts["INTENT VIOLATION"], 0)

    def test_the_sources_are_unchanged(self):
        """§L.4: preserve the originals."""
        import hashlib
        delivered = ROOT.parent / "_mus001b/source"
        if not delivered.exists():
            self.skipTest("the delivered package is not present")
        for name in self.SERIES:
            with self.subTest(composition=name):
                mine = (ROOT / ("music/%s.nmt" % name)).read_bytes()
                theirs = (delivered / ("%s.nmt" % name)).read_bytes()
                self.assertEqual(hashlib.sha256(mine).hexdigest(),
                                 hashlib.sha256(theirs).hexdigest())

    def test_the_motif_survives_all_three_periods(self):
        from nmt import analysis
        transformations = {}
        for name in self.SERIES:
            _report, details = analysis.analyse(ROOT / ("music/%s.nmt" % name))
            hits = (details.get("motifs") or {}).get("WATERMILL_MAIN") or []
            transformations[name] = [h["transformation"] for h in hits]
        self.assertEqual(len(transformations["mus001_01_periodI"]), 6)
        self.assertEqual(len(transformations["mus001_02_periodII"]), 4)
        self.assertIn(MO.AUGMENTED, transformations["mus001_03_periodIII"])
        self.assertIn(MO.MODAL, transformations["mus001_03_periodIII"])

    def test_the_retrograde_is_reported_as_interrupted_not_absent(self):
        """Period II's header puts it at bars 17-20; bar 17 cannot be read."""
        from nmt import analysis
        _report, details = analysis.analyse(
            ROOT / "music/mus001_02_periodII.nmt")
        progressions = (details["harmony"].get("progressions") or [])
        retrograde = [p for p in progressions
                      if "retrograde" in p["name"].lower()]
        self.assertTrue(retrograde)
        self.assertEqual(retrograde[0]["classification"], "interrupted")
        self.assertEqual(retrograde[0]["unreadable_positions"], [17])

    def test_the_restoration_candidate_shifts_the_royal_road(self):
        """A four-bar introduction moves everything after it by four bars."""
        from nmt import analysis
        _r1, approved = analysis.analyse(ROOT / "music/mus001_01_periodI.nmt")
        _r2, candidate = analysis.analyse(
            ROOT / "music/mus001_01_periodI_intro_candidate.nmt")
        first = [p for p in approved["harmony"]["progressions"]
                 if p["name"] == "Royal Road"][0]
        second = [p for p in candidate["harmony"]["progressions"]
                  if p["name"] == "Royal Road"][0]
        self.assertEqual(first["from_bar"], 17)
        self.assertEqual(second["from_bar"], 21)


class DataControlSet(unittest.TestCase):
    """WP K: the thirty controls, as a protected part of the suite.

    The harness itself is exercised here so that a control which stops
    discriminating fails the suite rather than waiting for someone to run
    `make analyze-controls`.
    """

    def test_every_mandatory_control_is_present(self):
        import verify_analysis
        ids = [c[0] for c in verify_analysis.CONTROLS]
        mandatory = ["MA-%02d" % n for n in range(1, 31)]
        self.assertEqual(ids[:30], mandatory,
                         "§K.1 lists MA-01 to MA-30 and all thirty must "
                         "exist, in order, before any later addition")
        # HMP-5.5-R1 added ten more for the relaxed motif forms. The thirty
        # are asserted as a PREFIX rather than as the whole list, so a
        # correction may add controls but cannot quietly drop one of them.
        self.assertEqual(ids[30:], ["MA-%d" % n for n in range(31, 41)],
                         "the HMP-5.5-R1 controls follow the mandatory thirty")
        self.assertEqual(len(ids), len(set(ids)), "control ids are unique")

    def test_positive_fixtures_accompany_the_fault_injections(self):
        """§K.1: valid artistic treatments must not be falsely rejected."""
        import verify_analysis
        accepts = [c[0] for c in verify_analysis.CONTROLS
                   if c[2] == "accept"]
        self.assertGreaterEqual(len(accepts), 5, accepts)

    def test_analysis_changes_no_production_byte(self):
        """MA-30, asserted directly: §6 allows zero NES resources and §K.2
        requires that enabling analysis change no compiled music."""
        import verify_analysis
        ok, detail = verify_analysis.ma30()
        self.assertTrue(ok, detail)

    def test_the_contour_control_rejects_an_unrelated_melody(self):
        """MA-21, the control §G.3 explicitly demands."""
        import verify_analysis
        ok, detail = verify_analysis.ma21()
        self.assertTrue(ok, detail)

    def test_the_passing_tone_control_accepts(self):
        """MA-02: the B natural over F major must not be a finding."""
        import verify_analysis
        ok, detail = verify_analysis.ma02()
        self.assertTrue(ok, detail)

    def test_the_declared_bass_is_examined(self):
        """MA-06: §B.4 requires the lowest sounding note be compared with a
        declared inversion, which identical pitch classes cannot reveal."""
        import verify_analysis
        ok, detail = verify_analysis.ma06()
        self.assertTrue(ok, detail)

    def test_a_substitution_is_not_reported_as_exact(self):
        """MA-23."""
        import verify_analysis
        ok, detail = verify_analysis.ma23()
        self.assertTrue(ok, detail)

    def test_two_controls_are_satisfied_by_the_compiler(self):
        """MA-14 and MA-15 are refused during parsing, which is better than
        detecting them late, and is recorded as the compiler's result."""
        import verify_analysis
        for control in (verify_analysis.ma14, verify_analysis.ma15):
            ok, detail = control()
            self.assertTrue(ok, detail)
            self.assertIn("refused during parsing", detail)
