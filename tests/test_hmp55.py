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
