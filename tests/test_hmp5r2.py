#!/usr/bin/env python3
"""HMP-5-R2 regression tests: instrument initialization and silent channels.

THE DEFECT THESE EXIST FOR. A channel's instrument select was emitted by
exactly one narrow path -- a hoist that fired only when the loop point was
frame 0, the channel used one instrument, and that instrument was selected at
frame 0. Every other placement was dropped silently, because a channel-level
`@instrument` compiles to an events item of ZERO FRAMES and the encoder's
`for f in range(frames)` never ran for it. A channel that never selects an
instrument plays nothing, so a composition that compiled, validated and
rendered to a WAV of the right length was silent on one channel or on all four.

SC-01 to SC-14 are the mandatory coverage. Each is named for the condition it
holds, and each one that can be made to FAIL by reverting the correction has
been checked against the pre-correction compiler at 9c5507d: SC-02, SC-03,
SC-04, SC-05, SC-06 and SC-07 all emitted no select, or the wrong one, before
the correction and all emit the right one after it. SC-01, SC-11, SC-12 and
SC-13 are byte-identical across the correction ON PURPOSE -- they are the
cases the hoist already covered, and their job is to prove the correction did
not disturb them.

Class names beginning `Data` need neither assembler nor emulator. `Runtime`
classes exercise ACTUAL PLAYBACK and skip themselves, saying which dependency
is missing, when they cannot.
"""
import dataclasses
import pathlib
import re
import shutil
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from nmt import audibility, emit_famistudio, mml, playback, produce  # noqa: E402

FIXTURES = ROOT / "tests/fixtures/hmp5r2"

HAVE_TOOLCHAIN = all(
    pathlib.Path(produce.default_tool(t)).exists() or shutil.which(t)
    for t in ("ca65", "ld65"))
HAVE_EMULATOR = playback.EmulatorBackend.find_library() is not None

# The audibility gate renders at a reduced rate and strides its samples; the
# tests use the same reading the gate uses so that a test cannot pass on a
# measurement the gate would not make.
RATE = 11025
LOOPS = 2


def score_of(name):
    return mml.parse_file(FIXTURES / (name + ".nmt"))


def selects(text, chan, prefix="fsd", song=0):
    """Every instrument select in one channel's own stream, with its label.

    A select is `$80 | index << 1`: bit 7 set, bit 0 CLEAR. Bit 0 set is an
    empty-run count, and the two are distinguished here exactly as the engine
    distinguishes them.
    """
    head = "%s_song%d_%s" % (prefix, song, chan)
    lines = text.splitlines()
    start = next((i for i, l in enumerate(lines)
                  if l.strip() == head + ":"), None)
    if start is None:
        return None
    out, label = [], head
    for line in lines[start + 1:]:
        s = line.strip()
        if s.endswith(":") and not s.startswith(";"):
            if not s[:-1].startswith(head):
                break
            label = s[:-1]
            continue
        m = re.match(r"\.byte\s+(.*)$", s)
        if not m:
            continue
        for tok in m.group(1).split(","):
            tok = tok.strip()
            if tok.startswith("$"):
                v = int(tok[1:], 16)
                if v & 0x80 and not (v & 0x01):
                    out.append((label, (v & 0x7F) >> 1))
    return out


def named_selects(score, text, chan):
    names = [i.name for i in score.instruments]
    return [(lbl, names[i] if i < len(names) else "?%d" % i)
            for lbl, i in (selects(text, chan) or [])]


class DataInstrumentSelection(unittest.TestCase):
    """SC-01 to SC-07: what the COMPILED DATA contains."""

    def emit(self, name):
        score = score_of(name)
        return score, emit_famistudio.emit(score)

    def test_sc01_single_instrument_loop_at_frame_zero(self):
        """SC-01. The shape the hoist was written for, which must not move."""
        score, text = self.emit("sc01_single_zero_loop")
        got = named_selects(score, text, "pulse1")
        self.assertEqual(got, [("fsd_song0_pulse1", "lead.flute")],
                         "the single select must still sit BEFORE the loop "
                         "label, which is the optimisation the hoist exists "
                         "for: looping back must not re-select")

    def test_sc02_single_instrument_non_zero_loop_point(self):
        """SC-02. MUS-001-01's first revision: total silence on four channels.

        A play-once introduction puts the loop past frame 0, so the hoist
        cannot fire. Every channel must still select.
        """
        score, text = self.emit("sc02_single_nonzero_loop")
        self.assertIsNotNone(score.loop_frame)
        self.assertGreater(score.loop_frame, 0, "the fixture must loop late")
        for chan, want in (("pulse1", "lead.flute"),
                           ("pulse2", "harmony.warm"),
                           ("triangle", "bass.sustained"),
                           ("noise", "perc.tick")):
            got = named_selects(score, text, chan)
            self.assertTrue(got, "%s emitted NO instrument select; a channel "
                                 "that never selects plays nothing" % chan)
            self.assertEqual(got[0][1], want)

    def test_sc03_several_instruments_library_style(self):
        """SC-03. Declaration style A: names from the imported library."""
        score, text = self.emit("sc03_multi_library")
        got = [name for _lbl, name in named_selects(score, text, "pulse2")]
        self.assertEqual(got, ["harmony.warm", "pad.strings"],
                         "both channel-level selections must survive, in "
                         "order; before the correction both were dropped")

    def test_sc04_several_instruments_local_style(self):
        """SC-04. Declaration style B: `@instrument ... end` in the file."""
        score, text = self.emit("sc04_multi_local")
        got = [name for _lbl, name in named_selects(score, text, "pulse2")]
        self.assertEqual(got, ["local_a", "local_b"],
                         "the select path must not depend on where the "
                         "instrument was defined")

    def test_sc05_selection_immediately_preceding_a_phrase(self):
        """SC-05. A zero-frame selection whose next item is a reference.

        The channel rests first, so the selection is not at frame 0 and the
        hoist cannot stand in for it. The select must land at its own position
        -- after the rest, before the reference -- or the phrase plays on a
        channel that has selected nothing.
        """
        score, text = self.emit("sc05_select_before_phrase")
        got = named_selects(score, text, "pulse2")
        self.assertEqual([n for _l, n in got], ["pad.strings"],
                         "the selection must survive even though it is not "
                         "at frame 0, so the hoist cannot stand in for it")
        index = score.instrument_index("pad.strings")
        want = "$%02X, $%02X" % (0x80 | (index << 1),
                                 emit_famistudio.OP_SET_REFERENCE)
        self.assertIn(want, text,
                      "the select must be the byte immediately before the "
                      "set-reference opcode, so the engine applies it and "
                      "reads straight on into the phrase in the same update")

    def test_sc06_instrument_change_immediately_preceding_a_phrase(self):
        """SC-06. MUS-001-03's shape: a change between two references."""
        score, text = self.emit("sc06_change_before_phrase")
        got = [name for _lbl, name in named_selects(score, text, "pulse2")]
        self.assertEqual(got, ["harmony.warm", "pad.strings"])

    def test_sc07_non_zero_loop_point_with_instrument_changes(self):
        """SC-07. The instrument must be RESTORED at the loop label.

        The instrument in effect at the loop frame is selected before the loop
        point and the channel changes instrument after it, so on a loop return
        the engine holds the last instrument of the pass and not the one the
        score has in effect there. Without an explicit restoration every pass
        after the first plays the wrong voice -- which is audible, not silent,
        and so even harder to notice.
        """
        score, text = self.emit("sc07_nonzero_loop_changes")
        for chan, first, changed in (("pulse1", "lead.flute", "bell.chime"),
                                     ("pulse2", "harmony.warm",
                                      "pad.strings")):
            got = named_selects(score, text, chan)
            labels = dict()
            for lbl, name in got:
                labels.setdefault(lbl, []).append(name)
            head = "fsd_song0_%s" % chan
            loop = head + "_loop"
            self.assertEqual(labels.get(head), [first],
                             "%s must select before the loop label" % chan)
            self.assertEqual(labels.get(loop), [first, changed],
                             "%s must RE-select %r at the loop label, "
                             "because the stream ends holding %r"
                             % (chan, first, changed))

    def test_sc13_rests_and_unused_channels_are_untouched(self):
        """SC-13. Intentional silence must not provoke an emission."""
        score, text = self.emit("sc13_rests_and_unused")
        self.assertEqual(named_selects(score, text, "noise"), [],
                         "an unused channel must not acquire a select")
        self.assertEqual(
            [n for _l, n in named_selects(score, text, "pulse2")],
            ["harmony.warm"],
            "a channel that rests on purpose still selects exactly once")


class DataZeroFrameItems(unittest.TestCase):
    """The mechanism itself, independent of any one fixture."""

    def test_a_zero_frame_item_emits_its_state(self):
        score = score_of("sc03_multi_library")
        items = score.channels["pulse2"]
        zero = [i for i in items if i.kind == "events"
                and i.length_frames == 0]
        self.assertTrue(zero, "the fixture must contain a zero-frame item, "
                              "which is how a channel-level @instrument "
                              "compiles")
        emitter = emit_famistudio.FamiStudioEmitter(score)
        rows, stream = emitter._encode_events("pulse2", zero[0].events, 0)
        self.assertEqual(rows, 0, "a zero-frame item occupies no row, so a "
                                  "phrase reference's row count is unchanged")
        self.assertTrue(stream, "a zero-frame item must still emit its "
                                "state-setting bytes; emitting nothing is the "
                                "HMP-5-R2 defect")

    def test_an_event_on_the_item_boundary_is_not_dropped(self):
        """The zero-frame item is the degenerate case of this."""
        score = score_of("sc05_select_before_phrase")
        emitter = emit_famistudio.FamiStudioEmitter(score)
        flat = score.flatten()["pulse2"]
        sel = [e for e in flat if e.kind == "instrument"]
        self.assertTrue(sel)
        rest_item = score.channels["pulse2"][0]
        self.assertGreater(rest_item.length_frames, 0)
        _rows, stream = emitter._encode_events(
            "pulse2", rest_item.events, rest_item.length_frames)
        self.assertTrue(
            any(kind == "b" and (v & 0x80) and not (v & 0x01)
                for kind, v in stream if isinstance(v, int)),
            "an instrument event at frame == the item's length must be "
            "emitted at the end of the item's stream, which is the first "
            "thing the engine reads on the next item's opening frame")

    def test_a_phrase_cannot_carry_a_boundary_selection(self):
        """A reference's row counter expires before those bytes are read.

        Emitting them would be dead weight that LOOKS like a selection, so the
        compiler refuses and names the fix instead.
        """
        score = score_of("sc03_multi_library")
        emitter = emit_famistudio.FamiStudioEmitter(score)
        phrase = next(iter(score.phrases.values()))
        selection = next(e for e in score.flatten()["pulse2"]
                         if e.kind == "instrument")
        events = list(phrase.events) + [
            dataclasses.replace(selection, frame=phrase.length_frames)]
        with self.assertRaises(emit_famistudio.EmitError) as caught:
            emitter._encode_events(phrase.channel, events,
                                   phrase.length_frames,
                                   boundary_reachable=False)
        self.assertIn("Move the selection out of the pattern",
                      str(caught.exception))


class DataExistingRepertoire(unittest.TestCase):
    """SC-14: the correction must not change music that already worked."""

    # Every composition in the repertoire. The correction was measured to
    # leave all of them byte-identical; this asserts the property that makes
    # that true rather than the bytes themselves, which would make the test a
    # second copy of the compiler.
    def test_sc14_every_composition_still_compiles_and_selects(self):
        sources = sorted((ROOT / "music").glob("*.nmt"))
        self.assertGreaterEqual(len(sources), 12)
        for src in sources:
            with self.subTest(source=src.name):
                score = mml.parse_file(src)
                text = emit_famistudio.emit(score)
                for chan in audibility.CHANNELS:
                    exp = audibility.expect(score, chan)
                    if not exp.intended_audible:
                        continue
                    here = selects(text, chan) or []
                    inphrase = re.search(
                        r"fsd_phrase_\w+_%s:" % chan, text)
                    self.assertTrue(
                        here or inphrase,
                        "%s on %s has audible notes and the compiled data "
                        "contains no instrument select anywhere"
                        % (src.name, chan))


class DataAudibilityExpectation(unittest.TestCase):
    """The gate's score-side reading, which decides every exemption."""

    def test_an_unused_channel_is_exempt(self):
        exp = audibility.expect(score_of("sc11_pulses_audible"), "noise")
        self.assertFalse(exp.used)
        self.assertFalse(exp.intended_audible)
        self.assertIn("does not use", exp.exemption)

    def test_a_zero_volume_envelope_is_exempt(self):
        exp = audibility.expect(score_of("ctl_zero_volume"), "pulse2")
        self.assertFalse(exp.intended_audible)
        self.assertIn("zero throughout", exp.exemption)

    def test_a_rested_section_is_not_expected_to_sound(self):
        exp = audibility.expect(score_of("sc13_rests_and_unused"), "pulse2")
        self.assertTrue(exp.intended_audible)
        self.assertLess(sum(1 for b in exp.sounding if b), exp.blocks,
                        "the deliberately rested bars must not be expected "
                        "to sound, or the gate accuses the composition")

    def test_silence_is_reported_only_where_sound_is_expected(self):
        exp = audibility.expect(score_of("sc11_pulses_audible"), "pulse1")
        self.assertTrue(exp.intended_audible)
        quiet = [0.0] * (exp.blocks * audibility.BLOCK_FRAMES)
        findings = audibility.audit(exp, frame_levels=quiet)
        self.assertEqual([f.kind for f in findings], ["complete_silence"])
        loud = [0.3] * (exp.blocks * audibility.BLOCK_FRAMES)
        self.assertEqual(audibility.audit(exp, frame_levels=loud), [])

    def test_a_channel_that_disappears_after_the_loop_is_reported(self):
        """The shape a single-pass check cannot see at all.

        Asserted on synthetic levels so that the detector is known to be live
        rather than unreachable: the blockwise readings cannot fire here,
        because the score's own expectation ends before the second pass does.
        """
        score = score_of("sc07_nonzero_loop_changes")
        exp = audibility.expect(score, "pulse1")
        period = score.length_frames - score.loop_frame
        levels = [0.3] * score.length_frames + [0.0] * period
        findings = audibility.audit(exp, frame_levels=levels,
                                    loop_frame=score.loop_frame)
        self.assertEqual([f.kind for f in findings], ["lost_after_loop"])

    def test_the_render_is_long_enough_for_that_reading(self):
        """A detector that never has the samples it needs is not a detector."""
        score = score_of("sc07_nonzero_loop_changes")
        period = score.length_frames - score.loop_frame
        rendered = produce.loop_seconds(score, LOOPS) * 60.0988
        self.assertGreaterEqual(
            rendered, score.length_frames + period,
            "two rendered loops must cover the whole song plus a further "
            "pass, or the after-the-loop reading is unreachable")

    def test_a_channel_the_engine_never_drives_is_reported(self):
        exp = audibility.expect(score_of("sc11_pulses_audible"), "pulse1")
        silent_traffic = [(0, 0x4015, 0x0F), (1, 0x4000, 0x30)]
        findings = audibility.audit(
            exp, activity=audibility.apu_activity(silent_traffic, "pulse1"))
        self.assertEqual([f.kind for f in findings], ["never_driven"])

    def test_the_apu_reading_counts_triggers_and_level(self):
        traffic = [(0, 0x4015, 0x0F), (1, 0x4000, 0x3A), (1, 0x4003, 0x08),
                   (2, 0x4000, 0x30), (3, 0x4003, 0x08)]
        act = audibility.apu_activity(traffic, "pulse1")
        self.assertEqual(act["triggers"], 2)
        self.assertEqual(act["active"], [1])
        self.assertTrue(act["channel_enable_seen"])


class DataStudioExposure(unittest.TestCase):
    """The Executive must be able to see the answer, not just the gate."""

    def test_the_studio_reports_which_channels_should_be_audible(self):
        from nmt import studio
        q = studio.qualification("music/demo_village.nmt")
        self.assertEqual(sorted(q["expected_audible"]),
                         ["noise", "pulse1", "pulse2", "triangle"],
                         "the expectation is read from the loaded score, so "
                         "it is available whether or not a measurement is")

    def test_the_studio_never_decides_audibility_itself(self):
        """It carries the measurement's verdict or says there is none.

        The same rule HMP-5 WP G set for the CPU verdict: a studio that
        computes its own answer can show a pass nobody measured.
        """
        from nmt import studio
        q = studio.qualification("music/demo_village.nmt")
        if q["evidence_state"] != "CURRENT":
            self.assertIsNone(q["audibility"],
                              "with no current measurement there is no "
                              "audibility verdict to show")
        self.assertIsInstance(q["silent_channels"], list)

    def test_a_silent_channel_withholds_production_acceptance(self):
        """The wiring, asserted where the decision is actually made."""
        import cpu_budget
        self.assertIn("PERIODIC", cpu_budget.PRODUCTION_BOUNDS)
        source = pathlib.Path(cpu_budget.__file__).read_text()
        self.assertIn("and not silent", source,
                      "production_qualified must depend on the silent-channel "
                      "reading, or the gate is advisory")


class DataMusicalActivity(unittest.TestCase):
    """HMP-5-R2.1: the replacement for the removed attack-count check."""

    def test_the_activity_checks_are_the_oracle_s_own(self):
        """Not a new instrument. The oracle already asks the right question.

        `check_note_onsets` requires that SOMETHING in the APU changed within
        one frame of each note the score attacks -- period, volume, duty or the
        triangle's linear counter. That is re-articulation observed, rather
        than inferred from one register the engine deliberately avoids
        rewriting.
        """
        import oracle
        import verify_activity
        names = dict(oracle.ALL_CHECKS)
        for check in verify_activity.ACTIVITY_CHECKS:
            self.assertIn(check, names,
                          "the activity verification must be built from the "
                          "oracle's checks, which the negative controls "
                          "already prove discriminate")

    def test_the_whole_composition_is_traced_not_a_prefix(self):
        """These checks refuse to pass a note they could not observe.

        Pointed at a prefix they report "past the end of the trace" rather
        than verifying an opening and calling the arrangement checked, so the
        trace length must follow the composition.
        """
        import verify_activity
        self.assertIsNone(
            verify_activity.verify.__defaults__[0],
            "the default trace length must be the composition's own length, "
            "not a fixed window")

    def test_a_channel_with_no_instrument_programmes_volume_zero(self):
        """Why the retrigger check is the one that catches this defect.

        With no instrument selected the engine programmes volume 0, so the
        period still changes at every note and `note_onsets` PASSES on data
        whose channel is inaudible. `retrigger` compares the programmed volume
        against the instrument's own envelope and fails. Recorded because it
        is the reason the check set is a set.
        """
        import verify_activity
        self.assertIn("retrigger", verify_activity.ACTIVITY_CHECKS,
                      "note_onsets alone passes on a channel that has no "
                      "instrument: the period still changes at every note and "
                      "only the volume is wrong. Measured against the "
                      "pre-correction compiler, retrigger is the check that "
                      "failed -- see WP_C_REGRESSION.json")
        self.assertIn("note_onsets", verify_activity.ACTIVITY_CHECKS)


class DataQualificationTerminology(unittest.TestCase):
    """HMP-5-R2.1 closure: the gate must not understate what was qualified.

    The gate's closing banner said "FORMAT-VERIFIED only: the application has
    not been executed" for long after an external run had returned artifacts
    FamiStudio 4.5.5 itself produced. It was stale, it was printed at the end of
    every qualification run, and nobody noticed because it erred towards
    claiming LESS. A claim that is too weak is still a wrong claim.
    """

    def test_the_gate_banner_does_not_deny_the_external_run(self):
        banner = (ROOT / "Makefile").read_text()
        self.assertNotIn("has not been executed", banner,
                         "the banner must not assert the application was "
                         "never run: it was, externally, on 2026-12-18")
        self.assertIn("APPLICATION-VERIFIED", banner,
                      "the banner must say which claim is application level")
        self.assertIn("FORMAT-VERIFIED", banner,
                      "and which is format level")

    def test_the_banner_defers_to_the_matrix(self):
        """A banner is a summary; the matrix is the deliverable."""
        banner = (ROOT / "Makefile").read_text()
        self.assertIn("FAMISTUDIO_COMPATIBILITY.md", banner)

    def test_the_two_statuses_describe_different_things(self):
        """Format level is about the reader; application level is about the
        application having done it. Neither implies the other."""
        matrix = (ROOT / "docs/FAMISTUDIO_COMPATIBILITY.md").read_text()
        self.assertIn("no row in §1 does", matrix,
                      "per-feature rows must stay FORMAT-VERIFIED")
        self.assertIn("still never been run here", matrix,
                      "the environment limitation must stay stated")
        self.assertIn("run externally", matrix.replace("**", ""),
                      "and so must the external run that promoted the "
                      "direction rows")


@unittest.skipUnless(HAVE_TOOLCHAIN, "ca65/ld65 needed to build an NSF")
class RuntimeNsfContainer(unittest.TestCase):
    """HMP-AUDIO-002: the NSF image is correct; the backend is not."""

    FIXTURE = "defect_noise_leading_rest"

    def nsf_rom(self, name):
        import nsf_to_rom
        nsf, _info = produce.build_nsf(FIXTURES / (name + ".nmt"))
        out = ROOT / "build/hmp5r2/audio002" / (name + "_wrapped.nes")
        nsf_to_rom.build(nsf, out)
        return out

    def test_the_wrapper_runs_an_nsf_where_it_can_be_observed(self):
        """The instrument itself: an NSF image, executed and watched.

        Black-box differential testing against the audio backend reached its
        limit -- it advances the track, warns about nothing, and emits zero.
        So the image is run under a machine built to the NSF specification and
        its register traffic read directly.
        """
        import nesemu.nes as nes_mod
        rom = self.nsf_rom(self.FIXTURE)
        machine = nes_mod.NES(str(rom), ram_seed=0)
        machine.reset()
        machine.run_frames(120)
        writes = machine.apu_writes
        self.assertGreater(len(writes), 500,
                           "the wrapped NSF must actually run: no register "
                           "traffic means the wrapper, not the image, is what "
                           "failed")
        enables = {v for _c, a, v in writes if a == 0x4015}
        self.assertIn(0x0F, enables,
                      "the engine must enable the channels under the NSF "
                      "container exactly as it does on the cartridge")

    def test_the_failing_image_drives_the_pulses_correctly(self):
        """The finding, stated as an assertion.

        The defect silences every channel in the backend. Under a conformant
        machine the pulse channels are driven normally, which is what shows
        the silence cannot come from the image.
        """
        import nesemu.nes as nes_mod
        rom = self.nsf_rom(self.FIXTURE)
        machine = nes_mod.NES(str(rom), ram_seed=0)
        machine.reset()
        machine.run_frames(120)
        for reg, chan in ((0x4000, "pulse1"), (0x4004, "pulse2")):
            levels = {v & 0x0F for _c, a, v in machine.apu_writes if a == reg}
            self.assertTrue(
                levels - {0},
                "%s is never programmed above volume 0 under the NSF "
                "container, which would make the image itself the cause"
                % chan)

    @unittest.skipUnless(HAVE_EMULATOR, "libgme needed")
    def test_the_cartridge_plays_what_the_backend_will_not(self):
        """The production claim, and the limitation beside it.

        The cartridge ROM is the production artifact and plays this data. The
        audition backend renders it silent. If this test ever fails because
        the backend HAS played it, the backend was upgraded and
        docs/evidence/hmp5r2/HMP_AUDIO_002_ROOT_CAUSE.json plus the standing
        limitation should be retired -- that is a result worth being told
        about, not a breakage.
        """
        render, _info = produce.render(FIXTURES / (self.FIXTURE + ".nmt"),
                                       loops=1, rate=RATE)
        self.assertEqual(
            render.peak(), 0,
            "the audition backend now plays HMP-AUDIO-002's fixture. Check "
            "whether the vendored Game Music Emu changed, then retire the "
            "limitation if it did")


@unittest.skipUnless(HAVE_TOOLCHAIN and HAVE_EMULATOR,
                     "ca65/ld65 and libgme are needed for real playback")
class RuntimeAudibility(unittest.TestCase):
    """SC-08 to SC-12: ACTUAL PLAYBACK, one channel at a time.

    These render the real NSF through the emulator and read each channel in
    isolation, because that is the only reading that can answer "would a
    listener hear it" -- and the only one a working channel cannot cover for.
    """

    @classmethod
    def setUpClass(cls):
        cls.backend = playback.EmulatorBackend(rate=RATE)

    def levels(self, name, chan, loops=LOOPS):
        import verify_audibility
        mute = tuple(c for c in playback.CHANNELS if c != chan)
        render, _info = produce.render(FIXTURES / (name + ".nmt"),
                                       loops=loops, mute=mute, rate=RATE,
                                       backend=self.backend)
        return verify_audibility.frame_peaks(render.samples, render.rate,
                                             render.channels)

    def assertAudible(self, name, chan):
        score = score_of(name)
        exp = audibility.expect(score, chan)
        self.assertTrue(exp.intended_audible,
                        "the fixture must intend %s to sound" % chan)
        levels = self.levels(name, chan)
        findings = audibility.audit(exp, frame_levels=levels,
                                   loop_frame=score.loop_frame)
        self.assertEqual(
            [f.kind for f in findings], [],
            "%s on %s: %s (isolated peak %.4f)"
            % (name, chan, "; ".join(f.detail for f in findings),
               max(levels) if levels else 0.0))
        return levels

    def test_sc08_the_right_instrument_on_initial_playback(self):
        """SC-08. The first pass must sound, on every channel that should."""
        for chan in ("pulse1", "pulse2", "triangle", "noise"):
            with self.subTest(channel=chan):
                self.assertAudible("sc02_single_nonzero_loop", chan)

    def test_sc09_still_sounding_after_the_first_loop_return(self):
        """SC-09. Two passes are rendered; the second must sound too."""
        score = score_of("sc07_nonzero_loop_changes")
        for chan in ("pulse1", "pulse2"):
            with self.subTest(channel=chan):
                levels = self.assertAudible("sc07_nonzero_loop_changes", chan)
                period = score.length_frames - score.loop_frame
                second = levels[score.length_frames:
                                score.length_frames + period]
                self.assertTrue(second, "the render must cover a second pass")
                self.assertGreaterEqual(
                    max(second), audibility.SILENCE_FLOOR,
                    "%s fell silent after the loop seam" % chan)

    def test_sc10_still_sounding_across_repeated_returns(self):
        """SC-10. Three passes: a channel may not fade out over time."""
        score = score_of("sc03_multi_library")
        chan = "pulse2"
        levels = self.levels("sc03_multi_library", chan, loops=3)
        period = score.length_frames - (score.loop_frame or 0)
        passes = []
        for n in range(3):
            window = levels[n * period:(n + 1) * period]
            if window:
                passes.append(max(window))
        self.assertEqual(len(passes), 3, "three passes must be rendered")
        for n, peak in enumerate(passes):
            self.assertGreaterEqual(
                peak, audibility.SILENCE_FLOOR,
                "pass %d of %s is silent; the instrument state did not "
                "survive the loop" % (n + 1, chan))

    def test_sc11_both_pulse_channels_are_audible(self):
        for chan in ("pulse1", "pulse2"):
            with self.subTest(channel=chan):
                self.assertAudible("sc11_pulses_audible", chan)

    def test_sc12_triangle_and_noise_are_audible(self):
        for chan in ("triangle", "noise"):
            with self.subTest(channel=chan):
                self.assertAudible("sc12_triangle_noise_audible", chan)

    def test_sc13_intentional_silence_is_not_reported(self):
        """SC-13 at runtime: the gate must stay quiet about intended quiet."""
        score = score_of("sc13_rests_and_unused")
        findings, _exp = audibility.audit_score(
            score, levels={c: self.levels("sc13_rests_and_unused", c)
                           for c in ("pulse1", "pulse2", "triangle")})
        self.assertEqual([f.to_dict() for f in findings], [])

    def test_a_silenced_channel_is_detected(self):
        """The gate's own discrimination, and the argument for isolation.

        pulse2 is muted inside the emulator, so the DATA is untouched and the
        mix stays loud. A whole-song peak amplitude passes this; the gate must
        not.
        """
        src = FIXTURES / "sc11_pulses_audible.nmt"
        import verify_audibility
        mixed, _ = produce.render(src, loops=LOOPS, mute=("pulse2",),
                                  rate=RATE, backend=self.backend)
        self.assertGreater(mixed.peak(), 3000,
                           "the mix must still be loud with pulse2 silent, "
                           "which is why the gate cannot be a mix-level "
                           "measurement")
        solo, _ = produce.render(src, loops=LOOPS,
                                 mute=tuple(playback.CHANNELS), rate=RATE,
                                 backend=self.backend)
        exp = audibility.expect(score_of("sc11_pulses_audible"), "pulse2")
        findings = audibility.audit(exp, frame_levels=verify_audibility
                                   .frame_peaks(solo.samples, solo.rate,
                                                solo.channels))
        self.assertTrue(findings, "a silent channel must be reported")
        self.assertEqual(findings[0].kind, "complete_silence")


if __name__ == "__main__":
    unittest.main(verbosity=2)
