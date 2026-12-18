#!/usr/bin/env python3
"""HMP-5 regression tests: playback, caching, provenance and isolation.

The cache tests are the ones that matter most. A playback cache that replays
audio from before an edit is worse than having no cache at all: the Executive
would audition a composition that no longer exists and approve it. So each
input the rendered audio depends on has a control that changes it and asserts
the cache notices.

Class names beginning `Host` need no assembler and no emulator; those that do
skip themselves when the dependency is absent, and say which.
"""
import hashlib
import json
import pathlib
import shutil
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from nmt import ir, mml, playback, produce                      # noqa: E402

SOURCE = "music/demo_village.nmt"
LIBRARY = "instruments/pulse.nmtinst"

HAVE_TOOLCHAIN = all(
    pathlib.Path(produce.default_tool(t)).exists() or shutil.which(t)
    for t in ("ca65", "ld65"))
HAVE_EMULATOR = playback.EmulatorBackend.find_library() is not None


class _Restores(unittest.TestCase):
    """Restores any file it perturbs, even when an assertion fails."""

    def perturb(self, relative, replace, with_):
        path = ROOT / relative
        original = path.read_text()
        self.assertIn(replace, original, "fixture text not found in %s"
                      % relative)
        self.addCleanup(path.write_text, original)
        path.write_text(original.replace(replace, with_, 1))
        return path


# ------------------------------------------------------------ provenance
class HostProvenance(unittest.TestCase):
    def test_the_ladder_is_ordered_and_complete(self):
        self.assertEqual(playback.PROVENANCE_ORDER,
                         ("MODEL-RENDERED", "RUNTIME-TRACE",
                          "EMULATOR-RENDERED", "CROSS-VERIFIED",
                          "HARDWARE-VERIFIED"))

    def test_a_backend_cannot_raise_its_own_classification(self):
        """Provenance is set where the audio is made, from the backend's own
        constant, so no caller can promote it by passing an argument."""
        self.assertEqual(playback.ModelBackend.provenance,
                         playback.MODEL_RENDERED)
        self.assertEqual(playback.EmulatorBackend.provenance,
                         playback.EMULATOR_RENDERED)
        source = (ROOT / "nmt/playback.py").read_text()
        self.assertNotIn("HARDWARE_VERIFIED =", source.split("\n", 60)[0])
        # Nothing in the module may assert hardware verification at all.
        self.assertNotIn('provenance = HARDWARE_VERIFIED', source)

    def test_an_absent_backend_is_reported_not_silently_downgraded(self):
        state = playback.available_backends()
        self.assertIn("emulator", state)
        self.assertEqual(state["model"]["provenance"],
                         playback.MODEL_RENDERED)
        if not state["emulator"]["available"]:
            self.assertTrue(state["emulator"]["why_not"],
                            "an unavailable backend must say why")


# ---------------------------------------------------------------- caching
class HostCacheKey(_Restores):
    """Every input the audio depends on must be in the key."""

    def key(self):
        return produce.cache_key(ROOT / SOURCE)[0]

    def test_the_key_is_stable_when_nothing_changes(self):
        self.assertEqual(self.key(), self.key())

    def test_editing_the_composition_changes_the_key(self):
        before = self.key()
        self.perturb(SOURCE, "\n", "\n\n", )
        self.assertNotEqual(before, self.key())

    def test_editing_an_INSTRUMENT_LIBRARY_changes_the_key(self):
        """The mistake available here: keying on the .nmt alone. Editing an
        envelope changes what is heard and leaves the .nmt untouched."""
        before = self.key()
        self.perturb(LIBRARY,
                     "volume       = 15 15 14 13 12 12 10 7 4 1 0",
                     "volume       = 15 15 14 13 12 12 10 7 4 2 0")
        self.assertNotEqual(before, self.key(),
                            "an instrument edit did not invalidate the cache")

    def test_the_dependency_list_names_the_library(self):
        _key, inputs = produce.cache_key(ROOT / SOURCE)
        joined = " ".join(inputs["dependencies"])
        self.assertIn("demo_village.nmt", joined)
        self.assertIn("instruments", joined)

    def test_the_toolchain_is_in_the_key(self):
        """cc65 is not on PATH in this project. Looking only there reported
        both tools as unavailable and dropped them out of the key, so a
        toolchain change would not have invalidated."""
        _key, inputs = produce.cache_key(ROOT / SOURCE)
        if HAVE_TOOLCHAIN:
            self.assertNotEqual(inputs["toolchain"]["ca65"], "unavailable")
            self.assertNotEqual(inputs["toolchain"]["ld65"], "unavailable")

    def test_a_missing_composition_is_reported_clearly(self):
        with self.assertRaises(produce.ProduceError) as caught:
            produce.cache_key(ROOT / "music/does_not_exist.nmt")
        self.assertIn("no such composition", str(caught.exception))

    def test_an_invalid_source_is_reported_with_its_location(self):
        self.perturb(SOURCE, "#IMPORT", "#IMPROT")
        with self.assertRaises(produce.ProduceError) as caught:
            produce.cache_key(ROOT / SOURCE)
        self.assertIn("demo_village.nmt", str(caught.exception))

    def test_a_missing_instrument_library_names_what_was_tried(self):
        self.perturb(SOURCE, "#IMPORT instruments",
                     "#IMPORT instruments_that_do_not_exist")
        with self.assertRaises(produce.ProduceError) as caught:
            produce.cache_key(ROOT / SOURCE)
        message = str(caught.exception)
        self.assertIn("no such instrument library", message)
        self.assertIn("Tried:", message)


class HostAuditionIsNotTheProductionGate(unittest.TestCase):
    def test_the_pipeline_never_consults_the_cpu_budget(self):
        """An over-budget composition must stay auditionable: a composer needs
        to hear what is too expensive in order to fix it. Auditioning must not
        become a route around the gate either, so the gate stays where it is
        and this module simply does not import it."""
        import ast
        tree = ast.parse((ROOT / "nmt/produce.py").read_text())
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(a.name for a in node.names)
            elif isinstance(node, ast.ImportFrom):
                imported.add(node.module or "")
                imported.update(a.name for a in node.names)
        # The docstring explains the separation, so a text search would match
        # the explanation. What matters is that the module does not IMPORT the
        # gate and therefore cannot consult it.
        self.assertNotIn("cpu_budget", imported)
        for name in imported:
            self.assertNotIn("budget", name, name)


# --------------------------------------------------------- build and render
@unittest.skipUnless(HAVE_TOOLCHAIN, "ca65/ld65 not available")
class BuildCache(_Restores):
    def test_a_second_build_is_served_from_cache(self):
        produce.build_nsf(ROOT / SOURCE)
        _nsf, info = produce.build_nsf(ROOT / SOURCE)
        self.assertTrue(info["cached"])

    def test_an_instrument_edit_forces_a_rebuild(self):
        nsf, _info = produce.build_nsf(ROOT / SOURCE)
        self.perturb(LIBRARY,
                     "volume       = 15 15 14 13 12 12 10 7 4 1 0",
                     "volume       = 15 15 14 13 12 12 10 7 4 2 0")
        rebuilt, info = produce.build_nsf(ROOT / SOURCE)
        self.assertFalse(info["cached"],
                         "stale audio would have been served")
        self.assertNotEqual(rebuilt.parent, nsf.parent,
                            "the rebuild must not overwrite the old artifact")

    def test_force_rebuilds_even_when_valid(self):
        produce.build_nsf(ROOT / SOURCE)
        _nsf, info = produce.build_nsf(ROOT / SOURCE, force=True)
        self.assertFalse(info["cached"])


@unittest.skipUnless(HAVE_TOOLCHAIN and HAVE_EMULATOR,
                     "needs ca65/ld65 and the built emulator backend")
class EmulatorRendering(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.score = mml.parse_file(ROOT / SOURCE)

    def test_a_render_is_emulator_rendered_and_the_right_length(self):
        render, _info = produce.render(ROOT / SOURCE)
        self.assertEqual(render.provenance, playback.EMULATOR_RENDERED)
        expected = self.score.length_frames / playback.NTSC_FPS
        self.assertAlmostEqual(render.seconds, expected, places=2)
        self.assertGreater(render.peak(), 0, "silence is not a render")

    def test_more_loops_last_proportionally_longer(self):
        one, _ = produce.render(ROOT / SOURCE, loops=1)
        two, _ = produce.render(ROOT / SOURCE, loops=2)
        self.assertAlmostEqual(two.seconds, one.seconds * 2, places=1)

    def test_soloing_a_channel_silences_the_others(self):
        for channel in ("pulse1", "pulse2", "triangle", "noise"):
            with self.subTest(channel=channel):
                mute = [c for c in playback.CHANNELS if c != channel]
                render, _ = produce.render(ROOT / SOURCE, mute=mute)
                self.assertGreater(render.peak(), 0,
                                   "%s alone produced silence" % channel)

    def test_muting_everything_is_silent(self):
        """The isolation control: if muting does nothing, every other
        isolation result is meaningless."""
        render, _ = produce.render(ROOT / SOURCE,
                                   mute=list(playback.CHANNELS))
        self.assertEqual(render.peak(), 0)

    def test_the_dmc_channel_is_silent(self):
        """DPCM is disabled under the qualified configuration."""
        render, _ = produce.render(
            ROOT / SOURCE,
            mute=[c for c in playback.CHANNELS if c != "dmc"])
        self.assertEqual(render.peak(), 0, "DMC produced audio")

    def test_an_unknown_channel_is_refused_by_name(self):
        with self.assertRaises(playback.PlaybackError) as caught:
            produce.render(ROOT / SOURCE, mute=["pulse3"])
        self.assertIn("pulse3", str(caught.exception))

    def test_a_fade_is_recorded_as_an_export_feature(self):
        render, _ = produce.render(ROOT / SOURCE, fade_msec=1000)
        self.assertTrue(any("fade" in n for n in render.notes))
        self.assertTrue(any("composition is unchanged" in n
                            for n in render.notes))


if __name__ == "__main__":
    unittest.main(verbosity=2)
