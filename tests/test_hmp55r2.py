#!/usr/bin/env python3
"""HMP-5.5-R2 regression tests: three application stability defects.

WHAT THESE CANNOT DO. Every test in this file inspects the server or the page
SOURCE. None of them can establish that a button works: the defects corrected
here were all in behaviour, and the HMP-5.5-R1 control that was supposed to
cover the worst of them passed while the audition sat at bar 1 for 1,511 seek
cycles. The evidence for behaviour is `tools/browser_controls.py`, which drives
Chrome and Firefox and reads the media element's own clock.

What these tests DO is pin the mechanisms, so that a future edit which
reintroduces one of the three causes fails here, in a second, rather than in a
browser nobody ran:

  * the seek-on-canplay cycle (WP A),
  * a redraw detaching the player mid-playback (WP A/B),
  * an export that navigates, or whose failure is swallowed (WP C).
"""
import pathlib
import re
import sys
import unittest
import urllib.error
import urllib.parse
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from nmt import studio                                            # noqa: E402

MUSIC = ROOT / "music"
SOURCE = "music/mus001_03_periodIII.nmt"


def script_of(page):
    return page[page.index("<script>") + 8:page.rindex("</script>")]


class TheSeekCycleCannotComeBack(unittest.TestCase):
    """WP A. The cause, pinned where it is cheap to check.

    MEASURED BEFORE THE CORRECTION, in both engines: `canplay` 1,511 times in
    twelve seconds, `seeking` 1,511, `seeked` 1,511, `play` 0, `currentTime`
    0.000 throughout. A seek inside a `canplay` handler makes `canplay` fire
    again; the handler also rebuilt the player's DOM, so the element was reset
    as well.
    """

    def setUp(self):
        self.script = script_of(studio.PAGE)

    def test_nothing_seeks_from_a_canplay_handler(self):
        for match in re.finditer(r"'canplay'", self.script):
            window = self.script[match.start():match.start() + 420]
            with self.subTest(at=match.start()):
                self.assertNotIn("currentTime =", window,
                                 "a seek inside a canplay handler is the "
                                 "cycle this release removed")

    def test_the_seek_happens_once_and_is_guarded(self):
        self.assertIn("if(seeked) return;", self.script)
        self.assertIn("seeked = true;", self.script)
        self.assertIn("el.currentTime = opts.from", self.script)
        # And it is driven by loadedmetadata, which fires once per load.
        self.assertIn("on(el,'loadedmetadata'", self.script)

    def test_the_region_end_pauses_and_never_seeks(self):
        start = self.script.index("on(el,'timeupdate'")
        window = self.script[start:start + 400]
        self.assertIn("el.pause();", window)
        self.assertNotIn("currentTime =", window)

    def test_every_handler_checks_the_session_token(self):
        """A stale handler must not be able to touch the next audition."""
        self.assertIn("const token = ++audioSession;", self.script)
        bound = re.findall(r"on\(el,'([a-z]+)'", self.script)
        self.assertTrue(bound, "the media session binds no events at all")
        for handler in re.finditer(r"on\(el,'[a-z]+',\s*\(\)=>\{",
                                   self.script):
            window = self.script[handler.start():handler.start() + 260]
            with self.subTest(at=window[:40]):
                # Either form of the guard, or a delegation to `fail`, which
                # performs the same check before it touches anything.
                self.assertTrue(
                    "token!==audioSession" in window
                    or "token===audioSession" in window
                    or "fail(" in window,
                    "this handler does not check the session token: %s"
                    % window[:80])

    def test_listeners_are_abortable_rather_than_merely_ignored(self):
        self.assertIn("new AbortController()", self.script)
        self.assertIn("{signal:ctl.signal}", self.script)
        self.assertIn("audioCtl.abort();", self.script)

    def test_a_failure_is_shown_rather_than_swallowed(self):
        self.assertNotIn(".play().catch(()=>{})", self.script)
        self.assertIn("playback was refused by the browser", self.script)
        self.assertIn("the audio could not be played", self.script)

    def test_the_dom_is_built_before_anything_loads(self):
        """No handler rebuilds the host, so no handler resets the element."""
        start = self.script.index("function startAudio(")
        body = self.script[start:self.script.index("// A REDRAW MUST NOT")]
        self.assertEqual(body.count("host.innerHTML"), 1)
        self.assertLess(body.index("host.appendChild(el)"),
                        body.index("on(el,'loadedmetadata'"))


class ThePlayerSurvivesARedraw(unittest.TestCase):
    """WP A/B. `draw()` rebuilds the transport row the player lives in.

    MEASURED: one second after pressing Play in Chrome,
    `document.contains(audio)` was false, because the first draw had replaced
    the element's host. The sound continued in a detached node with no
    controls and nothing for the cursor to draw on.
    """

    def setUp(self):
        self.script = script_of(studio.PAGE)

    def test_a_draw_reattaches_the_live_element(self):
        self.assertIn("function reattachAudio()", self.script)
        draw = self.script[self.script.index("function draw(){"):]
        draw = draw[:draw.index("function drawArrange")]
        self.assertIn("reattachAudio();", draw)

    def test_the_fallback_host_always_exists(self):
        window = self.script[self.script.index("function reattachAudio()"):]
        window = window[:window.index("// ---")]
        self.assertIn("$('#player')", window)
        self.assertIn('id="player"', studio.PAGE)


class TheCursorIsDrivenByTheAudioClock(unittest.TestCase):
    """WP B. Not by a timer, and not by two animation loops."""

    def setUp(self):
        self.script = script_of(studio.PAGE)

    def test_the_cursor_reads_the_media_elements_own_time(self):
        self.assertIn("paintCursor(audio.currentTime)", self.script)
        self.assertIn("requestAnimationFrame(step)", self.script)
        self.assertNotIn("setInterval", self.script,
                         "a timer and the audio drift apart within seconds")

    def test_only_one_animation_loop_can_run(self):
        window = self.script[self.script.index("function startCursor("):]
        window = window[:window.index("function stopCursor(")]
        self.assertIn("if(cursorRaf && cursorToken===token) return;", window)
        self.assertIn("stopCursor();", window)

    def test_pausing_stops_the_loop_and_leaves_the_line_where_it_was(self):
        self.assertIn("on(el,'pause',()=>{ if(token===audioSession){ "
                      "stopCursor();", self.script)

    def test_the_fold_goes_to_the_loop_target_and_not_to_zero(self):
        window = self.script[self.script.index("function frameOfTime("):]
        window = window[:window.index("function paintCursor(")]
        self.assertIn("t.loop_frame", window)
        self.assertIn("loopAt + ((frame - t.length_frames) % span)", window)

    def test_the_cursor_is_actually_visible(self):
        """A one-pixel line at 80% opacity is what "no cursor" looked like."""
        rule = studio.PAGE[studio.PAGE.index(".playhead{"):]
        rule = rule[:rule.index("}")]
        width = re.search(r"width:(\d+)px", rule)
        self.assertIsNotNone(width)
        self.assertGreaterEqual(int(width.group(1)), 3)
        self.assertIn("box-shadow", rule)

    def test_every_lane_carries_one_and_the_roll_reports_the_position(self):
        self.assertIn('class="playhead"', studio.PAGE)
        self.assertIn('id="cursortime"', studio.PAGE)


class ExportingCannotTakeTheSessionWithIt(unittest.TestCase):
    """WP C. The Executive's Chrome crash came from the export button."""

    def setUp(self):
        self.script = script_of(studio.PAGE)

    def test_the_export_is_fetched_rather_than_navigated_to(self):
        window = self.script[self.script.index("async function exportAs("):]
        window = window[:window.index("// -----")]
        self.assertIn("await fetch(url", window)
        self.assertIn("URL.createObjectURL(blob)", window)
        self.assertIn("link.download = name", window)
        self.assertNotIn("a2.href=url", self.script,
                         "the old anchor-at-the-endpoint download is gone")
        self.assertNotIn("location.href = url", self.script)

    def test_an_http_error_becomes_a_sentence(self):
        window = self.script[self.script.index("async function exportAs("):]
        window = window[:window.index("// -----")]
        self.assertIn("if(!reply.ok)", window)
        self.assertIn("body.action", window)
        self.assertIn("export failed: ", window)

    def test_only_one_export_runs_at_a_time(self):
        window = self.script[self.script.index("async function exportAs("):]
        window = window[:window.index("// -----")]
        self.assertIn("if(exporting){", window)
        self.assertIn("b.disabled = true", window)
        self.assertIn("b.disabled = false", window)

    def test_the_blob_is_released(self):
        self.assertIn("URL.revokeObjectURL(href)", self.script)

    def test_the_server_names_the_file_in_a_header_of_its_own(self):
        data, content_type, filename, _notes = studio.export_bytes(
            SOURCE, "fstext")
        self.assertTrue(filename.endswith("_famistudio.txt"))
        self.assertTrue(data.startswith(b"Project "))
        self.assertEqual(content_type, "text/plain; charset=utf-8")


class TheServerAnswersAMediaClient(unittest.TestCase):
    """WP A/C, server side: ranges, caching, and a client that walks away."""

    @classmethod
    def setUpClass(cls):
        cls.port = studio.DEFAULT_PORT + 311
        cls.server, _thread = studio.serve(host="127.0.0.1", port=cls.port,
                                           background=True)
        cls.audio = ("http://127.0.0.1:%d/api/audio?src=%s&mute=&loops=1"
                     % (cls.port, urllib.parse.quote(SOURCE)))

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def test_a_byte_range_is_answered_as_one(self):
        """Without this a media element cannot seek past what it buffered."""
        with urllib.request.urlopen(self.audio, timeout=180) as reply:
            total = len(reply.read())
            self.assertEqual(reply.headers.get("Accept-Ranges"), "bytes")
        request = urllib.request.Request(self.audio,
                                         headers={"Range": "bytes=2048-4095"})
        with urllib.request.urlopen(request, timeout=180) as reply:
            body = reply.read()
            self.assertEqual(reply.status, 206)
            self.assertEqual(len(body), 2048)
            self.assertEqual(reply.headers.get("Content-Range"),
                             "bytes 2048-4095/%d" % total)

    def test_an_impossible_range_is_refused_with_the_real_length(self):
        request = urllib.request.Request(
            self.audio, headers={"Range": "bytes=999999999-"})
        with self.assertRaises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(request, timeout=180)
        self.assertEqual(caught.exception.code, 416)
        self.assertTrue(caught.exception.headers.get("Content-Range")
                        .startswith("bytes */"))

    def test_the_render_is_reused_rather_than_repeated(self):
        """A seeking client asks several times; each ask was a full render."""
        first = studio.audio_wav(SOURCE, mute=(), loops=1)
        second = studio.audio_wav(SOURCE, mute=(), loops=1)
        self.assertIs(first, second)
        self.assertLessEqual(
            sum(len(v) for v in studio._AUDIO_CACHE.values()),
            studio.AUDIO_CACHE_BYTES)

    def test_a_client_that_walks_away_is_not_an_error(self):
        """Chrome aborts a media request as a matter of course."""
        self.assertIn("BrokenPipeError", (ROOT / "nmt/studio.py").read_text())
        handler = studio.Handler
        self.assertTrue(hasattr(handler, "_write_body"))

    def test_the_export_reply_carries_a_filename_header(self):
        url = ("http://127.0.0.1:%d/api/export?src=%s&format=fstext&loops=1"
               % (self.port, urllib.parse.quote(SOURCE)))
        with urllib.request.urlopen(url, timeout=180) as reply:
            self.assertEqual(reply.headers.get("X-NMT-Filename"),
                             "mus001_03_periodIII_famistudio.txt")
            self.assertIn("attachment",
                          reply.headers.get("Content-Disposition"))
            body = reply.read()
        self.assertTrue(body.startswith(b"Project "))
        self.assertIn(b"TempoMode=", body.split(b"\n")[0])

    def test_exporting_does_not_disturb_the_rendered_audio(self):
        before = studio.audio_wav(SOURCE, mute=(), loops=1)
        studio.export_bytes(SOURCE, "fstext")
        studio.export_bytes(SOURCE, "json")
        self.assertIs(studio.audio_wav(SOURCE, mute=(), loops=1), before)


class TheBrowserHarnessCanProvePlayback(unittest.TestCase):
    """WP D. A control that cannot fail on the defect is not a control."""

    def setUp(self):
        import browser_controls
        self.controls = browser_controls

    def test_both_engines_are_driven(self):
        self.assertTrue(hasattr(self.controls, "Marionette"))
        self.assertTrue(hasattr(self.controls, "Chrome"))
        self.assertTrue(hasattr(self.controls, "find_chrome"))

    def test_the_twelve_new_controls_exist_in_order(self):
        ids = [c[0] for c in self.controls.CONTROLS]
        self.assertEqual(ids[:8], ["BR-%02d" % n for n in range(1, 9)])
        # A PREFIX, not the whole list: HMP-5.6 appends BR-21 onward, and a
        # later milestone may append more. What must not happen is one of
        # these twelve going missing.
        self.assertEqual(ids[8:20], ["BR-%02d" % n for n in range(9, 21)])
        self.assertEqual(len(ids), len(set(ids)))

    def test_playback_controls_read_the_clock_more_than_once(self):
        source = pathlib.Path(self.controls.__file__).read_text()
        self.assertIn("def advances(", source)
        self.assertIn("minimum=0.5", source)
        for control in ("br09", "br12", "br19"):
            with self.subTest(control=control):
                body = source[source.index("def %s(" % control):]
                body = body[:body.index("\n\ndef ")]
                self.assertIn("advances(", body)

    def test_clicks_are_real_input_events(self):
        """Chrome refuses play() without user activation."""
        source = pathlib.Path(self.controls.__file__).read_text()
        self.assertIn("Input.dispatchMouseEvent", source)
        self.assertIn("WebDriver:ElementClick", source)

    def test_an_absent_browser_is_reported_and_not_claimed(self):
        source = pathlib.Path(self.controls.__file__).read_text()
        self.assertIn("NOT AVAILABLE", source)
        self.assertIn("an unverified one", source.replace("\n", " ")
                      .replace('"', "").replace("  ", " "))


if __name__ == "__main__":
    unittest.main()
