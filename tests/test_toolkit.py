#!/usr/bin/env python3
"""HMP-0 toolkit test suite.

Test classes follow the host project's convention, because the class of claim a
test makes is load bearing and a reader of the output needs to know which kind
they are looking at:

    Host*       the host-side tools are correct, or an artifact is well formed
    Emulated*   the ROM behaves correctly under the verification emulator

There is deliberately no third class here: nothing in this repository has been
run under an independent emulator or on hardware, so no test may imply it.

Run with:  python3 -I tests/run_tests.py
"""
import hashlib
import pathlib
import subprocess
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from nmt import ir, mml, emit_famistudio, emit_nmtc, emit_fstext   # noqa: E402
import benchlib                                                    # noqa: E402
from nesemu import nes as nes_mod                                  # noqa: E402

CPU_HZ = 1789773.0
BENCH = ROOT / "build/bench"


def midi_hz(midi):
    return 440.0 * (2.0 ** ((midi - 69) / 12.0))


# ---------------------------------------------------------------- language
class HostCompositionLanguage(unittest.TestCase):
    def parse(self, text):
        return mml.parse_string(text, source="<test>")

    def test_a_bar_line_catches_music_that_does_not_add_up(self):
        with self.assertRaises(mml.MMLError) as cm:
            self.parse("#TIME 4/4\n#TICKS_PER_BEAT 48\nPULSE1:\n l8 c d e f |\n")
        self.assertIn("bar line", str(cm.exception))
        self.assertIn("4/4", str(cm.exception))

    def test_a_digit_after_a_note_is_a_length_and_the_error_says_so(self):
        # `c5` is a 1/5 note, not "C in octave 5", and that is the single most
        # likely mistake a human or an agent makes in MML.
        with self.assertRaises(mml.MMLError) as cm:
            self.parse("PULSE1:\n c5\n")
        self.assertIn("octave", str(cm.exception))

    def test_a_pattern_name_beginning_with_a_note_letter_resolves(self):
        score = self.parse(
            "#TICKS_PER_BEAT 48\n"
            "@pattern bassline\n o2 l4 c g c g\nend\n"
            "TRIANGLE:\n bassline\n")
        # NMT-IR v2 keeps the pattern STRUCTURE, so the channel is a timeline
        # of items and the notes live in the phrase. `flatten()` is the one
        # derivation of the v1 view and the assertion through it is unchanged.
        self.assertEqual(
            len([e for e in score.flatten()["triangle"] if e.kind == "note"]),
            4)
        self.assertEqual([i.kind for i in score.channels["triangle"]],
                         ["call"])

    def test_a_pattern_may_not_be_named_so_it_parses_as_music(self):
        with self.assertRaises(mml.MMLError) as cm:
            self.parse("@pattern c\n r4\nend\nPULSE1:\n r4\n")
        self.assertIn("would also parse", str(cm.exception))

    def test_an_unknown_instrument_names_the_ones_that_exist(self):
        with self.assertRaises(mml.MMLError) as cm:
            self.parse("@instrument Lead\n volume = 8\nend\n"
                       "PULSE1:\n @Bass c4\n")
        self.assertIn("Lead", str(cm.exception))

    def test_an_unterminated_block_is_reported_at_its_opening_line(self):
        with self.assertRaises(mml.MMLError) as cm:
            self.parse("@instrument Lead\n volume = 8\n")
        self.assertIn("never closed", str(cm.exception))

    def test_a_repeat_block_repeats(self):
        once = self.parse("#TICKS_PER_BEAT 48\nPULSE1:\n l4 c d e f\n")
        twice = self.parse("#TICKS_PER_BEAT 48\nPULSE1:\n l4 [c d e f]*2\n")
        self.assertEqual(len(twice.flatten()["pulse1"]),
                         2 * len(once.flatten()["pulse1"]))
        self.assertEqual(twice.length_frames, 2 * once.length_frames)
        # And the repeat became a CALL rather than a copy, which is the whole
        # point of NMT-IR v2.
        calls = [i for i in twice.channels["pulse1"] if i.kind == "call"]
        self.assertTrue(calls)
        self.assertEqual(sum(i.repeat for i in calls), 2)

    def test_a_tie_joins_the_same_pitch_and_refuses_a_different_one(self):
        score = self.parse("#TICKS_PER_BEAT 48\nPULSE1:\n c4&c4\n")
        notes = score.flatten()["pulse1"]
        self.assertEqual(len(notes), 1)
        self.assertEqual(notes[0].duration, 2 * 30)   # two quarters at 120 BPM
        with self.assertRaises(mml.MMLError) as cm:
            self.parse("#TICKS_PER_BEAT 48\nPULSE1:\n c4&d4\n")
        self.assertIn("SAME pitch", str(cm.exception))

    def test_tempo_is_a_property_of_the_score_not_of_a_channel(self):
        with self.assertRaises(mml.MMLError) as cm:
            self.parse("#TICKS_PER_BEAT 48\n"
                       "PULSE1:\n t100 c4\n"
                       "PULSE2:\n t150 c4\n")
        self.assertIn("different tempos", str(cm.exception))

    def test_middle_c_is_midi_sixty(self):
        score = self.parse("PULSE1:\n o4 c4\n")
        self.assertEqual(score.flatten()["pulse1"][0].note, 60)

    def test_a_noise_pitch_outside_the_four_bit_register_is_refused(self):
        with self.assertRaises(mml.MMLError) as cm:
            self.parse("NOISE:\n n16\n")
        self.assertIn("0..15", str(cm.exception))


# ---------------------------------------------------------------------- IR
class HostCanonicalRepresentation(unittest.TestCase):
    def test_the_ir_round_trips_through_json(self):
        score = mml.parse_file(ROOT / "music/bench2_envelopes.nmt")
        again = ir.Score.from_json(score.to_json())
        self.assertEqual(again.to_json(), score.to_json())

    def test_a_foreign_ir_version_is_refused_rather_than_guessed(self):
        with self.assertRaises(ir.IRError):
            ir.Score.from_json('{"nmt_ir_version": 999}')

    def test_the_frame_clock_does_not_accumulate_rounding_error(self):
        # Converting each duration independently and rounding each one drifts;
        # converting the absolute position does not. At 120 BPM a beat is
        # 30.0494 frames, so after 64 beats a per-duration conversion would be
        # three frames early.
        clock = ir.FrameClock(48, 120.0)
        for beat in range(1, 65):
            exact = beat * 60.0 / 120.0 * ir.NTSC_FRAME_HZ
            self.assertLessEqual(abs(clock.frame(beat * 48) - exact), 0.5 + 1e-9)

    def test_an_envelope_value_outside_the_hardware_range_is_refused(self):
        inst = ir.Instrument(name="x", volume=ir.Envelope(values=[16]))
        with self.assertRaises(ir.IRError):
            inst.validate()


# -------------------------------------------------------- FamiStudio target
class HostFamiStudioEmitter(unittest.TestCase):
    def test_the_recomputed_note_table_matches_the_vendored_one(self):
        """The whole index-to-pitch mapping rests on this agreeing."""
        base = ROOT / "third_party/famistudio/NoteTables"
        lsb = (base / "famistudio_note_table_lsb.bin").read_bytes()
        msb = (base / "famistudio_note_table_msb.bin").read_bytes()
        self.assertEqual(len(lsb), 97)
        for i in range(1, 97):
            with self.subTest(index=i):
                self.assertEqual(lsb[i] | (msb[i] << 8),
                                 emit_famistudio._famistudio_period(i))

    def test_a_single_value_envelope_gets_a_long_repeat(self):
        env = ir.Envelope(values=[2])
        self.assertEqual(emit_famistudio.encode_envelope(env),
                         [0xC2, 0x7F, 0x00, 0x00])

    def test_an_envelope_value_is_offset_by_one_hundred_and_ninety_two(self):
        env = ir.Envelope(values=[15, 14, 13], loop=2)
        data = emit_famistudio.encode_envelope(env)
        self.assertEqual(data[0:3], [0xCF, 0xCE, 0xCD])
        self.assertEqual(data[-2], 0x00)        # loop marker
        self.assertEqual(data[-1], 2)           # loop target index

    def test_a_repeated_value_is_run_length_encoded(self):
        env = ir.Envelope(values=[8] * 10 + [4], loop=10)
        data = emit_famistudio.encode_envelope(env)
        self.assertIn(0xC8, data)
        self.assertIn(9, data)                  # nine further repeats
        self.assertLess(len(data), 11)

    def test_a_release_without_a_loop_is_refused_with_the_reason(self):
        env = ir.Envelope(values=[15, 10, 5], release=1)
        with self.assertRaises(emit_famistudio.EmitError) as cm:
            emit_famistudio.encode_envelope(env, lead_byte=0x00)
        self.assertIn("loop", str(cm.exception))

    def test_a_note_below_the_eleven_bit_timer_is_refused(self):
        score = mml.parse_string("PULSE1:\n o1 c4\n")
        with self.assertRaises(emit_famistudio.EmitError) as cm:
            emit_famistudio.emit(score)
        self.assertIn("eleven bits", str(cm.exception))

    def test_vibrato_reproduces_the_engines_own_table(self):
        env = emit_famistudio.vibrato_envelope(depth=4, speed=6)
        self.assertEqual(len(env.values),
                         emit_famistudio.VIBRATO_SPEED_LENGTH[6])
        self.assertEqual(env.values[0], 0)
        self.assertEqual(max(env.values),
                         emit_famistudio.VIBRATO_DEPTH[4] // 2)


# ------------------------------------------------------------ NMT-C target
class HostNmtcEmitter(unittest.TestCase):
    def test_the_period_table_is_generated_from_the_documented_formula(self):
        table = emit_nmtc.period_table()
        self.assertEqual(len(table), 96)
        # Index 46 is A4; 1789773 / (16 * (253 + 1)) = 440.4 Hz.
        self.assertEqual(table[46], 253)

    def test_an_unsupported_feature_is_refused_rather_than_dropped(self):
        score = mml.parse_string("#TICKS_PER_BEAT 48\nPULSE1:\n ~4,6 o4 c4\n")
        with self.assertRaises(emit_nmtc.EmitError) as cm:
            emit_nmtc.emit(score)
        self.assertIn("vibrato", str(cm.exception))

    def test_a_pitch_envelope_is_refused(self):
        score = mml.parse_string(
            "@instrument P\n volume = 8\n pitch = 0 1 2 | loop 0\nend\n"
            "PULSE1:\n @P o4 c4\n")
        with self.assertRaises(emit_nmtc.EmitError) as cm:
            emit_nmtc.emit(score)
        self.assertIn("pitch envelope", str(cm.exception))

    def test_the_benchmarks_nmtc_can_and_cannot_play_are_the_documented_ones(self):
        playable, refused = [], []
        for name in ("bench1_quartet", "bench2_envelopes", "bench3_patterns",
                     "bench4_vibrato", "bench6_stress"):
            score = mml.parse_file(ROOT / "music" / (name + ".nmt"))
            try:
                emit_nmtc.emit(score)
                playable.append(name)
            except emit_nmtc.EmitError:
                refused.append(name)
        self.assertEqual(playable, ["bench1_quartet", "bench3_patterns"])
        self.assertEqual(refused, ["bench2_envelopes", "bench4_vibrato",
                                   "bench6_stress"])


# -------------------------------------------------- FamiStudio text format
class HostFamiStudioTextExport(unittest.TestCase):
    """These assert the SHAPE of the output against the format's own reader.

    They are NOT evidence that FamiStudio accepts the file: running FamiStudio
    was not possible in the HMP-0 environment. See emit_fstext's docstring.
    """

    def setUp(self):
        self.score = mml.parse_file(ROOT / "music/bench1_quartet.nmt")
        self.text = emit_fstext.emit(self.score)

    def test_it_declares_famistudio_tempo_mode(self):
        self.assertIn('TempoMode="FamiStudio"', self.text.splitlines()[0])

    def test_every_channel_with_events_appears_with_its_internal_name(self):
        for internal in ("Square1", "Square2", "Triangle", "Noise"):
            self.assertIn('Channel Type="%s"' % internal, self.text)

    def test_every_pattern_declared_is_also_instanced(self):
        declared = {line.split('"')[1] for line in self.text.splitlines()
                    if line.strip().startswith("Pattern Name=")}
        instanced = {line.split('Pattern="')[1].split('"')[0]
                     for line in self.text.splitlines()
                     if "PatternInstance" in line}
        self.assertTrue(declared)
        self.assertEqual(declared, instanced)

    def test_middle_c_is_named_c4(self):
        self.assertEqual(emit_fstext.friendly_name(60), "C4")


# ----------------------------------------------------------- emulated ROMs
class EmulatedPlaybackPitch(unittest.TestCase):
    """The pitch a ROM actually programs into the APU is the pitch intended.

    This is the test that catches an octave error, and an octave error on the
    triangle is entirely plausible: one note table serves both channel kinds at
    a one-octave offset, so getting the shift wrong produces music that sounds
    like music.
    """

    def program(self, rom, frames=120):
        machine = nes_mod.NES(str(rom))
        machine.reset()
        machine.run_frames(frames)
        reg, seq = {}, {"pulse1": [], "pulse2": [], "triangle": []}
        for _, addr, value in machine.apu_writes:
            if addr in (0x4002, 0x4003, 0x4006, 0x4007, 0x400A, 0x400B):
                reg[addr] = value
            if addr == 0x4003:
                seq["pulse1"].append(reg.get(0x4002, 0) | ((value & 7) << 8))
            elif addr == 0x4007:
                seq["pulse2"].append(reg.get(0x4006, 0) | ((value & 7) << 8))
            elif addr == 0x400B:
                seq["triangle"].append(reg.get(0x400A, 0) | ((value & 7) << 8))
        return seq

    def assert_pitch(self, period, midi, divisor, where):
        got = CPU_HZ / (divisor * (period + 1))
        want = midi_hz(midi)
        cents = 1200.0 * (got / want - 1.0) / 0.0005946
        self.assertLess(abs(got - want) / want, 0.01,
                        "%s: period %d is %.2f Hz, wanted MIDI %d = %.2f Hz "
                        "(%.0f cents out)" % (where, period, got, midi, want,
                                              cents))

    @unittest.skipUnless((BENCH / "fs-full-b1/fs-full-b1.nes").exists(),
                         "run tools/run_benchmarks.py first")
    def test_the_famistudio_build_programs_the_intended_pitches(self):
        seq = self.program(BENCH / "fs-full-b1/fs-full-b1.nes")
        self.assert_pitch(seq["pulse1"][0], 60, 16, "FamiStudio pulse 1")
        self.assert_pitch(seq["pulse2"][0], 52, 16, "FamiStudio pulse 2")
        self.assert_pitch(seq["triangle"][0], 36, 32, "FamiStudio triangle")

    @unittest.skipUnless((BENCH / "nmtc-b1/nmtc-b1.nes").exists(),
                         "run tools/run_benchmarks.py first")
    def test_the_nmtc_build_programs_the_intended_pitches(self):
        seq = self.program(BENCH / "nmtc-b1/nmtc-b1.nes")
        self.assert_pitch(seq["pulse1"][0], 60, 16, "NMT-C pulse 1")
        self.assert_pitch(seq["triangle"][0], 36, 32, "NMT-C triangle")

    @unittest.skipUnless((BENCH / "nmtc-b1/nmtc-b1.nes").exists(),
                         "run tools/run_benchmarks.py first")
    def test_the_two_engines_agree_on_the_first_note_of_the_same_score(self):
        a = self.program(BENCH / "fs-full-b1/fs-full-b1.nes")
        b = self.program(BENCH / "nmtc-b1/nmtc-b1.nes")
        self.assertEqual(a["pulse1"][0], b["pulse1"][0])
        self.assertEqual(a["triangle"][0], b["triangle"][0])


class EmulatedHardwareContract(unittest.TestCase):
    """Constraints the host engine imposes, checked on the benchmark ROMs."""

    ROMS = ("baseline", "fs-full-b1", "fs-min-b1", "fs-full-b6", "nmtc-b1")

    def each_rom(self):
        for name in self.ROMS:
            rom = BENCH / name / (name + ".nes")
            if rom.exists():
                yield name, rom

    def run_rom(self, rom, frames=240):
        machine = nes_mod.NES(str(rom))
        machine.reset()
        machine.run_frames(frames)
        return machine

    def test_no_rom_touches_the_forbidden_register_ranges(self):
        ran = 0
        for name, rom in self.each_rom():
            with self.subTest(rom=name):
                machine = self.run_rom(rom)
                self.assertEqual(machine.violations, [])
                ran += 1
        self.assertGreater(ran, 0, "no benchmark ROMs were present to check")

    def test_no_rom_enables_a_mapper_irq(self):
        for name, rom in self.each_rom():
            with self.subTest(rom=name):
                machine = self.run_rom(rom)
                self.assertEqual(machine.mapper.irq_enable_writes, 0)

    def test_no_rom_leaves_the_apu_frame_irq_enabled(self):
        for name, rom in self.each_rom():
            with self.subTest(rom=name):
                machine = self.run_rom(rom)
                frame_writes = [v for _, a, v in machine.apu_writes
                                if a == 0x4017]
                self.assertTrue(frame_writes, "nothing wrote $4017 at all")
                for value in frame_writes:
                    self.assertTrue(value & 0x40,
                                    "$4017 was written as $%02X, which ENABLES "
                                    "the frame IRQ" % value)

    def test_no_rom_writes_prg_ram(self):
        for name, rom in self.each_rom():
            with self.subTest(rom=name):
                machine = self.run_rom(rom)
                self.assertEqual(machine.prg_ram_writes, [])

    def test_no_rom_reads_ppudata_with_the_dmc_enabled(self):
        for name, rom in self.each_rom():
            with self.subTest(rom=name):
                machine = self.run_rom(rom)
                self.assertEqual(machine.ppudata_reads_with_dmc, [])


class EmulatedUpdateCost(unittest.TestCase):
    """The measured per-call cost, pinned so a regression is visible.

    The figures are the ones the HMP-0 report quotes. They are pinned as
    inequalities with a stated margin rather than as exact values, because an
    exact pin would fail on any harmless change and a reader who sees that
    once stops believing the line.
    """

    @unittest.skipUnless((BENCH / "baseline/baseline.nes").exists(),
                         "run tools/run_benchmarks.py first")
    def test_the_null_candidate_costs_only_its_return(self):
        segs, exports = benchlib.parse_map(BENCH / "baseline/baseline.map")
        prof, _ = benchlib.profile_rom(BENCH / "baseline/baseline.nes",
                                       exports["bench_audio_update"], 120)
        self.assertEqual(prof.worst, 6)
        self.assertEqual(prof.nmi_during_update, 0)

    @unittest.skipUnless((BENCH / "fs-full-b1/fs-full-b1.nes").exists(),
                         "run tools/run_benchmarks.py first")
    def test_no_measured_window_was_interrupted_by_an_nmi(self):
        """If one ever is, every cycle figure in the report is wrong."""
        for name in ("fs-full-b1", "fs-full-b6", "nmtc-b1"):
            rom = BENCH / name / (name + ".nes")
            if not rom.exists():
                continue
            with self.subTest(rom=name):
                _, exports = benchlib.parse_map(BENCH / name / (name + ".map"))
                prof, _ = benchlib.profile_rom(
                    rom, exports["bench_audio_update"], 300)
                self.assertEqual(prof.nmi_during_update, 0)

    @unittest.skipUnless((BENCH / "fs-full-b6/fs-full-b6.nes").exists(),
                         "run tools/run_benchmarks.py first")
    def test_the_stress_workloads_first_call_is_reported_separately(self):
        """Initialisation is measured and judged apart from steady playback.

        REPLACES HMP-0's `..._is_dearer_than_every_later_one`. That assertion
        was true at HMP-0 -- 4,033 against a steady worst of 3,817 -- and is no
        longer, because HMP-1 found the LOOP SEAM: the frame on which every
        channel takes its loop jump and then reads its first row costs more
        than initialisation does. The replacement coverage is stronger, not
        weaker: it pins that the first call is still dear enough to need the
        initialisation scheduling contract, and `tools/cpu_budget.py` reports
        and judges the two separately, which HMP-0 did not do at all.
        """
        _, exports = benchlib.parse_map(BENCH / "fs-full-b6/fs-full-b6.map")
        prof, _ = benchlib.profile_rom(BENCH / "fs-full-b6/fs-full-b6.nes",
                                       exports["bench_audio_update"], 600)
        steady = prof.samples[1:]
        median = sorted(steady)[len(steady) // 2]
        self.assertGreater(prof.samples[0], median,
                           "the first call establishes every envelope and must "
                           "cost more than a typical frame")
        self.assertGreater(max(steady), 3500,
                           "the stress benchmark is a deliberate worst case "
                           "and must exceed the hard limit, or it is not "
                           "serving as the over-budget control")


class HostArtifacts(unittest.TestCase):
    def test_the_benchmark_build_is_deterministic(self):
        """A second build of the same sources produces the same bytes."""
        rom = BENCH / "baseline/baseline.nes"
        if not rom.exists():
            self.skipTest("run tools/run_benchmarks.py first")
        first = hashlib.sha256(rom.read_bytes()).hexdigest()
        proc = subprocess.run(
            [sys.executable, "-I", "tools/build_bench.py", "--name",
             "baseline-recheck", "--source", "bench/src/header.s",
             "--source", "bench/src/harness.s",
             "--source", "bench/src/shim_baseline.s"],
            cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        second = hashlib.sha256(
            (BENCH / "baseline-recheck/baseline-recheck.nes").read_bytes()
        ).hexdigest()
        self.assertEqual(first, second)

    def test_no_benchmark_material_uses_a_commercial_soundtrack(self):
        """HMP-0 section 12: original diagnostic music only.

        The upstream FamiStudio demo carries transcriptions of three commercial
        NES soundtracks. None is vendored and none may be used as material, so
        the check is scoped to the places material could actually come from --
        the scores, the generated data, the benchmark sources and the host
        tools. `third_party/famistudio/VENDORED.md` NAMES them, in the section
        recording that they were deliberately not taken, and a check that
        failed on that would be punishing the documentation for being explicit.
        """
        forbidden = ("silius", "shatterhand", "silver_surfer", "silver surfer")
        roots = ("music", "bench", "nmt", "tools", "build/gen")
        checked = 0
        for root in roots:
            for path in sorted((ROOT / root).rglob("*")):
                if not path.is_file() or "__pycache__" in path.as_posix():
                    continue
                if path.suffix.lower() not in (".py", ".s", ".inc", ".asm",
                                               ".cfg", ".json", ".nmt", ".sh"):
                    continue
                checked += 1
                text = path.read_text(errors="ignore").lower()
                for word in forbidden:
                    self.assertNotIn(
                        word, text,
                        "%s uses %r" % (path.relative_to(ROOT), word))
        self.assertGreater(checked, 20, "the scan found almost nothing to "
                                        "check, so it is not discriminating")

    def test_the_upstream_demo_songs_were_not_vendored(self):
        """The three commercial transcriptions live in `SoundEngine/DemoSource`
        upstream. Vendoring that directory is the way they would arrive."""
        self.assertFalse((ROOT / "third_party/famistudio/DemoSource").exists())
        for path in (ROOT / "third_party").rglob("*"):
            self.assertNotIn("song_", path.name,
                             "%s looks like an upstream demo song"
                             % path.relative_to(ROOT))

    def test_every_vendored_third_party_component_carries_its_licence(self):
        vendored = ROOT / "third_party"
        found = 0
        for child in sorted(vendored.iterdir()):
            if not child.is_dir():
                continue
            found += 1
            with self.subTest(component=child.name):
                # Upstream projects do not agree on the filename: the
                # FamiStudio engine ships LICENSE, Game Music Emu ships
                # license.txt. Either satisfies the obligation; neither being
                # present does not.
                names = ("LICENSE", "LICENSE.txt", "license.txt", "COPYING",
                         "COPYING.LESSER")
                self.assertTrue(any((child / n).exists() for n in names),
                                "%s carries no licence notice (looked for %s)"
                                % (child.name, ", ".join(names)))
                self.assertTrue((child / "VENDORED.md").exists(),
                                "%s has no VENDORED.md recording its upstream "
                                "revision" % child.name)
        self.assertGreater(found, 0)

    def test_the_vendored_famistudio_engine_is_unmodified(self):
        """It is configured from outside, so it must never need editing."""
        digest = hashlib.sha256(
            (ROOT / "third_party/famistudio/famistudio_ca65.s").read_bytes()
        ).hexdigest()
        self.assertEqual(
            digest,
            "e126a8f32b6c879d6ce29b39bcedf2b23c5e03419aec80357f3497739dbd71fe")


if __name__ == "__main__":
    unittest.main()
