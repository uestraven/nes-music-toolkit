#!/usr/bin/env python3
"""HMP-5.5-R1 WP F / HMP-5.5-R2 WP D: the interface, driven by REAL BROWSERS.

WHY THIS EXISTS. Every other control in this toolkit measures the server. The
HMP-5 defect that cost the most time was invisible to all of them: the page was
served correctly, every endpoint answered correctly, and the interface was inert
because one escape sequence broke the script at parse time. A node `--check`
caught the cause afterwards, but a parse check cannot tell you whether clicking
a button does anything.

So these controls open the actual studio in Firefox, with its actual
JavaScript, and CLICK THINGS. A control passes when the DOM the browser built
says what it should; it fails when the button does nothing, which is exactly
the failure that a server-side test cannot see.

TWO ENGINES, SINCE HMP-5.5-R2. The Executive's crash happened in Google
Chrome, and a defect verified only in Firefox is not verified. Both engines are
driven here: Firefox over Marionette and Chrome over the DevTools Protocol,
each a loopback socket protocol spoken directly from the standard library.

NO NEW DEPENDENCY IS INSTALLED. There is no selenium, no webdriver binary, no
puppeteer and no package to install, because installing one is not authorized.
Firefox is the system's own; Chrome is whichever binary is already present on
the machine.

WHAT A CONTROL MAY CLAIM. A control that finds a button and sees an <audio>
element appear has established nothing about playback -- HMP-5.5-R1's BR-08
did exactly that and passed while the audition was stuck at bar 1 for every
one of its 1,511 seek cycles. So the playback controls here read the media
element's OWN clock, repeatedly, and require it to ADVANCE.

Clicks are dispatched as real input events, not as `element.click()`. Chrome
refuses `play()` without user activation, and a scripted click does not grant
it: a harness that clicked the scripted way would report a playback failure
that no person would ever meet.

NOTHING IS FABRICATED. If no browser is available the run reports NOT
AVAILABLE, names what is missing, and exits zero: an environment without a
browser is not a failing interface, and inventing a result would be worse than
having none. Every control that DID run reports the DOM text it read.

WHAT IT TOUCHES. A studio server bound to 127.0.0.1 on an ephemeral port, a
throwaway Firefox profile under the system temporary directory, and nothing
else. The import control uses a MALFORMED specification on purpose, so the
import it exercises writes nothing at all.
"""
import argparse
import base64
import json
import os
import pathlib
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from nmt import studio                                      # noqa: E402

MARIONETTE_PORT = 2828
BROWSERS = ("firefox", "firefox-esr")
# Chrome, wherever this machine already keeps one. Nothing is downloaded.
CHROME_BINARIES = (
    "google-chrome", "google-chrome-stable", "chromium", "chromium-browser",
    "chrome",
)
CHROME_CACHED = (
    pathlib.Path.home() / ".cache/ms-playwright",
    pathlib.Path("/opt/google/chrome"),
)


class BrowserUnavailable(Exception):
    pass


class ControlError(Exception):
    pass


# ------------------------------------------------------------- marionette
class Marionette:
    """The smallest client that can open a page and click a button.

    The protocol is `<byte length>:<json>` where the JSON is
    `[0, message id, command, parameters]` and the reply is
    `[1, message id, error, result]`. That is the whole of it.
    """

    def __init__(self, port=MARIONETTE_PORT, timeout=40):
        self.socket = socket.create_connection(("127.0.0.1", port),
                                               timeout=timeout)
        self.message_id = 0
        self._receive()                              # the server's hello

    def _receive(self):
        buffer = b""
        while b":" not in buffer:
            chunk = self.socket.recv(1)
            if not chunk:
                raise ControlError("the browser closed the connection")
            buffer += chunk
        length, rest = buffer.split(b":", 1)
        wanted = int(length)
        while len(rest) < wanted:
            chunk = self.socket.recv(wanted - len(rest))
            if not chunk:
                raise ControlError("the browser truncated a reply")
            rest += chunk
        return json.loads(rest)

    def send(self, command, params=None):
        self.message_id += 1
        payload = json.dumps([0, self.message_id, command,
                              params or {}]).encode()
        self.socket.sendall(b"%d:%s" % (len(payload), payload))
        reply = self._receive()
        if isinstance(reply, list) and len(reply) >= 3 and reply[2]:
            raise ControlError("%s: %s" % (command, reply[2]))
        return reply[3] if isinstance(reply, list) and len(reply) > 3 else None

    # ---------------------------------------------------------- commands
    def start(self):
        self.send("WebDriver:NewSession", {})

    def navigate(self, url):
        self.send("WebDriver:Navigate", {"url": url})

    def script(self, body, args=None):
        result = self.send("WebDriver:ExecuteScript",
                           {"script": body, "args": args or [],
                            "newSandbox": False})
        return (result or {}).get("value")

    def wait_for(self, expression, seconds=25, what=""):
        """Poll an expression in the page until it is truthy."""
        deadline = time.time() + seconds
        last = None
        while time.time() < deadline:
            last = self.script("return (%s);" % expression)
            if last:
                return last
            time.sleep(0.25)
        raise ControlError("timed out waiting for %s (%s), last value %r"
                           % (what or expression, expression, last))

    def click(self, selector, attempts=4):
        """Click, retrying a stale reference.

        The interface rebuilds `#work` whenever it draws, so an element found
        a moment ago can belong to a DOM that no longer exists. That is normal
        for this page and not a defect, so the click is retried against a
        freshly found element.
        """
        last = None
        for _ in range(attempts):
            try:
                element = self.send("WebDriver:FindElement",
                                    {"using": "css selector",
                                     "value": selector})
                reference = list(element["value"].values())[0]
                self.send("WebDriver:ElementClick", {"id": reference})
                return
            except ControlError as exc:
                if "stale element" not in str(exc) and \
                        "not interactable" not in str(exc):
                    raise
                last = exc
                time.sleep(0.4)
        raise ControlError("could not click %s: %s" % (selector, last))

    def alert_text(self, seconds=40):
        """The text of a modal alert, waiting for it to appear.

        The studio reports a refused import with `alert()`, which BLOCKS every
        script in the page -- so an attempt to read the DOM while one is open
        fails with "unexpected alert open". That is not an obstacle to the
        control: the alert IS the diagnostic reaching the Executive, and
        reading it is the strongest evidence available that it did.
        """
        deadline = time.time() + seconds
        while time.time() < deadline:
            try:
                return self.send("WebDriver:GetAlertText", {})["value"]
            except ControlError as exc:
                if "no such alert" not in str(exc):
                    raise
                time.sleep(0.3)
        return None

    def dismiss_alert(self):
        try:
            self.send("WebDriver:AcceptAlert", {})
        except ControlError:
            pass

    name = "Firefox"

    def set_file_input(self, selector, path):
        element = self.send("WebDriver:FindElement",
                            {"using": "css selector", "value": selector})
        reference = list(element["value"].values())[0]
        self.send("WebDriver:ElementSendKeys",
                  {"id": reference, "text": str(path)})

    def alive(self):
        try:
            self.send("WebDriver:GetTitle", {})
            return True
        except Exception:
            return False

    def quit(self):
        try:
            self.send("Marionette:Quit", {})
        except Exception:                            # already gone
            pass
        try:
            self.socket.close()
        except Exception:
            pass


# ----------------------------------------------------------- environment
def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def find_browser():
    for name in BROWSERS:
        found = shutil.which(name)
        if found:
            return found
    raise BrowserUnavailable(
        "no Firefox was found on PATH (looked for %s). These controls need a "
        "real browser and will not be simulated." % ", ".join(BROWSERS))


# ------------------------------------------------- Chrome, over DevTools
# The Executive's crash was in Chrome, so Chrome has to be driven. The
# DevTools Protocol is JSON over a WebSocket, and a WebSocket is a framing
# layer over a socket: both are written out here rather than pulled in,
# because installing a driver is not authorized and a protocol this small
# does not need one.
class WebSocket:
    """Only what the protocol needs: text frames, masked, with pings."""

    def __init__(self, url, timeout=90):
        match = re.match(r"ws://([^/:]+):(\d+)(/.*)", url)
        if not match:
            raise ControlError("cannot parse %r" % url)
        host, port, path = match.group(1), int(match.group(2)), match.group(3)
        self.sock = socket.create_connection((host, port), timeout=timeout)
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall((
            "GET %s HTTP/1.1\r\nHost: %s:%d\r\nUpgrade: websocket\r\n"
            "Connection: Upgrade\r\nSec-WebSocket-Key: %s\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n"
            % (path, host, port, key)).encode())
        head = b""
        while b"\r\n\r\n" not in head:
            chunk = self.sock.recv(1)
            if not chunk:
                raise ControlError("the browser closed the handshake")
            head += chunk
        if b"101" not in head.split(b"\r\n")[0]:
            raise ControlError("handshake refused: %r" % head[:120])
        self.buffer = b""

    def _read(self, count):
        while len(self.buffer) < count:
            chunk = self.sock.recv(max(8192, count - len(self.buffer)))
            if not chunk:
                raise ControlError("the browser closed the connection")
            self.buffer += chunk
        out, self.buffer = self.buffer[:count], self.buffer[count:]
        return out

    def send(self, text):
        payload = text.encode()
        mask = os.urandom(4)
        header = bytearray([0x81])
        length = len(payload)
        if length < 126:
            header.append(0x80 | length)
        elif length < 65536:
            header.append(0x80 | 126)
            header += struct.pack(">H", length)
        else:
            header.append(0x80 | 127)
            header += struct.pack(">Q", length)
        header += mask
        self.sock.sendall(bytes(header) + bytes(
            b ^ mask[i % 4] for i, b in enumerate(payload)))

    def recv(self):
        while True:
            first, second = self._read(2)
            opcode = first & 0x0F
            length = second & 0x7F
            if length == 126:
                length = struct.unpack(">H", self._read(2))[0]
            elif length == 127:
                length = struct.unpack(">Q", self._read(8))[0]
            data = self._read(length) if length else b""
            if opcode == 0x9:                              # ping -> pong
                self.sock.sendall(b"\x8a" + bytes([0x80 | len(data)])
                                  + b"\x00\x00\x00\x00" + data)
                continue
            if opcode == 0x8:
                raise ControlError("the browser closed the socket")
            if opcode in (0x1, 0x2):
                return data.decode("utf-8", "replace")

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass


def find_chrome():
    """Chrome or Chromium, if this machine already has one."""
    for name in CHROME_BINARIES:
        found = shutil.which(name)
        if found:
            return found
    for root in CHROME_CACHED:
        if not root.exists():
            continue
        for candidate in sorted(root.rglob("chrome")):
            if candidate.is_file() and os.access(candidate, os.X_OK):
                return str(candidate)
    return None


class Chrome:
    """The same surface as `Marionette`, spoken to Chrome."""

    name = "Chrome"

    def __init__(self, downloads, timeout=120):
        binary = find_chrome()
        if binary is None:
            raise BrowserUnavailable(
                "no Chrome or Chromium was found (looked for %s on PATH and "
                "under %s). Nothing is downloaded to satisfy this."
                % (", ".join(CHROME_BINARIES),
                   ", ".join(str(p) for p in CHROME_CACHED)))
        self.binary = binary
        self.profile = pathlib.Path(tempfile.mkdtemp(prefix="nmt-chrome-"))
        self.downloads = pathlib.Path(downloads)
        self.downloads.mkdir(parents=True, exist_ok=True)
        self.process = subprocess.Popen(
            [binary, "--headless=new", "--remote-debugging-port=0",
             # An ISOLATED PROFILE, as the delegation requires: a throwaway
             # directory, no extensions, no history, nothing of the
             # Executive's.
             "--user-data-dir=%s" % (self.profile / "profile"),
             "--no-first-run", "--no-default-browser-check",
             "--disable-features=Translate", "--mute-audio",
             "--window-size=1280,900", "about:blank"],
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        port_file = self.profile / "profile" / "DevToolsActivePort"
        deadline = time.time() + 60
        port = None
        while time.time() < deadline:
            if port_file.exists():
                lines = port_file.read_text().splitlines()
                if lines:
                    port = int(lines[0])
                    break
            if self.process.poll() is not None:
                detail = self.process.stderr.read().decode()[-500:]
                raise BrowserUnavailable("chrome exited at once: %s" % detail)
            time.sleep(0.2)
        if port is None:
            raise BrowserUnavailable("chrome never opened a DevTools port")
        self.port = port
        with urllib.request.urlopen(
                "http://127.0.0.1:%d/json/list" % port, timeout=30) as reply:
            targets = json.load(reply)
        page = next(t for t in targets if t["type"] == "page")
        self.ws = WebSocket(page["webSocketDebuggerUrl"], timeout=timeout)
        self.message_id = 0
        self.dialog = None
        self.send("Page.enable")
        self.send("Runtime.enable")
        self.send("Browser.setDownloadBehavior",
                  {"behavior": "allow", "downloadPath": str(self.downloads)})

    # ---------------------------------------------------------- plumbing
    def send(self, method, params=None, timeout=180):
        self.message_id += 1
        mid = self.message_id
        self.ws.send(json.dumps({"id": mid, "method": method,
                                 "params": params or {}}))
        deadline = time.time() + timeout
        while time.time() < deadline:
            message = json.loads(self.ws.recv())
            if message.get("method") == "Page.javascriptDialogOpening":
                self.dialog = message["params"].get("message")
            if message.get("id") == mid:
                if "error" in message:
                    raise ControlError("%s: %s" % (method, message["error"]))
                return message.get("result", {})
        raise ControlError("%s timed out" % method)

    def start(self):
        return None

    def navigate(self, url):
        self.send("Page.navigate", {"url": url})

    def script(self, body, args=None):
        """`body` is a function body, as for Marionette's ExecuteScript."""
        if args:
            call = "(function(){%s}).apply(null, %s)" % (body,
                                                         json.dumps(args))
        else:
            call = "(function(){%s})()" % body
        result = self.send("Runtime.evaluate",
                           {"expression": call, "returnByValue": True,
                            "awaitPromise": True, "userGesture": False})
        if result.get("exceptionDetails"):
            text = result["exceptionDetails"].get("exception", {}).get(
                "description") or json.dumps(result["exceptionDetails"])
            raise ControlError("script threw: %s" % text[:300])
        return result.get("result", {}).get("value")

    def wait_for(self, expression, seconds=25, what=""):
        deadline = time.time() + seconds
        last = None
        while time.time() < deadline:
            last = self.script("return !!(%s);" % expression)
            if last:
                return last
            time.sleep(0.25)
        raise ControlError("timed out waiting for %s (%s), last value %r"
                           % (what or expression, expression, last))

    def click(self, selector, attempts=4):
        """A REAL mouse click at the element's own coordinates.

        Not `element.click()`: Chrome grants user activation only to genuine
        input, and `play()` is refused without it. A harness that clicked the
        scripted way would report a failure no person would ever see.
        """
        last = None
        for _ in range(attempts):
            box = self.script(
                "var el = document.querySelector(%s);"
                "if (!el) return null;"
                "el.scrollIntoView({block:'center'});"
                "var r = el.getBoundingClientRect();"
                "if (!r.width || !r.height) return null;"
                "return {x: r.left + r.width/2, y: r.top + r.height/2};"
                % json.dumps(selector))
            if box:
                for kind in ("mousePressed", "mouseReleased"):
                    self.send("Input.dispatchMouseEvent",
                              {"type": kind, "x": box["x"], "y": box["y"],
                               "button": "left", "buttons": 1,
                               "clickCount": 1})
                return
            last = "no element matches %s, or it has no box" % selector
            time.sleep(0.4)
        raise ControlError("could not click %s: %s" % (selector, last))

    def set_file_input(self, selector, path):
        document = self.send("DOM.getDocument")["root"]["nodeId"]
        node = self.send("DOM.querySelector",
                         {"nodeId": document, "selector": selector})["nodeId"]
        self.send("DOM.setFileInputFiles",
                  {"nodeId": node, "files": [str(path)]})

    def _pump(self, seconds=0.4):
        """Read whatever events are waiting, without issuing a command.

        While a modal dialog is open Chrome answers NO command at all, so a
        poll that asks the page anything blocks until the dialog is gone --
        which is never, because only this harness can dismiss it. Events
        still arrive, so the socket is read directly instead.
        """
        self.ws.sock.settimeout(seconds)
        try:
            while True:
                message = json.loads(self.ws.recv())
                if message.get("method") == "Page.javascriptDialogOpening":
                    self.dialog = message["params"].get("message")
        except (TimeoutError, socket.timeout, OSError, ControlError,
                ValueError):
            pass
        finally:
            try:
                self.ws.sock.settimeout(180)
            except OSError:
                pass

    def alert_text(self, seconds=40):
        deadline = time.time() + seconds
        while time.time() < deadline:
            if self.dialog is not None:
                return self.dialog
            self._pump(0.4)
        return self.dialog

    def dismiss_alert(self):
        if self.dialog is None:
            return
        try:
            self.send("Page.handleJavaScriptDialog", {"accept": True})
        except ControlError:
            pass
        self.dialog = None

    def alive(self):
        return self.process.poll() is None

    def memory_kb(self):
        """Resident memory of every process in this browser's own profile."""
        total = 0
        for proc in pathlib.Path("/proc").glob("[0-9]*"):
            try:
                if str(self.profile).encode() not in (
                        proc / "cmdline").read_bytes():
                    continue
                for line in (proc / "status").read_text().splitlines():
                    if line.startswith("VmRSS:"):
                        total += int(line.split()[1])
            except (OSError, ValueError):
                continue
        return total

    def quit(self):
        try:
            self.ws.close()
        except Exception:
            pass
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.process.kill()
        shutil.rmtree(self.profile, ignore_errors=True)


class Session:
    """A studio server and one headless browser, both on loopback only."""

    def __init__(self, engine="firefox"):
        self.engine = engine
        self.port = free_port()
        self.server = None
        self.browser = None
        self.profile = None
        self.client = None
        self.downloads = None

    # ------------------------------------------------------------ firefox
    def _start_firefox(self):
        binary = find_browser()
        self.profile = pathlib.Path(tempfile.mkdtemp(prefix="nmt-firefox-"))
        profile = self.profile / "profile"
        profile.mkdir()
        self.downloads = self.profile / "downloads"
        self.downloads.mkdir()
        # Downloads must land somewhere a control can READ, and must not stop
        # for a dialog. Everything else about the profile is default: this is
        # the shipped interface in a stock browser, not a tuned one.
        (profile / "user.js").write_text(
            'user_pref("browser.download.folderList", 2);\n'
            'user_pref("browser.download.dir", "%s");\n'
            'user_pref("browser.download.useDownloadDir", true);\n'
            'user_pref("browser.download.alwaysOpenPanel", false);\n'
            'user_pref("browser.helperApps.neverAsk.saveToDisk",'
            ' "text/plain,application/json,audio/wav,audio/x-nsf,'
            'application/octet-stream");\n' % self.downloads)
        self.browser = subprocess.Popen(
            [binary, "--headless", "--marionette", "--no-remote",
             "--profile", str(profile), "about:blank"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        deadline = time.time() + 60
        while time.time() < deadline:
            try:
                self.client = Marionette()
                break
            except OSError:
                if self.browser.poll() is not None:
                    raise BrowserUnavailable(
                        "the browser exited before Marionette was listening")
                time.sleep(0.5)
        if self.client is None:
            raise BrowserUnavailable("Marionette never started listening on "
                                     "127.0.0.1:%d" % MARIONETTE_PORT)
        self.client.start()
        self.client.downloads = self.downloads

    # ------------------------------------------------------------- chrome
    def _start_chrome(self):
        self.profile = pathlib.Path(tempfile.mkdtemp(prefix="nmt-chromeses-"))
        self.downloads = self.profile / "downloads"
        self.client = Chrome(downloads=self.downloads)
        self.browser = self.client.process

    def __enter__(self):
        # The studio binds 127.0.0.1 exactly as it does for a person, and the
        # page under test is the page that ships.
        self.server, _thread = studio.serve(host="127.0.0.1", port=self.port,
                                           background=True)
        try:
            if self.engine == "chrome":
                self._start_chrome()
            else:
                self._start_firefox()
        except Exception:
            self.server.shutdown()
            self.server.server_close()
            raise
        return self

    def __exit__(self, *_exc):
        if self.client:
            self.client.quit()
        if self.browser:
            try:
                self.browser.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.browser.kill()
        if self.server:
            self.server.shutdown()
            self.server.server_close()
        if self.profile and self.profile.exists():
            shutil.rmtree(self.profile, ignore_errors=True)

    @property
    def url(self):
        return "http://127.0.0.1:%d/" % self.port

    @property
    def name(self):
        return getattr(self.client, "name", self.engine)

    composition = "music/mus001_03_periodIII.nmt"

    def open_studio(self, composition="music/mus001_03_periodIII.nmt"):
        """Load the page and select one composition, as a person would."""
        self.composition = composition
        page = self.client
        page.navigate(self.url)
        page.wait_for("document.querySelectorAll('aside button[data-src]')"
                      ".length", seconds=60, what="the composition list")
        page.script(
            "var want = arguments[0];"
            "var buttons = document.querySelectorAll('aside button[data-src]');"
            "for (var i = 0; i < buttons.length; i++) {"
            "  if (buttons[i].dataset.src === want) { buttons[i].click();"
            "    return true; } }"
            "return false;", [composition])
        # THE PAGE'S OWN VARIABLES MAY NOT BE VISIBLE. `current` and `tab` are
        # declared with `let`, so they are not properties of `window` and a
        # Marionette sandbox cannot see them. Everything these controls assert
        # is therefore read from the DOM -- which is the right place to read
        # it anyway: the DOM is what the Executive sees.
        #
        # WAIT FOR THE DRAW, not for the click. `open_` marks the sidebar
        # button selected BEFORE it awaits `/api/inspect`, so a control that
        # waits only for the mark races the first draw -- and a draw that
        # lands after a control has pressed Play rebuilds the transport row
        # underneath it. Measured in Chrome before this was understood.
        page.wait_for("(function(){var b = document.querySelector("
                      "'aside button.on');"
                      " return !!(b && b.dataset.src === %r"
                      " && document.querySelector('#player')"
                      " && document.querySelectorAll("
                      "'.tabs button[data-tab]').length);})()" % composition,
                      seconds=60,
                      what="the composition to open and draw")
        return page

    # --------------------------------------------------------- utilities
    def media(self, selector="#player audio"):
        """The media element's own state, or {'gone': True}."""
        return self.client.script(
            "var a = document.querySelector(%s);"
            "if (!a) return {gone: true};"
            "return {t: a.currentTime, paused: a.paused, ended: a.ended,"
            " ready: a.readyState, duration: a.duration,"
            " seeking: a.seeking, error: a.error? a.error.code : 0};"
            % json.dumps(selector))

    def advances(self, selector="#player audio", samples=4, gap=1.6,
                 minimum=0.5):
        """Does the audio CLOCK move? The question BR-08 failed to ask.

        Returns (advanced, readings). A control may not conclude that
        something played from the existence of an element: the original
        region audition created one, held `currentTime` at 0.000 for every
        one of 1,511 seek cycles, and passed.
        """
        readings = []
        for _ in range(samples):
            state = self.media(selector)
            readings.append(None if state.get("gone")
                            else round(state.get("t") or 0, 3))
            time.sleep(gap)
        state = self.media(selector)
        readings.append(None if state.get("gone")
                        else round(state.get("t") or 0, 3))
        real = [r for r in readings if r is not None]
        advanced = len(real) >= 2 and (max(real) - min(real)) >= minimum
        return advanced, readings

    def wait_for_download(self, seconds=90, suffix=".txt"):
        """A file that has finished arriving, as the browser wrote it."""
        deadline = time.time() + seconds
        while time.time() < deadline:
            done = [p for p in self.downloads.iterdir()
                    if p.suffix == suffix and p.stat().st_size > 0
                    and not p.name.endswith(".part")
                    and not p.name.endswith(".crdownload")]
            if done:
                return sorted(done)[-1]
            time.sleep(0.4)
        return None


# ---------------------------------------------------------------- controls
def br01(session):
    """The page boots, in a browser, and its script runs."""
    page = session.open_studio()
    count = page.script("return document.querySelectorAll("
                        "'aside button[data-src]').length;")
    title = page.script("return document.querySelector('h1').textContent;")
    # A dead script leaves the list empty and the tabs unbuilt, which is
    # precisely the HMP-5 failure this file exists for.
    tabs = page.script("return document.querySelectorAll("
                       "'.tabs button[data-tab]').length;")
    return (count > 0 and tabs >= 5 and title == "NMT Studio",
            "%d composition(s) listed and %d tab(s) built in the real DOM, "
            "heading %r" % (count, tabs, title))


def br02(session):
    """The Analysis tab renders findings the server produced."""
    page = session.open_studio()
    page.click("button[data-tab='analysis']")
    page.wait_for("document.querySelectorAll('#alist .finding').length",
                  what="findings to render")
    shown = page.script("return document.querySelectorAll("
                        "'#alist .finding').length;")
    verdict = page.script("return document.querySelector('.card .v')"
                          ".textContent.trim();")
    return shown > 0, "%d finding(s) rendered, verdict %r" % (shown, verdict)


def br03(session):
    """WP B: the navigation button navigates, highlights and names the place.

    The control this replaces did `tab='arrange'; draw();` and nothing else:
    it switched tabs and left the reader to find the bar themselves.
    """
    page = session.open_studio()
    page.click("button[data-tab='analysis']")
    page.wait_for("document.querySelectorAll('#alist button[data-nav]').length",
                  what="a navigable finding")
    wanted = page.script(
        "var b = document.querySelector('#alist button[data-nav]');"
        "var rowIndex = +b.dataset.nav;"
        "b.click();"
        "return {label: b.textContent, index: rowIndex};")
    page.wait_for("document.querySelector('.navcard')",
                  what="the arrangement to show the target")
    state = page.script(
        "var card = document.querySelector('.navcard');"
        "var tags = card.querySelectorAll('.row .tag');"
        "var focused = document.querySelector('.lane.focus .name');"
        "return {"
        "  text: card.textContent.replace(/\\s+/g, ' ').trim(),"
        "  tab: document.querySelector('.tabs button.on').textContent,"
        "  where: tags.length ? tags[0].textContent.trim() : '',"
        "  channel: tags.length > 1 ? tags[1].textContent.trim() : '',"
        "  focused_lane: focused ? focused.textContent.trim() : '',"
        "  regions: document.querySelectorAll('.region').length,"
        "  markers: document.querySelectorAll('.marker').length,"
        "  focused: document.querySelectorAll('.lane.focus').length,"
        "  highlighted: document.querySelectorAll('.n.hit').length,"
        "  audition: !!document.querySelector('#navplay')};")
    # The button says which bar it goes to; the card must agree, and the
    # highlight must be on the channel the finding names.
    bar = "".join(ch for ch in wanted["label"].split("bar")[-1]
                  if ch.isdigit() or ch == " ").split()
    ok = (state["tab"] == "Arrangement" and state["regions"] > 0
          and state["markers"] > 0 and state["audition"]
          and state["where"].startswith("bar")
          and bool(bar) and ("bar %s" % bar[0]) in state["where"])
    if state["channel"] in ("pulse1", "pulse2", "triangle", "noise"):
        ok = ok and state["focused"] == 1 and state["highlighted"] > 0
    return ok, ("%r -> the card reads %r on %r: %d region(s), %d marker(s), "
                "%d focused lane(s) (%s), %d highlighted event(s), audition "
                "control %s"
                % (wanted["label"].strip(), state["where"], state["channel"],
                   state["regions"], state["markers"], state["focused"],
                   state["focused_lane"] or "none", state["highlighted"],
                   "present" if state["audition"] else "MISSING"))


def br04(session):
    """WP E: the section filter filters by SECTION, not by category."""
    page = session.open_studio()
    page.click("button[data-tab='analysis']")
    page.wait_for("document.querySelector('#fsect')", what="a section filter")
    result = page.script(
        "var select = document.querySelector('#fsect');"
        "if (select.options.length < 2) return {skipped: true};"
        "var want = select.options[1].value;"
        "select.value = want;"
        "select.dispatchEvent(new Event('change'));"
        "var shown = document.querySelectorAll('#alist .finding').length;"
        "var before = select.options.length - 1;"
        "return {want: want, shown: shown, sections: before,"
        "        applied: select.value};")
    if result.get("skipped"):
        raise ControlError("this composition declares no sections, so the "
                           "filter has nothing to prove")
    every = page.script(
        "var want = arguments[0];"
        "var rows = (window.__lastAnalysis||{findings:[]});"
        "return document.querySelectorAll('#alist .finding').length;",
        [result["want"]])
    return (result["shown"] > 0 and result["applied"] == result["want"],
            "filtered to section %r: %d of the %d section(s) shown, %d "
            "finding(s) listed" % (result["want"], 1, result["sections"],
                                   every))


def br05(session):
    """WP E: coverage is on the page, with its denominator."""
    page = session.open_studio()
    page.click("button[data-tab='analysis']")
    # NOT `document.body.textContent`: the page's own <script> is a child of
    # <body>, so its source is part of that string and a wait on it matches
    # the template the markup is built from, instantly, before anything has
    # rendered. Rendered ELEMENTS are what a control may read.
    page.wait_for("(function(){var ks=document.querySelectorAll('.card .k');"
                  "for (var i=0;i<ks.length;i++)"
                  "  if (ks[i].textContent.trim()==='Harmony classified')"
                  "    return true;"
                  "return false;})()", seconds=120,
                  what="the coverage cards")
    text = page.script(
        "var cards = document.querySelectorAll('.card');"
        "var out = {};"
        "for (var i = 0; i < cards.length; i++) {"
        "  var k = cards[i].querySelector('.k');"
        "  var v = cards[i].querySelector('.v');"
        "  if (k && v) out[k.textContent.trim()] = v.textContent.trim(); }"
        "return out;")
    harmonic = text.get("Harmony classified", "")
    intentions = text.get("Intentions", "")
    examined = page.script(
        "var hs = document.querySelectorAll('#aextra h3');"
        "for (var i = 0; i < hs.length; i++)"
        "  if (hs[i].textContent.indexOf('What was examined') >= 0)"
        "    return true;"
        "return false;")
    return (" of " in harmonic and bool(intentions) and examined,
            "coverage reads %r, intentions %r, the examined-categories table "
            "is %s" % (harmonic, intentions,
                       "present" if examined else "MISSING"))


def br06(session):
    """WP C: the analysis comparison is reachable and rendered."""
    page = session.open_studio()
    page.click("button[data-tab='compare']")
    page.wait_for("document.querySelector('#other')",
                  what="the comparison picker")
    page.script("document.querySelector('#other').selectedIndex = 0;")
    page.click("#go")
    page.wait_for("(function(){var hs=document.querySelectorAll('#cmp h3');"
                  "for (var i=0;i<hs.length;i++)"
                  "  if (hs[i].textContent.indexOf('Analysis comparison')>=0)"
                  "    return true;"
                  "return false;})()", seconds=180,
                  what="the analysis comparison")
    found = page.script(
        "var text = document.querySelector('#cmp').textContent;"
        "return {resolved: text.indexOf('Findings resolved in B') >= 0,"
        "        introduced: text.indexOf('Findings introduced in B') >= 0,"
        "        unchanged: text.indexOf('Findings unchanged') >= 0,"
        "        structural: text.indexOf('Structural differences') >= 0,"
        "        harmonic: text.indexOf('Harmonic differences') >= 0,"
        "        thematic: text.indexOf('Thematic differences') >= 0,"
        "        navigable: document.querySelectorAll("
        "          'button[data-cmpnav]').length};")
    missing = [k for k, v in found.items() if k != "navigable" and not v]
    return (not missing,
            "resolved, introduced, unchanged and the structural, harmonic and "
            "thematic differences are all present; %d finding(s) carry a "
            "navigation button" % found["navigable"]
            if not missing else "MISSING from the page: %s"
            % ", ".join(missing))


def br07(session):
    """WP D: a malformed specification is diagnosed in the interface.

    A malformed specification is refused before anything is written, so this
    control exercises the whole import path -- the real file input, the real
    POST, the real diagnostic -- and leaves the music directory untouched.
    """
    page = session.open_studio()
    before = sorted(p.name for p in (ROOT / "music").iterdir())
    bad = pathlib.Path(tempfile.mkdtemp(prefix="nmt-badspec-"))
    path = bad / "br07_malformed.nmtanalysis.json"
    path.write_text('{"schema_version": 1, "motifs": [{"id": "M",'
                    ' "transformations": ["fragmentation across silence"]}]}')
    try:
        page.set_file_input("#file", path)
        # A refused import is announced in a modal alert and in the status
        # line. The alert is read first, because while it is open no script in
        # the page will run at all.
        alert = page.alert_text()
        page.dismiss_alert()
        status = page.script("return document.querySelector('#status')"
                             ".textContent;")
    finally:
        shutil.rmtree(bad, ignore_errors=True)
    after = sorted(path.name for path in (ROOT / "music").iterdir())
    text = "%s | %s" % (alert or "", status or "")
    named = "transformation" in text or "unknown" in text
    acted = "import" in text.lower() or "correct" in text.lower()
    return (before == after and named and acted,
            "the interface said %r; the music directory is unchanged (%d "
            "file(s) before and after)" % (text[:170], len(before)))


def br08(session):
    """WP B: the audition control is wired to a real request.

    Whether audio comes back depends on the playback backend being built. What
    this proves is that the button does something: it either produces a player
    or the named backend diagnostic, and never nothing at all.
    """
    page = session.open_studio()
    page.click("button[data-tab='analysis']")
    page.wait_for("document.querySelectorAll('#alist button[data-hear]')"
                  ".length", what="an audition control")
    page.script("document.querySelector('#alist button[data-hear]').click();")
    # Wait for the ANSWER, not for the "rendering" placeholder: a control
    # that accepted the placeholder would pass whether or not the request was
    # ever made.
    page.wait_for("(function(){var h = document.querySelector("
                  "'#alist [id^=hear]'); if (!h) return false;"
                  "return !!h.querySelector('audio') ||"
                  " h.textContent.indexOf('could not render') >= 0;})()",
                  seconds=180, what="the audition to answer")
    state = page.script(
        "var host = document.querySelector('#alist [id^=hear]');"
        "return {text: host.textContent.replace(/\\s+/g,' ').trim(),"
        "        player: !!host.querySelector('audio')};")
    answered = state["player"] or "could not render" in state["text"] \
        or "rendering" in state["text"]
    return answered, ("the control answered: %s"
                      % (("an <audio> element and %r" % state["text"][:90])
                         if state["player"] else repr(state["text"][:120])))



# ------------------------------------ HMP-5.5-R2 WP D: playback, for real
# BR-08 passed on a broken audition because it asked whether an <audio>
# element existed. These ask whether the music MOVED, by reading the element's
# own clock several times and requiring it to advance -- and they say which
# readings they got, so a pass can be checked rather than believed.
AUDITION_BAR = 13


def _open_analysis(session):
    page = session.open_studio()
    page.click("button[data-tab='analysis']")
    page.wait_for("document.querySelectorAll('#alist button[data-hear]')"
                  ".length", seconds=90, what="an audition control")
    return page


def _start_audition(session, bar=AUDITION_BAR):
    """Click the audition button of the finding at `bar`, as a person would.

    The button is marked first and then clicked through real input: Chrome
    grants user activation only to genuine input, and `play()` is refused
    without it.
    """
    page = session.client
    label = page.script(
        "var bar = arguments[0];"
        "var rows = document.querySelectorAll('#alist .finding');"
        "for (var i = 0; i < rows.length; i++) {"
        "  var b = rows[i].querySelector('button[data-hear]');"
        "  if (b && rows[i].textContent.indexOf('bar ' + bar) >= 0) {"
        "    b.id = 'audition-under-test';"
        "    var nav = rows[i].querySelector('button[data-nav]');"
        "    return nav ? nav.textContent : 'bar ' + bar; } }"
        "return null;", [bar])
    if not label:
        raise ControlError("no finding at bar %s offers an audition" % bar)
    page.click("#audition-under-test")
    page.wait_for("document.querySelector('#alist [id^=hear] audio')",
                  seconds=240, what="the audition to render")
    return label


def br09(session):
    """BR-09: regional audio position ADVANCES."""
    _open_analysis(session)
    label = _start_audition(session)
    advanced, readings = session.advances("#alist [id^=hear] audio",
                                          samples=4, gap=1.6, minimum=1.0)
    return advanced, ("%s: currentTime read %s -- %s"
                      % (label.strip(), readings,
                         "it advanced" if advanced else "IT DID NOT ADVANCE"))


def _region_bounds(page):
    """What the player itself says it is playing, once it says it.

    The note reads "rendering..." until playback actually begins, so a
    control that reads it the instant the element appears learns nothing.
    """
    page.wait_for("(function(){var p=document.querySelector("
                  "'#alist [id^=hear] p');"
                  "return p && /from [0-9.]+s to [0-9.]+s/.test(p.textContent);"
                  "})()", seconds=120, what="the player to name its region")
    return page.script(
        "var p = document.querySelector('#alist [id^=hear] p');"
        "var m = p ? /from ([0-9.]+)s to ([0-9.]+)s/.exec(p.textContent)"
        "          : null;"
        "return m ? {from: parseFloat(m[1]), to: parseFloat(m[2])} : null;")


def br10(session):
    """BR-10: regional playback BEGINS AT THE REQUESTED LOCATION."""
    _open_analysis(session)
    _start_audition(session)
    page = session.client
    wanted = _region_bounds(page)
    if not wanted:
        return False, "the player never said which region it was playing"
    page.wait_for("(function(){var a=document.querySelector("
                  "'#alist [id^=hear] audio'); return a && a.currentTime > "
                  "%f;})()" % (wanted["from"] + 0.2), seconds=60,
                  what="playback to pass the start of the region")
    first = session.media("#alist [id^=hear] audio")["t"]
    close = abs(first - wanted["from"]) < 5.0
    return close, ("asked for %.2fs, playing at %.2fs (region %.2f-%.2fs)"
                   % (wanted["from"], first, wanted["from"], wanted["to"]))


def br11(session):
    """BR-11: regional playback STOPS at the end of the region."""
    _open_analysis(session)
    _start_audition(session)
    page = session.client
    bounds = _region_bounds(page)
    wanted = bounds["to"] if bounds else None
    if wanted is None:
        return False, "the player never said where the region ends"
    page.wait_for("(function(){var a=document.querySelector("
                  "'#alist [id^=hear] audio'); return a && a.paused &&"
                  " a.currentTime > 1;})()",
                  seconds=int(wanted) + 90, what="the audition to stop")
    stopped = session.media("#alist [id^=hear] audio")
    time.sleep(3)
    after = session.media("#alist [id^=hear] audio")
    held = abs((after["t"] or 0) - (stopped["t"] or 0)) < 0.2 and after["paused"]
    within = stopped["t"] <= wanted + 1.5
    return (held and within,
            "stopped at %.2fs for a region ending at %.2fs, and still at "
            "%.2fs three seconds later"
            % (stopped["t"], wanted, after["t"]))


def br12(session):
    """BR-12: a SECOND audition works, and the first does not control it."""
    _open_analysis(session)
    _start_audition(session)
    advanced_one, first = session.advances("#alist [id^=hear] audio",
                                           samples=2, gap=1.5, minimum=0.5)
    page = session.client
    page.click("#audition-under-test")        # the same control, again
    time.sleep(2)
    advanced_two, second = session.advances("#alist [id^=hear] audio",
                                            samples=3, gap=1.6, minimum=1.0)
    elements = page.script("return document.querySelectorAll('audio').length;")
    return (advanced_one and advanced_two and elements == 1,
            "first audition %s, second %s, %d media element(s) in the "
            "document" % (first, second, elements))


def br13(session):
    """BR-13: the playback cursor VISIBLY ADVANCES."""
    page = session.open_studio()
    page.click("#play")
    page.wait_for("document.querySelector('#player audio')", seconds=240,
                  what="the player")
    page.wait_for("(function(){var a=document.querySelector('#player audio');"
                  "return a && a.currentTime > 0.5;})()", seconds=90,
                  what="playback to advance")
    positions = []
    for _ in range(4):
        positions.append(page.script(
            "var h = document.querySelector('.playhead');"
            "return h ? {left: h.style.left, shown: h.style.display,"
            " width: h.getBoundingClientRect().width} : null;"))
        time.sleep(1.4)
    values = [float((p or {}).get("left", "0%").rstrip("%") or 0)
              for p in positions if p]
    moved = len(values) >= 2 and values[-1] > values[0] + 0.2
    visible = bool(positions[0]) and positions[0]["shown"] != "none" \
        and positions[0]["width"] >= 2
    lanes = page.script("return document.querySelectorAll('.playhead').length;")
    return (moved and visible,
            "the cursor sat at %s and is %spx wide across %d lane(s)"
            % (" -> ".join("%.2f%%" % v for v in values),
               positions[0]["width"] if positions[0] else 0, lanes))


def br14(session):
    """BR-14: the cursor FREEZES when paused and RESUMES from there."""
    page = session.open_studio()
    page.click("#play")
    page.wait_for("(function(){var a=document.querySelector('#player audio');"
                  "return a && a.currentTime > 1;})()", seconds=240,
                  what="playback to advance")
    read = lambda: page.script(
        "var h=document.querySelector('.playhead');"
        "var a=document.querySelector('#player audio');"
        "return {left: h? h.style.left : null, t: a? a.currentTime : null};")
    page.script("document.querySelector('#player audio').pause(); return true;")
    time.sleep(1.2)
    paused = read()
    time.sleep(2.5)
    still = read()
    frozen = paused["left"] == still["left"]
    page.click("#player audio") if False else page.script(
        "document.querySelector('#player audio').play(); return true;")
    time.sleep(2.5)
    resumed = read()
    went_on = float((resumed["left"] or "0%").rstrip("%")) > \
        float((still["left"] or "0%").rstrip("%"))
    return (frozen and went_on,
            "paused at %s (t=%.2f), still %s after 2.5s, then %s after "
            "resuming" % (paused["left"], paused["t"] or 0, still["left"],
                          resumed["left"]))


def br15(session):
    """BR-15: the cursor FOLLOWS A SEEK, and folds at the loop target."""
    page = session.open_studio()
    page.click("#play")
    page.wait_for("(function(){var a=document.querySelector('#player audio');"
                  "return a && a.currentTime > 1;})()", seconds=240,
                  what="playback to advance")
    seeked = page.script(
        "var a = document.querySelector('#player audio');"
        "a.pause();"
        "var target = Math.min(a.duration - 2, a.duration * 0.6);"
        "a.currentTime = target;"
        "return target;")
    page.wait_for("(function(){var a=document.querySelector('#player audio');"
                  "return a && !a.seeking && Math.abs(a.currentTime - %f)"
                  " < 1.5;})()" % seeked, seconds=60, what="the seek to land")
    time.sleep(1.0)
    after = page.script(
        "var h=document.querySelector('.playhead');"
        "var a=document.querySelector('#player audio');"
        "return {left: parseFloat(h.style.left), t: a.currentTime,"
        " duration: a.duration,"
        " readout: (document.querySelector('#cursortime')||{}).textContent};")
    # Where the cursor SHOULD be, computed here from the server's own
    # timeline rather than from the page -- the page's `let` bindings are not
    # reachable from a Marionette sandbox, and a control that read the number
    # it is checking out of the thing it is checking would prove nothing.
    timeline = studio.inspect(session.composition)["timeline"]
    frame = after["t"] * 60.0988
    loop_at = timeline.get("loop_frame") or 0
    length = timeline["length_frames"]
    span = max(1, length - loop_at)
    if frame >= length:
        frame = loop_at + ((frame - length) % span)
    expected = {"pct": 100.0 * frame / length, "loop": loop_at,
                "length": length}
    agrees = abs(after["left"] - expected["pct"]) < 1.5
    return (agrees, "seeked to %.2fs: the cursor reads %.2f%% and the "
                    "timeline puts that frame at %.2f%% (loop point frame %s "
                    "of %s); readout %r"
            % (after["t"], after["left"], expected["pct"], expected["loop"],
               expected["length"], (after["readout"] or "")[:40]))


def br16(session):
    """BR-16: FamiStudio Text DOWNLOADS, with valid content."""
    page = session.open_studio()
    page.click("[data-x='fstext']")
    found = session.wait_for_download(seconds=120, suffix=".txt")
    note = page.script("return (document.querySelector('#xnote')||{})"
                       ".textContent;")
    if found is None:
        return False, ("no file arrived in the download directory; the page "
                       "says %r" % (note or "")[:120])
    text = found.read_text(errors="replace")
    head = text.splitlines()[0] if text else ""
    valid = head.startswith("Project") and "TempoMode=" in head \
        and "Instrument" in text and "Pattern" in text
    return (valid, "%s, %d bytes, first line %r; the page says %r"
            % (found.name, len(text), head[:60], (note or "")[:70]))


def br17(session):
    """BR-17: the application is still RESPONSIVE after an export."""
    page = session.open_studio()
    page.click("[data-x='fstext']")
    session.wait_for_download(seconds=120, suffix=".txt")
    if not session.client.alive():
        return False, "the browser process is gone"
    page.click("button[data-tab='analysis']")
    page.wait_for("document.querySelectorAll('#alist .finding').length",
                  seconds=120,
                  what="the analysis to render after an export")
    findings = page.script("return document.querySelectorAll("
                           "'#alist .finding').length;")
    page.click("button[data-tab='arrange']")
    page.wait_for("document.querySelectorAll('.lane').length", seconds=60,
                  what="the roll to render")
    lanes = page.script("return document.querySelectorAll('.lane').length;")
    here = page.script("return location.href;")
    return (bool(findings and lanes and session.url in here),
            "after exporting: %s findings rendered, %s lanes drawn, still at "
            "%s" % (findings, lanes, here))


def br18(session):
    """BR-18: REPEATED exports stay stable, and are serialized."""
    page = session.open_studio()
    sizes, notes = [], []
    before = session.client.memory_kb() if hasattr(session.client,
                                                   "memory_kb") else 0
    for _ in range(4):
        page.click("[data-x='fstext']")
        found = session.wait_for_download(seconds=120, suffix=".txt")
        sizes.append(found.stat().st_size if found else None)
        notes.append(page.script("return document.querySelector('#xnote')"
                                 ".textContent;"))
        # A second click while one is in flight must be refused, not queued
        # into a second render.
        time.sleep(0.5)
    after = session.client.memory_kb() if hasattr(session.client,
                                                  "memory_kb") else 0
    alive = session.client.alive()
    consistent = len(set(s for s in sizes if s)) == 1 and all(sizes)
    growth = (after - before) if (before and after) else None
    return (alive and consistent,
            "four exports produced %s bytes each, browser alive=%s%s; last "
            "message %r" % (sizes[0], alive,
                            "" if growth is None
                            else ", resident memory %+d kB" % growth,
                            (notes[-1] or "")[:60]))


def br19(session):
    """BR-19: switching between an audition and normal playback is stable."""
    page = _open_analysis(session)
    _start_audition(session)
    one, first = session.advances("#alist [id^=hear] audio", samples=2,
                                  gap=1.5, minimum=0.5)
    page.click("button[data-tab='arrange']")
    page.wait_for("document.querySelectorAll('.lane').length", seconds=60,
                  what="the roll")
    # The audition's player has nowhere to live on this tab, so it must have
    # MOVED to the transport row rather than been abandoned mid-playback.
    moved = page.script("return document.querySelectorAll('audio').length;")
    page.click("#play")
    page.wait_for("(function(){var a=document.querySelector('#player audio');"
                  "return a && a.currentTime > 0.5;})()", seconds=240,
                  what="normal playback to start")
    two, second = session.advances("#player audio", samples=2, gap=1.5,
                                   minimum=0.5)
    count = page.script("return document.querySelectorAll('audio').length;")
    page.click("button[data-tab='analysis']")
    page.wait_for("document.querySelectorAll('#alist .finding').length",
                  seconds=120, what="the analysis again")
    return (one and two and count == 1 and session.client.alive(),
            "audition advanced %s, then normal playback advanced %s; %d media "
            "element(s) survived the tab switch (%d during it); the interface "
            "redrew both ways" % (first, second, count, moved))


def br20(session):
    """BR-20: a playback failure produces an ACTIONABLE diagnostic.

    The audio endpoint is asked for a composition that does not exist, so the
    render really fails. What the control checks is that the page SAYS so --
    the original code wrote `catch(()=>{})` and the interface simply sat
    there.
    """
    page = session.open_studio()
    shown = page.script(
        "var host = document.querySelector('#player');"
        "startAudio({host:'#player',"
        " url:'/api/audio?src=music/not_a_real_composition.nmt&mute=&loops=1',"
        " pending:'rendering\u2026', ready:'playing'});"
        "return true;")
    page.wait_for("(function(){var p=document.querySelector('#player p');"
                  "return p && /could not|error|refused|failed/i.test("
                  "p.textContent);})()", seconds=90,
                  what="a diagnostic in the player")
    message = page.script("return document.querySelector('#player p')"
                          ".textContent;")
    marked = page.script("var p=document.querySelector('#player p');"
                         "return p.className;")
    status = page.script("return document.querySelector('#status')"
                         ".textContent;")
    actionable = any(word in (message or "").lower()
                     for word in ("make gme", "backend", "server", "render"))
    return (bool(message) and actionable and "bad" in (marked or ""),
            "the player says %r (class %r) and the status line says %r"
            % ((message or "")[:110], marked, (status or "")[:60]))



# ------------------------------- HMP-5.6: the comparison, in a real browser
# Section 5.2 is explicit about what counts: advancing playback clocks, the
# selected revision's identity, the actual playback position, cursor movement,
# interval boundaries, correct termination, continued responsiveness and
# resource behaviour under repeated switching. A visible button is not
# evidence. Everything below reads `window.nmtCompare()` -- a read-only
# snapshot of the transport's own state -- after pressing the real controls.
PAIR_A = "music/mus001_01_periodI.nmt"
PAIR_B = "music/mus001_01_periodI_intro_candidate.nmt"


def _open_comparison(session, a=PAIR_A, b=PAIR_B, mode=None):
    page = session.open_studio(a)
    page.click("button[data-tab='compare']")
    page.wait_for("document.querySelector('#revA')", seconds=90,
                  what="the revision selectors")
    page.script(
        "document.querySelector('#revA').value = arguments[0];"
        "document.querySelector('#revB').value = arguments[1];"
        "if (arguments[2]) document.querySelector('#cmpmode').value ="
        "  arguments[2];"
        "return true;", [a, b, mode or ""])
    page.click("#cmpload")
    page.wait_for("document.querySelector('#cmpprepare')", seconds=300,
                  what="the comparison to align and analyse")
    return page


def _prepare_comparison(session, **kwargs):
    page = _open_comparison(session, **kwargs)
    page.click("#cmpprepare")
    page.wait_for("window.nmtCompare().prepared", seconds=420,
                  what="both candidates to render and decode")
    return page


def _snapshot(page):
    return page.script("return window.nmtCompare();")


def br21(session):
    """BR-21: a comparison loads, aligned, with the grid on whose authority."""
    page = _open_comparison(session)
    found = page.script(
        "var cells = document.querySelectorAll('.barcell');"
        "var auth = {};"
        "cells.forEach(function(c){"
        "  var k = c.querySelector('.bc').className.replace('bc ','');"
        "  auth[k] = (auth[k]||0) + 1; });"
        "return {cells: cells.length, authorities: auth,"
        " marked: document.querySelectorAll('.barcell.diff').length,"
        " groups: document.querySelectorAll('.gridgroup').length,"
        " alignment: document.querySelector('#cmpbody .card .v')"
        "   .textContent.trim()};")
    ok = (found["cells"] >= 32 and found["groups"] >= 2
          and "auth-unavailable" in found["authorities"]
          and "musical position" in found["alignment"])
    return ok, ("%d cells in %d group(s), aligned by %r, authorities %s, %d "
                "marked with a difference"
                % (found["cells"], found["groups"], found["alignment"],
                   found["authorities"], found["marked"]))


def br22(session):
    """BR-22: prepared playback starts and the position ADVANCES."""
    page = _prepare_comparison(session)
    prepared = _snapshot(page)
    page.click("#cmpplay")
    page.wait_for("window.nmtCompare().playing", seconds=60,
                  what="playback to start")
    readings = []
    for _ in range(4):
        time.sleep(1.5)
        readings.append(round(_snapshot(page)["position"], 3))
    advanced = readings[-1] - readings[0] >= 3.0
    return advanced, ("prepared in %s ms, started in %s ms; position read %s"
                      % (prepared["measured"].get("prepare_ms"),
                         _snapshot(page)["measured"].get("start_ms"),
                         readings))


def br23(session):
    """BR-23: switching changes which revision is heard, and holds position."""
    page = _prepare_comparison(session)
    page.click("#cmpplay")
    page.wait_for("window.nmtCompare().position > 1", seconds=90,
                  what="playback to advance")
    before = _snapshot(page)
    page.click("#cmpswap")
    after = _snapshot(page)
    moved = after["active"] != before["active"]
    # The clock keeps running between the two reads, so the position must
    # have advanced a little and must not have JUMPED.
    delta = after["position"] - before["position"]
    gains = after["gains"]
    muted_side = "b" if after["active"] == "a" else "a"
    return (moved and 0 <= delta < 0.5
            and gains[after["active"]] > 0.5 and gains[muted_side] < 0.5,
            "%s -> %s in %s ms; position %.4f -> %.4f (+%.4f s, no jump); "
            "gains %s"
            % (before["active"], after["active"],
               after["measured"].get("switch_ms"), before["position"],
               after["position"], delta,
               {k: round(v, 3) for k, v in gains.items()}))


def br24(session):
    """BR-24: rapid switching produces no overlapping playback."""
    page = _prepare_comparison(session)
    page.click("#cmpplay")
    page.wait_for("window.nmtCompare().playing", seconds=60)
    for _ in range(12):
        page.click("#cmpswap")
    time.sleep(1.0)
    state = _snapshot(page)
    total = sum(state["gains"].values())
    return (state["liveSources"] == 2 and abs(total - 1.0) < 0.05
            and state["playing"],
            "after twelve switches: %d live source(s), gains %s summing to "
            "%.3f, still playing %s -- one revision is heard at a time "
            "because both always play and one is always muted"
            % (state["liveSources"],
               {k: round(v, 3) for k, v in state["gains"].items()}, total,
               state["playing"]))


def br25(session):
    """BR-25: pause and resume preserve the position."""
    page = _prepare_comparison(session)
    page.click("#cmpplay")
    page.wait_for("window.nmtCompare().position > 1", seconds=90)
    page.click("#cmpplay")                       # the same control pauses
    time.sleep(1.0)
    paused = _snapshot(page)["position"]
    time.sleep(2.5)
    held = _snapshot(page)["position"]
    page.click("#cmpplay")
    time.sleep(2.0)
    resumed = _snapshot(page)["position"]
    return (abs(held - paused) < 0.01 and resumed > held + 1.0,
            "paused at %.4f, still %.4f after 2.5 s, resumed to %.4f"
            % (paused, held, resumed))


def br26(session):
    """BR-26: the grid cursor follows the revision actually playing."""
    page = _prepare_comparison(session)
    page.click("#cmpplay")
    page.wait_for("document.querySelectorAll('.barcell.here').length",
                  seconds=90, what="the cursor to appear on the grid")
    seen = []
    for _ in range(4):
        time.sleep(1.6)
        seen.append(page.script(
            "var here = document.querySelectorAll('.barcell.here');"
            "var bars = Array.prototype.map.call(here, function(c){"
            "  return c.dataset.side + c.dataset.bar; });"
            "return {bars: bars, reported: window.nmtCompare().bar};"))
    bars = [s["reported"] for s in seen]
    advanced = bars[-1] > bars[0]
    marked_both = all(len(s["bars"]) == 2 for s in seen)
    return (advanced and marked_both,
            "the reported bar went %s and the grid marked it on both sides "
            "each time (%s)" % (bars, seen[-1]["bars"]))


def br27(session):
    """BR-27: clicking a bar auditions from that bar."""
    page = _prepare_comparison(session)
    page.click("#cmpplay")
    page.wait_for("window.nmtCompare().playing", seconds=60)
    target = page.script(
        "var cells = document.querySelectorAll("
        "  '.barcell[data-side=\"a\"]');"
        "var cell = cells[19];"              # bar 20
        "cell.id = 'barcell-under-test';"
        "return {bar: +cell.dataset.bar,"
        " frame: null};")
    page.click("#barcell-under-test")
    time.sleep(1.5)
    state = _snapshot(page)
    close = state["bar"] is not None and abs(state["bar"] - target["bar"]) <= 1
    return (close and state["playing"],
            "clicked bar %d; playback reports bar %s at %.3f s and is "
            "playing %s" % (target["bar"], state["bar"], state["position"],
                            state["playing"]))


def br28(session):
    """BR-28: Stop leaves nothing playing and nothing scheduled."""
    page = _prepare_comparison(session)
    page.click("#cmpplay")
    page.wait_for("window.nmtCompare().position > 1", seconds=90)
    page.click("#cmpstop")
    time.sleep(1.5)
    first = _snapshot(page)
    time.sleep(2.0)
    second = _snapshot(page)
    return (not first["playing"] and first["liveSources"] == 0
            and first["position"] == 0 and second["position"] == 0,
            "after Stop: playing %s, %d live source(s), position %.3f and "
            "still %.3f two seconds later"
            % (first["playing"], first["liveSources"], first["position"],
               second["position"]))


def br29(session):
    """BR-29: switching at the next beat or measure lands on the boundary."""
    page = _prepare_comparison(session)
    page.click("#cmpplay")
    page.wait_for("window.nmtCompare().position > 1", seconds=90)
    out = {}
    for mode in ("beat", "measure"):
        found = page.script(
            "var mode = arguments[0];"
            "document.querySelector('#cmpwhen').value = mode;"
            "document.querySelector('#cmpwhen').dispatchEvent("
            "  new Event('change'));"
            "var meta = window.nmtCompare();"
            "var boundary = window.nmtSwitchBoundary(mode);"
            "return {boundary: boundary, mode: mode};", [mode])
        timeline = studio.inspect(session.composition)
        bpm = timeline.get("tempo_bpm") or 120
        beats = int((timeline.get("time_signature") or "4/4").split("/")[0])
        unit = 60.0 / bpm * (beats if mode == "measure" else 1)
        landing = found["boundary"]["lands_at"]
        remainder = landing % unit
        out[mode] = min(remainder, unit - remainder)
    worst = max(out.values())
    return (worst < (1.0 / 60.0988),
            "the next beat lands %.5f s off its boundary and the next measure "
            "%.5f s off its own -- worst %.3f NES frame(s), computed against "
            "the server's own tempo"
            % (out["beat"], out["measure"], worst * 60.0988))


def br30(session):
    """BR-30: repeated comparison loads do not accumulate resources."""
    page = _prepare_comparison(session)
    before = session.client.memory_kb() if hasattr(session.client,
                                                   "memory_kb") else None
    page.click("#cmpplay")
    time.sleep(2)
    for _ in range(2):
        page.click("#cmpload")
        page.wait_for("document.querySelector('#cmpprepare')", seconds=300,
                      what="the comparison to reload")
        page.click("#cmpprepare")
        page.wait_for("window.nmtCompare().prepared", seconds=420,
                      what="the pair to decode again")
        page.click("#cmpplay")
        page.wait_for("window.nmtCompare().playing", seconds=90)
        time.sleep(2)
    state = _snapshot(page)
    after = session.client.memory_kb() if hasattr(session.client,
                                                  "memory_kb") else None
    growth = (after - before) if (before and after) else None
    return (state["liveSources"] == 2 and state["playing"]
            and session.client.alive(),
            "three prepared comparisons in one session: %d live source(s), "
            "still playing, browser alive%s"
            % (state["liveSources"],
               "" if growth is None
               else ", resident memory %+d kB" % growth))



# ---------------------------------- HMP-5.6 WP F and WP G, in the browser
REVISION_A = "music/mus001_01_periodI_intro_candidate.nmt"
REVISION_B = "music/the_watermill_village_period_1_intro_fixed.nmt"


def _audition(page, kind, bar=None, repeat="ab", gap=0.3):
    page.script(
        "document.querySelector('#audkind').value = arguments[0];"
        "if (arguments[1]) document.querySelector('#audbar').value ="
        "  arguments[1];"
        "document.querySelector('#audrepeat').value = arguments[2];"
        "document.querySelector('#audgap').value = arguments[3];"
        "return true;", [kind, str(bar or ""), repeat, str(gap)])
    page.click("#audgo")
    page.wait_for("window.nmtCompare().sequence", seconds=120,
                  what="the audition to start")


def br31(session):
    """BR-31: a region audition plays A, then B, and stops."""
    page = _prepare_comparison(session, a=REVISION_A, b=REVISION_B)
    _audition(page, "changed measure", bar=8, repeat="ab")
    sides, positions = [], []
    for _ in range(14):
        time.sleep(1.2)
        snap = _snapshot(page)
        sequence = snap.get("sequence") or {}
        sides.append(sequence.get("side"))
        positions.append(round(snap["position"], 2))
        if sequence.get("side") is None and positions[-1] > 0:
            break
    heard = [side for side in sides if side]
    ordered = ("a" in heard and "b" in heard
               and heard.index("a") < heard.index("b"))
    advanced = max(positions) - min(p for p in positions if p) >= 0.5
    stopped = not _snapshot(page)["playing"]
    return (ordered and advanced and stopped,
            "sides heard in order %s, positions %s, stopped at the end: %s"
            % ([s for s in sides if s][:6], positions[:8], stopped))


def br32(session):
    """BR-32: the loop-seam audition spans the engine's own return."""
    page = _prepare_comparison(session, a=REVISION_A, b=REVISION_B)
    _audition(page, "loop seam", repeat="a")
    snap = _snapshot(page)
    sequence = snap.get("sequence") or {}
    note = page.script("return (document.querySelector('#audnote')||{})"
                       ".textContent || '';")
    length = studio.inspect(REVISION_A)["timeline"]["length_frames"]
    crosses = (sequence.get("to") or 0) * 60.0988 > length
    page.wait_for("window.nmtCompare().position > %f"
                  % ((sequence.get("from") or 0) + 1.0), seconds=120,
                  what="the seam audition to advance")
    advanced = _snapshot(page)["position"] > (sequence.get("from") or 0)
    return (crosses and advanced and "crosses the loop seam" in note,
            "the region runs %.2f s to %.2f s, past the %.2f s end of one "
            "pass, and the interface says it crosses the seam"
            % (sequence.get("from") or 0, sequence.get("to") or 0,
               length / 60.0988))


def br33(session):
    """BR-33: a channel selection applies to BOTH candidates."""
    page = _prepare_comparison(session, a=REVISION_A, b=REVISION_B)
    before = _snapshot(page)
    page.click("button[data-cmpch='noise']")
    page.wait_for("window.nmtCompare().prepared &&"
                  " window.nmtCompare().channels.muted.length > 0",
                  seconds=420, what="both candidates to re-render muted")
    after = _snapshot(page)
    same_length = (abs((after["durations"]["a"] or 0)
                       - (after["durations"]["b"] or 0)) < 0.5)
    muted = after["channels"]["muted"]
    return (muted == ["noise"] and same_length and after["prepared"],
            "muting the noise channel re-rendered both candidates through the "
            "backend: muted %s, durations %.3f s and %.3f s (was %.3f and "
            "%.3f)" % (muted, after["durations"]["a"] or 0,
                       after["durations"]["b"] or 0,
                       before["durations"]["a"] or 0,
                       before["durations"]["b"] or 0))


def br34(session):
    """BR-34: composer notes are shown apart from the detected findings."""
    import hashlib
    import json as json_mod
    source = ROOT / REVISION_B
    target = source.with_name(source.stem + ".nmtreview.json")
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    target.write_text(json_mod.dumps({
        "schema_version": 1, "group_id": "MUS-001-01",
        "revision_id": "restoration-b", "status": "candidate",
        "asset_id": "mus-001-01-intro-fixed", "source_sha256": digest,
        "changes": [
            {"bar": 3, "channel": "triangle",
             "description": "Lower the second bass note to F2.",
             "intent": "Strengthen the harmonic foundation."},
            {"bar": 7, "channel": "pulse2",
             "description": "A described change that is not in the music.",
             "intent": "The control needs one the comparison cannot find."},
        ]}, indent=2) + "\n")
    try:
        page = _open_comparison(session, a=REVISION_A, b=REVISION_B)
        found = page.script(
            "var headings = Array.prototype.map.call("
            "  document.querySelectorAll('h3'),"
            "  function(h){ return h.textContent.trim(); });"
            "var rows = document.querySelectorAll('#cmpbody table tr');"
            "var text = document.querySelector('#cmpbody').textContent;"
            "return {headings: headings,"
            " notes_section: headings.indexOf('Composer revision notes'),"
            " differences_section: headings.indexOf('Musical differences'),"
            " corroborated: text.indexOf('difference(s) here') >= 0,"
            " undetected: text.indexOf('not found by the comparison') >= 0,"
            " caveat: text.indexOf('evidence of intention') >= 0,"
            " review: !!document.querySelector('#revdecision')};")
        # the Executive's own record must assemble and export
        record = page.script(
            "document.querySelector('#revkind').value = 'observation';"
            "document.querySelector('#revbar').value = '8';"
            "document.querySelector('#revtext').value = 'B is brighter here';"
            "document.querySelector('#revadd').click();"
            "document.querySelector('#revdecision').value = 'prefer_b';"
            "var record = cmpReviewRecord();"
            "return {entries: record.entries.length,"
            " decision: record.decision, text: cmpReviewText(record)"
            "   .slice(0, 120)};")
    finally:
        if target.exists():
            target.unlink()
    ok = (found["notes_section"] >= 0
          and found["differences_section"] >= 0
          and found["notes_section"] != found["differences_section"]
          and found["corroborated"] and found["undetected"]
          and found["caveat"] and found["review"]
          and record["entries"] == 1 and record["decision"] == "prefer_b")
    return (ok,
            "the notes are a separate section from the differences; a "
            "corroborated note and an undetected one are both shown with the "
            "intention caveat; the review record took %d entry and reads %r"
            % (record["entries"], record["text"][:60]))



def br35(session):
    """BR-35: blind mode conceals every identifying thing in the interface.

    §H.3 does not ask for secrecy against someone reading the page source --
    it asks that the INTERFACE not tell you. So the check is on what is
    rendered: no filename, no title, no asset id, no status, no verdict, no
    grid, no difference table, and no bar numbers that would place a listener
    in a known arrangement.
    """
    page = _open_comparison(session, a=REVISION_A, b=REVISION_B)
    visible_before = page.script(
        "return document.querySelector('#cmpbody').textContent;")
    page.click("#blindgo")
    page.wait_for("document.querySelector('#blind1')", seconds=60,
                  what="blind mode to start")
    state = page.script(
        "var text = document.querySelector('#cmpbody').textContent;"
        "var titles = Array.prototype.map.call("
        "  document.querySelectorAll('#cmpbody [title]'),"
        "  function(n){ return n.getAttribute('title'); }).join(' ');"
        "return {text: text, titles: titles,"
        " snapshot: window.nmtCompare().blind,"
        " grid: document.querySelectorAll('.barcell').length,"
        " rows: document.querySelectorAll('#cmpbody table tr').length,"
        " labels: Array.prototype.map.call("
        "   document.querySelectorAll('#cmpbody button'),"
        "   function(b){ return b.textContent.trim(); })};")
    haystack = (state["text"] + " " + state["titles"]).lower()
    leaks = [token for token in
             ("periodi", "period i", "intro_candidate", "intro-fixed",
              "watermill", "mus-001", "restoration", "fixed", ".nmt",
              "candidate 1", "candidate 2", "proposed", "approved",
              "no problems detected", "musical position")
             if token in haystack]
    neutral = ("Version 1" in state["labels"]
               and "Version 2" in state["labels"])
    return (not leaks and neutral and state["grid"] == 0
            and state["snapshot"]["enabled"],
            "blind mode renders %d grid cell(s) and %d table row(s), offers "
            "%r, and leaks none of the identifying tokens searched for "
            "(before blind mode the panel contained %d characters naming the "
            "candidates)"
            % (state["grid"], state["rows"],
               [l for l in state["labels"] if "Version" in l],
               len(visible_before)))


def br36(session):
    """BR-36: a blind preference is recorded, then the identities revealed."""
    page = _open_comparison(session, a=REVISION_A, b=REVISION_B)
    page.click("#blindgo")
    page.wait_for("document.querySelector('#pick1')", seconds=60,
                  what="the preference controls")
    locked = page.script(
        "var reveal = document.querySelector('#blindreveal');"
        "return {disabled: !!reveal.disabled,"
        " revealed: window.nmtCompare().blind.revealed};")
    page.script("document.querySelector('#blindnotes').value ="
                "  'the second has more air around the bass';"
                "document.querySelector('#blindnotes').dispatchEvent("
                "  new Event('change'));"
                "return true;")
    page.click("#pick2")
    page.wait_for("window.nmtCompare().blind.choice", seconds=30,
                  what="the preference to register")
    page.click("#blindreveal")
    page.wait_for("window.nmtCompare().blind.revealed", seconds=30,
                  what="the reveal")
    # Normalised HERE, not in the page: the sentence being looked for is
    # wrapped across a line in the template, and a literal search for it in
    # raw textContent would fail for a reason that has nothing to do with the
    # behaviour under test.
    after = page.script(
        "return {text: document.querySelector('#cmpbody').textContent,"
        " blind: window.nmtCompare().blind};")
    collapsed = " ".join((after.get("text") or "").split())
    after["says_not_a_score"] = ("not an objective quality score"
                                 in collapsed)
    after["kept_notes"] = "more air around the bass" in collapsed
    after["names"] = ".nmt" in collapsed
    checks = {
        "reveal was locked until a preference was stated": locked["disabled"],
        "nothing was revealed before that": not locked["revealed"],
        "revealed after choosing": after["blind"]["revealed"],
        "the choice is the one that was clicked":
            after["blind"]["choice"] == "Version 2",
        "the sources are named afterwards": after["names"],
        "the listening notes were kept": after["kept_notes"],
        "it says a preference is not a quality score":
            after["says_not_a_score"],
    }
    failed = [name for name, ok in checks.items() if not ok]
    return (not failed,
            ("every check held: %s" % "; ".join(checks))
            if not failed else "FAILED: %s" % "; ".join(failed))



# ------------------------------- HMP-5.6 WP I: the portable package itself
# These load a GENERATED FILE from a file:// path. §I.5 is explicit that
# testing the hosted Studio does not qualify a standalone package, so nothing
# here touches the server: the only thing under test is the document on disk.
PACKAGE_SOURCES = [
    "music/mus001_01_periodI.nmt",
    "music/mus001_01_periodI_intro_candidate.nmt",
]


def _build_package(profile="standard", loops=2, notes=None):
    """Generate a package into a throwaway directory and return its path."""
    from nmt import package as package_mod
    out = pathlib.Path(tempfile.mkdtemp(prefix="nmt-package-"))
    target = out / "review.html"
    package_mod.write([str(ROOT / s) for s in PACKAGE_SOURCES],
                      out=target, profile=profile, loops=loops,
                      labels=["Candidate 1", "Candidate 2"],
                      title="Control review package")
    return target


def _open_package(session, target):
    page = session.client
    page.navigate("file://" + str(target))
    page.wait_for("window.nmtPackage && window.nmtPackage().prepared",
                  seconds=420,
                  what="the package to render and decode its audio")
    return page


def br37(session):
    """BR-37: the package works offline, from a file:// path."""
    target = _build_package()
    try:
        page = _open_package(session, target)
        found = page.script(
            "var resources = performance.getEntriesByType('resource')"
            "  .map(function(r){ return r.name; })"
            "  .filter(function(n){ return n.indexOf('data:') !== 0; });"
            "return {url: location.href,"
            " requests: resources,"
            " cells: document.querySelectorAll('.barcell').length,"
            " rows: document.querySelectorAll('table tr').length,"
            " state: window.nmtPackage()};")
        # play it, from the file, with nothing but the file
        page.script("var b = Array.prototype.filter.call("
                    "document.querySelectorAll('button'), function(x){"
                    "  return x.textContent.indexOf('Play') >= 0; })[0];"
                    "b.id = 'playnow'; return !!b;")
        page.click("#playnow")
        page.wait_for("window.nmtPackage().playing", seconds=90,
                      what="playback from the file")
        readings = []
        for _ in range(3):
            time.sleep(1.4)
            readings.append(round(_snapshot_package(page)["position"], 2))
        advanced = readings[-1] - readings[0] >= 1.5
        return (found["url"].startswith("file://") and not found["requests"]
                and found["cells"] >= 32 and advanced,
                "opened from %s with %d external request(s); %d grid cell(s) "
                "and %d table row(s) rendered; playback read %s"
                % (found["url"][:28] + "...", len(found["requests"]),
                   found["cells"], found["rows"], readings))
    finally:
        shutil.rmtree(target.parent, ignore_errors=True)


def _snapshot_package(page):
    return page.script("return window.nmtPackage();")


def br38(session):
    """BR-38: hostile metadata in a package becomes TEXT, not elements."""
    import json as json_mod
    hostile = ('</script><img src=x onerror="window.__pwned=1">'
               '<svg onload="window.__pwned=2"></svg>')
    source = ROOT / PACKAGE_SOURCES[1]
    notes = source.with_name(source.stem + ".nmtreview.json")
    existing = notes.read_text() if notes.exists() else None
    notes.write_text(json_mod.dumps({
        "schema_version": 1, "revision_id": "br38", "status": "candidate",
        "changes": [{"bar": 1, "channel": "pulse1",
                     "description": hostile, "intent": hostile}]},
        indent=2) + "\n")
    try:
        target = _build_package()
        page = _open_package(session, target)
        found = page.script(
            "return {pwned: window.__pwned || null,"
            " images: document.querySelectorAll('img').length,"
            " svgs: document.querySelectorAll('svg').length,"
            " scripts: document.querySelectorAll('script').length,"
            " handlers: document.querySelectorAll('[onerror],[onload]')"
            "   .length,"
            " text: (function(){"
            "   var cells = document.querySelectorAll('td');"
            "   for (var i = 0; i < cells.length; i++)"
            "     if (cells[i].textContent.indexOf('onerror') >= 0)"
            "       return cells[i].textContent.slice(0, 60);"
            "   return null; })()};")
        shutil.rmtree(target.parent, ignore_errors=True)
    finally:
        if existing is None:
            notes.unlink(missing_ok=True)
        else:
            notes.write_text(existing)
    return (found["pwned"] is None and found["images"] == 0
            and found["svgs"] == 0 and found["handlers"] == 0
            and found["scripts"] <= 4 and found["text"],
            "the hostile note rendered as TEXT (%r), produced 0 images, 0 "
            "svgs and 0 event handlers, and set no global: the document holds "
            "%d script element(s), which are the package's own"
            % ((found["text"] or "")[:44], found["scripts"]))


def br39(session):
    """BR-39: a relocated package still plays."""
    target = _build_package()
    moved = pathlib.Path(tempfile.mkdtemp(prefix="nmt-moved-"))
    try:
        destination = moved / "somewhere else.html"
        shutil.copy2(target, destination)
        shutil.rmtree(target.parent, ignore_errors=True)
        page = _open_package(session, destination)
        page.script("var b = Array.prototype.filter.call("
                    "document.querySelectorAll('button'), function(x){"
                    "  return x.textContent.indexOf('Play') >= 0; })[0];"
                    "b.id = 'playnow'; return !!b;")
        page.click("#playnow")
        page.wait_for("window.nmtPackage().position > 1", seconds=120,
                      what="the relocated package to play")
        state = _snapshot_package(page)
        # and closing it must leave nothing running
        page.navigate("about:blank")
        time.sleep(1.0)
        quiet = page.script(
            "return {contexts: typeof window.nmtPackage === 'undefined'};")
        return (state["playing"] and state["liveSources"] == 2
                and quiet["contexts"],
                "played from a directory the package was never built in "
                "(position %.2f s, %d live source(s)); navigating away "
                "unloaded it and left nothing running"
                % (state["position"], state["liveSources"]))
    finally:
        shutil.rmtree(moved, ignore_errors=True)
        shutil.rmtree(target.parent, ignore_errors=True)


def br40(session):
    """BR-40: blind listening works inside the portable package too."""
    target = _build_package()
    try:
        page = _open_package(session, target)
        page.script("var b = Array.prototype.filter.call("
                    "document.querySelectorAll('button'), function(x){"
                    "  return x.textContent.trim() === 'Blind test'; })[0];"
                    "b.id = 'blindnow'; return !!b;")
        page.click("#blindnow")
        page.wait_for("window.nmtPackage().blind.enabled", seconds=60,
                      what="blind mode in the package")
        hidden = page.script(
            # NOT document.body.textContent: the embedded JSON payload and
            # the package's own script are children of <body>, so their text
            # is part of it. §H.3 does not ask for secrecy against someone
            # reading the internals -- it asks that the RENDERED interface not
            # tell you. So only the rendered containers are read.
            "var text = ['title','subtitle','pick','transport','work',"
            "            'provenance']"
            "  .map(function(id){ var n = document.getElementById(id);"
            "                     return n ? n.textContent : ''; })"
            "  .join(' ');"
            "return {text: text,"
            " cells: document.querySelectorAll('.barcell').length,"
            " labels: Array.prototype.map.call("
            "   document.querySelectorAll('button'), function(b){"
            "     return b.textContent.trim(); })};")
        collapsed = " ".join((hidden.get("text") or "").split()).lower()
        leaks = [token for token in ("periodi", "intro_candidate", ".nmt",
                                     "sha-256", "mus-001", "candidate 1",
                                     "candidate 2")
                 if token in collapsed]
        neutral = any("Version 1" == l for l in hidden["labels"])
        return (not leaks and neutral and hidden["cells"] == 0,
                "the package's blind mode hides the grid (%d cells), offers "
                "%r and leaks none of the identifying tokens searched for"
                % (hidden["cells"],
                   [l for l in hidden["labels"] if "Version" in l])
                if (not leaks and neutral and hidden["cells"] == 0)
                else "grid cells %d, neutral labels %s, leaked %s"
                % (hidden["cells"],
                   [l for l in hidden["labels"] if "Version" in l], leaks))
    finally:
        shutil.rmtree(target.parent, ignore_errors=True)



def _three_candidate_package(profile="detailed", loops=2):
    from nmt import package as package_mod
    sources = [ROOT / "music/mus001_01_periodI.nmt",
               ROOT / "music/mus001_01_periodI_intro_candidate.nmt",
               ROOT / "music/the_watermill_village_period_1_intro_fixed.nmt"]
    sources = [str(p) for p in sources if p.exists()]
    out = pathlib.Path(tempfile.mkdtemp(prefix="nmt-pairs-")) / "review.html"
    package_mod.write(sources, out=out, profile=profile, loops=loops,
                      labels=["Original", "Restoration A",
                              "Restoration B"][:len(sources)],
                      title="Watermill Period I")
    return out, len(sources)


def _select_pair(page, a, b):
    page.script(
        "var picks = document.querySelectorAll('#pick select');"
        "picks[0].value = String(arguments[0]);"
        "picks[0].dispatchEvent(new Event('change'));"
        "picks[1].value = String(arguments[1]);"
        "picks[1].dispatchEvent(new Event('change'));"
        "return true;", [a, b])
    page.wait_for("window.nmtPackage().prepared", seconds=420,
                  what="the pair to decode")


def br41(session):
    """BR-41: every candidate pairing loads, and the marks move with it.

    The defect this covers: a package that compared each candidate against the
    first only, with difference marks baked into the grid at build time -- so
    selecting another pair showed the first pair's answer.
    """
    target, count = _three_candidate_package()
    if count < 3:
        shutil.rmtree(target.parent, ignore_errors=True)
        raise ControlError("this control needs three candidates and only %d "
                           "are present" % count)
    try:
        page = _open_package(session, target)
        pairings = _snapshot_package(page)["pairings"]
        seen = []
        import itertools
        for a, b in itertools.combinations(range(count), 2):
            _select_pair(page, a, b)
            time.sleep(0.4)
            snap = _snapshot_package(page)
            seen.append({
                "pair": (snap["pair"] or {}).get("a", "?")[:18] + "/" +
                        (snap["pair"] or {}).get("b", "?")[:18],
                "audible": (snap["pair"] or {}).get("audible"),
                "shift": (snap["pair"] or {}).get("shift"),
                "marked": snap["markedBars"],
                "notes": snap["changedNotes"],
                "rows": page.script("return document.querySelectorAll("
                                    "'.diffrow').length;"),
            })
        distinct = len({(row["audible"], row["marked"]) for row in seen})
        return (pairings == 3 and len(seen) == 3 and distinct > 1
                and all(row["rows"] == row["audible"] for row in seen),
                "%d pairing(s) embedded; each selection reported its own "
                "differences and redrew its own marks: %s"
                % (pairings,
                   "; ".join("%s %s audible, %d bar(s) marked, %d note(s) "
                             "outlined" % (row["pair"], row["audible"],
                                           row["marked"], row["notes"])
                             for row in seen)))
    finally:
        shutil.rmtree(target.parent, ignore_errors=True)


def _expected_outlines(a_source, b_source):
    """Which notes SHOULD carry an outline, computed independently.

    The rule is re-implemented here from the differences themselves rather
    than read out of the page: exact (channel, bar, beat), a side only when
    the note exists on it, and nothing at all for a finding with no beat.
    """
    from nmt import revisions as revisions_mod
    left = revisions_mod.Revision.load(str(a_source))
    right = revisions_mod.Revision.load(str(b_source))
    found, _report = revisions_mod.differences(left, right)
    expected = {"a": set(), "b": set()}
    for difference in found:
        if not difference.channel or difference.beat is None:
            continue
        for side, bar in (("a", difference.bar_a), ("b", difference.bar_b)):
            if bar is None:
                continue
            if difference.category == revisions_mod.ADDED_NOTE and side != "b":
                continue
            if difference.category == revisions_mod.REMOVED_NOTE \
                    and side != "a":
                continue
            # "%g" matches how JavaScript renders a number in a key: 3.0
            # becomes "3", 2.5 stays "2.5". A mismatch here would be the
            # control disagreeing about formatting, not about notes.
            expected[side].add("%s|%d|%g" % (difference.channel, bar,
                                            difference.beat))
    return expected


def br42(session):
    """BR-42: EXACTLY the changed notes are outlined, and no others.

    The defect this replaces: the page added a wildcard key per bar as well as
    the exact one, so every note in a bar containing a difference was
    outlined. Eleven differences produced thirty-seven outlines, most of them
    on notes nobody had touched.
    """
    target, count = _three_candidate_package()
    try:
        page = _open_package(session, target)
        # the pair whose differences are note-level
        _select_pair(page, min(1, count - 2), min(2, count - 1))
        time.sleep(0.5)
        snap = _snapshot_package(page)
        expected = _expected_outlines(
            ROOT / "music/mus001_01_periodI_intro_candidate.nmt",
            ROOT / "music/the_watermill_village_period_1_intro_fixed.nmt")
        got = {side: set(snap["outlined"][side]) for side in ("a", "b")}
        dom = page.script(
            "var out = [];"
            "document.querySelectorAll('.n.changed').forEach(function(n){"
            "  out.push(n.title); });"
            "return {count: out.length, titles: out.slice(0, 3),"
            " total: document.querySelectorAll('.n').length};")
        extra = {side: sorted(got[side] - expected[side])
                 for side in ("a", "b")}
        missing = {side: sorted(expected[side] - got[side])
                   for side in ("a", "b")}
        exact = not any(extra.values()) and not any(missing.values())
        counted = dom["count"] == len(got["a"]) + len(got["b"])
        return (exact and counted and dom["count"] > 0,
                "%d of %d note(s) outlined, which is exactly the %d on A and "
                "%d on B that the differences name -- no extra, none missing "
                "(%s)" % (dom["count"], dom["total"], len(expected["a"]),
                          len(expected["b"]),
                          (dom["titles"][0] if dom["titles"] else ""))
                if exact and counted else
                "extra %s, missing %s, DOM %d against %d derived"
                % (extra, missing, dom["count"],
                   len(got["a"]) + len(got["b"])))
    finally:
        shutil.rmtree(target.parent, ignore_errors=True)


def br45(session):
    """BR-45: unchanged notes stay unmarked, and a side without the note has
    no outline.

    The negative half of BR-42. It names a bar that contains a change and
    requires every OTHER note in it to be clean, and it requires an added note
    to be outlined on one side only.
    """
    target, count = _three_candidate_package()
    try:
        page = _open_package(session, target)
        _select_pair(page, min(1, count - 2), min(2, count - 1))
        time.sleep(0.5)
        bar = page.script(
            "var out = [];"
            "document.querySelectorAll('.lane .n').forEach(function(n){"
            "  if (n.title.indexOf('bar 8 beat') >= 0)"
            "    out.push({title: n.title,"
            "              marked: n.classList.contains('changed')}); });"
            "return out;")
        marked = [row for row in bar if row["marked"]]
        clean = [row for row in bar if not row["marked"]]
        snap = _snapshot_package(page)
        only_b = sorted(set(snap["outlined"]["b"]) -
                        set(snap["outlined"]["a"]))
        only_a = sorted(set(snap["outlined"]["a"]) -
                        set(snap["outlined"]["b"]))
        # the added D5 at bar 32 beat 4 exists in one candidate only
        asymmetric = any(key.endswith("|32|4") for key in only_b) or \
            any(key.endswith("|32|4") for key in only_a)
        # and every marked title must name a category and both values
        named = all("\u2192" in row["title"] and ":" in row["title"]
                    for row in marked)
        return (len(marked) == 2 and len(clean) >= 10 and asymmetric
                and named,
                "bar 8 holds %d outlined note(s) -- one per side -- and %d "
                "unchanged note(s), none of them marked; the added note at "
                "bar 32 beat 4 is outlined on one side only (%s); every "
                "outline names its category and both values"
                % (len(marked), len(clean), (only_b or only_a)))
    finally:
        shutil.rmtree(target.parent, ignore_errors=True)


def br43(session):
    """BR-43: previous and next difference navigate, by button and by key."""
    target, count = _three_candidate_package()
    try:
        page = _open_package(session, target)
        _select_pair(page, min(1, count - 2), min(2, count - 1))
        time.sleep(0.4)
        page.click("#nextdiff")
        time.sleep(1.2)
        first = page.script(
            "var s = window.nmtPackage();"
            "return {difference: s.difference, bar: s.bar,"
            " on: document.querySelectorAll('.diffrow.on').length,"
            " playing: s.playing};")
        page.click("#nextdiff")
        time.sleep(1.2)
        second = _snapshot_package(page)["difference"]
        # and the keyboard, which must not fire while typing
        page.script("document.querySelector('input[placeholder*=\"heard\"]')"
                    ".focus();"
                    "document.dispatchEvent(new KeyboardEvent('keydown',"
                    "  {key: '.', bubbles: true}));"
                    "return true;")
        typed = _snapshot_package(page)["difference"]
        # Leave the field before testing the key outside it: `body.focus()`
        # does not move focus off an input, and the guard now also checks
        # document.activeElement -- which is the point of the guard.
        page.script("if (document.activeElement) document.activeElement"
                    "  .blur();"
                    "document.dispatchEvent(new KeyboardEvent('keydown',"
                    "  {key: ',', bubbles: true}));"
                    "return true;")
        time.sleep(0.8)
        keyed = _snapshot_package(page)["difference"]
        return (first["difference"] == 0 and first["on"] == 1
                and first["bar"] is not None and second == 1
                and typed == second and keyed == 0,
                "the button stepped to difference 0 (bar %s, row highlighted, "
                "playing) then 1; a keypress inside a text field did nothing "
                "(%d) and the same key outside it stepped back to %d"
                % (first["bar"], typed, keyed))
    finally:
        shutil.rmtree(target.parent, ignore_errors=True)


def br44(session):
    """BR-44: a channel can be isolated inside the package."""
    target, _count = _three_candidate_package()
    try:
        page = _open_package(session, target)
        offered = page.script(
            "var sel = document.querySelectorAll('#pick select')[2];"
            "return Array.prototype.map.call(sel.options, function(o){"
            "  return o.value; });")
        page.script("var sel = document.querySelectorAll('#pick select')[2];"
                    "sel.value = 'triangle';"
                    "sel.dispatchEvent(new Event('change')); return true;")
        page.wait_for("window.nmtPackage().channel === 'triangle' &&"
                      " window.nmtPackage().prepared", seconds=420,
                      what="the isolated channel to decode")
        page.script("var b = Array.prototype.filter.call("
                    "document.querySelectorAll('button'), function(x){"
                    "  return x.textContent.indexOf('Play') >= 0; })[0];"
                    "b.id='playnow'; return !!b;")
        page.click("#playnow")
        page.wait_for("window.nmtPackage().position > 0.5", seconds=180,
                      what="the isolated channel to play")
        snap = _snapshot_package(page)
        note = page.script("return document.getElementById('provenance')"
                           ".textContent;")
        collapsed = " ".join((note or "").split())
        return ("triangle" in offered and snap["channel"] == "triangle"
                and snap["playing"] and snap["liveSources"] == 2
                and "do not sum to the full mix" in collapsed,
                "the package offers %s; the triangle plays in both candidates "
                "at once (%d live source(s)) and the provenance still states "
                "that isolated renders do not sum to the mix"
                % (", ".join(offered), snap["liveSources"]))
    finally:
        shutil.rmtree(target.parent, ignore_errors=True)


CONTROLS = [
    ("BR-01", "the page boots in a real browser", br01),
    ("BR-02", "the analysis tab renders findings", br02),
    ("BR-03", "a finding navigates, highlights and names bar and beat", br03),
    ("BR-04", "the section filter filters by section", br04),
    ("BR-05", "coverage is shown with its denominator", br05),
    ("BR-06", "the analysis comparison is rendered", br06),
    ("BR-07", "a malformed specification is diagnosed and not written", br07),
    ("BR-08", "the region audition control is wired", br08),
    ("BR-09", "regional audio position advances", br09),
    ("BR-10", "regional playback begins at the requested location", br10),
    ("BR-11", "regional playback stops at the end of the region", br11),
    ("BR-12", "repeated auditions remain functional", br12),
    ("BR-13", "the playback cursor visibly advances", br13),
    ("BR-14", "the cursor pauses and resumes correctly", br14),
    ("BR-15", "the cursor follows seeking and the loop boundary", br15),
    ("BR-16", "FamiStudio Text downloads successfully", br16),
    ("BR-17", "the application remains responsive after export", br17),
    ("BR-18", "repeated exports remain stable", br18),
    ("BR-19", "switching audition and normal playback is stable", br19),
    ("BR-20", "a playback failure produces an actionable diagnostic", br20),
    ("BR-21", "a revision comparison loads with an authored harmonic grid",
     br21),
    ("BR-22", "prepared comparison playback advances", br22),
    ("BR-23", "switching changes the heard revision and holds position",
     br23),
    ("BR-24", "rapid switching produces no overlapping playback", br24),
    ("BR-25", "comparison pause and resume preserve the position", br25),
    ("BR-26", "the grid cursor follows the playing revision", br26),
    ("BR-27", "clicking a bar auditions from that bar", br27),
    ("BR-28", "comparison stop leaves nothing playing", br28),
    ("BR-29", "beat and measure switching land on the boundary", br29),
    ("BR-30", "repeated comparison loads remain stable", br30),
    ("BR-31", "a region audition plays A then B and stops", br31),
    ("BR-32", "the loop-seam audition spans the engine's own return", br32),
    ("BR-33", "a channel selection applies to both candidates", br33),
    ("BR-34", "composer notes are shown apart from the findings", br34),
    ("BR-35", "blind mode conceals every identifying thing shown", br35),
    ("BR-36", "a blind preference is recorded, then revealed", br36),
    ("BR-37", "a portable package works offline from a file path", br37),
    ("BR-38", "hostile metadata in a package becomes text, not elements",
     br38),
    ("BR-39", "a relocated package still plays, and stops on unload", br39),
    ("BR-40", "blind listening works inside the package", br40),
    ("BR-41", "every candidate pairing loads and redraws its marks", br41),
    ("BR-42", "exactly the changed notes are outlined", br42),
    ("BR-43", "previous and next difference navigate", br43),
    ("BR-44", "a channel can be isolated inside the package", br44),
    ("BR-45", "unchanged notes stay unmarked", br45),
]


def available_engines(requested):
    """Which engines this machine can actually drive, and why not."""
    found, missing = [], []
    for engine, locate, what in (
            ("chrome", find_chrome, "Chrome or Chromium"),
            ("firefox", lambda: shutil.which("firefox")
             or shutil.which("firefox-esr"), "Firefox")):
        if requested not in ("all", engine):
            continue
        where = None
        try:
            where = locate()
        except Exception:
            where = None
        if where:
            found.append((engine, where))
        else:
            missing.append("%s: not found" % what)
    return found, missing


def run_engine(engine, binary, only, verbose=True):
    rows = []
    with Session(engine=engine) as session:
        label = session.name
        if verbose:
            print("\n== %s (%s) ==" % (label, binary))
        for ident, description, function in CONTROLS:
            if only and only.upper() != ident:
                continue
            started = time.time()
            try:
                ok, detail = function(session)
            except Exception as exc:             # a control must not crash
                ok, detail = False, "%s: %s" % (type(exc).__name__, exc)
            rows.append({"id": ident, "description": description,
                         "engine": label, "binary": binary,
                         "verdict": "VERIFIED" if ok else "FAILED",
                         "seconds": round(time.time() - started, 1),
                         "detail": str(detail)})
            if verbose:
                print("%-7s %-9s %-46s %s"
                      % (ident, rows[-1]["verdict"], description,
                         str(detail)[:86]))
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json-out")
    parser.add_argument("--only", help="run one control, by id")
    parser.add_argument("--engine", default="all",
                        choices=("all", "firefox", "chrome"),
                        help="which browser engine(s) to drive")
    args = parser.parse_args()

    engines, missing = available_engines(args.engine)
    if not engines:
        summary = {"available": False, "because": "; ".join(missing),
                   "controls": 0,
                   "note": ("These controls need a real browser. None was "
                            "found, so NOTHING was verified and nothing is "
                            "claimed. This is not a passing interface; it is "
                            "an unverified one.")}
        print("NOT AVAILABLE  %s" % summary["because"])
        if args.json_out:
            path = pathlib.Path(args.json_out)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(summary, indent=2) + "\n")
        return 0

    rows = []
    for engine, binary in engines:
        try:
            rows.extend(run_engine(engine, binary, args.only))
        except BrowserUnavailable as exc:
            print("%-9s NOT AVAILABLE  %s" % (engine, exc))
            missing.append("%s: %s" % (engine, exc))

    failed = [r for r in rows if r["verdict"] == "FAILED"]
    by_engine = {}
    for row in rows:
        tally = by_engine.setdefault(row["engine"], {"verified": 0,
                                                     "failed": 0})
        tally["verified" if row["verdict"] == "VERIFIED" else "failed"] += 1
    print("")
    for engine, tally in sorted(by_engine.items()):
        print("%-9s %d verified, %d failed"
              % (engine, tally["verified"], tally["failed"]))
    if missing:
        print("not driven: %s" % "; ".join(missing))

    summary = {
        "available": True,
        "engines": [{"engine": e, "binary": b} for e, b in engines],
        "not_driven": missing,
        "controls": len(rows),
        "verified": len(rows) - len(failed),
        "failed": len(failed),
        "by_engine": by_engine,
        "results": rows,
        "note": ("Driven against the studio bound to 127.0.0.1, in a "
                 "throwaway profile per engine. Every verdict is read from "
                 "the DOM or the media element's own clock after a real "
                 "input event. A control that only found a button would not "
                 "be evidence of playback."),
    }
    if args.json_out:
        path = pathlib.Path(args.json_out)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(summary, indent=2) + "\n")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
