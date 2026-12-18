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
import re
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

    def test_an_instrument_edit_yields_a_different_artifact(self):
        """The property that actually prevents stale audio.

        An earlier version asserted that the second build was NOT served from
        cache, and that is the wrong property -- it failed in a full suite run
        for a correct reason. If the edited state had been built before (a
        control does exactly that), its artifact is already present and reusing
        it is right: the artifact for THAT EXACT INPUT is valid, whenever it
        was made.

        What must hold is that the two input states map to DIFFERENT
        artifacts, so neither can ever serve the other's audio. "Did it
        rebuild" is a question about history; "is the artifact bound to the
        input" is the question about staleness.
        """
        nsf, _info = produce.build_nsf(ROOT / SOURCE)
        self.perturb(LIBRARY,
                     "volume       = 15 15 14 13 12 12 10 7 4 1 0",
                     "volume       = 15 15 14 13 12 12 10 7 4 2 0")
        edited, _info = produce.build_nsf(ROOT / SOURCE)
        self.assertNotEqual(edited.parent, nsf.parent,
                            "both input states resolved to the same artifact, "
                            "so one would serve the other's audio")
        self.assertTrue(edited.exists() and nsf.exists(),
                        "both artifacts must remain, each bound to its input")

    def test_a_never_seen_state_is_actually_built(self):
        """The cache must not claim a hit for something it has never built."""
        marker = "; cache probe %s\n" % id(self)
        self.perturb(SOURCE, "#IMPORT", marker + "#IMPORT")
        _nsf, info = produce.build_nsf(ROOT / SOURCE)
        self.assertFalse(info["cached"],
                         "a state never built before was reported as cached")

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


# ------------------------------------------------------- audio fidelity
class HostFidelityMethod(unittest.TestCase):
    """The parts of the fidelity method that can be checked without rendering.

    These guard the two measurement rules that cost the most to find.
    """

    def setUp(self):
        sys.path.insert(0, str(ROOT / "tools"))
        import audio_features
        import verify_audio_fidelity
        self.af = audio_features
        self.vf = verify_audio_fidelity

    def test_duty_prediction_matches_the_pulse_series(self):
        """H2/H1 energy for duty d is (sin(2*pi*d)/2)^2 / sin(pi*d)^2."""
        self.assertAlmostEqual(self.vf.theoretical_h2_over_h1(2), 0.0,
                               places=6)
        self.assertAlmostEqual(self.vf.theoretical_h2_over_h1(1), 0.5,
                               places=6)
        self.assertAlmostEqual(self.vf.theoretical_h2_over_h1(0), 0.853,
                               places=2)
        # 25% and 75% are the same waveform inverted: identical magnitudes.
        self.assertAlmostEqual(self.vf.theoretical_h2_over_h1(1),
                               self.vf.theoretical_h2_over_h1(3), places=6)

    def test_duty_detection_on_synthetic_squares(self):
        """The instrument itself, against waveforms of known duty."""
        import math
        rate = 44100
        for duty, fraction in ((0, 0.125), (1, 0.25), (2, 0.5)):
            period = rate / 440.0
            buf = [12000 if (i % period) < period * fraction else -12000
                   for i in range(20000)]
            ratios = self.af.harmonic_ratios(buf, 0, 440.0, rate, count=2)
            predicted = self.vf.theoretical_h2_over_h1(duty)
            with self.subTest(duty=duty):
                self.assertAlmostEqual(ratios[1], predicted, places=2)

    def test_the_expansion_agrees_with_the_oracle_without_sharing_it(self):
        """Independence plus an equality test, rather than a shared helper.

        Two verifiers that share a model of the engine do not corroborate each
        other: if the model is wrong they agree and are both wrong. So the
        audio tool expands envelopes with its own code and this test asserts
        the two agree across the whole library -- a disagreement would be
        visible instead of cancelling out.
        """
        import oracle
        from nmt import instrument as inst_mod
        library = inst_mod.Library.load(ROOT / "instruments")
        checked = 0
        for key in library:
            inst = library.get(key)
            for field in ("volume", "duty"):
                env = getattr(inst, field)
                if env is None:
                    continue
                checked += 1
                with self.subTest(instrument=inst.name, envelope=field):
                    self.assertEqual(
                        self.vf.expand_envelope(env, 40),
                        oracle._expand_envelope(env, 40),
                        "%s's %s envelope expands differently" % (inst.name,
                                                                  field))
        self.assertGreater(checked, 20)

    def test_the_oracle_never_clamps_a_signed_envelope(self):
        """The impact assessment, kept as a test.

        oracle._expand_envelope clamps to 0..15, which is correct for volume
        and would be wrong for pitch and arpeggio. It is never applied to
        either: the oracle has _expand_envelope_raw for that case and uses
        env.values directly in its pitch and arpeggio checks. This asserts the
        clamping version is not reachable from a signed envelope.
        """
        import re
        source = (ROOT / "tools/oracle.py").read_text()
        calls = re.findall(r"_expand_envelope\((\w+(?:\.\w+)?)", source)
        for argument in calls:
            with self.subTest(argument=argument):
                self.assertNotIn("pitch", argument)
                self.assertNotIn("arpeggio", argument)

    def test_the_frame_offset_cannot_be_chosen_per_result(self):
        """A verifier must not shift measurements until they pass.

        The alignment is a property of the backend, frozen as a constant. A
        composition may MEASURE its own and report a disagreement, but it may
        not adopt one.
        """
        source = (ROOT / "tools/verify_audio_fidelity.py").read_text()
        self.assertEqual(self.vf.CALIBRATED_FRAME_OFFSET, 1)
        self.assertIn("NO CORRELATION-BASED FALLBACK", source)
        # The applied offset must only ever be the frozen constant.
        assignments = re.findall(r"self\.frame_offset = (.+)", source)
        for value in assignments:
            with self.subTest(assignment=value):
                self.assertIn("CALIBRATED_FRAME_OFFSET", value)

    def test_a_signed_envelope_is_not_clamped_to_zero(self):
        """oracle._expand_envelope clamps to 0..15, which is right for volume
        and wrong for pitch and arpeggio -- both go negative."""
        env = ir.Envelope(values=[0, -3, 0, 3], loop=0)
        at = self.vf.Fidelity._envelope_at
        self.assertEqual([at(env, n) for n in range(4)], [0, -3, 0, 3])

    def test_the_tool_declares_what_it_does_not_cover(self):
        report_scope = self.vf.Fidelity.run.__doc__ or ""
        source = (ROOT / "tools/verify_audio_fidelity.py").read_text()
        # Sound effects cannot be triggered from an NSF at all; the tool must
        # say so rather than imply coverage.
        self.assertIn("an NSF carries music only", source)
        self.assertIn("sfx_oracle", source)


# ------------------------------------------------------------ NMT Studio
class HostStudioExposure(unittest.TestCase):
    """The studio opens a listening socket, so the bind is a release gate."""

    def test_the_default_bind_is_loopback(self):
        from nmt import studio
        self.assertEqual(studio.DEFAULT_HOST, "127.0.0.1")

    def test_no_wildcard_bind_anywhere_in_the_toolkit(self):
        """Checked across the project, not just the studio: a wildcard bind
        introduced anywhere later would make this application reachable from
        other machines."""
        offenders = []
        for path in list((ROOT / "nmt").glob("*.py")) + \
                list((ROOT / "tools").glob("*.py")):
            text = path.read_text()
            for pattern in ("0.0.0.0", "[::]", 'host="0', "host='0"):
                if pattern in text:
                    offenders.append("%s: %s" % (path.name, pattern))
        self.assertEqual(offenders, [], "non-loopback bind: %s" % offenders)

    def test_a_composition_path_from_a_url_is_checked_by_membership(self):
        """A served path that comes from a query string is a traversal hole
        unless it is checked against something, and a prefix test is not that
        check: `music/../../etc/passwd` starts with `music/`."""
        from nmt import studio
        with self.assertRaises(KeyError):
            studio.resolve("music/../../etc/passwd")
        with self.assertRaises(KeyError):
            studio.resolve("/etc/passwd")
        self.assertTrue(studio.resolve("music/demo_village.nmt").exists())

    def test_the_page_loads_no_external_resource(self):
        """Offline operation is a requirement, and a single CDN reference
        would break it silently on a machine with no network."""
        from nmt import studio
        for pattern in ("http://", "https://", "//cdn", "<script src",
                        "<link rel=\"stylesheet\""):
            self.assertNotIn(pattern, studio.PAGE, pattern)


class HostStudioPageParses(unittest.TestCase):
    """The page script must actually PARSE.

    It did not, and the failure was invisible from the server side: every
    endpoint served correctly while the interface was inert. `PAGE` is a
    non-raw triple-quoted Python string, so a `\\n` written for a JavaScript
    string literal became a REAL NEWLINE in the page, breaking the literal and
    killing the entire script at parse time -- so the Import button did
    nothing, drag-and-drop did nothing, and the composition list never
    populated either, which looked like three separate faults and was one.

    Serving a page is not the same as the page working, and nothing in the
    HTTP tests could tell the difference.
    """

    def setUp(self):
        from nmt import studio
        page = studio.PAGE
        self.script = page[page.index("<script>") + 8:
                           page.rindex("</script>")]

    def test_the_page_source_escapes_its_javascript_newlines(self):
        """The CAUSE, checked precisely in Python.

        `PAGE` is a non-raw triple-quoted string, so a `\\n` written for a
        JavaScript string literal is converted by Python into a real newline
        and breaks the literal. The effect is checked by node below; this
        checks the cause, which is cheap, exact, and needs no JS engine.

        Distinguishing a regular expression from a division operator needs a
        real parser, so no hand-rolled scanner is attempted here -- one was,
        and it reported `/[&<>"]/` as an unterminated string.
        """
        source = (ROOT / "nmt/studio.py").read_text()
        page_source = source[source.index('PAGE = """'):]
        offenders = []
        for number, line in enumerate(page_source.splitlines(), 1):
            if re.search(r"(?<!\\)\\[nrt]", line):
                offenders.append("line %d: %s" % (number, line.strip()[:70]))
        self.assertEqual(
            offenders, [],
            "single-backslash escape(s) in a non-raw page string; Python will "
            "turn these into real characters: %s" % offenders)

    def test_the_script_parses(self):
        """The strong check, when a JS engine is available."""
        import shutil
        import subprocess
        import tempfile
        node = shutil.which("node")
        if node is None:
            self.skipTest("no node available for a real parse")
        tmp = pathlib.Path(tempfile.mkdtemp()) / "studio.js"
        tmp.write_text(self.script)
        result = subprocess.run([node, "--check", str(tmp)],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0,
                         "the studio script does not parse:\n%s"
                         % result.stderr[:600])

    def test_the_import_and_export_controls_are_wired(self):
        """Present in the markup AND referenced by the script, because one
        without the other is a dead control."""
        for element, handler in (("id=\"pick\"", "$('#pick').onclick"),
                                 ("id=\"file\"", "$('#file').onchange"),
                                 ("id=\"drop\"", "veil.classList")):
            with self.subTest(element=element):
                from nmt import studio
                self.assertIn(element, studio.PAGE)
                self.assertIn(handler, self.script)
        self.assertIn("wireImport()", self.script)
        self.assertIn("data-x=", self.script)


class HostStudioApi(unittest.TestCase):
    """The data the interface is built from, without starting a server."""

    def test_inspect_reports_the_arrangement(self):
        from nmt import studio
        report = studio.inspect("music/demo_village.nmt")
        self.assertEqual(report["title"], "Hearthlight")
        self.assertEqual(sorted(report["timeline"]["channels"]),
                         ["noise", "pulse1", "pulse2", "triangle"])
        self.assertGreater(report["total_notes"], 50)

    def test_noise_events_are_marked_percussive(self):
        """A noise event drawn as a pitched note is a lie the eye believes."""
        from nmt import studio
        report = studio.inspect("music/demo_village.nmt")
        noise = [n for n in report["timeline"]["channels"]["noise"]
                 if not n.get("rest")]
        self.assertTrue(noise)
        self.assertTrue(all(n["percussive"] for n in noise))
        pitched = [n for n in report["timeline"]["channels"]["pulse1"]
                   if not n.get("rest")]
        self.assertTrue(all(not n["percussive"] for n in pitched))

    def test_an_unmeasured_composition_shows_no_successful_verdict(self):
        """WP G: a composition that has not been measured must never display a
        successful qualification badge."""
        from nmt import studio
        report = studio.qualification("music/bench7_expression.nmt")
        if report["cpu"] is None:
            self.assertEqual(report["verdict"], "NOT MEASURED")
            self.assertIn("No CPU measurement", report["why"])

    def test_the_studio_never_computes_its_own_verdict(self):
        """It reports measured evidence or says there is none. A verdict
        invented in the presentation layer would be the worst possible place
        for one."""
        source = (ROOT / "nmt/studio.py").read_text()
        self.assertIn("NOT MEASURED", source)
        self.assertNotIn("cpu_budget", source)


# ------------------------------------------------- the platform boundary
class HostPlatformBoundary(unittest.TestCase):
    """The amendment's rule, made enforceable.

    The frontend, backend and production pipeline are shared; only dependency
    resolution, native binaries, launching and OS integration may differ. If
    adding a platform ever means touching anything but the tables in
    nmt/platform.py, that is a design failure rather than a new platform's
    fault -- so this test fails instead.
    """

    def test_only_the_platform_module_branches_on_the_platform(self):
        offenders = []
        for path in sorted((ROOT / "nmt").glob("*.py")):
            if path.name == "platform.py":
                continue
            text = path.read_text()
            for marker in ("sys.platform", "platform.system()", "'darwin'",
                           '"darwin"', "'win32'", '"win32"'):
                if marker in text:
                    offenders.append("%s: %s" % (path.name, marker))
        self.assertEqual(offenders, [],
                         "platform branching outside nmt/platform.py: %s"
                         % offenders)

    def test_every_platform_has_every_concern_covered(self):
        from nmt import platform as plat
        for key in (plat.MACOS, plat.LINUX, plat.WINDOWS):
            with self.subTest(platform=key):
                self.assertIn(key, plat.LIBRARY_NAMES)
                self.assertIn(key, plat.CC65_DIRS)
                self.assertIn(key, plat.PLAYERS)
                self.assertIn(key, plat.LAUNCHER)
                self.assertIn(key, plat.EXE_SUFFIX)

    def test_a_launcher_is_written_for_this_platform(self):
        import tempfile
        from nmt import platform as plat
        directory = pathlib.Path(tempfile.mkdtemp())
        path = plat.write_launcher(directory)
        self.assertTrue(path.exists())
        self.assertIn("nmt-cli.py studio", path.read_text())

    def test_requirements_names_what_is_missing(self):
        from nmt import platform as plat
        report = plat.requirements()
        for key in ("platform", "python", "playback_library", "assembler",
                    "audio_device"):
            self.assertIn(key, report)
        if not report["audio_device"]:
            self.assertTrue(report["audio_device_note"],
                            "an unavailable device must say why")


# ----------------------------------------------------------- exports
class HostExports(unittest.TestCase):
    """WP I. Two labels must survive: an isolated render is an audition, and a
    fade is a presentation feature of one export."""

    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(ROOT / "tools"))

    def test_an_isolated_render_is_marked_as_an_audition(self):
        path = ROOT / "build/export_solo/demo_village/MANIFEST.json"
        if not path.exists():
            self.skipTest("run tools/export_all.py --solo first")
        manifest = json.loads(path.read_text())
        self.assertTrue(manifest["isolated_channel_export"])
        self.assertIn("AUDITION", manifest["isolated_note"])
        audio = [f for f in manifest["files"] if f["kind"] == "wav"]
        self.assertTrue(audio and all(f["audition"] for f in audio))

    def test_a_fade_is_recorded_as_export_only(self):
        path = ROOT / "build/export_solo/demo_village/MANIFEST.json"
        if not path.exists():
            self.skipTest("run tools/export_all.py --fade-ms first")
        manifest = json.loads(path.read_text())
        self.assertIn("changes nothing about the composition",
                      manifest["fade_note"])

    def test_the_full_export_is_not_marked_as_an_audition(self):
        path = ROOT / "build/export/demo_village/MANIFEST.json"
        if not path.exists():
            self.skipTest("run tools/export_all.py first")
        manifest = json.loads(path.read_text())
        self.assertFalse(manifest["isolated_channel_export"])
        kinds = {f["kind"] for f in manifest["files"]}
        for required in ("source", "canonical-ir", "assembly",
                         "famistudio-text", "nsf", "rom", "wav"):
            self.assertIn(required, kinds, required)


class HostInstrumentAuditions(unittest.TestCase):
    """WP E: an instrument audition must use the production path."""

    def test_auditions_are_generated_from_the_definitions(self):
        from nmt import studio
        found = studio.auditions()
        if not found:
            self.skipTest("run tools/audition.py first")
        self.assertGreaterEqual(len(found), 20)
        from nmt import instrument as inst_mod
        library = inst_mod.Library.load(ROOT / "instruments")
        # Keyed by instrument ID, which is what an IR instrument carries as
        # its name; `definition.name` is the human display name.
        for key in library:
            self.assertIn(key, found, key)

    def test_an_audition_is_served_through_the_same_path(self):
        """Not a separate synthesis route: the audition is a .nmt that goes
        through the production compiler and the same backend."""
        from nmt import studio
        found = studio.auditions()
        if not found:
            self.skipTest("run tools/audition.py first")
        source = sorted(found.values())[0]
        self.assertTrue(studio.resolve(source).exists())
        self.assertTrue(source.endswith(".nmt"))


class HostQualificationEvidence(unittest.TestCase):
    """WP G: cached evidence is valid only when it matches the source now."""

    def test_evidence_is_matched_by_fingerprint_not_by_name(self):
        from nmt import studio
        source = (ROOT / "nmt/studio.py").read_text()
        self.assertIn("MATCHED BY FINGERPRINT, NOT BY NAME", source)
        self.assertIn("measurement_key", source)
        report = studio.qualification("music/demo_village.nmt")
        self.assertIn(report["evidence_state"],
                      ("CURRENT", "STALE", "UNFINGERPRINTED", "NONE"))
        if report["evidence_state"] != "CURRENT":
            self.assertEqual(report["verdict"], "NOT MEASURED")

    def test_the_cache_key_does_not_depend_on_path_spelling(self):
        """Two callers naming the same file differently must get the same key.
        They did not: the dependency path is folded into the digest, so an
        absolute spelling and a relative one disagreed, and a measurement
        recorded by one looked STALE to the other while matching exactly."""
        relative, _ = produce.cache_key(ROOT / SOURCE)
        absolute, _ = produce.cache_key(pathlib.Path(ROOT / SOURCE).resolve())
        self.assertEqual(relative, absolute)

    def test_the_studio_export_does_not_touch_the_qualification_set(self):
        """build/interchange is copied wholesale into the Executive package,
        so an ad-hoc studio export must not land in it."""
        source = (ROOT / "nmt/studio.py").read_text()
        self.assertIn("build/studio_export", source)
        self.assertNotIn('ROOT / "build/interchange"', source)

    def test_a_promotion_check_never_promotes(self):
        from nmt import studio
        returned = ROOT / "handoff/return/demo_village_unmodified.txt"
        if not returned.exists():
            self.skipTest("no returned FamiStudio file present")
        report = studio.promotion_check("music/demo_village.nmt",
                                        returned.as_posix())
        self.assertFalse(report["promoted"])
        self.assertIn("deliberate act", report["promotion_rule"])
        for key in ("material_difference_count", "unsupported",
                    "storage_delta"):
            self.assertIn(key, report)


# ------------------------------------------- HMP-5-R1 import and export
class HostImportSafety(unittest.TestCase):
    """A filename arriving from a browser is untrusted input.

    This endpoint WRITES FILES, so the name is the attack surface. "Starts
    with the right directory" is not a check -- `../../etc/cron.d/x.nmt` has
    the right suffix.
    """

    def setUp(self):
        from nmt import studio
        self.studio = studio

    def test_a_path_in_the_name_is_refused(self):
        for bad in ("../../etc/passwd.nmt", "music/x.nmt", "/etc/x.nmt",
                    "..\\..\\x.nmt"):
            with self.subTest(name=bad):
                with self.assertRaises(self.studio.ImportRejected):
                    self.studio.safe_target(bad)

    def test_only_importable_extensions_are_accepted(self):
        # .nsf is deliberately absent: it is a compiled OUTPUT, and there is no
        # inverse from 6502 code and engine-specific data back to a source.
        for bad in ("x.py", "x.nes", "x.nsf", "x.mid", "x", ".nmt"):
            with self.subTest(name=bad):
                with self.assertRaises(self.studio.ImportRejected):
                    self.studio.safe_target(bad)
        for name, where in (("a.nmt", "music/a.nmt"),
                            ("a.nmtinst", "instruments/a.nmtinst"),
                            ("a.txt", "build/revisions/a.txt")):
            with self.subTest(name=name):
                self.assertTrue(str(self.studio.safe_target(name))
                                .endswith(where))

    def test_a_compiled_output_is_refused_as_an_input(self):
        """An NSF cannot be imported, and the refusal should say so rather
        than look like an oversight."""
        with self.assertRaises(self.studio.ImportRejected) as caught:
            self.studio.safe_target("song.nsf")
        self.assertIn(".nsf", caught.exception.reason)
        self.assertTrue(caught.exception.action)

    def test_hostile_characters_are_refused(self):
        for bad in ("a;rm -rf.nmt", "a$(x).nmt", "a\nb.nmt", "a b.nmt",
                    "-a.nmt"):
            with self.subTest(name=bad):
                with self.assertRaises(self.studio.ImportRejected):
                    self.studio.safe_target(bad)

    def test_an_oversized_upload_is_refused(self):
        big = b"x" * (self.studio.MAX_UPLOAD_BYTES + 1)
        with self.assertRaises(self.studio.ImportRejected) as caught:
            self.studio.import_files([("big.nmt", big)])
        self.assertIn("larger than", caught.exception.reason)

    def test_a_rejection_tells_the_executive_what_to_do(self):
        with self.assertRaises(self.studio.ImportRejected) as caught:
            self.studio.safe_target("score.mid")
        self.assertTrue(caught.exception.action,
                        "a rejection with no action is a dead end")


class HostImportProvenance(unittest.TestCase):
    """Loopback is not enough on its own.

    The bind keeps other MACHINES out. It does not keep other PAGES out: a
    page on any website the Executive visits can make their browser POST to
    http://127.0.0.1:8731/api/import, and the browser will send it. A hostile
    name resolving to 127.0.0.1 reaches the same server through a Host header
    this process never chose.
    """

    def setUp(self):
        from nmt import studio
        self.studio = studio

    def test_only_a_loopback_host_is_answered(self):
        for good in ("127.0.0.1:8731", "localhost:8731", "[::1]:8731",
                     "127.0.0.1"):
            self.assertTrue(self.studio.host_is_loopback(good), good)
        for bad in ("attacker.test", "evil.com:8731", "10.0.0.5:8731", ""):
            self.assertFalse(self.studio.host_is_loopback(bad), bad)

    def test_a_foreign_origin_is_refused(self):
        host = "127.0.0.1:8731"
        for bad in ("https://evil.example", "http://evil.example:8731",
                    "null", "file://"):
            self.assertFalse(self.studio.origin_is_self(bad, host), bad)
        for good in ("http://127.0.0.1:8731", "http://localhost:8731"):
            self.assertTrue(self.studio.origin_is_self(good, host), good)

    def test_a_request_with_no_origin_is_allowed(self):
        """A command-line client sends none, and is not a browser being driven
        by someone else's page."""
        self.assertTrue(self.studio.origin_is_self(None, "127.0.0.1:8731"))
        self.assertTrue(self.studio.origin_is_self("", "127.0.0.1:8731"))

    def test_a_get_that_writes_is_also_guarded(self):
        """A GET that creates a file is still a write."""
        self.assertIn("/api/famistudio-export",
                      self.studio.Handler.WRITING_ROUTES)
        self.assertIn("/api/import", self.studio.Handler.WRITING_ROUTES)


class HostImportSymlinks(unittest.TestCase):
    """No write ever follows a symbolic link.

    A name is only half the problem: if `music/foo.nmt` is a link, or `music/`
    itself is, a perfectly-named file lands wherever the link points --
    outside the tree, having passed every name check.
    """

    def setUp(self):
        from nmt import studio
        self.studio = studio

    def test_writing_through_a_file_symlink_is_refused(self):
        import tempfile
        outside = pathlib.Path(tempfile.mkdtemp()) / "target"
        outside.write_text("must not be overwritten\n")
        link = ROOT / "music" / "hmp5close_link.nmt"
        if link.exists() or link.is_symlink():
            link.unlink()
        link.symlink_to(outside)
        self.addCleanup(lambda: link.is_symlink() and link.unlink())
        with self.assertRaises(self.studio.ImportRejected) as caught:
            self.studio.safe_target("hmp5close_link.nmt")
        self.assertIn("symbolic link", caught.exception.reason)
        self.assertEqual(outside.read_text(), "must not be overwritten\n")

    def test_a_symlinked_directory_component_is_refused(self):
        import tempfile
        real = pathlib.Path(tempfile.mkdtemp())
        linked = ROOT / "hmp5close_linked_dir"
        if linked.is_symlink():
            linked.unlink()
        linked.symlink_to(real)
        self.addCleanup(lambda: linked.is_symlink() and linked.unlink())
        original = dict(self.studio.IMPORTABLE)
        self.studio.IMPORTABLE[".nmtinst"] = "hmp5close_linked_dir"
        self.addCleanup(lambda: (self.studio.IMPORTABLE.clear(),
                                 self.studio.IMPORTABLE.update(original)))
        with self.assertRaises(self.studio.ImportRejected) as caught:
            self.studio.safe_target("x.nmtinst")
        self.assertIn("symbolic link", caught.exception.reason)

    def test_an_ordinary_name_still_resolves(self):
        self.assertTrue(str(self.studio.safe_target("plain.nmt"))
                        .endswith("music/plain.nmt"))


class HostImportBehaviour(_Restores):
    """Overwrite confirmation, dependency order, and diagnostics."""

    def setUp(self):
        from nmt import studio
        self.studio = studio
        self.made = []

    def tearDown(self):
        for path in self.made:
            if path.exists():
                path.unlink()

    def track(self, relative):
        path = ROOT / relative
        self.made.append(path)
        return path

    def test_an_existing_file_is_not_overwritten_without_confirmation(self):
        name = "hmp5r1_dupe.nmt"
        self.track("music/" + name)
        body = (ROOT / SOURCE).read_bytes()
        first = self.studio.import_files([(name, body)])
        self.assertEqual(first["accepted"], 1)
        with self.assertRaises(self.studio.ImportRejected) as caught:
            self.studio.import_files([(name, body)])
        self.assertIn("already exist", caught.exception.reason)
        self.assertIn("confirm", caught.exception.action)
        again = self.studio.import_files([(name, body)], overwrite=True)
        self.assertEqual(again["replaced"], ["music/" + name])

    def test_nothing_is_written_when_any_name_is_refused(self):
        """A partial import would leave half a delivery on disk."""
        good = "hmp5r1_partial.nmt"
        target = self.track("music/" + good)
        with self.assertRaises(self.studio.ImportRejected):
            self.studio.import_files([(good, b"x"), ("../evil.nmt", b"y")])
        self.assertFalse(target.exists(),
                         "a refused delivery still wrote a file")

    def test_a_library_and_its_composition_import_together(self):
        """The point of importing a DELIVERY rather than a file: libraries are
        written first, so a composition naming one resolves immediately."""
        audition = ROOT / "build/gen/auditions/lead_clear.nmt"
        if not audition.exists():
            self.skipTest("run tools/audition.py first")
        composition = audition.read_text().replace(
            "#IMPORT instruments", '#IMPORT "hmp5r1_lib.nmtinst"')
        library = (ROOT / "instruments/pulse.nmtinst").read_text()
        self.track("music/hmp5r1_theme.nmt")
        self.track("instruments/hmp5r1_lib.nmtinst")
        result = self.studio.import_files(
            [("hmp5r1_theme.nmt", composition.encode()),
             ("hmp5r1_lib.nmtinst", library.encode())], overwrite=True)
        self.assertEqual(result["rejected"], 0,
                         [r.get("error") for r in result["imported"]])
        self.assertEqual(result["accepted"], 2)
        self.assertIn("music/hmp5r1_theme.nmt", result["compositions"])

    def test_a_missing_dependency_is_diagnosed_not_hidden(self):
        broken = (ROOT / SOURCE).read_text().replace(
            "#IMPORT instruments", '#IMPORT "hmp5r1_absent.nmtinst"')
        self.track("music/hmp5r1_broken.nmt")
        result = self.studio.import_files(
            [("hmp5r1_broken.nmt", broken.encode())], overwrite=True)
        row = result["imported"][0]
        self.assertFalse(row["ok"])
        self.assertIn("no such instrument library", row["error"])
        self.assertIn("Tried:", row["error"])
        self.assertTrue(row["action"])

    def test_an_invalid_composition_names_its_line(self):
        self.track("music/hmp5r1_invalid.nmt")
        bad = (ROOT / SOURCE).read_text().replace("#IMPORT", "#IMPROT")
        result = self.studio.import_files(
            [("hmp5r1_invalid.nmt", bad.encode())], overwrite=True)
        self.assertFalse(result["imported"][0]["ok"])
        self.assertIn("hmp5r1_invalid.nmt", result["imported"][0]["error"])

    def test_the_library_directory_is_searched_last(self):
        """Added so a delivered library resolves by bare name. It must be the
        LAST candidate, so no composition that resolves today resolves
        differently -- it can only succeed where it previously failed."""
        source = (ROOT / "nmt/mml.py").read_text()
        self.assertIn("is tried LAST", source)
        index = source.index("for base in (self._search_root")
        order = source[index:index + 260]
        self.assertLess(order.index("pathlib.Path.cwd()"),
                        order.index("library_dir"))


class HostFamiStudioTextImport(_Restores):
    """A FamiStudio Text file is the application-qualified inbound path.

    It arrives as a REVISION, never as a source: there is no IR-to-NMT-MML
    writer, and HMP-4 is explicit that an imported revision must not silently
    replace an authoritative .nmt. Inventing a `.nmt` from an import would
    manufacture a source the composer never wrote.
    """

    def setUp(self):
        from nmt import studio
        self.studio = studio
        self.made = []

    def tearDown(self):
        for path in self.made:
            if path.exists():
                path.unlink()

    def track(self, relative):
        path = ROOT / relative
        self.made.append(path)
        return path

    def test_a_text_file_imports_as_a_revision_not_a_source(self):
        returned = ROOT / "handoff/return/demo_village_unmodified.txt"
        if not returned.exists():
            self.skipTest("no FamiStudio Text file available")
        self.track("build/revisions/hmp5r1_rev.json")
        self.track("build/revisions/hmp5r1_rev.txt")
        result = self.studio.import_files(
            [("hmp5r1_rev.txt", returned.read_bytes())], overwrite=True)
        row = result["imported"][0]
        self.assertTrue(row["ok"], row.get("error"))
        self.assertTrue(row["revision"])
        self.assertTrue(row["file"].endswith(".json"),
                        "a revision is stored as canonical IR")
        self.assertNotIn("music/", row["file"],
                         "a revision must not be written as a source")
        self.assertIn("remains authoritative", row["note"])

    def test_the_carrier_file_is_not_left_behind(self):
        """The .txt is a carrier, not an asset: once converted it goes."""
        returned = ROOT / "handoff/return/demo_village_unmodified.txt"
        if not returned.exists():
            self.skipTest("no FamiStudio Text file available")
        carrier = self.track("build/revisions/hmp5r1_carrier.txt")
        self.track("build/revisions/hmp5r1_carrier.json")
        self.studio.import_files(
            [("hmp5r1_carrier.txt", returned.read_bytes())], overwrite=True)
        self.assertFalse(carrier.exists())

    def test_a_revision_is_auditionable_and_comparable(self):
        returned = ROOT / "handoff/return/demo_village_unmodified.txt"
        if not returned.exists():
            self.skipTest("no FamiStudio Text file available")
        self.track("build/revisions/hmp5r1_cmp.json")
        self.track("build/revisions/hmp5r1_cmp.txt")
        result = self.studio.import_files(
            [("hmp5r1_cmp.txt", returned.read_bytes())], overwrite=True)
        revision = result["imported"][0]["file"]
        self.assertIn(revision, self.studio.revisions())
        report = self.studio.inspect(revision)
        self.assertEqual(report["title"], "Hearthlight")
        comparison = self.studio.compare_revisions(
            "music/demo_village.nmt", revision)
        self.assertEqual(comparison["material"], [],
                         "the qualified round trip should still be equivalent")

    def test_a_reported_error_carries_no_engineering_path(self):
        """A diagnostic shown in an interface must not lead with an absolute
        path. It did, and because the sidebar truncated the message to 70
        characters the Executive saw the path and nothing else -- a display
        that hid the only useful part of the error."""
        self.track("build/revisions/hmp5r1_famitracker.txt")
        result = self.studio.import_files(
            [("hmp5r1_famitracker.txt",
              b"# FamiTracker text export 0.4.2\n")], overwrite=True)
        row = result["imported"][0]
        self.assertFalse(row["ok"])
        self.assertNotIn(str(ROOT), row["error"])
        self.assertNotIn("build/revisions/", row["error"])
        self.assertTrue(row["error"].startswith("hmp5r1_famitracker.txt"),
                        row["error"][:80])
        self.assertIn("FamiTracker text export", row["error"])

    def test_the_interface_shows_the_whole_diagnostic(self):
        """The renderer must not truncate: the remedy is at the end."""
        script = self.studio.PAGE
        self.assertNotIn(".slice(0,70)", script)
        self.assertIn("r.error||'unknown error'", script)

    def test_a_text_file_that_is_not_famistudio_is_refused_clearly(self):
        self.track("build/revisions/hmp5r1_garbage.txt")
        result = self.studio.import_files(
            [("hmp5r1_garbage.txt", b"not a famistudio project\n")],
            overwrite=True)
        row = result["imported"][0]
        self.assertFalse(row["ok"])
        self.assertTrue(row["action"])
        self.assertIn("FamiStudio Text", row["action"])

    def test_an_ir_revision_builds_through_the_same_pipeline(self):
        """No separate path: a revision compiles with the production
        compiler, exactly as a .nmt does."""
        from nmt import produce
        candidates = self.studio.revisions()
        if not candidates:
            self.skipTest("no revision present")
        score = produce.load_score(ROOT / candidates[0])
        self.assertGreater(score.length_frames, 0)
        key, inputs = produce.cache_key(ROOT / candidates[0])
        self.assertEqual(len(inputs["dependencies"]), 1,
                         "an IR document is self-contained")


class HostExportSurface(unittest.TestCase):
    """WP B: every required format, downloadable, correctly labelled."""

    def setUp(self):
        from nmt import studio
        self.studio = studio

    def test_every_mandated_format_exists(self):
        for required in ("wav", "nsf", "fstext", "mp3", "json"):
            self.assertIn(required, self.studio.EXPORT_FORMATS, required)

    def test_an_unknown_format_is_refused_with_the_options(self):
        with self.assertRaises(self.studio.ImportRejected) as caught:
            self.studio.export_bytes(SOURCE, "flac")
        self.assertIn("wav", caught.exception.action)

    def test_an_unknown_solo_channel_is_refused(self):
        with self.assertRaises(self.studio.ImportRejected) as caught:
            self.studio.export_bytes(SOURCE, "wav", solo="pulse9")
        self.assertIn("pulse9", caught.exception.reason)

    def test_a_text_export_needs_no_backend(self):
        data, content_type, filename, _notes = self.studio.export_bytes(
            SOURCE, "fstext")
        self.assertTrue(data.startswith(b"Project "))
        self.assertTrue(filename.endswith("_famistudio.txt"))
        self.assertIn("text/plain", content_type)

    def test_an_isolated_export_is_named_and_labelled(self):
        if not self.studio.playback.EmulatorBackend.find_library():
            self.skipTest("playback backend not built")
        _data, _ct, filename, notes = self.studio.export_bytes(
            SOURCE, "wav", solo="triangle")
        self.assertIn("triangle_only", filename)
        self.assertTrue(any("AUDITION" in n for n in notes))

    def test_a_qualification_export_states_its_evidence(self):
        data, _ct, filename, _notes = self.studio.export_bytes(SOURCE, "json")
        report = json.loads(data)
        self.assertIn("evidence_state", report)
        self.assertIn("verdict", report)
        self.assertTrue(filename.endswith("_qualification.json"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
