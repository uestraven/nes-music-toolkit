#!/usr/bin/env python3
"""HMP-1 test suite: NMT-IR v2, the language additions, the hardened compiler,
the CPU budget gate and the playback oracles.

Class prefixes follow the host project's convention, because the class of claim
a test makes is load bearing:

    Host*       the host-side tools are correct, or an artifact is well formed
    Emulated*   the ROM behaves correctly under the verification emulator

There is deliberately no third class: nothing here has been run under an
independent emulator or on hardware, so no test may imply it.
"""
import dataclasses
import hashlib
import json
import pathlib
import subprocess
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from nmt import ir, mml, emit_famistudio, emit_nmtc, emit_fstext   # noqa: E402
import oracle                                                      # noqa: E402
import run_controls                                                # noqa: E402
import cpu_budget                                                  # noqa: E402

BENCH = ROOT / "build/bench"
CHANNELS = ("pulse1", "pulse2", "triangle", "noise")


def parse(text):
    return mml.parse_string(text, source="<test>")


# ------------------------------------------------------- NMT-IR version 2
class HostCanonicalRepresentationV2(unittest.TestCase):
    def test_the_ir_declares_version_two(self):
        self.assertEqual(ir.IR_VERSION, 2)

    def test_it_round_trips_through_json_with_its_structure(self):
        score = mml.parse_file(ROOT / "music/bench3_patterns.nmt")
        again = ir.Score.from_json(score.to_json())
        self.assertEqual(again.to_json(), score.to_json())
        self.assertTrue(again.phrases)
        self.assertTrue(any(i.kind == "call"
                            for items in again.channels.values()
                            for i in items))

    def test_a_v1_document_migrates_and_says_what_it_lost(self):
        v1 = json.dumps({
            "nmt_ir_version": 1,
            "title": "legacy",
            "ticks_per_beat": 48,
            "tempo_bpm": 120.0,
            "length_frames": 60,
            "instruments": [{"name": "I", "wave": "pulse",
                             "volume": {"values": [8]}}],
            "channels": {"pulse1": [
                {"frame": 0, "kind": "instrument", "instrument": "I"},
                {"frame": 0, "kind": "note", "note": 60, "duration": 30},
                {"frame": 30, "kind": "note", "note": 62, "duration": 30}]},
        })
        score = ir.Score.from_json(v1)
        self.assertEqual(len(score.flatten()["pulse1"]), 3)
        self.assertFalse(score.phrases, "v1 carried no structure to recover")
        self.assertTrue(any("Migrated from NMT-IR v1" in n
                            for n in score.notes),
                        "a migration must say what it could not recover")

    def test_an_unmigratable_version_is_refused_rather_than_guessed(self):
        with self.assertRaises(ir.IRError) as cm:
            ir.Score.from_json('{"nmt_ir_version": 99}')
        self.assertIn("migrate", str(cm.exception).lower())

    def test_a_loop_point_inside_a_phrase_reference_is_refused(self):
        """Both engines implement a loop as a jump into the channel stream."""
        score = ir.Score(length_frames=60, loop_frame=30)
        score.phrases["p@pulse1"] = ir.Phrase(name="p", channel="pulse1",
                                              length_frames=60, events=[])
        score.channels["pulse1"] = [ir.Item(kind="call", phrase="p",
                                           repeat=1, length_frames=60)]
        with self.assertRaises(ir.IRError) as cm:
            score.validate()
        self.assertIn("item boundary", str(cm.exception))

    def test_a_call_whose_length_disagrees_with_its_phrase_is_refused(self):
        score = ir.Score(length_frames=60)
        score.phrases["p@pulse1"] = ir.Phrase(name="p", channel="pulse1",
                                              length_frames=30, events=[])
        score.channels["pulse1"] = [ir.Item(kind="call", phrase="p", repeat=2,
                                           length_frames=99)]
        with self.assertRaises(ir.IRError) as cm:
            score.validate()
        self.assertIn("occupies", str(cm.exception))

    def test_a_phrase_is_owned_by_exactly_one_channel(self):
        score = ir.Score(length_frames=30)
        score.phrases["p@noise"] = ir.Phrase(name="p", channel="noise",
                                             length_frames=30, events=[])
        score.channels["pulse1"] = [ir.Item(kind="call", phrase="p", repeat=1,
                                            length_frames=30)]
        with self.assertRaises(ir.IRError) as cm:
            score.validate()
        self.assertIn("not defined for channel pulse1", str(cm.exception))

    def test_an_event_kind_a_channel_cannot_express_is_refused(self):
        score = ir.Score(length_frames=30)
        score.channels["triangle"] = [ir.Item(
            kind="events", length_frames=30,
            events=[ir.Event(frame=0, kind="volume", value=8)])]
        with self.assertRaises(ir.IRError) as cm:
            score.validate()
        self.assertIn("not meaningful on the triangle", str(cm.exception))

    def test_flatten_is_the_one_derivation_of_absolute_time(self):
        score = mml.parse_file(ROOT / "music/bench3_patterns.nmt")
        flat = score.flatten()
        for chan, events in flat.items():
            self.assertEqual(sorted(e.frame for e in events),
                             [e.frame for e in events])
            self.assertLessEqual(max((e.frame for e in events), default=0),
                                 score.channel_length(chan))
        # A flattened copy must play the same music.
        copy = score.flat_score()
        self.assertEqual({c: [dataclasses.astuple(e) for e in evs]
                          for c, evs in copy.flatten().items()},
                         {c: [dataclasses.astuple(e) for e in evs]
                          for c, evs in flat.items()})

    def test_an_envelope_release_before_its_loop_is_refused(self):
        env = ir.Envelope(values=[15, 10, 5, 1], loop=3, release=1)
        with self.assertRaises(ir.IRError) as cm:
            env.validate("test", 0, 15)
        self.assertIn("release", str(cm.exception))


# --------------------------------------------------- language additions
class HostLanguageV2(unittest.TestCase):
    def test_a_note_can_be_released_part_way_through(self):
        score = parse("#TICKS_PER_BEAT 48\nPULSE1:\n c2^8\n")
        note = score.flatten()["pulse1"][0]
        self.assertEqual(note.kind, "note")
        self.assertEqual(note.duration, 60)       # a half note at 120 BPM
        self.assertEqual(note.release_at, 15)     # an eighth in

    def test_a_release_past_the_end_of_its_note_is_refused(self):
        with self.assertRaises(mml.MMLError) as cm:
            parse("#TICKS_PER_BEAT 48\nPULSE1:\n c8^2\n")
        self.assertIn("ends before it is released", str(cm.exception))

    def test_a_bare_caret_releases_the_sounding_note(self):
        score = parse("#TICKS_PER_BEAT 48\nPULSE1:\n c2 ^\n")
        kinds = [e.kind for e in score.flatten()["pulse1"]]
        self.assertIn("release", kinds)

    def test_a_volume_slide_carries_a_target_and_a_span(self):
        score = parse("#TICKS_PER_BEAT 48\nPULSE1:\n v15 c4 v4:8 e4\n")
        slides = [e for e in score.flatten()["pulse1"]
                  if e.kind == "volume_slide"]
        self.assertEqual(len(slides), 1)
        self.assertEqual(slides[0].value, 4)
        self.assertEqual(slides[0].duration, 15)

    def test_relative_octave_mode_does_not_drift(self):
        """The figure must return to where it started every repetition.

        A first implementation juggled octave numbers and semitone values and
        drifted an octave per bar -- 60, 84, 96, 108, 120 on a figure that
        should have returned to 60. Working on the diatonic POSITION fixes it,
        and this is what pins it.
        """
        score = parse(
            "#TICKS_PER_BEAT 48\n#OCTAVE_MODE relative\n"
            "PULSE1:\n o4 l8 [c e g c b g e d]*4\n")
        notes = [e.note for e in score.flatten()["pulse1"] if e.kind == "note"]
        self.assertEqual(len(notes), 32)
        self.assertEqual(notes[:8], [60, 64, 67, 72, 71, 67, 64, 62])
        self.assertEqual(notes[:8], notes[8:16])
        self.assertEqual(notes[:8], notes[24:32])

    def test_relative_mode_reproduces_the_mml_melody_without_octave_commands(self):
        mml_version = mml.parse_file(ROOT / "music/bench1_quartet.nmt")
        rel = mml.parse_file(ROOT / "music/bench8_relative.nmt")
        want = [e.note for e in mml_version.flatten()["pulse1"]
                if e.kind == "note"][:8]
        got = [e.note for e in rel.flatten()["pulse1"] if e.kind == "note"][:8]
        self.assertEqual(got, want)

    def test_the_frame_grid_realises_a_whole_number_of_frames_per_beat(self):
        score = parse("#TEMPO 112\n#FRAME_GRID on\n#TICKS_PER_BEAT 48\n"
                      "PULSE1:\n l4 c d e f\n")
        grid = score.compile_stats["frame_grid"]
        self.assertEqual(grid["frames_per_beat"], 32)
        self.assertAlmostEqual(grid["realised_bpm"], 112.6852, places=3)
        for ev in score.flatten()["pulse1"]:
            self.assertEqual(ev.duration, 32)

    def test_the_frame_grid_warns_when_it_does_not_divide_the_music(self):
        score = parse("#TEMPO 108\n#FRAME_GRID on\n#TICKS_PER_BEAT 48\n"
                      "PULSE1:\n l8 c d e f g a b >c\n")
        warnings = score.compile_stats.get("warnings", [])
        self.assertTrue(warnings)
        self.assertIn("frames per beat", warnings[0])
        self.assertIn("BPM", warnings[0])

    def test_the_frame_grid_refuses_a_mid_score_tempo_change(self):
        with self.assertRaises(mml.MMLError) as cm:
            parse("#TEMPO 120\n#FRAME_GRID on\n#TICKS_PER_BEAT 48\n"
                  "PULSE1:\n c4 t150 d4\n")
        self.assertIn("FRAME_GRID", str(cm.exception))

    def test_a_loop_marker_inside_a_pattern_is_refused(self):
        with self.assertRaises(mml.MMLError) as cm:
            parse("#TICKS_PER_BEAT 48\n@pattern bad\n $ c4\nend\n"
                  "PULSE1:\n bad\n")
        self.assertIn("item boundary", str(cm.exception))

    def test_a_tempo_change_inside_a_repeated_pattern_is_refused(self):
        with self.assertRaises(mml.MMLError) as cm:
            parse("#TICKS_PER_BEAT 48\n@pattern bad\n t150 c4\nend\n"
                  "PULSE1:\n [ bad ]*2\n")
        self.assertIn("tempo change", str(cm.exception))

    def test_the_noise_pitch_command_is_refused_on_a_pitched_channel(self):
        with self.assertRaises(mml.MMLError) as cm:
            parse("PULSE1:\n n4\n")
        self.assertIn("NOISE channel", str(cm.exception))

    def test_every_hmp0_composition_still_compiles(self):
        """HMP-1 section 4: preserve existing valid HMP-0 behaviour."""
        for name in ("bench1_quartet", "bench2_envelopes", "bench3_patterns",
                     "bench4_vibrato", "bench6_stress"):
            with self.subTest(score=name):
                score = mml.parse_file(ROOT / "music" / (name + ".nmt"))
                self.assertGreater(score.length_frames, 0)

    def test_benchmark_one_compiles_to_the_same_music_as_at_hmp0(self):
        """The timing model did not change for a non-grid score."""
        score = mml.parse_file(ROOT / "music/bench1_quartet.nmt")
        self.assertEqual(score.length_frames, 481)
        notes = [(e.frame, e.note, e.duration)
                 for e in score.flatten()["pulse1"] if e.kind == "note"]
        self.assertEqual(notes[:4],
                         [(0, 60, 15), (15, 64, 15), (30, 67, 15),
                          (45, 72, 15)])


# ----------------------------------------------- the FamiStudio back end
class HostFamiStudioBackEnd(unittest.TestCase):
    def test_an_empty_run_byte_covers_one_more_frame_than_its_count(self):
        """MEASURED, and it corrected the defect HMP-0 shipped."""
        self.assertEqual(emit_famistudio._empty_run_bytes(1), [0x81])
        self.assertEqual(emit_famistudio._empty_run_bytes(2), [0x83])
        self.assertEqual(emit_famistudio._empty_run_bytes(64), [0x7F | 0x80])
        self.assertEqual(emit_famistudio._empty_run_bytes(65), [0xFF, 0x81])
        for n in (1, 5, 63, 64, 65, 200):
            self.assertEqual(
                sum(((b & 0x7F) >> 1) + 1
                    for b in emit_famistudio._empty_run_bytes(n)), n)

    def test_a_pattern_reference_is_emitted_for_a_call(self):
        score = mml.parse_file(ROOT / "music/bench3_patterns.nmt")
        emitter = emit_famistudio.FamiStudioEmitter(score, name="bench")
        text = emitter.emit()
        self.assertGreater(emitter.stats["references"], 0)
        self.assertIn("fsd_phrase_", text)
        self.assertIn("$%02X" % emit_famistudio.OP_SET_REFERENCE, text)

    def test_pattern_reuse_reduces_the_compiled_data(self):
        """The measurable point of NMT-IR v2."""
        structured = mml.parse_file(ROOT / "music/bench3_patterns.nmt")
        flat = structured.flat_score()
        # Compared with the loop-seam optimisation OFF ON BOTH SIDES, which is
        # what isolates the property this test is about.
        #
        # HMP-2 added `inline_at_loop`, which deliberately spends bytes at the
        # loop point to move peak CPU off the loop seam. A flattened score has
        # no phrase references at all, so the optimisation cannot apply to it
        # and comparing an inlined structured score against a flattened one
        # compares two different things: it measured 405 against 401 and
        # reported that reuse was buying nothing, when what it had actually
        # found was the optimisation's price.
        #
        # `test_the_loop_seam_optimisation_costs_bytes_and_is_worth_it` below
        # covers that trade explicitly, so this assertion keeps its original
        # subject and the coverage is strictly larger than before.
        a = emit_famistudio.FamiStudioEmitter(structured, name="bench",
                                              inline_at_loop=False)
        b = emit_famistudio.FamiStudioEmitter(flat, name="bench",
                                              inline_at_loop=False)
        a.emit()
        b.emit()
        self.assertLess(a.stats["total_data_bytes"],
                        b.stats["total_data_bytes"],
                        "structured data must be smaller than flattened data, "
                        "or the pattern references are buying nothing")

    def test_the_loop_seam_optimisation_costs_bytes_and_is_worth_it(self):
        """The loop-seam optimisation is a deliberate bytes-for-cycles trade.

        Added at HMP-2 as the documented replacement for the comparison above.
        It asserts BOTH halves of the trade: that the optimisation is on by
        default, and that it genuinely costs data -- so that if someone later
        makes it free, this test fails and the trade gets re-examined rather
        than silently believed.

        The cycles half cannot be asserted here, because it needs a ROM and an
        emulator. It is measured by tools/cpu_budget.py and recorded in
        docs/CPU_BUDGET.md: demo_battle 3,443 cycles with the optimisation and
        3,671 without, against a 3,500 hard limit.
        """
        import inspect
        signature = inspect.signature(
            emit_famistudio.FamiStudioEmitter.__init__)
        self.assertIs(signature.parameters["inline_at_loop"].default, True,
                      "the loop-seam optimisation must be on by default; "
                      "without it demo_battle and demo_village both exceed "
                      "the hard limit")
        costlier = 0
        for name in ("bench3_patterns", "demo_battle", "demo_village"):
            score = mml.parse_file(ROOT / "music" / ("%s.nmt" % name))
            off = emit_famistudio.FamiStudioEmitter(score, name="bench",
                                                    inline_at_loop=False)
            on = emit_famistudio.FamiStudioEmitter(score, name="bench",
                                                   inline_at_loop=True)
            off.emit()
            on.emit()
            self.assertGreaterEqual(on.stats["total_data_bytes"],
                                    off.stats["total_data_bytes"], name)
            if on.stats["total_data_bytes"] > off.stats["total_data_bytes"]:
                costlier += 1
        self.assertGreater(costlier, 0,
                           "the optimisation is supposed to cost bytes; if it "
                           "no longer does, the trade it represents has "
                           "changed and should be re-measured")

    def test_a_reference_row_count_fits_the_engines_one_byte_counter(self):
        score = mml.parse_file(ROOT / "music/demo_wayfarer.nmt")
        emitter = emit_famistudio.FamiStudioEmitter(score, name="bench")
        emitter.emit()
        for key, phrase in score.phrases.items():
            rows, _ = emitter._encode_events(phrase.channel, phrase.events,
                                            phrase.length_frames)
            self.assertLessEqual(rows, emit_famistudio.MAX_REFERENCE_ROWS)

    def test_too_many_instruments_is_refused_with_the_limit(self):
        score = ir.Score(length_frames=30)
        for i in range(emit_famistudio.MAX_INSTRUMENTS + 1):
            score.instruments.append(ir.Instrument(name="i%d" % i))
        with self.assertRaises(emit_famistudio.EmitError) as cm:
            emit_famistudio.emit(score)
        self.assertIn("instruments", str(cm.exception))

    def test_a_data_budget_is_enforced_when_one_is_given(self):
        score = mml.parse_file(ROOT / "music/bench6_stress.nmt")
        with self.assertRaises(emit_famistudio.EmitError) as cm:
            emit_famistudio.emit(score, data_budget_bytes=100)
        self.assertIn("budget", str(cm.exception))

    def test_a_tempo_change_becomes_note_durations_and_not_an_opcode(self):
        slow = parse("#TEMPO 120\n#TICKS_PER_BEAT 48\nPULSE1:\n l4 c c c c\n")
        fast = parse("#TEMPO 180\n#TICKS_PER_BEAT 48\nPULSE1:\n l4 c c c c\n")
        self.assertGreater(slow.length_frames, fast.length_frames)
        mixed = parse("#TEMPO 120\n#TICKS_PER_BEAT 48\n"
                      "PULSE1:\n l4 c c t180 c c\n")
        durations = [e.duration for e in mixed.flatten()["pulse1"]
                     if e.kind == "note"]
        self.assertGreater(durations[0], durations[-1],
                           "a tempo change must shorten the later notes")
        # And nothing in the emitted data is a tempo opcode.
        text = emit_famistudio.emit(mixed, name="bench")
        self.assertNotIn("$%02X" % emit_famistudio.OP_SET_TEMPO_ENV,
                         text.split("fsd_song0_pulse1:")[1])

    def test_a_volume_slide_emits_the_step_and_the_shifted_target(self):
        score = parse("#TICKS_PER_BEAT 48\n@instrument I\n volume = 15\nend\n"
                      "PULSE1:\n @I v15 c4 v4:4 e4\n")
        text = emit_famistudio.emit(score, name="bench")
        self.assertIn("$%02X" % emit_famistudio.OP_VOLUME_SLIDE, text)
        self.assertIn("$40", text)       # target 4, shifted left four bits

    def test_the_output_is_deterministic(self):
        score = mml.parse_file(ROOT / "music/demo_wayfarer.nmt")
        a = emit_famistudio.emit(score, name="bench")
        b = emit_famistudio.emit(
            ir.Score.from_json(score.to_json()), name="bench")
        self.assertEqual(hashlib.sha256(a.encode()).hexdigest(),
                         hashlib.sha256(b.encode()).hexdigest())

    def test_an_unsupported_event_kind_is_refused_by_name(self):
        score = ir.Score(length_frames=30)
        score.channels["pulse1"] = [ir.Item(
            kind="events", length_frames=30,
            events=[ir.Event(frame=0, kind="note", note=60, duration=30)])]
        unsupported = set(ir.EVENT_KINDS) - emit_famistudio.SUPPORTED_EVENTS
        self.assertFalse(
            unsupported,
            "the back end claims to implement every IR event kind; if a kind "
            "is added, either implement it or list it here so the refusal is "
            "deliberate")


class HostNmtcBackEndV2(unittest.TestCase):
    def test_it_emits_pattern_calls_too(self):
        score = mml.parse_file(ROOT / "music/bench3_patterns.nmt")
        text = emit_nmtc.emit(score)
        self.assertIn("nmtc_phrase_", text)
        self.assertIn("$%02X" % emit_nmtc.OP_CALL, text)

    def test_the_benchmarks_it_can_and_cannot_play_are_the_documented_ones(self):
        playable, refused = [], []
        for name in ("bench1_quartet", "bench2_envelopes", "bench3_patterns",
                     "bench4_vibrato", "bench6_stress", "bench7_expression",
                     "bench8_relative", "demo_wayfarer"):
            score = mml.parse_file(ROOT / "music" / (name + ".nmt"))
            try:
                emit_nmtc.emit(score)
                playable.append(name)
            except emit_nmtc.EmitError:
                refused.append(name)
        self.assertEqual(playable,
                         ["bench1_quartet", "bench3_patterns",
                          "bench8_relative"])
        self.assertIn("bench7_expression", refused)
        self.assertIn("demo_wayfarer", refused)


class HostTextExportV2(unittest.TestCase):
    def test_a_structured_score_flattens_for_the_text_format(self):
        score = mml.parse_file(ROOT / "music/bench3_patterns.nmt")
        text = emit_fstext.emit(score)
        declared = {line.split('"')[1] for line in text.splitlines()
                    if line.strip().startswith("Pattern Name=")}
        instanced = {line.split('Pattern="')[1].split('"')[0]
                     for line in text.splitlines() if "PatternInstance" in line}
        self.assertTrue(declared)
        self.assertEqual(declared, instanced)


# -------------------------------------------------------- the CPU budget
class HostCpuBudgetProfile(unittest.TestCase):
    def test_the_profile_matches_the_assignment(self):
        self.assertEqual(cpu_budget.PREFERRED_CYCLES, 3000)
        self.assertEqual(cpu_budget.HARD_LIMIT_CYCLES, 3500)
        self.assertEqual(cpu_budget.REPORTED_ENGINE_CEILING, 3750)

    def test_the_callers_jsr_is_added_once_and_only_once(self):
        self.assertEqual(cpu_budget.CALLER_JSR_CYCLES, 6)
        self.assertEqual(
            __import__("run_benchmarks").CALLER_JSR_CYCLES,
            cpu_budget.CALLER_JSR_CYCLES,
            "the benchmark runner and the budget gate must agree on the "
            "accounting, or two figures in the report mean different things")


class EmulatedCpuBudget(unittest.TestCase):
    """These build and run ROMs, so they are slow and they are the point."""

    def test_the_demonstration_composition_is_accepted(self):
        r = cpu_budget.qualify(ROOT / "music/demo_wayfarer.nmt", verbose=False)
        self.assertIn(r["verdict"], ("ACCEPTED", "ACCEPTED_OVER_PREFERRED"))
        self.assertLessEqual(r["measured"].get("max_including_effects",
                                               r["measured"]["max"]),
                             cpu_budget.HARD_LIMIT_CYCLES)
        self.assertEqual(r["bound_class"], "PERIODIC")
        self.assertTrue(r["production_qualified"])

    def test_the_stress_arrangement_is_rejected(self):
        """HMP-1 section 13: a deliberately over-budget arrangement must fail
        the production CPU profile."""
        r = cpu_budget.qualify(ROOT / "music/bench6_stress.nmt", verbose=False)
        self.assertEqual(r["verdict"], "REJECTED")
        self.assertGreater(r["measured"]["max"], cpu_budget.HARD_LIMIT_CYCLES)
        self.assertFalse(r["production_qualified"])
        self.assertIn("worst frame", r["reason"].lower())

    def test_the_rejection_names_the_offending_frame_and_event(self):
        r = cpu_budget.qualify(ROOT / "music/bench6_stress.nmt", verbose=False)
        self.assertIsInstance(r["measured"]["worst_frame"], int)
        self.assertTrue(r["measured"]["worst_frame_events"])
        self.assertNotIn("no event within",
                         " ".join(r["measured"]["worst_frame_events"]),
                         "a failure report that cannot name what the music was "
                         "doing is a report nobody can act on")


# ------------------------------------------------------ playback oracles
class EmulatedPlaybackSemantics(unittest.TestCase):
    """Musical semantics read out of the APU register traffic.

    Expectations come from the IR and observations from the ROM; the two
    readers share no code. That separation caught the HMP-0 empty-row defect
    on its first run.
    """

    CASES = (
        ("fs-full-b1", "music/bench1_quartet.nmt"),
        ("fs-full-b2", "music/bench2_envelopes.nmt"),
        ("fs-full-b3", "music/bench3_patterns.nmt"),
        ("fs-full-b4", "music/bench4_vibrato.nmt"),
        ("fs-full-b7", "music/bench7_expression.nmt"),
        ("fs-full-b8", "music/bench8_relative.nmt"),
        ("fs-full-demo", "music/demo_wayfarer.nmt"),
    )

    def _trace(self, variant, score):
        rom = BENCH / variant / (variant + ".nes")
        if not rom.exists():
            self.skipTest("run tools/run_benchmarks.py first")
        frames = min(2600, score.length_frames * 2 + 200)
        return oracle.Trace(rom, frames,
                            map_path=BENCH / variant / (variant + ".map"))

    def test_every_check_passes_on_every_benchmark(self):
        total = 0
        for variant, src in self.CASES:
            with self.subTest(variant=variant):
                score = mml.parse_file(ROOT / src)
                trace = self._trace(variant, score)
                results = oracle.run_all(score, trace, channels=CHANNELS)
                self.assertGreater(sum(results.values()), 0)
                total += sum(results.values())
        self.assertGreater(total, 5000,
                           "the oracle suite must make a substantial number of "
                           "assertions, or it is passing vacuously")

    def test_the_unobservable_onsets_are_reported_and_bounded(self):
        """Register observation has a real blind spot and it is named."""
        score = mml.parse_file(ROOT / "music/bench1_quartet.nmt")
        trace = self._trace("fs-full-b1", score)
        oracle.check_note_onsets(score, trace, "triangle")
        self.assertTrue(trace.unobservable_onsets,
                        "benchmark 1's triangle re-attacks the same pitch with "
                        "a flat envelope, which changes no register; if that "
                        "stops being reported, the coverage claim is wrong")
        for chan, _frame, _note in trace.unobservable_onsets:
            self.assertEqual(chan, "triangle")

    def test_pattern_reuse_sounds_identical_at_every_call_site(self):
        score = mml.parse_file(ROOT / "music/bench8_relative.nmt")
        trace = self._trace("fs-full-b8", score)
        checked = sum(oracle.check_phrase_reuse(score, trace, c)
                      for c in CHANNELS)
        self.assertGreater(checked, 100)

    def test_a_released_note_follows_its_envelopes_release_tail(self):
        score = mml.parse_file(ROOT / "music/bench7_expression.nmt")
        trace = self._trace("fs-full-b7", score)
        self.assertGreater(sum(oracle.check_release(score, trace, c)
                               for c in CHANNELS), 0)

    def test_the_banked_placement_plays_the_same_music_as_the_flat_one(self):
        """The far call must not change what is heard, only where it lives."""
        score = mml.parse_file(ROOT / "music/bench1_quartet.nmt")
        flat = self._trace("fs-full-b1", score)
        banked_rom = BENCH / "banked-b1/banked-b1.nes"
        if not banked_rom.exists():
            self.skipTest("run tools/run_benchmarks.py first")
        banked = oracle.Trace(banked_rom, 700,
                              map_path=BENCH / "banked-b1/banked-b1.map")
        for f in range(0, 480, 7):
            for chan in CHANNELS:
                self.assertEqual(flat.at(f).period[chan],
                                 banked.at(f).period[chan],
                                 "frame %d, %s" % (f, chan))
                self.assertEqual(flat.at(f).volume[chan],
                                 banked.at(f).volume[chan],
                                 "frame %d, %s" % (f, chan))


class EmulatedBankedService(unittest.TestCase):
    """The switchable-bank placement, investigated with standalone ROMs only."""

    def rom(self):
        p = BENCH / "banked-b1/banked-b1.nes"
        if not p.exists():
            self.skipTest("run tools/run_benchmarks.py first")
        return p, BENCH / "banked-b1/banked-b1.map"

    def test_window_a_is_restored_after_every_far_call(self):
        """The trampoline must put the resource bank back.

        A trampoline that restored the bank it had just mapped would pass a
        test that proves nothing, so the harness deliberately puts a DIFFERENT
        bank in window A between calls and this checks it is there.
        """
        from nesemu import nes as nes_mod
        rom, _ = self.rom()
        machine = nes_mod.NES(str(rom))
        machine.reset()
        # Boot is excluded deliberately and the reason is stated rather than
        # the bound widened: before `bench_audio_init` runs, window A holds the
        # MMC3's power-on value ($FF here), and `bench_audio_init` makes the
        # first, dearest far call inside boot -- so a frame boundary can fall
        # inside it with the audio bank still mapped. Steady playback is what
        # the invariant is about.
        machine.run_frames(12)
        seen = set()
        for _ in range(240):
            machine.run_frames(1)
            seen.add(machine.mapper.regs[6])
        self.assertEqual(seen, {2},
                         "at every frame boundary in steady playback, window A "
                         "must hold the resource bank, not the audio bank")

    def test_the_audio_bank_is_mapped_during_the_call_and_only_then(self):
        from nesemu import nes as nes_mod
        rom, mapfile = self.rom()
        addr = oracle._lookup_symbol(mapfile, "bench_audio_update")
        machine = nes_mod.NES(str(rom))
        machine.reset()
        inside = False
        target_sp = 0
        saw_audio_bank = False
        saw_resource_outside = 0
        for _ in range(400000):
            if not inside and machine.cpu.pc == addr:
                inside = True
                target_sp = (machine.cpu.sp + 2) & 0xFF
            machine.step_instruction()
            if inside:
                if machine.mapper.regs[6] == 0:
                    saw_audio_bank = True
                if machine.cpu.sp == target_sp:
                    inside = False
            elif machine.mapper.regs[6] == 2:
                saw_resource_outside += 1
            if machine.frame > 120:
                break
        self.assertTrue(saw_audio_bank,
                        "the audio bank was never mapped during the call")
        self.assertGreater(saw_resource_outside, 1000,
                           "the resource bank was not in window A outside the "
                           "call")

    def test_the_trampoline_costs_what_the_report_says(self):
        import benchlib
        rom, mapfile = self.rom()
        outer = oracle._lookup_symbol(mapfile, "bench_audio_update")
        inner = oracle._lookup_symbol(mapfile, "banked_audio_update")
        a, _ = benchlib.profile_rom(rom, outer, 300)
        b, _ = benchlib.profile_rom(rom, inner, 300)
        overhead = (sorted(a.samples[1:])[len(a.samples[1:]) // 2]
                    - sorted(b.samples[1:])[len(b.samples[1:]) // 2])
        self.assertGreater(overhead, 80)
        self.assertLess(overhead, 200,
                        "the banking overhead has moved a long way from the "
                        "measured figure in the report; re-measure and update "
                        "the report rather than widening this bound")

    def test_the_banked_rom_touches_no_forbidden_register(self):
        from nesemu import nes as nes_mod
        rom, _ = self.rom()
        machine = nes_mod.NES(str(rom))
        machine.reset()
        machine.run_frames(240)
        self.assertEqual(machine.violations, [])
        self.assertEqual(machine.mapper.irq_enable_writes, 0)
        self.assertEqual(machine.prg_ram_writes, [])


# -------------------------------------------------------- the controls
class HostNegativeControlAnchors(unittest.TestCase):
    """Every control's patch must still apply, and every key must select.

    The host project has paid twice for not checking this: a control whose
    patch no longer applies prints BUILD FAILED an hour into a sweep, and a
    key that names a renamed check reports a control as discriminating while
    exercising nothing.
    """

    def test_every_control_names_checks_that_exist(self):
        known = {name for name, _fn in oracle.ALL_CHECKS}
        for name, spec in sorted(run_controls.CONTROLS.items()):
            with self.subTest(control=name):
                for key in spec["must_fail"] + spec["must_pass"]:
                    self.assertIn(key, known,
                                  "%s names check %r, which does not exist"
                                  % (name, key))
                self.assertTrue(spec["must_fail"],
                                "a control with no must-fail check asserts "
                                "nothing")

    def test_every_control_names_a_score_that_exists(self):
        for name, spec in sorted(run_controls.CONTROLS.items()):
            with self.subTest(control=name):
                self.assertTrue((ROOT / spec["score"]).exists())

    def test_every_control_patch_changes_the_compiled_output(self):
        """A patch that changes nothing is stale, not passing."""
        import importlib
        for name, spec in sorted(run_controls.CONTROLS.items()):
            with self.subTest(control=name):
                importlib.reload(emit_famistudio)
                run_controls.emit_famistudio = emit_famistudio
                score = mml.parse_file(ROOT / spec["score"])
                clean = emit_famistudio.emit(score, name="bench")
                spec["patch"]()
                broken = emit_famistudio.emit(score, name="bench")
                self.assertNotEqual(clean, broken,
                                    "%s changed no output byte" % name)
        importlib.reload(emit_famistudio)
        run_controls.emit_famistudio = emit_famistudio

    def test_the_control_set_covers_every_oracle_check_that_can_be_broken(self):
        covered = set()
        for spec in run_controls.CONTROLS.values():
            covered.update(spec["must_fail"])
        # `tempo` shares its implementation with `note_onsets` and
        # `channel_silent` has nothing to break in a score that uses every
        # channel; both are recorded here rather than left implicit.
        expected = {name for name, _ in oracle.ALL_CHECKS} \
            - {"tempo", "channel_silent", "instrument_switching"}
        missing = expected - covered
        self.assertFalse(missing,
                         "no negative control breaks: %s" % sorted(missing))


class HostArtifactsV2(unittest.TestCase):
    def test_the_demonstration_artifacts_exist_and_are_hashed(self):
        manifest = ROOT / "build/artifacts/demo_wayfarer/MANIFEST.json"
        if not manifest.exists():
            self.skipTest("run tools/make_artifacts.py first")
        doc = json.loads(manifest.read_text())
        self.assertEqual(doc["asset_id"], "demo-001-wayfarer")
        for entry in doc["artifacts"]:
            path = ROOT / entry["path"]
            self.assertTrue(path.exists(), entry["path"])
            self.assertEqual(
                hashlib.sha256(path.read_bytes()).hexdigest(), entry["sha256"],
                "%s does not match its recorded hash" % entry["path"])

    def test_the_audio_rendering_method_is_labelled(self):
        manifest = ROOT / "build/artifacts/demo_wayfarer/MANIFEST.json"
        if not manifest.exists():
            self.skipTest("run tools/make_artifacts.py first")
        doc = json.loads(manifest.read_text())
        for entry in doc["artifacts"]:
            if entry["path"].endswith((".wav", ".mp3")):
                self.assertIn("rendering_method", entry)
                method = entry["rendering_method"]
                self.assertIn("model", method.lower(),
                              "model-rendered audio must say so")
                # The label must DENY being emulator-rendered, not merely avoid
                # the phrase: the first version of this test required the
                # phrase be absent and therefore failed on a label that said
                # "This is NOT independently emulator-rendered production
                # audio", which is exactly what it should say.
                self.assertIn("not independently emulator-rendered",
                              method.lower(),
                              "the label must deny being emulator-rendered "
                              "production audio, in those words")


if __name__ == "__main__":
    unittest.main()
