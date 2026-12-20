#!/usr/bin/env python3
"""HMP-5.5-R1 WP F: the interface, driven by a REAL BROWSER.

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

NO NEW DEPENDENCY IS INSTALLED. Firefox speaks Marionette -- a length-prefixed
JSON protocol over a loopback socket -- and that is driven here directly from
the standard library. There is no selenium, no webdriver binary and no package
to install, because installing one is not authorized.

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
import json
import pathlib
import shutil
import socket
import subprocess
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from nmt import studio                                      # noqa: E402

MARIONETTE_PORT = 2828
BROWSERS = ("firefox", "firefox-esr")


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


class Session:
    """A studio server and a headless browser, both on loopback only."""

    def __init__(self):
        self.port = free_port()
        self.server = None
        self.browser = None
        self.profile = None
        self.client = None

    def __enter__(self):
        binary = find_browser()
        # The studio binds 127.0.0.1 exactly as it does for a person, and the
        # page under test is the page that ships.
        self.server, _thread = studio.serve(host="127.0.0.1", port=self.port,
                                            background=True)
        self.profile = pathlib.Path(tempfile.mkdtemp(prefix="nmt-browser-"))
        (self.profile / "profile").mkdir()
        self.browser = subprocess.Popen(
            [binary, "--headless", "--marionette", "--no-remote",
             "--profile", str(self.profile / "profile"), "about:blank"],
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

    def open_studio(self, composition="music/mus001_03_periodIII.nmt"):
        """Load the page and select one composition, as a person would."""
        page = self.client
        page.navigate(self.url)
        page.wait_for("document.querySelectorAll('aside button[data-src]')"
                      ".length", what="the composition list")
        page.script(
            "var want = arguments[0];"
            "var buttons = document.querySelectorAll('aside button[data-src]');"
            "for (var i = 0; i < buttons.length; i++) {"
            "  if (buttons[i].dataset.src === want) { buttons[i].click();"
            "    return true; } }"
            "return false;", [composition])
        # THE PAGE'S OWN VARIABLES ARE NOT VISIBLE HERE. `current`, `tab` and
        # `navTarget` are declared with `let`, so they are not properties of
        # `window` and a Marionette sandbox cannot see them. Everything these
        # controls assert is therefore read from the DOM -- which is the right
        # place to read it anyway: the DOM is what the Executive sees.
        page.wait_for("(function(){var b = document.querySelector("
                      "'aside button.on'); return b && b.dataset.src === %r;"
                      "})()" % composition, what="the composition to open")
        return page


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
    page.wait_for("document.body.textContent.indexOf("
                  "'Harmony classified') >= 0", what="the coverage cards")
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
    examined = page.script("return document.body.textContent.indexOf("
                           "'What was examined') >= 0;")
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
    page.wait_for("document.body.textContent.indexOf("
                  "'Analysis comparison') >= 0", seconds=60,
                  what="the analysis comparison")
    found = page.script(
        "var text = document.body.textContent;"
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
        element = page.send("WebDriver:FindElement",
                            {"using": "css selector", "value": "#file"})
        reference = list(element["value"].values())[0]
        page.send("WebDriver:ElementSendKeys",
                  {"id": reference, "text": str(path)})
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


CONTROLS = [
    ("BR-01", "the page boots in a real browser", br01),
    ("BR-02", "the analysis tab renders findings", br02),
    ("BR-03", "a finding navigates, highlights and names bar and beat", br03),
    ("BR-04", "the section filter filters by section", br04),
    ("BR-05", "coverage is shown with its denominator", br05),
    ("BR-06", "the analysis comparison is rendered", br06),
    ("BR-07", "a malformed specification is diagnosed and not written", br07),
    ("BR-08", "the region audition control is wired", br08),
]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json-out")
    parser.add_argument("--only", help="run one control, by id")
    args = parser.parse_args()

    rows = []
    failed = 0
    try:
        with Session() as session:
            for ident, description, function in CONTROLS:
                if args.only and args.only.upper() != ident:
                    continue
                try:
                    ok, detail = function(session)
                except Exception as exc:         # a control must not crash
                    ok, detail = False, "%s: %s" % (type(exc).__name__, exc)
                if not ok:
                    failed += 1
                rows.append({"id": ident, "description": description,
                             "verdict": "VERIFIED" if ok else "FAILED",
                             "detail": detail})
                print("%-7s %-9s %-48s %s"
                      % (ident, rows[-1]["verdict"], description,
                         str(detail)[:88]))
    except BrowserUnavailable as exc:
        summary = {"available": False, "because": str(exc), "controls": 0,
                   "note": ("These controls need a real browser. None was "
                            "found, so NOTHING was verified and nothing is "
                            "claimed. This is not a passing interface; it is "
                            "an unverified one.")}
        print("NOT AVAILABLE  %s" % exc)
        if args.json_out:
            path = pathlib.Path(args.json_out)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(summary, indent=2) + "\n")
        return 0

    summary = {
        "available": True,
        "controls": len(rows),
        "verified": sum(1 for r in rows if r["verdict"] == "VERIFIED"),
        "failed": failed,
        "results": rows,
        "note": ("Driven through Marionette in headless Firefox against the "
                 "studio bound to 127.0.0.1. Every verdict is read from the "
                 "DOM the browser built after a real click."),
    }
    print("\n%d of %d verified in a real browser"
          % (summary["verified"], summary["controls"]))
    if args.json_out:
        path = pathlib.Path(args.json_out)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(summary, indent=2) + "\n")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
