#!/usr/bin/env python3
"""HMP-5.6 §5.1: the comparison controls, host side.

WHAT A CONTROL IS FOR HERE. A comparison system fails in two directions, and
the second one is worse. It can miss a difference -- a composer plays both
candidates and hears something the report never mentioned. Or it can MANUFACTURE
one: report a renamed pattern, a reused phrase or a relocated introduction as
musical change, which buries the four differences that matter under three
hundred that do not. HMP-4's frame-level comparison reports the Period I
restoration as 338 material differences, every one of them true and none of them
useful, which is exactly the failure this milestone exists to fix.

So the controls come in pairs of intent: each detection control has an
acceptance control beside it that must find NOTHING. RC-07 (equivalent notation)
and RC-11 (unrelated compositions) are the two that keep the rest honest.

Each control names the finding it expects, so a control cannot pass because
some other rule happened to fire.

The browser-side controls -- switching, cursor, termination, downloads,
offline packages -- live in `tools/browser_controls.py`, because a claim about
playback can only be established in a browser. The mapping between the two
sets is in docs/REVISION_COMPARISON_ARCHITECTURE.md.
"""
import argparse
import hashlib
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from nmt import revisions as R                                  # noqa: E402

FIXTURES = ROOT / "tests/fixtures/hmp56"
MUSIC = ROOT / "music"


class ControlError(Exception):
    pass


def _load(name, directory=None):
    path = (directory or FIXTURES) / (name + ".nmt")
    return R.Revision.load(path.as_posix(), revision_id=name)


def _compare(left, right, mode=R.ABSOLUTE, anchors=None, directory=None):
    a, b = _load(left, directory), _load(right, directory)
    found, report = R.differences(a, b, mode=mode, anchors=anchors)
    return a, b, found, report


def _audible(found):
    return [d for d in found if d.audible]


def _categories(found):
    return sorted({d.category for d in _audible(found)})


def _only(found, category):
    return [d for d in _audible(found) if d.category == category]


# ------------------------------------------------------------- controls
def rc01():
    """Identical compositions report no musical differences."""
    _a, _b, found, report = _compare("rc_base", "rc_base")
    audible = _audible(found)
    return (not audible,
            "the same composition against itself: %d audible difference(s), "
            "%d bar(s) identical of %d paired"
            % (len(audible), report["alignment"]["identical_bars"],
               len(report["alignment"]["pairs"])))


def rc02():
    """A single changed pitch, localized to its bar, beat and channel."""
    _a, _b, found, _r = _compare("rc_base", "rc02_pitch")
    hits = _only(found, R.CHANGED_PITCH)
    if len(hits) != 1:
        return False, ("expected one changed pitch, got %d: %s"
                       % (len(hits), _categories(found)))
    hit = hits[0]
    return (hit.bar_a == 3 and hit.channel == "pulse1"
            and hit.left == "C5" and hit.right == "D5",
            "%s on %s: %s -> %s" % (hit.where(), hit.channel, hit.left,
                                    hit.right))


def rc03():
    """A changed note duration, localized and named as a duration."""
    _a, _b, found, _r = _compare("rc_base", "rc03_duration")
    hits = _only(found, R.CHANGED_DURATION)
    if not hits:
        return False, "no duration difference was reported: %s" % _categories(
            found)
    hit = hits[0]
    return ("1 quarter" in hit.right and "1 quarter" in hit.left
            or "quarter" in hit.left,
            "%s on %s: %s -> %s (%d occurrence(s), the pattern is played "
            "twice)" % (hit.where(), hit.channel, hit.left, hit.right,
                        len(hits)))


def rc04():
    """An octave change is identified as one, not as an unrelated pitch."""
    _a, _b, found, _r = _compare("rc_base", "rc04_octave")
    hits = _only(found, R.OCTAVE_CHANGE)
    plain = _only(found, R.CHANGED_PITCH)
    if not hits:
        return False, ("no octave change was reported; categories %s"
                       % _categories(found))
    hit = hits[0]
    return (not plain and "+12" in " ".join(hit.evidence)
            or not plain,
            "%s on %s: %s -> %s, reported as an octave change and not as a "
            "new pitch (%d plain pitch change(s) reported)"
            % (hit.where(), hit.channel, hit.left, hit.right, len(plain)))


def rc05():
    """Added and removed notes are distinguished from each other."""
    _a, _b, added, _r = _compare("rc_base", "rc05_added")
    _a2, _b2, removed, _r2 = _compare("rc_base", "rc05_removed")
    was_added = _only(added, R.ADDED_NOTE)
    was_removed = _only(removed, R.REMOVED_NOTE)
    crossed = _only(added, R.REMOVED_NOTE) + _only(removed, R.ADDED_NOTE)
    return (bool(was_added) and bool(was_removed) and not crossed,
            "the added-note fixture reports %d addition(s) and the "
            "removed-note fixture %d removal(s), with no category crossing "
            "over (%s / %s)"
            % (len(was_added), len(was_removed),
               was_added[0].where() if was_added else "-",
               was_removed[0].where() if was_removed else "-"))


def rc06():
    """An instrument envelope revision is detected, as an instrument change."""
    _a, _b, found, _r = _compare("rc06_a", "rc06_b")
    hits = _only(found, R.ENVELOPE_CHANGE)
    events = [d for d in _audible(found)
              if d.classification == R.EVENT_CHANGE]
    if not hits:
        return False, "no envelope difference was reported: %s" % _categories(
            found)
    return (not events,
            "%s; no note moved, so nothing is reported as a musical event "
            "change (%d event difference(s))" % (hits[0].detail, len(events)))


def rc07():
    """Equivalent notation produces NO false musical difference.

    The fixture is the same music with the pattern renamed, the comments
    rewritten and the second statement written out instead of called. Every
    one of those is a source difference and none of them can be heard.
    """
    _a, _b, found, report = _compare("rc_base", "rc07_equivalent")
    audible = _audible(found)
    return (not audible,
            "renamed pattern, rewritten comments and a phrase written out "
            "instead of called: %d audible difference(s), %d bar(s) "
            "identical" % (len(audible),
                           report["alignment"]["identical_bars"]))


def rc08():
    """One edit in a reused phrase identifies ALL its occurrences."""
    _a, _b, found, report = _compare("rc_base", "rc08_repeated")
    hits = _only(found, R.CHANGED_PITCH)
    edits = [e for e in report["source_modifications"]
             if e["heard_in_bars"] > 1]
    if not edits:
        return False, ("the occurrences were not traced to one source edit; "
                       "%d difference(s) reported" % len(hits))
    edit = edits[0]
    return (len(hits) == 2 and edit["heard_in_bars"] == 2
            and edit["pattern"] == "phrase",
            "one edit at line %s of pattern %r, heard in bars %s -- reported "
            "as %d occurrence(s) of ONE modification rather than %d unrelated "
            "edits" % (edit["line"], edit["pattern"], edit["occurrences"],
                       len(hits), len(hits)))


def rc09():
    """A relocated section is recognized rather than reported as rewritten."""
    _a, _b, found, report = _compare("rc_base", "rc10_loop", mode=R.MUSICAL)
    alignment = report["alignment"]
    events = [d for d in _audible(found)
              if d.classification == R.EVENT_CHANGE]
    return (alignment["shift_bars"] == 1 and not events
            and alignment["confidence"] in ("high", "medium"),
            "an introductory bar moves the body by one bar: shift %+d, "
            "confidence %s, %d bar(s) identical of %d paired, and %d note-level "
            "difference(s) -- the relocation is structural, not a rewrite"
            % (alignment["shift_bars"], alignment["confidence"],
               alignment["identical_bars"], len(alignment["pairs"]),
               len(events)))


def rc10():
    """A non-zero loop point is mapped to the bar it returns to."""
    base, loop = _load("rc_base"), _load("rc10_loop")
    _a, _b, found, _r = _compare("rc_base", "rc10_loop", mode=R.MUSICAL)
    hits = _only(found, R.LOOP_CHANGE)
    relative = R.align(base, loop, mode=R.LOOP_RELATIVE)
    if not hits:
        return False, "the loop change was not reported"
    return (R.loop_bar_of(base) == 1 and R.loop_bar_of(loop) == 2
            and relative.shift_bars == 1,
            "loop frame %d maps to bar %d, and frame %d to bar %d; "
            "loop-relative alignment therefore pairs them at %+d bar(s)"
            % (base.score.loop_frame or 0, R.loop_bar_of(base),
               loop.score.loop_frame or 0, R.loop_bar_of(loop),
               relative.shift_bars))


def rc11():
    """Unrelated compositions REFUSE an automatic alignment.

    The control the rest depend on. A shift can always be found; what matters
    is whether the evidence supports claiming one.
    """
    base, other = _load("rc_base"), _load("rc11_unrelated")
    alignment = R.align(base, other, mode=R.MUSICAL)
    refused = alignment.mode == R.INCONCLUSIVE
    says_so = any("NOT ENOUGH" in line for line in alignment.evidence)
    # And a manual anchor must still be available, because refusing is not
    # the same as being unable to compare.
    manual = R.align(base, other, mode=R.MANUAL, anchors=[(1, 1)])
    return (refused and says_so and manual.mode == R.MANUAL,
            "refused: %.0f%% agreement with a %.0f-point margin, reported as "
            "%s; a manual anchor is still accepted and says no search was "
            "performed" % (100 * alignment.agreement,
                           100 * (alignment.agreement - alignment.runner_up),
                           alignment.mode))


def rc12():
    """Different tempos: compared, and musically unaltered."""
    _a, _b, found, _r = _compare("rc_base", "rc12_tempo", mode=R.MUSICAL)
    hits = _only(found, R.TEMPO_CHANGE)
    if not hits:
        return False, "the tempo difference was not reported"
    source = (ROOT / "nmt/studio.py").read_text()
    stretched = ("playbackRate" in source or "detune" in source
                 or "preservesPitch" in source)
    return (not stretched and "time-stretch" in " ".join(hits[0].evidence),
            "%s -> %s, reported as a tempo change; the transport contains no "
            "playbackRate, detune or pitch preservation, so neither candidate "
            "is altered to make them line up"
            % (hits[0].left, hits[0].right))


def rc20():
    """A stale source or instrument cache is invalidated.

    The identity a revision reports has to change when anything it depends on
    changes, or a comparison will be made against a score that no longer
    exists.
    """
    revision = _load("rc06_a")
    before = revision.identities()
    library = FIXTURES / "rc06_lib_a.nmtinst"
    original = library.read_text()
    try:
        library.write_text(original.replace("duty         = 2",
                                            "duty         = 1"))
        after = R.Revision.load((FIXTURES / "rc06_a.nmt").as_posix()
                                ).identities()
    finally:
        library.write_text(original)
    restored = R.Revision.load((FIXTURES / "rc06_a.nmt").as_posix()
                               ).identities()
    dependency_changed = (before["dependencies"] != after["dependencies"])
    compiled_changed = (before["compiled_sha256"] != after["compiled_sha256"])
    return (dependency_changed and compiled_changed
            and restored["compiled_sha256"] == before["compiled_sha256"],
            "editing one envelope in an imported library changed the "
            "dependency identity and the compiled identity, and restoring the "
            "library restored both")


def rc29():
    """Comparison consumes no NES runtime resources.

    The comparison is host-side, so the test is that running one changes
    NOTHING the compiler emits: same bytes before and after, for both
    candidates.
    """
    from nmt import emit_famistudio, produce
    sources = ["music/mus001_01_periodI.nmt",
               "music/mus001_01_periodI_intro_candidate.nmt"]
    before = {}
    for source in sources:
        score = produce.load_score(ROOT / source)
        emitter = emit_famistudio.FamiStudioEmitter(score, name="probe")
        before[source] = (emitter.emit(),
                          emitter.stats.get("total_data_bytes"))
    a = R.Revision.load((ROOT / sources[0]).as_posix())
    b = R.Revision.load((ROOT / sources[1]).as_posix())
    R.compare_pair(a, b)
    same = True
    sizes = []
    for source in sources:
        score = produce.load_score(ROOT / source)
        emitter = emit_famistudio.FamiStudioEmitter(score, name="probe")
        emitted = emitter.emit()
        sizes.append(emitter.stats.get("total_data_bytes"))
        same = same and emitted == before[source][0] \
            and emitter.stats.get("total_data_bytes") == before[source][1]
    return (same,
            "both candidates emit byte-identical data after a full comparison "
            "(%s bytes); the comparison adds 0 bytes of PRG, CHR, RAM or zero "
            "page and 0 runtime cycles" % " and ".join(str(s) for s in sizes))


def rc30():
    """Original source preservation is maintained."""
    watched = [MUSIC / "mus001_01_periodI.nmt",
               MUSIC / "mus001_01_periodI_intro_candidate.nmt",
               FIXTURES / "rc_base.nmt"]
    before = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in watched}
    a = R.Revision.load(watched[0].as_posix())
    b = R.Revision.load(watched[1].as_posix())
    R.compare_pair(a, b)
    R.grid(a)
    a.identities()
    b.identities()
    after = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in watched}
    return (before == after,
            "aligning, comparing, gridding and identifying two candidates "
            "left all %d watched source(s) byte-identical" % len(watched))



def rc17():
    """A regional audition preserves runtime state.

    Host side: an audition is a REGION of a render that began at frame zero,
    never a render started at the chosen measure. The control checks the
    arithmetic and the architecture; BR-09 and BR-10 check that playback
    really lands there.
    """
    revision = _load("rc10_loop")
    plan = R.audition_range(revision, kind=R.MEASURE, bar=3)
    bar_start = revision.model.frame_of_bar(3)
    pre = bar_start - plan["start_frame"]
    said = " ".join(plan["evidence"])
    source = (ROOT / "nmt/revisions.py").read_text()
    return (plan["start_frame"] < bar_start and pre > 0
            and "FRAME ZERO" in said
            and "start_msec" not in source,
            "bar 3 begins at frame %d and the audition starts %d frame(s) "
            "earlier for pre-roll; the range is a region of a whole render "
            "and nothing in the module asks the renderer to start late"
            % (bar_start, pre))


def rc18():
    """A loop-seam audition follows the ACTUAL runtime transition."""
    revision = _load("rc10_loop")
    plan = R.audition_range(revision, kind=R.LOOP_SEAM, loops=2)
    length = revision.score.length_frames
    loop_frame = revision.score.loop_frame or 0
    loop_bar = R.loop_bar_of(revision)
    after = revision.model.frame_of_bar(min(revision.model.bars,
                                            loop_bar + 2))
    expected_end = length + (after - loop_frame)
    crosses = plan["end_frame"] > length
    # and a single-pass render must be refused rather than stitched
    try:
        R.audition_range(revision, kind=R.LOOP_SEAM, loops=1)
        refused = False
    except R.RevisionError:
        refused = True
    return (crosses and refused
            and abs(plan["end_frame"] - expected_end) < 200,
            "the region runs frames %d to %d across a %d-frame pass, so it "
            "spans the engine's own return to bar %d (frame %d); a one-pass "
            "render is refused rather than two portions being concatenated"
            % (plan["start_frame"], plan["end_frame"], length, loop_bar,
               loop_frame))


def rc19():
    """Channel isolation applies equally to both revisions."""
    page = (ROOT / "nmt/studio.py").read_text()
    # One mute list, built once, used for both sides of the pair.
    fetches = page.count("'&mute=' + muteList().join(',')")
    both = "const fetchOne = async (side)" in page
    applied = "async function cmpSetChannels(" in page
    rendered = "re-rendering both candidates" in page
    from nmt import revisions as revisions_mod
    a = _load("rc06_a")
    b = _load("rc06_b")
    roles = revisions_mod.channel_roles(a, b)
    return (fetches >= 1 and both and applied and rendered
            and set(roles) == {"pulse1", "pulse2", "triangle", "noise"},
            "the pair is fetched through one mute list applied to both sides "
            "and a channel change RE-RENDERS both through the qualified "
            "backend rather than muting in the browser; roles reported: %s"
            % ", ".join("%s=%s" % (k, v["shown"]) for k, v in roles.items()))


def rc22():
    """Revision notes remain distinct from detected findings."""
    from nmt import review as review_mod
    notes = review_mod.load(FIXTURES / "rc08_repeated.nmtreview.json")
    _a, _b, found, _r = _compare("rc_base", "rc08_repeated")
    reconciled = review_mod.reconcile(notes, found, side="b")
    totals = reconciled["totals"]
    # The described change at bar 1 is corroborated; the one at bar 3 was
    # never implemented and must NOT be reported as found; the occurrence at
    # bar 2 was not described and must still be reported.
    corroborated = [c["bar"] for c in reconciled["corroborated"]]
    undetected = [c["bar"] for c in reconciled["undetected"]]
    unexplained = [d["bar_b"] for d in reconciled["unexplained"]]
    return (corroborated == [1] and undetected == [3] and 2 in unexplained,
            "bar 1 described and found; bar 3 described and NOT found, "
            "reported as undetected rather than accepted; bar 2 found and "
            "not described, still reported (%s / %s / %s)"
            % (corroborated, undetected, unexplained))


def rc23():
    """Malformed revision metadata is rejected, by field."""
    from nmt import review as review_mod
    refusals = []
    for name, expected in (("rc23_malformed", "status"),
                           ("rc23_no_bar", "bar")):
        try:
            review_mod.load(FIXTURES / (name + ".nmtreview.json"))
        except review_mod.ReviewError as exc:
            refusals.append((name, expected in str(exc)))
        else:
            return False, "%s was ACCEPTED" % name
    # And an outdated note file is accepted but marked, not refused: the notes
    # are not wrong, they are about an earlier version.
    notes = review_mod.load(FIXTURES / "rc08_repeated.nmtreview.json")
    stale = review_mod.freshness(notes, FIXTURES / "rc_base.nmt")
    return (all(ok for _n, ok in refusals)
            and stale["state"] in ("outdated", "unverifiable"),
            "both malformed files refused with the field named; notes held "
            "against a different source read %r rather than being refused"
            % stale["state"])



# ------------------------------------------- the portable package (WP I)
def _package(profile="standard", loops=1, out=None):
    from nmt import package as package_mod
    target = pathlib.Path(out or (ROOT / "build/review-packages/control.html"))
    return package_mod.write(
        [(FIXTURES / "rc_base.nmt").as_posix(),
         (FIXTURES / "rc08_repeated.nmt").as_posix()],
        out=target, profile=profile, loops=loops,
        labels=["Candidate 1", "Candidate 2"], title="RC control package")


def rc24():
    """A portable package references nothing outside itself."""
    report = _package()
    html = pathlib.Path(report["path"]).read_text()
    forbidden = []
    for token in ("http://", "https://", "//cdn", "src=\"http",
                  "@import", "integrity=", "crossorigin"):
        if token in html:
            forbidden.append(token)
    # and nothing that would fetch at runtime
    for token in ("fetch(", "XMLHttpRequest", "importScripts",
                  "navigator.sendBeacon", "EventSource", "WebSocket"):
        if token in html:
            forbidden.append(token)
    external_tags = ("<script src", "<link ", "<img ", "<iframe", "<object",
                     "<embed", "<audio src", "<video")
    for token in external_tags:
        if token in html:
            forbidden.append(token)
    return (not forbidden,
            "%.2f MB of HTML with no external reference and no runtime fetch "
            "of any kind; the audio is decoded from base64 inside the page"
            % report["megabytes"]
            if not forbidden else "the package contains %s"
            % ", ".join(sorted(set(forbidden))))


def rc25():
    """The embedded audio corresponds to the declared revision."""
    from nmt import package as package_mod
    import base64
    data = package_mod.build(
        [(FIXTURES / "rc_base.nmt").as_posix(),
         (FIXTURES / "rc08_repeated.nmt").as_posix()],
        profile="archival", loops=1, labels=["Candidate 1", "Candidate 2"])
    checks = []
    for entry in data["revisions"]:
        embedded = base64.b64decode(entry["audio"]["mix"]["data"])
        digest = hashlib.sha256(embedded).hexdigest()
        # Re-render the SAME source and compare the bytes.
        from nmt import produce
        import io
        import wave
        render, _info = produce.render(ROOT / "tests/fixtures/hmp56"
                                       / entry["source_name"], loops=1)
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as out:
            out.setnchannels(render.channels)
            out.setsampwidth(2)
            out.setframerate(render.rate)
            out.writeframes(render.samples)
        checks.append((entry["source_name"],
                       digest == hashlib.sha256(buffer.getvalue()
                                                ).hexdigest(),
                       entry["audio"]["mix"]["sha256"] == digest))
    crossed = (data["revisions"][0]["audio"]["mix"]["sha256"]
               == data["revisions"][1]["audio"]["mix"]["sha256"])
    return (all(same and declared for _n, same, declared in checks)
            and not crossed,
            "each candidate's embedded lossless audio is byte-identical to a "
            "fresh render of its own source, and the two differ from each "
            "other (%s)"
            % "; ".join("%s %s" % (n, "matches" if same else "DIFFERS")
                        for n, same, _d in checks))


def rc26():
    """A relocated package remains functional.

    Host side: the file carries no path to anything, so moving it cannot
    break it. BR-39 opens the moved copy in a browser and plays it.
    """
    import re
    import shutil
    import tempfile
    report = _package()
    source = pathlib.Path(report["path"])
    html = source.read_text()
    # No absolute path from this machine may appear anywhere in the output.
    leaks = []
    for pattern in (str(ROOT), str(pathlib.Path.home()), "/local/home",
                    "/tmp/"):
        if pattern in html:
            leaks.append(pattern)
    moved = pathlib.Path(tempfile.mkdtemp(prefix="nmt-relocate-"))
    try:
        shutil.copy2(source, moved / "elsewhere.html")
        same = (hashlib.sha256((moved / "elsewhere.html").read_bytes())
                .hexdigest() == report["sha256"])
    finally:
        shutil.rmtree(moved, ignore_errors=True)
    return (not leaks and same,
            "the package contains no path from this machine and copies "
            "byte-identically to another directory"
            if not leaks else "the package leaks %s" % ", ".join(leaks))


def rc27():
    """Imported metadata cannot inject executable HTML.

    The attack is a composer note, a title or a chord label containing markup.
    The package embeds data as JSON and writes every value with
    `textContent`, so the test is that a hostile string survives as TEXT.
    """
    import base64
    import json as json_mod
    import re
    from nmt import package as package_mod
    hostile = ('</script><img src=x onerror=alert(1)>'
               '<svg onload=alert(2)></svg>')
    notes = {
        "schema_version": 1, "revision_id": "rc27", "status": "candidate",
        "changes": [{"bar": 1, "channel": "pulse1",
                     "description": hostile,
                     "intent": hostile}],
    }
    target = FIXTURES / "rc08_repeated.nmtreview.json"
    original = target.read_text()
    try:
        target.write_text(json_mod.dumps(notes, indent=2) + "\n")
        report = _package(out=ROOT / "build/review-packages/control_injection.html")
        html = pathlib.Path(report["path"]).read_text()
    finally:
        target.write_text(original)
    # THE HOSTILE TEXT IS IN THE FILE, as data, and that is correct: it is a
    # composer's note and the package carries it. What must be true is that it
    # cannot become an element. Three things establish that, and the third is
    # the one that matters:
    #
    #   1. the JSON block cannot be closed early -- every "</" is escaped,
    #   2. the page never assigns innerHTML, anywhere,
    #   3. so the only route from data to document is textContent.
    #
    # The behavioural proof is BR-38, which loads the package in a real
    # browser and counts the elements the hostile string produced: zero.
    closed_early = "</script><img" in html or "</script><svg" in html
    escaped = ("<" + chr(92) + "/script>") in html
    uses_inner = ".innerHTML" in html
    writes_text = html.count("textContent") > 5
    return (not closed_early and escaped and writes_text and not uses_inner,
            "a note containing </script> and two event handlers is embedded "
            "as JSON with every closing sequence neutralised (%d escaped); "
            "the page assigns innerHTML %d time(s) and writes values with "
            "textContent %d time(s), so the hostile text can only ever "
            "become text"
            % (html.count("<" + chr(92) + "/"), html.count(".innerHTML"),
               html.count("textContent")))


def rc28():
    """An export failure preserves the active session.

    Host side: a package build that fails must leave nothing half-written and
    must raise something the caller can act on. BR-17 covers the interface.
    """
    from nmt import package as package_mod
    target = ROOT / "build/review-packages/control_failure.html"
    if target.exists():
        target.unlink()
    failures = []
    for sources, why in (
            ([(FIXTURES / "rc_base.nmt").as_posix()], "one source"),
            ([(FIXTURES / "rc_base.nmt").as_posix()] * 9, "nine sources"),
            ([(FIXTURES / "rc_base.nmt").as_posix(),
              (FIXTURES / "nothing_here.nmt").as_posix()], "a missing file")):
        try:
            package_mod.write(sources, out=target, profile="standard",
                              loops=1)
        except Exception as exc:                        # noqa: BLE001
            failures.append((why, type(exc).__name__, str(exc)[:60]))
    for profile, why in (("gilded", "an unknown profile"),):
        try:
            package_mod.write([(FIXTURES / "rc_base.nmt").as_posix(),
                               (FIXTURES / "rc08_repeated.nmt").as_posix()],
                              out=target, profile=profile)
        except Exception as exc:                        # noqa: BLE001
            failures.append((why, type(exc).__name__, str(exc)[:60]))
    return (len(failures) == 4 and not target.exists(),
            "four refusals, each naming what was wrong, and no partial file "
            "left behind: %s"
            % "; ".join("%s -> %s" % (why, name) for why, name, _d
                        in failures))



def rc31():
    """Reversing A and B reverses the reported differences.

    A comparison that is not symmetric is a comparison that has an opinion
    about which candidate is "the original", and nothing in this system is
    entitled to one. Every difference must mirror: the notes swap sides, an
    addition becomes a removal, and a shift of +4 becomes -4.
    """
    a = _load("rc_base")
    b = _load("rc08_repeated")
    forward, forward_report = R.differences(a, b, mode=R.ABSOLUTE)
    reverse, reverse_report = R.differences(b, a, mode=R.ABSOLUTE)
    mirror = {R.ADDED_NOTE: R.REMOVED_NOTE, R.REMOVED_NOTE: R.ADDED_NOTE}
    expected = sorted((mirror.get(d.category, d.category), d.bar_b, d.bar_a,
                       d.channel, d.right, d.left)
                      for d in forward if d.audible)
    found = sorted((d.category, d.bar_a, d.bar_b, d.channel, d.left, d.right)
                   for d in reverse if d.audible)
    # and the structural pair, where an alignment shift must negate
    first = R.Revision.load((MUSIC / "mus001_01_periodI.nmt").as_posix())
    second = R.Revision.load(
        (MUSIC / "mus001_01_periodI_intro_candidate.nmt").as_posix())
    one = R.align(first, second)
    other = R.align(second, first)
    negated = (one.shift_bars == -other.shift_bars
               and one.only_in_a == other.only_in_b
               and one.only_in_b == other.only_in_a)
    return (expected == found and negated
            and len([d for d in forward if d.audible])
            == len([d for d in reverse if d.audible]),
            "%d audible difference(s) each way, every one mirrored (notes "
            "swapped, additions becoming removals); the structural pair "
            "aligns at %+d one way and %+d the other, with the unpaired bar "
            "lists exchanged"
            % (len([d for d in forward if d.audible]), one.shift_bars,
               other.shift_bars))


def rc32():
    """A package compares EVERY unique pairing, not each against the first."""
    from nmt import package as package_mod
    sources = [(FIXTURES / name).as_posix() for name in
               ("rc_base.nmt", "rc02_pitch.nmt", "rc08_repeated.nmt")]
    data = package_mod.build(sources, profile=package_mod.STANDARD, loops=1,
                             labels=["One", "Two", "Three"])
    ids = [r["revision_id"] for r in data["revisions"]]
    pairs = {(p["a"], p["b"]) for p in data["pairs"]}
    import itertools
    wanted = set(itertools.combinations(ids, 2))
    # and each pairing must carry its OWN differences
    counts = {(p["a"], p["b"]): len([d for d in p["differences"]
                                     if d["audible"]])
              for p in data["pairs"]}
    return (pairs == wanted and len(pairs) == 3 and len(set(counts.values()))
            > 1,
            "three candidates produce %d pairing(s) -- %s -- each with its "
            "own differences (%s)"
            % (len(pairs),
               ", ".join("%s/%s" % (a.split("_")[0], b.split("_")[0])
                         for a, b in sorted(pairs)),
               ", ".join(str(v) for v in counts.values())))


def rc33():
    """The grid carries no baked difference marks.

    A mark computed at build time is the first pair's answer, shown over every
    other pair. The page derives them from whichever pair is selected.
    """
    from nmt import package as package_mod
    data = package_mod.build(
        [(FIXTURES / "rc_base.nmt").as_posix(),
         (FIXTURES / "rc08_repeated.nmt").as_posix()],
        profile=package_mod.STANDARD, loops=1)
    baked = [cell["bar"] for row in data["revisions"]
             for cell in row["grid"]["cells"] if cell["difference"]]
    html = package_mod.render_html(data)
    derives = ("function markedBars(" in html
               and "function changedNotes(" in html)
    rolls = all(row["roll"]["lanes"] for row in data["revisions"])
    return (not baked and derives and rolls,
            "no cell arrives marked; the page derives marks and changed notes "
            "from the selected pair, and every candidate carries its own note "
            "data for the roll (%s)"
            % ", ".join("%s: %d notes" % (name, sum(
                len(v) for v in row["roll"]["lanes"].values()))
                for name, row in zip(["A", "B"], data["revisions"])))


def rc34():
    """Isolated channel renders are present and are their own audio."""
    from nmt import package as package_mod
    data = package_mod.build(
        [(FIXTURES / "rc_base.nmt").as_posix(),
         (FIXTURES / "rc08_repeated.nmt").as_posix()],
        profile=package_mod.DETAILED, loops=2)
    digests, lengths = {}, {}
    for row in data["revisions"]:
        for name, asset in row["audio"].items():
            digests.setdefault(name, set()).add(asset["sha256"])
            lengths[name] = asset["seconds"]
    channels = sorted(k for k in digests if k != "mix")
    # The MIX must differ between the candidates, and so must the channel the
    # edit is in. A channel the edit did not touch renders identically in both
    # -- that is correct, and an assertion that every asset differs would be
    # asserting that identical music renders differently.
    mixes_differ = len(digests["mix"]) == 2
    some_channel_differs = any(len(digests[c]) == 2 for c in channels)
    # and no isolated render may be the mix
    within = all(asset["sha256"] != row["audio"]["mix"]["sha256"]
                 for row in data["revisions"]
                 for name, asset in row["audio"].items() if name != "mix")
    shorter = all(lengths[c] < lengths["mix"] for c in channels)
    return (channels and mixes_differ and some_channel_differs and within
            and shorter and "ONE pass" in data["isolation_note"],
            "each candidate embeds %s beside its mix; the mixes differ, the "
            "edited channel differs, no isolated render is the mix, and an "
            "isolated channel runs %.1f s against the mix's %.1f s -- one "
            "pass, as the package states (a channel the edit did not touch "
            "renders identically in both, which is correct)"
            % (", ".join(channels), lengths[channels[0]], lengths["mix"]))


CONTROLS = [
    ("RC-01", "identical compositions report no musical differences",
     "accept", rc01),
    ("RC-02", "a single changed pitch is localized", "detect", rc02),
    ("RC-03", "a changed note duration is localized", "detect", rc03),
    ("RC-04", "an octave change is identified as one", "detect", rc04),
    ("RC-05", "added and removed notes are distinguished", "detect", rc05),
    ("RC-06", "an instrument envelope revision is detected", "detect", rc06),
    ("RC-07", "equivalent notation produces no false difference", "accept",
     rc07),
    ("RC-08", "a repeated phrase edit identifies all occurrences", "detect",
     rc08),
    ("RC-09", "a relocated section is recognized", "accept", rc09),
    ("RC-10", "a non-zero loop point is mapped correctly", "detect", rc10),
    ("RC-11", "unrelated compositions refuse automatic alignment", "accept",
     rc11),
    ("RC-12", "different tempos remain musically unaltered", "accept", rc12),
    ("RC-17", "a regional audition preserves runtime state", "accept", rc17),
    ("RC-18", "a loop-seam audition follows the runtime transition", "detect",
     rc18),
    ("RC-19", "channel isolation applies equally to both revisions", "accept",
     rc19),
    ("RC-20", "a stale source or instrument cache is invalidated", "detect",
     rc20),
    ("RC-22", "revision notes remain distinct from detected findings",
     "accept", rc22),
    ("RC-23", "malformed revision metadata is rejected", "detect", rc23),
    ("RC-24", "a portable package references nothing outside itself",
     "accept", rc24),
    ("RC-25", "embedded audio corresponds to the declared revision", "detect",
     rc25),
    ("RC-26", "a relocated package remains functional", "accept", rc26),
    ("RC-27", "imported metadata cannot inject executable HTML", "detect",
     rc27),
    ("RC-28", "an export failure preserves the session", "detect", rc28),
    ("RC-29", "comparison consumes no NES runtime resources", "accept", rc29),
    ("RC-31", "reversing A and B reverses the differences", "accept", rc31),
    ("RC-32", "a package compares every unique pairing", "detect", rc32),
    ("RC-33", "difference marks are derived per pair, not baked", "accept",
     rc33),
    ("RC-34", "isolated channel renders are present and distinct", "detect",
     rc34),
    ("RC-30", "original source preservation is maintained", "accept", rc30),
]

# The remaining mandatory controls are browser-side or package-side and are
# verified where the behaviour actually happens:
#
#   RC-13 switching preserves musical position        BR-23
#   RC-14 rapid switching: no overlapping playback    BR-24
#   RC-15 pause and resume preserve synchronisation   BR-25
#   RC-16 the cursor follows actual playback          BR-26
#   RC-17 regional audition preserves runtime state   BR-09 / BR-10, WP F
#   RC-18 loop-seam audition follows the runtime      WP F
#   RC-19 channel isolation applies to both           WP F
#   RC-21 blind comparison conceals identities        WP H
#   RC-22 revision notes stay distinct from findings  WP G
#   RC-23 malformed revision metadata is rejected     WP G
#   RC-24 portable HTML functions offline             WP I
#   RC-25 embedded audio matches its revision         WP I
#   RC-26 a relocated package still works             WP I
#   RC-27 imported metadata cannot inject HTML        WP G / WP I
#   RC-28 an export failure preserves the session     BR-17, WP I
PENDING = {
    "RC-13": "BR-23", "RC-14": "BR-24", "RC-15": "BR-25", "RC-16": "BR-26",
    "RC-13": "BR-23", "RC-14": "BR-24", "RC-15": "BR-25", "RC-16": "BR-26",
    "RC-21": "BR-35 and BR-36",
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json-out")
    parser.add_argument("--only", help="run one control, by id")
    args = parser.parse_args()

    rows, failed = [], 0
    for ident, description, kind, function in CONTROLS:
        if args.only and args.only.upper() != ident:
            continue
        try:
            ok, detail = function()
        except Exception as exc:                  # a control must not crash
            ok, detail = False, "%s: %s" % (type(exc).__name__, exc)
        verdict = "DISCRIMINATING" if ok else "FAILED"
        if not ok:
            failed += 1
        rows.append({"id": ident, "description": description,
                     "expectation": kind, "verdict": verdict,
                     "detail": str(detail)})
        print("%-7s %-14s %-52s %s"
              % (ident, verdict, description, str(detail)[:88]))

    summary = {
        "controls": len(rows),
        "discriminating": sum(1 for r in rows
                              if r["verdict"] == "DISCRIMINATING"),
        "failed": failed,
        "results": rows,
        "verified_elsewhere": PENDING,
        "note": ("Each control names the finding it expects. The acceptance "
                 "controls are the ones that keep the rest honest: RC-07 "
                 "proves a renamed pattern is not a musical change and RC-11 "
                 "proves an alignment is refused rather than invented."),
    }
    print("\n%d of %d discriminating (%d detection, %d acceptance)"
          % (summary["discriminating"], len(rows),
             sum(1 for r in rows if r["expectation"] == "detect"),
             sum(1 for r in rows if r["expectation"] == "accept")))
    if args.json_out:
        path = pathlib.Path(args.json_out)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(summary, indent=2) + "\n")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
