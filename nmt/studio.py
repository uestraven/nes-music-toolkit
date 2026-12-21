#!/usr/bin/env python3
"""NMT Studio -- a local auditioning and inspection application.

HMP-5 WP D. The Executive experience is the requirement: open a .nmt, press
Play, hear the compiled composition, see the arrangement, isolate channels,
compare revisions. Usability over visual sophistication.

WHY A LOCALLY SERVED BROWSER INTERFACE

The framework choice was free (HMP-5 §11) and this one is chosen for a reason
that matters more than looks: **the browser already has the audio device.**
A desktop toolkit would need a Python audio binding -- another dependency, one
more thing to build on macOS, and the exact class of dependency that blocked
HMP-4 for a milestone. An `<audio>` element plays a WAV the server renders,
with no audio library anywhere in the stack.

It also follows from what is already true: this host has no `/dev/snd`, so
nothing here can be heard locally whatever is built. Serving audio over
loopback means the Executive's own machine plays it, which is where the
qualification has to happen anyway.

  * stdlib `http.server` only -- no Flask, no Electron, no npm, no CDN
  * one self-contained HTML page, no external asset of any kind
  * offline after install; nothing is fetched at run time
  * macOS needs only Python and the built playback backend

BOUND TO LOOPBACK, DELIBERATELY

`DEFAULT_HOST = "127.0.0.1"`. This is a single-user desktop application and the
loopback bind is its security boundary: the audience is the person at the
machine. There are no accounts, no remote access and no external service, which
is what §7 requires. The bind default is part of the deliverable, so it is a
constant here rather than something a caller has to remember to pass.

A composition path arrives from the URL, so it is resolved against the known
composition list and rejected if it is not in it. A served file path that comes
from a query string is a path-traversal hole unless it is checked against
something, and "starts with the right directory" is not that check.
"""
import dataclasses
import html
import json
import re
import mimetypes
import pathlib
import socketserver
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer

from . import audibility
from . import compare as compare_mod
from . import ir, mml, playback, produce

ROOT = pathlib.Path(__file__).resolve().parent.parent

# LOOPBACK. See the module docstring: this is the application's security
# boundary and it is not configurable away by accident.
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8731

MUSIC_DIRS = ("music", "compositions")
# Per-instrument diagnostic phrases, generated from each instrument's OWN
# definition by tools/audition.py rather than hand-written -- a hand-written
# demonstration flatters the instrument it was written for. They are rendered
# through the same production path as a composition, so what an instrument
# sounds like here is what it sounds like in a piece.
AUDITION_DIR = "build/gen/auditions"
AUDITIONABLE = ("pulse1", "pulse2", "triangle", "noise")

CHANNEL_LABEL = {"pulse1": "Pulse 1", "pulse2": "Pulse 2",
                 "triangle": "Triangle", "noise": "Noise"}


def compositions():
    """Every .nmt the studio will serve, as repo-relative paths."""
    found = []
    for name in MUSIC_DIRS:
        directory = ROOT / name
        if directory.is_dir():
            found += sorted(p.relative_to(ROOT).as_posix()
                            for p in directory.glob("*.nmt"))
    return found


def auditions():
    """The instrument audition sources, keyed by instrument id.

    Mapped FORWARD from the library, not inferred backwards from filenames.
    `tools/audition.py` names a file by replacing dots with underscores, which
    is not invertible: `perc.hat_closed` becomes `perc_hat_closed`, and
    reversing that gives `perc.hat.closed`. Guessing the id from the filename
    silently lost the audition button for exactly the instruments whose id
    already contains an underscore.
    """
    directory = ROOT / AUDITION_DIR
    if not directory.is_dir():
        return {}
    from . import instrument as inst_mod
    try:
        library = inst_mod.Library.load(ROOT / "instruments")
    except inst_mod.InstrumentError:
        return {}
    out = {}
    for key in library:
        candidate = directory / ("%s.nmt" % key.replace(".", "_"))
        if candidate.exists():
            out[key] = candidate.relative_to(ROOT).as_posix()
    return out


def revisions():
    """Imported FamiStudio revisions, as repo-relative IR paths."""
    directory = ROOT / REVISION_DIR
    if not directory.is_dir():
        return []
    return sorted(p.relative_to(ROOT).as_posix()
                  for p in directory.glob("*.json"))


def resolve(source):
    """A composition path from a query string, checked against the list.

    Membership, not a prefix test: `music/../../etc/passwd` starts with
    `music/` and is not a composition.
    """
    allowed = (set(compositions()) | set(auditions().values())
               | set(revisions()))
    if source not in allowed:
        raise KeyError(source)
    return ROOT / source


def timeline(score):
    """The arrangement, as the piano roll needs it."""
    flat = score.flatten()
    out = {"length_frames": score.length_frames,
           "loop_frame": score.loop_frame,
           "channels": {}}
    for channel in AUDITIONABLE:
        events = flat.get(channel, [])
        notes = []
        current = None
        for event in events:
            if event.kind == "instrument":
                current = event.instrument
            elif event.kind == "note" and event.note is not None:
                notes.append({
                    "frame": event.frame,
                    "duration": max(1, event.duration),
                    "note": event.note,
                    "instrument": event.instrument or current,
                    # The noise channel has no pitch: showing it on a piano
                    # roll as though it had one is a lie the eye believes.
                    "percussive": channel == "noise",
                })
            elif event.kind == "rest":
                notes.append({"frame": event.frame,
                              "duration": max(1, event.duration),
                              "rest": True})
        out["channels"][channel] = notes
    out["phrases"] = sorted(score.phrases)
    return out


def inspect(source):
    path = resolve(source)
    score = produce.load_score(path)
    flat = score.flatten()
    instruments = []
    for inst in score.instruments:
        instruments.append({
            "name": inst.name,
            "wave": inst.wave,
            "volume": inst.volume.values if inst.volume else None,
            "volume_loop": inst.volume.loop if inst.volume else None,
            "volume_release": inst.volume.release if inst.volume else None,
            "duty": inst.duty.values if inst.duty else None,
            "pitch": inst.pitch.values if inst.pitch else None,
            "arpeggio": inst.arpeggio.values if inst.arpeggio else None,
        })
    return {
        "source": source,
        "title": score.title,
        "author": score.author,
        "asset_id": score.asset_id,
        "revision": score.source_revision,
        "key": score.key,
        "tempo_bpm": score.tempo_bpm,
        "time_signature": score.time_signature,
        "length_frames": score.length_frames,
        "loop_frame": score.loop_frame,
        "seconds": round(score.length_frames / playback.NTSC_FPS, 2),
        "total_notes": sum(1 for evs in flat.values() for e in evs
                           if e.kind == "note"),
        "channels": sorted(c for c in AUDITIONABLE if flat.get(c)),
        "instruments": instruments,
        "timeline": timeline(score),
        "backends": playback.available_backends(),
    }


def qualification(source):
    """Measured qualification, or an explicit statement that there is none.

    HMP-5 WP G: a composition that has not been measured must never show a
    successful badge. The studio reports what it can prove and says "not
    measured" otherwise -- it never computes a verdict of its own.
    """
    path = resolve(source)
    score = produce.load_score(path)
    from . import emit_famistudio
    emitter = emit_famistudio.FamiStudioEmitter(score, name="studio")
    emitter.emit()
    out = {
        "source": source,
        "source_validated": True,
        "compiler": "ok",
        "data_bytes": emitter.stats.get("total_data_bytes"),
        "instrument_count": len(score.instruments),
        "cpu": None,
        "verdict": "NOT MEASURED",
        "evidence_state": "NONE",
        # HMP-5-R2 WP D. Carried from the measurement, never computed here:
        # whether every channel the SCORE says should be heard was actually
        # driven. `expected_audible` IS derived here, because it is a reading
        # of the loaded score and not a verdict about it.
        "audibility": None,
        "silent_channels": [],
        "expected_audible": [c for c in audibility.CHANNELS
                             if audibility.expect(score, c).intended_audible],
        "audio_provenance": playback.EMULATOR_RENDERED
        if playback.EmulatorBackend.find_library() else
        playback.MODEL_RENDERED,
        "why": "No CPU measurement is cached for this composition. Run "
               "`make cpu` to measure it; until then no production verdict "
               "exists and none is shown.",
    }
    cached = ROOT / "build/gen/cpu_demos.json"
    if cached.exists():
        try:
            rows = json.loads(cached.read_text())
        except ValueError:
            rows = []
        # MATCHED BY FINGERPRINT, NOT BY NAME. A cached measurement is valid
        # only when the source, the instrument libraries it imports, the
        # compiler and the toolchain all match what is loaded now. An asset id
        # does not change when the music does, so matching on it alone would
        # show a figure measured against a composition that no longer exists.
        try:
            key_now, _inputs = produce.cache_key(path)
        except produce.ProduceError:
            key_now = None
        for row in rows if isinstance(rows, list) else []:
            if not (row.get("asset_id")
                    and row["asset_id"] == score.asset_id):
                continue
            recorded = row.get("measurement_key")
            if recorded is None:
                out["verdict"] = "NOT MEASURED"
                out["why"] = (
                    "A measurement exists for this composition but carries no "
                    "fingerprint, so it cannot be confirmed to match the "
                    "source as it is now. Re-run `make cpu` to record one. "
                    "An unconfirmable measurement is treated as no "
                    "measurement.")
                out["evidence_state"] = "UNFINGERPRINTED"
                break
            if key_now is not None and recorded != key_now:
                out["verdict"] = "NOT MEASURED"
                out["why"] = (
                    "The cached measurement was taken against a different "
                    "source, instrument library, compiler or toolchain than "
                    "the one loaded now, so it does not describe this "
                    "composition. Re-run `make cpu`.")
                out["evidence_state"] = "STALE"
                break
            out["evidence_state"] = "CURRENT"
            if True:
                measured = row.get("measured", {})
                out["cpu"] = {
                    "worst_cycles": measured.get("max_including_effects"),
                    "music_only": measured.get("max"),
                    "median": measured.get("median"),
                    "preferred": row.get("budget", {}).get("preferred"),
                    "hard_limit": row.get("budget", {}).get("hard_limit"),
                    "bound_class": row.get("bound_class"),
                }
                out["verdict"] = row.get("verdict", "NOT MEASURED")
                out["why"] = row.get("reason", "")
                out["audibility"] = (row.get("audibility") or {}).get(
                    "verdict")
                out["silent_channels"] = row.get("silent_channels", [])
                if out["silent_channels"]:
                    out["why"] = (
                        "%s PRODUCTION ACCEPTANCE IS WITHHELD: %s produced no "
                        "sound although the score has audible notes there."
                        % (out["why"], ", ".join(out["silent_channels"])))
            break
    return out


def musical_analysis(source):
    """HMP-5.5 WP J: the musical analysis of one composition.

    READ-ONLY with respect to musical content (§J.4). This endpoint parses and
    measures; it writes nothing and offers no correction. There is no automatic
    correction button anywhere in the interface, and none is authorized.
    """
    from . import analysis as analysis_mod
    from . import intent as intent_mod
    path = resolve(source)
    try:
        report, details = analysis_mod.analyse(path)
    except intent_mod.IntentError as exc:
        return {"source": source, "specification_error": readable(str(exc)),
                "note": ("the analysis specification beside this composition "
                         "could not be read, so no analysis was attempted")}
    payload = report.to_dict()
    payload["intent"] = details["intent"]
    payload["seams"] = details.get("seams", [])
    payload["harmony_summary"] = {
        k: v for k, v in (details.get("harmony") or {}).items()
        if k not in ("readings",)}
    payload["register_profiles"] = details.get("register_profiles", {})
    payload["arrangement"] = (details.get("arrangement") or {}).get(
        "score_metrics", {})
    payload["motifs"] = details.get("motifs", {})
    # HMP-5.5-R1 WP B. The bar index is what makes a finding navigable: the
    # interface needs the FRAME of a bar to position a marker and to play the
    # region back, and only the parser's clock can convert a bar to a frame.
    payload["bars"] = details.get("bars", [])
    # HMP-5.5-R1 WP E: how much of the music was classified, over what total,
    # and whether the intentions it was measured against are confirmed.
    payload["coverage"] = details.get("coverage", {})
    payload["exceptions_applied"] = details.get("exceptions_applied", 0)
    payload["seconds"] = details.get("seconds")
    payload["scope"] = details.get("scope")
    payload["read_only"] = True
    return payload


def compare_revisions(a, b):
    left = produce.load_score(resolve(a))
    right = produce.load_score(resolve(b))
    report = compare_mod.compare(left.flat_score(), right.flat_score())
    from . import emit_famistudio
    sizes = {}
    for label, score in (("a", left), ("b", right)):
        emitter = emit_famistudio.FamiStudioEmitter(score, name="studio")
        emitter.emit()
        sizes[label] = emitter.stats.get("total_data_bytes")
    return {
        "a": a, "b": b,
        "a_title": left.title, "b_title": right.title,
        "a_seconds": round(left.length_frames / playback.NTSC_FPS, 2),
        "b_seconds": round(right.length_frames / playback.NTSC_FPS, 2),
        "a_bytes": sizes["a"], "b_bytes": sizes["b"],
        "a_instruments": [i.name for i in left.instruments],
        "b_instruments": [i.name for i in right.instruments],
        "equivalence": report["equivalence"],
        "summary": report["summary"],
        "material": report["material_differences"][:40],
        "tolerated": report["tolerated_differences"][:20],
        "note": "Structural and semantic comparison of the canonical "
                "representation. PLAYBACK equivalence needs two built ROMs "
                "and is not claimed here.",
        "analysis": _analysis_delta(a, b),
    }


def revision_comparison(a, b, mode=None, anchors=None):
    """HMP-5.6: one MUSICAL A/B comparison, assembled server-side.

    Named apart from `compare_revisions` deliberately. That one compares two
    canonical representations event by event and is what proves a FamiStudio
    round trip preserved the music; this one compares two candidates as MUSIC
    and is what an Executive chooses between arrangements with. Both are
    offered, because they answer different questions -- and an earlier draft
    of this module gave them the same name, which silently replaced the older
    answer with the newer one.

    The interface gets the alignment, the differences, both harmonic grids and
    the identities in a single reply, because those pieces have to AGREE --
    the marks on the grid are the differences in the table, placed at the same
    alignment, and computing them in two places would eventually let them
    drift apart.
    """
    from . import revisions as revisions_mod
    left = revisions_mod.Revision.load(resolve(a).as_posix(),
                                       revision_id=pathlib.Path(a).stem,
                                       label="A")
    right = revisions_mod.Revision.load(resolve(b).as_posix(),
                                        revision_id=pathlib.Path(b).stem,
                                        label="B")
    left.source, right.source = a, b
    payload = revisions_mod.compare_pair(
        left, right, mode=mode or revisions_mod.MUSICAL, anchors=anchors)
    payload["a"]["source"] = a
    payload["b"]["source"] = b
    payload["notes_a"] = _revision_notes(a, payload, side="a")
    payload["notes_b"] = _revision_notes(b, payload, side="b")
    payload["audio"] = {
        "a": "/api/audio?src=" + urllib.parse.quote(a),
        "b": "/api/audio?src=" + urllib.parse.quote(b),
        "note": ("Both are rendered by the qualified emulator backend from "
                 "the compiled production data. No synthesis happens in the "
                 "browser (section 2.5)."),
    }
    return payload


def audition_plan(a, b, kind=None, bar=None, to_bar=None, mode=None,
                  preroll=None, postroll=None, loops=2):
    """HMP-5.6 WP F: the same passage in both candidates, in frames.

    Frames, not a new render: §F.4 forbids reconstructing a musical state by
    starting the compiler at the chosen measure, so an audition is a REGION of
    a render that began at frame zero.
    """
    from . import revisions as revisions_mod
    left = revisions_mod.Revision.load(resolve(a).as_posix(),
                                       revision_id=pathlib.Path(a).stem,
                                       label="A")
    right = revisions_mod.Revision.load(resolve(b).as_posix(),
                                        revision_id=pathlib.Path(b).stem,
                                        label="B")
    plan = revisions_mod.audition_plan(
        left, right, kind=kind or revisions_mod.MEASURE,
        bar=int(bar) if bar else None,
        to_bar=int(to_bar) if to_bar else None,
        preroll_beats=float(preroll) if preroll else None,
        postroll_beats=float(postroll) if postroll else None,
        loops=int(loops or 2),
        alignment=revisions_mod.align(left, right,
                                      mode=mode or revisions_mod.MUSICAL))
    plan["channel_roles"] = revisions_mod.channel_roles(left, right)
    return plan


def _revision_notes(source, payload, side):
    """The composer's notes for one candidate, reconciled with the findings.

    Reconciled, never merged. §G.1: an explanation is evidence of intention
    and not proof of implementation, so the two are reported beside each other
    and the places where they disagree are named.
    """
    from . import review as review_mod
    from . import revisions as revisions_mod
    path = resolve(source)
    notes, how = review_mod.load_for(path)
    if notes is None:
        return {"present": False, "source": how,
                "note": ("no revision notes accompany this candidate, which "
                         "is fully supported: a revision without metadata is "
                         "compared exactly as one with it (§G.1)")}
    found = []
    for raw in payload.get("differences", []):
        found.append(revisions_mod.MusicalDifference(**{
            k: v for k, v in raw.items()
            if k in {f.name for f in
                     dataclasses.fields(revisions_mod.MusicalDifference)}}))
    out = notes.to_dict()
    out["present"] = True
    out["source"] = how
    out["freshness"] = review_mod.freshness(notes, path)
    out["reconciliation"] = review_mod.reconcile(notes, found, side=side)
    return out


def _analysis_delta(a, b):
    """§J.3: which findings a revision resolved, introduced and kept.

    Matched by identity, never counted. A revision that resolves two findings
    and introduces an ERROR is a different composition, not a better score.

    HMP-5.5-R1 WP C adds the three MUSICAL differences beside the findings,
    because "two warnings resolved" says nothing about what changed in the
    music. A reader wants to know whether the structure moved, whether the
    harmony was reinterpreted, and whether the theme still appears where it
    did -- and each of those is already measured on both sides.
    """
    from . import analysis as analysis_mod
    from . import findings as findings_mod
    from . import intent as intent_mod
    try:
        before, left = analysis_mod.analyse(resolve(a))
        after, right = analysis_mod.analyse(resolve(b))
    except (intent_mod.IntentError, Exception) as exc:
        return {"unavailable": readable(str(exc))}
    delta = findings_mod.compare(before, after)
    delta["verdicts"] = {"a": before.verdict, "b": after.verdict}
    delta["structural"] = _structural_delta(left, right)
    delta["harmonic"] = _harmonic_delta(left, right)
    delta["thematic"] = _thematic_delta(left, right)
    delta["musical_note"] = (
        "These three comparisons describe the MUSIC, not the report. A "
        "difference here is a difference a listener could hear or a reader "
        "could point at in the score; it is not a judgement, and neither "
        "side is called better.")
    return delta


def _rows(left, right, fields):
    """One table of A-against-B, naming only what actually differs."""
    out = []
    for key, label in fields:
        first, second = left.get(key), right.get(key)
        out.append({"field": label, "a": first, "b": second,
                    "changed": first != second})
    return out


def _structural_delta(left, right):
    """Bars, sections and seams: where the music is laid out differently."""
    def shape(details):
        model = details.get("analysis_model") or {}
        seams = details.get("seams") or []
        return {
            "bars": model.get("bars"),
            "ticks": model.get("musical_end_tick") or model.get("end_tick"),
            "meter": model.get("time_signature"),
            "loop_bar": next((s["to_bar"] for s in seams
                              if s.get("kind") == "loop"), None),
            "section_seams": len([s for s in seams
                                  if s.get("kind") == "section"]),
            "sections": ", ".join(str(s.get("name")) for s in seams
                                  if s.get("kind") == "section") or None,
        }
    first, second = shape(left), shape(right)
    return {"rows": _rows(first, second, [
        ("bars", "bars"), ("meter", "time signature"),
        ("ticks", "authored length in ticks"),
        ("loop_bar", "loop returns to bar"),
        ("section_seams", "section transitions"),
        ("sections", "sections")])}


def _harmonic_delta(left, right):
    """The inferred harmony, bar by bar, and the coverage behind it."""
    def chords(details):
        found = {}
        for reading in (details.get("harmony") or {}).get("readings") or []:
            found.setdefault((reading["bar"], reading.get("beat", 1.0)),
                             reading.get("chord"))
        return found
    first, second = chords(left), chords(right)
    changed = []
    for place in sorted(set(first) | set(second)):
        one, two = first.get(place), second.get(place)
        if one != two:
            changed.append({"bar": place[0], "beat": place[1],
                            "a": one or "no reading",
                            "b": two or "no reading"})
    left_h = left.get("harmony") or {}
    right_h = right.get("harmony") or {}
    return {
        "changed_chords": changed[:60],
        "changed_total": len(changed),
        "rows": _rows(left_h, right_h, [
            ("key", "key"), ("key_source", "key read from"),
            ("harmonic_units", "harmonic units"),
            ("units_with_a_reading", "units with a chord reading")]),
        "note": ("Every chord on both sides is INFERRED from sounding "
                 "pitches. A changed reading can mean the harmony changed, "
                 "or that a voice that disambiguated it moved."),
    }


def _thematic_delta(left, right):
    """Where each declared motif appears, on each side."""
    first = left.get("motifs") or {}
    second = right.get("motifs") or {}
    out = []
    for motif_id in sorted(set(first) | set(second)):
        def places(found):
            return [{"bar": m["bar"], "channel": m["channel"],
                     "transformation": m["transformation"],
                     "confidence": m["confidence"]}
                    for m in found.get(motif_id, [])]
        here, there = places(first), places(second)
        bars_a = {(m["bar"], m["channel"]) for m in here}
        bars_b = {(m["bar"], m["channel"]) for m in there}
        out.append({
            "motif_id": motif_id,
            "a": here, "b": there,
            "lost": sorted("bar %d (%s)" % place for place in bars_a - bars_b),
            "gained": sorted("bar %d (%s)" % place
                             for place in bars_b - bars_a),
            "kept": sorted("bar %d (%s)" % place
                           for place in bars_a & bars_b),
        })
    return {"motifs": out,
            "note": ("A motif lost or gained is a change to the thematic "
                     "argument of the piece. It is reported, not judged: a "
                     "statement removed on purpose is not a defect.")}


# ------------------------------------------------------------------ import
# A FILENAME ARRIVING FROM A BROWSER IS UNTRUSTED. It is reduced to its base
# name, checked against an allowed extension, and checked against a
# conservative character set. "Starts with the right directory" is not a check
# -- `../../etc/cron.d/x.nmt` has the right suffix -- and neither is trusting
# the browser to send something sane.
SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,78}$")
# A .txt is a FamiStudio Text interchange file. It is NOT written to music/:
# it is not an authoring source, and HMP-4 is explicit that an imported
# FamiStudio revision must never silently replace an authoritative .nmt. It
# becomes a canonical-IR revision under build/revisions/, auditionable and
# comparable, and promotion stays a deliberate act.
#
# HMP-5.5-R1 WP D: a musical specification is importable too. Its extension is
# TWO parts -- `.nmtanalysis.json` -- so it cannot be looked up by
# `PurePosixPath.suffix`, which would see `.json` and admit any JSON file in
# the world. `import_kind` does the matching, and a bare `.json` remains
# exactly as unimportable as it was.
SPECIFICATION_SUFFIX = ".nmtanalysis.json"
# HMP-5.6 WP G: composer revision notes, beside the composition they describe.
# Same two-part-extension rule as a specification, for the same reason: a bare
# .json must stay as unimportable as it was.
REVIEW_SUFFIX = ".nmtreview.json"
IMPORTABLE = {".nmt": "music", ".nmtinst": "instruments",
              ".txt": "build/revisions",
              SPECIFICATION_SUFFIX: "music",
              REVIEW_SUFFIX: "music"}
REVISION_DIR = "build/revisions"
MAX_UPLOAD_BYTES = 4 * 1024 * 1024


def readable(message):
    """A diagnostic with the engineering path taken out.

    Messages carry absolute paths because they are also read in logs, and an
    absolute path at the FRONT of a message is pure noise in an interface --
    worse than noise, because a display that truncates then shows nothing but
    the path. Repo-relative is enough for someone looking at their own files.
    """
    text = str(message)
    text = text.replace(str(ROOT) + "/", "").replace(str(ROOT), "")
    # The staging directory is an implementation detail: the row already
    # names the file, so repeating "build/revisions/" in front of the
    # sentence adds nothing a person wants.
    return text.replace(REVISION_DIR + "/", "")


# --------------------------------------------------- request provenance
# LOOPBACK IS NOT ENOUGH ON ITS OWN. A page on any website the Executive
# visits can make their browser POST to http://127.0.0.1:8731/api/import, and
# the browser will send it -- the bind keeps other MACHINES out, not other
# PAGES. And a hostile name resolving to 127.0.0.1 (DNS rebinding) reaches a
# loopback-bound server through a Host header this process never chose.
#
# So a request that WRITES must prove where it came from:
#   * `Host` must be a loopback literal, which defeats rebinding, because the
#     browser sends the name it was given rather than the address;
#   * `Origin`, when the browser sends one, must be this server.
#
# A request with no Origin at all is allowed: that is a command-line client,
# which is not a browser being driven by someone else's page.
LOOPBACK_HOSTS = ("127.0.0.1", "[::1]", "::1", "localhost")


def host_is_loopback(host_header):
    if not host_header:
        return False
    name = host_header.rsplit(":", 1)[0] if host_header.count(":") == 1 \
        else host_header
    if host_header.startswith("["):
        name = host_header.split("]")[0] + "]"
    return name in LOOPBACK_HOSTS


def origin_is_self(origin, host_header):
    """An Origin that is this server, or absent."""
    if not origin:
        return True                      # not a browser-initiated request
    parsed = urllib.parse.urlparse(origin)
    if parsed.scheme not in ("http", "https"):
        return False
    return host_is_loopback(parsed.netloc) and (
        parsed.netloc == host_header
        or parsed.hostname in LOOPBACK_HOSTS)


class ImportRejected(Exception):
    """A rejection the Executive can act on, not a traceback."""

    def __init__(self, reason, action=None):
        super().__init__(reason)
        self.reason = reason
        self.action = action


def import_kind(name):
    """Which importable kind a file name is, or None.

    The two-part specification extension is checked first and literally. A
    file called `notes.json` is not a specification and is not importable;
    nothing here guesses from content.
    """
    lower = str(name).lower()
    if lower.endswith(SPECIFICATION_SUFFIX):
        return SPECIFICATION_SUFFIX
    if lower.endswith(REVIEW_SUFFIX):
        return REVIEW_SUFFIX
    suffix = pathlib.PurePosixPath(lower).suffix
    return suffix if suffix in IMPORTABLE else None


def safe_target(filename):
    """Where an uploaded file may be written, or a rejection explaining why."""
    name = pathlib.PurePosixPath(str(filename).replace("\\", "/")).name
    if not name or name != filename:
        # Any directory component at all is a refusal, not a cleanup: a client
        # sending one is not doing what this endpoint is for.
        raise ImportRejected(
            "the file name %r contains a path" % filename,
            "send a plain file name")
    suffix = import_kind(name)
    if suffix is None:
        shown = pathlib.PurePosixPath(name).suffix.lower()
        raise ImportRejected(
            "%s is not an importable file type" % (shown or "a file with no "
                                                   "extension"),
            "NMT Studio imports .nmt compositions, .nmtinst instrument "
            "libraries, .nmtanalysis.json musical specifications and "
            "FamiStudio Text (.txt)")
    if not SAFE_NAME.match(name):
        raise ImportRejected(
            "the file name %r has characters this toolkit will not write"
            % name,
            "use letters, digits, dots, dashes and underscores")

    directory = ROOT / IMPORTABLE[suffix]
    target = directory / name

    # NO WRITE EVER FOLLOWS A SYMLINK. A name is only half the problem: if
    # `music/foo.nmt` is a symlink, or `music/` itself is, then writing a
    # perfectly-named file lands wherever the link points -- outside the tree,
    # with the file name having passed every check. So the destination and
    # every directory above it are required to be real, and the resolved path
    # is required to still be inside the directory it was meant for.
    for parent in (directory, *directory.parents):
        if parent == ROOT.parent:
            break
        if parent.is_symlink():
            raise ImportRejected(
                "%s is a symbolic link, and this toolkit will not write "
                "through one" % parent.relative_to(ROOT.parent).as_posix(),
                "replace the link with a real directory")
    if target.is_symlink():
        raise ImportRejected(
            "%s already exists as a symbolic link, and this toolkit will not "
            "write through one" % target.relative_to(ROOT).as_posix(),
            "remove the link, or import under a different name")
    resolved_dir = directory.resolve()
    if (resolved_dir / name).parent != resolved_dir:
        raise ImportRejected("the destination resolves outside %s"
                             % IMPORTABLE[suffix],
                             "import into the toolkit's own directories")
    return target


def import_files(uploads, overwrite=False):
    """Write uploaded compositions and libraries, then validate them.

    `uploads` is a list of (filename, bytes). Instrument libraries are written
    FIRST, so that a composition arriving with its dependencies in one drop
    can resolve them immediately -- which is the whole point of importing a
    delivery rather than a file.

    Nothing is written until every name is accepted and every overwrite is
    confirmed: a partial import that left half a delivery on disk would be
    worse than a refusal.
    """
    planned = []
    for filename, data in uploads:
        if len(data) > MAX_UPLOAD_BYTES:
            raise ImportRejected(
                "%s is %.1f MB, larger than this endpoint accepts"
                % (filename, len(data) / 1048576.0),
                "compositions and libraries are text and are far smaller "
                "than %d MB" % (MAX_UPLOAD_BYTES // 1048576))
        target = safe_target(filename)
        if import_kind(filename) == REVIEW_SUFFIX:
            # Validated before it is written, like a specification: a
            # malformed note file would otherwise sit beside a composition
            # claiming to explain it.
            _validate_review(filename, data)
        if import_kind(filename) == SPECIFICATION_SUFFIX:
            # A SPECIFICATION IS VALIDATED BEFORE IT IS WRITTEN, which is the
            # opposite of the rule for everything else here, and deliberately
            # so: a malformed specification sitting beside a composition makes
            # that composition UNANALYSABLE -- `analyse` refuses to guess at a
            # broken declaration -- so writing one would break a working score
            # and then report the breakage. It is validated in memory and
            # refused before it can do that.
            _validate_specification(filename, data)
        planned.append((target, data, filename))

    existing = [t for t, _d, _f in planned if t.exists()]
    if existing and not overwrite:
        raise ImportRejected(
            "%s already exist(s)"
            % ", ".join(t.relative_to(ROOT).as_posix() for t in existing),
            "confirm the overwrite to replace it, or rename the file")

    # Libraries, then compositions, then specifications. A specification's
    # asset identity is checked against the composition it names, and that
    # composition may be arriving in the same drop.
    def order(row):
        kind = import_kind(row[0].name)
        return {".nmtinst": 0, ".nmt": 1}.get(kind, 2)
    planned.sort(key=order)
    written = []
    replaced = []
    for target, data, _filename in planned:
        if target.exists():
            replaced.append(target.relative_to(ROOT).as_posix())
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        written.append(target)

    # Validate AFTER writing, because a composition's dependencies may be in
    # the same delivery, and report per file so a bad one names itself.
    results = []
    for target in written:
        relative = target.relative_to(ROOT).as_posix()
        kind = import_kind(target.name)
        row = {"file": relative, "kind": IMPORTABLE[kind],
               "what": ("composer revision notes"
                        if kind == REVIEW_SUFFIX else
                        "musical specification"
                        if kind == SPECIFICATION_SUFFIX else
                        "composition" if kind == ".nmt" else
                        "instrument library" if kind == ".nmtinst" else
                        "FamiStudio Text"),
               "replaced": relative in replaced}
        if kind == REVIEW_SUFFIX:
            row.update(_review_row(target))
            results.append(row)
            continue
        if kind == SPECIFICATION_SUFFIX:
            row.update(_specification_row(target))
            results.append(row)
            continue
        if kind == ".txt":
            from . import import_fstext
            try:
                result = import_fstext.import_file(
                    target, application_source="FamiStudio (imported in "
                                               "NMT Studio)")
            except import_fstext.ImportRefused as exc:
                row.update({"ok": False,
                            "error": readable(exc.diagnostic),
                            "action": exc.diagnostic.corrective_action,
                            "revision": False})
                results.append(row)
                continue
            except (import_fstext.ImportError_, ir.IRError) as exc:
                row.update({"ok": False, "error": readable(exc),
                            "action": "the file must be FamiStudio Text; "
                                      "File > Export > FamiStudio Text",
                            "revision": False})
                results.append(row)
                continue
            revision = target.with_suffix(".json")
            revision.write_text(result.score.to_json())
            target.unlink()          # the .txt was a carrier, not an asset
            row.update({
                "ok": True, "revision": True,
                "file": revision.relative_to(ROOT).as_posix(),
                "title": result.score.title,
                "length_frames": result.score.length_frames,
                "instruments": [i.name for i in result.score.instruments],
                "losses": [d.to_json() for d in result.losses],
                "note": "Imported as a REVISION, not as a source. The .nmt it "
                        "came from remains authoritative until a revision is "
                        "promoted deliberately.",
            })
            results.append(row)
            continue
        if kind == ".nmt":
            try:
                score = mml.parse_file(target)
                row.update({"ok": True, "title": score.title,
                            "asset_id": score.asset_id,
                            "length_frames": score.length_frames,
                            "instruments": [i.name for i in
                                            score.instruments]})
            except (mml.MMLError, ir.IRError) as exc:
                row.update({"ok": False, "error": readable(exc),
                            "action": "fix the source, or send the "
                                      "instrument library it imports"})
        else:
            from . import instrument as inst_mod
            try:
                library = inst_mod.parse_file(target)
                row.update({"ok": True,
                            "definitions": [d.name for d in library]})
            except inst_mod.InstrumentError as exc:
                row.update({"ok": False, "error": readable(exc),
                            "action": "fix the definition"})
        results.append(row)

    return {
        "imported": results,
        "accepted": sum(1 for r in results if r.get("ok")),
        "rejected": sum(1 for r in results if not r.get("ok")),
        "replaced": replaced,
        "compositions": compositions(),
        "revisions": revisions(),
        "specifications": [r["file"] for r in results
                           if r.get("what") == "musical specification"],
        "note": "Instrument libraries are written before compositions, and "
                "specifications after both, so a delivery that includes a "
                "composition, its instruments and its analysis specification "
                "resolves in one import.",
    }


def _validate_review(filename, data):
    """Refuse malformed revision notes before they reach the music tree."""
    from . import review as review_mod
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise ImportRejected("%s is not UTF-8 text" % filename,
                             "revision notes are a UTF-8 JSON document")
    try:
        parsed = json.loads(text)
    except ValueError as exc:
        raise ImportRejected(
            "%s is not valid JSON: %s" % (filename, exc),
            "check for a trailing comma, a single quote or an unquoted key")
    try:
        review_mod.validate(parsed, path=filename)
    except review_mod.ReviewError as exc:
        raise ImportRejected(
            readable(str(exc)),
            "correct the revision notes and import them again. Nothing was "
            "written.")


def _review_row(target):
    """What imported revision notes say, and whether they still apply."""
    from . import review as review_mod
    try:
        notes = review_mod.load(target)
    except review_mod.ReviewError as exc:          # pragma: no cover
        return {"ok": False, "error": readable(str(exc)),
                "action": "correct the revision notes"}
    companion = target.parent / (target.name[:-len(REVIEW_SUFFIX)] + ".nmt")
    row = {"ok": True, "revision_id": notes.revision_id,
           "status": notes.status, "group_id": notes.group_id,
           "declares": {"changes": len(notes.changes),
                        "bars": notes.bars()},
           "companion": companion.relative_to(ROOT).as_posix()}
    if not companion.exists():
        row.update({"orphan": True,
                    "note": "no composition named %s is present yet; these "
                            "notes will be shown beside it when one is "
                            "imported" % companion.name})
        return row
    state = review_mod.freshness(notes, companion)
    row["freshness"] = state
    if not state["identity_matches"]:
        row.update({"ok": False, "error": state["identity_note"],
                    "action": "import the notes beside the candidate they "
                              "describe, or correct the asset id"})
    elif state["state"] == "outdated":
        row["note"] = ("accepted, but OUTDATED: " + state["because"])
    else:
        row["note"] = ("accepted; %d change(s) described at bars %s"
                       % (len(notes.changes),
                          ", ".join(str(b) for b in notes.bars())))
    return row


def _validate_specification(filename, data):
    """Refuse a malformed specification before it reaches the music tree."""
    from . import intent as intent_mod
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise ImportRejected(
            "%s is not UTF-8 text" % filename,
            "an analysis specification is a UTF-8 JSON document")
    try:
        parsed = json.loads(text)
    except ValueError as exc:
        raise ImportRejected(
            "%s is not valid JSON: %s" % (filename, exc),
            "check for a trailing comma, a single quote or an unquoted key")
    if not isinstance(parsed, dict):
        raise ImportRejected(
            "%s is a JSON %s, not an object" % (filename,
                                                type(parsed).__name__),
            'a specification is an object: {"schema_version": 1, ...}')
    try:
        intent_mod.validate(parsed, path=filename)
    except intent_mod.IntentError as exc:
        raise ImportRejected(
            readable(str(exc)),
            "correct the specification and import it again. Nothing was "
            "written, so the composition it accompanies still analyses.")


def _specification_row(target):
    """What an imported specification declares, and whether it names THIS work.

    ASSET IDENTITY IS THE POINT OF THIS CHECK. A specification carries the
    asset it describes, and a specification dropped beside the wrong
    composition would silently measure one piece against another piece's
    declared intentions. The file is already validated, so what remains is
    whether it belongs here.
    """
    from . import intent as intent_mod
    try:
        spec = intent_mod.load(target)
    except intent_mod.IntentError as exc:      # pragma: no cover - validated
        return {"ok": False, "error": readable(str(exc)),
                "action": "correct the specification"}
    companion = target.parent / (
        target.name[:-len(SPECIFICATION_SUFFIX)] + ".nmt")
    row = {"ok": True, "asset_id": spec.asset_id,
           "declares": {
               "chords": len(spec.chord_chart or []),
               "motifs": len(spec.motifs or []),
               "sections": len(spec.sections or []),
           },
           "companion": companion.relative_to(ROOT).as_posix()}
    if not companion.exists():
        row.update({
            "ok": True, "orphan": True,
            "note": "no composition named %s is present yet. This "
                    "specification will be used the moment one is imported "
                    "under that name, and until then nothing reads it."
                    % companion.name})
        return row
    try:
        score = mml.parse_file(companion)
    except (mml.MMLError, ir.IRError) as exc:
        row.update({"ok": False, "error": readable(exc),
                    "action": "the composition beside this specification does "
                              "not compile, so identity cannot be checked"})
        return row
    row["composition_asset_id"] = score.asset_id
    if spec.asset_id and score.asset_id and spec.asset_id != score.asset_id:
        row.update({
            "ok": False,
            "error": "this specification declares asset %r and %s declares "
                     "%r" % (spec.asset_id, companion.name, score.asset_id),
            "action": "import the specification beside the composition it "
                      "describes, or correct one of the two asset ids. The "
                      "file was written, and the analysis will report the "
                      "mismatch rather than measure the wrong intentions.",
        })
    else:
        row["note"] = ("identity agrees with %s; its analysis now runs "
                       "against this specification" % companion.name)
    return row


def famistudio_export(source):
    """WP K step 3: write FamiStudio Text beside the composition.

    The file is written, its path returned, and NOTHING about the canonical
    source changes. Promotion is a separate, explicit act (see
    `promotion_check`), because the toolkit must never silently replace an
    authoritative NMT source with an imported revision.
    """
    path = resolve(source)
    from . import emit_fstext
    score = produce.load_score(path)
    # NOT build/interchange: that directory is the qualification interchange
    # set, and tools/make_external_package.py copies it wholesale into the
    # Executive package. An ad-hoc export from the studio landing there added
    # a seventh file to a package whose checksum list is asserted to have
    # eighteen members, which is how it was caught.
    out = ROOT / "build/studio_export"
    out.mkdir(parents=True, exist_ok=True)
    target = out / (path.stem + "_famistudio.txt")
    target.write_text(emit_fstext.emit(score))
    return {
        "source": source,
        "exported": target.relative_to(ROOT).as_posix(),
        "bytes": target.stat().st_size,
        "next": "Edit it in FamiStudio, then bring it back with "
                "`nmt import-fstext`. The canonical source is unchanged and "
                "stays authoritative until a revision is promoted "
                "deliberately.",
        "application_verified": False,
    }


def promotion_check(source, returned):
    """WP K step 6/7: what must be reviewed BEFORE a source is replaced.

    This reports; it never promotes. Material musical differences, unsupported
    features and the change in assembled storage all have to be visible first,
    which is the whole point of the step.
    """
    from . import emit_famistudio, import_fstext
    path = resolve(source)
    original = produce.load_score(path)
    returned_path = pathlib.Path(returned)
    if not returned_path.is_absolute():
        returned_path = ROOT / returned_path
    result = import_fstext.import_file(returned_path)
    report = compare_mod.compare(original.flat_score(), result.score)
    sizes = {}
    for label, score in (("current", original.flat_score()),
                         ("returned", result.score)):
        emitter = emit_famistudio.FamiStudioEmitter(score, name="studio")
        emitter.emit()
        sizes[label] = emitter.stats.get("total_data_bytes")
    material = report["material_differences"]
    return {
        "source": source,
        "returned": returned_path.name,
        "equivalence": report["equivalence"],
        "material_difference_count": len(material),
        "material": material[:40],
        "unsupported": [d.to_json() for d in result.diagnostics
                        if d.classification == import_fstext.UNSUPPORTED],
        "losses": [d.to_json() for d in result.losses],
        "storage_bytes": sizes,
        "storage_delta": sizes["returned"] - sizes["current"],
        "promoted": False,
        "promotion_rule": "The toolkit does not replace an authoritative NMT "
                          "source automatically. Promotion is a deliberate "
                          "act, taken after these differences have been "
                          "reviewed; until then the .nmt remains the source "
                          "of record.",
    }


def render_audio(source, mute=(), loops=1):
    path = resolve(source)
    render, info = produce.render(path, loops=loops, mute=mute)
    return render, info


# ------------------------------------------------- rendered audio, cached
# HMP-5.5-R2 WP C asks about repeated requests and resource consumption. A
# media element that seeks issues SEVERAL requests for the same audio, and
# re-rendering a 68-second arrangement through the emulator for each of them
# is both slow and a way to saturate the machine from the browser. So a WAV is
# kept, keyed by exactly what produced it, and the cache is BOUNDED by total
# bytes rather than by entry count -- the thing that actually runs out is
# memory, and one arrangement's WAV is twelve megabytes.
_AUDIO_CACHE = {}
_AUDIO_ORDER = []
_AUDIO_LOCK = threading.Lock()
AUDIO_CACHE_BYTES = 64 * 1024 * 1024


def audio_wav(source, mute=(), loops=1):
    """The WAV bytes for one audition, rendered once and reused."""
    key = (str(source), tuple(sorted(mute)), int(loops))
    with _AUDIO_LOCK:
        hit = _AUDIO_CACHE.get(key)
        if hit is not None:
            _AUDIO_ORDER.remove(key)
            _AUDIO_ORDER.append(key)
            return hit
    render, _info = render_audio(source, mute=mute, loops=loops)
    import io
    import wave as wave_mod
    buffer = io.BytesIO()
    with wave_mod.open(buffer, "wb") as out:
        out.setnchannels(render.channels)
        out.setsampwidth(2)
        out.setframerate(render.rate)
        out.writeframes(render.samples)
    data = buffer.getvalue()
    with _AUDIO_LOCK:
        _AUDIO_CACHE[key] = data
        _AUDIO_ORDER.append(key)
        held = sum(len(v) for v in _AUDIO_CACHE.values())
        while held > AUDIO_CACHE_BYTES and len(_AUDIO_ORDER) > 1:
            oldest = _AUDIO_ORDER.pop(0)
            held -= len(_AUDIO_CACHE.pop(oldest, b""))
    return data


# ------------------------------------------------------------------ export
EXPORT_FORMATS = {
    "wav": ("audio/wav", ".wav", "lossless listening"),
    "mp3": ("audio/mpeg", ".mp3", "convenient review"),
    "nsf": ("audio/x-nsf", ".nsf", "NES music playback"),
    "fstext": ("text/plain; charset=utf-8", "_famistudio.txt",
               "FamiStudio Text, for external editing"),
    "json": ("application/json", "_qualification.json",
             "machine-readable qualification"),
    "ir": ("application/json", ".json", "canonical representation"),
}


def export_bytes(source, fmt, loops=1, solo=None):
    """One export, as (bytes, content type, download filename, notes).

    Everything is produced by the SAME pipeline the studio plays through --
    no separate export path exists, so a downloaded WAV is the audio that was
    auditioned rather than something regenerated by other means.
    """
    if fmt not in EXPORT_FORMATS:
        raise ImportRejected("unknown export format %r" % fmt,
                             "choose one of: %s"
                             % ", ".join(sorted(EXPORT_FORMATS)))
    path = resolve(source)
    stem = path.stem
    content_type, suffix, _why = EXPORT_FORMATS[fmt]
    notes = []

    mute = ()
    if solo:
        if solo not in playback.CHANNELS:
            raise ImportRejected("unknown channel %r" % solo,
                                 "choose one of: %s"
                                 % ", ".join(c for c in playback.CHANNELS
                                             if c != "dmc"))
        mute = tuple(c for c in playback.CHANNELS if c != solo)
        stem = "%s_%s_only" % (stem, solo)
        notes.append("An isolated-channel render is an AUDITION artifact, "
                     "not the canonical production mix.")

    if fmt in ("wav", "mp3"):
        render, _info = produce.render(path, loops=loops, mute=mute)
        notes.append("%s, %d loop(s)" % (render.provenance, loops))
        import io
        import wave as wave_mod
        buffer = io.BytesIO()
        with wave_mod.open(buffer, "wb") as out:
            out.setnchannels(render.channels)
            out.setsampwidth(2)
            out.setframerate(render.rate)
            out.writeframes(render.samples)
        data = buffer.getvalue()
        if fmt == "mp3":
            import shutil
            import subprocess
            import tempfile
            if shutil.which("ffmpeg") is None:
                raise ImportRejected(
                    "MP3 export needs ffmpeg and it is not installed",
                    "export WAV instead, or install ffmpeg")
            tmp = pathlib.Path(tempfile.mkdtemp())
            wav_path = tmp / "a.wav"
            mp3_path = tmp / "a.mp3"
            wav_path.write_bytes(data)
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error",
                            "-i", str(wav_path), "-codec:a", "libmp3lame",
                            "-q:a", "4", str(mp3_path)], check=True)
            data = mp3_path.read_bytes()
        return data, content_type, stem + suffix, notes

    if fmt == "nsf":
        nsf, info = produce.build_nsf(path)
        notes.append("playback artifact %s"
                     % ("reused from cache" if info["cached"] else "built now"))
        return nsf.read_bytes(), content_type, stem + suffix, notes

    score = produce.load_score(path)
    if fmt == "fstext":
        from . import emit_fstext
        notes.append("FORMAT-VERIFIED interchange; the .nmt remains the "
                     "source of record until a revision is promoted.")
        return (emit_fstext.emit(score).encode(), content_type,
                stem + suffix, notes)
    if fmt == "ir":
        return score.to_json().encode(), content_type, stem + suffix, notes

    report = qualification(source)
    report["exported_for"] = source
    notes.append("Reports measured evidence or states that there is none.")
    return (json.dumps(report, indent=2).encode(), content_type,
            stem + suffix, notes)


class Handler(BaseHTTPRequestHandler):
    server_version = "NMTStudio/1.0"

    def _send_media(self, data, content_type):
        """Audio, with BYTE RANGES honoured.

        HMP-5.5-R2 WP A. A media element seeks by asking for a byte range. A
        server that answers 200 with the whole body to every request leaves
        the element unable to seek past what it happens to have buffered: it
        re-requests from zero, arrives at the start, and a handler that seeks
        on every `canplay` then does it again -- which is precisely the loop
        that made the region audition sit at bar 1 forever.

        So ranges are answered properly. It is twenty lines, it is what every
        audio client expects, and the alternative is a client-side workaround
        for a server that is simply wrong.
        """
        total = len(data)
        header = self.headers.get("Range") or ""
        start, end = 0, total - 1
        partial = False
        if header.startswith("bytes="):
            spec = header[6:].split(",")[0].strip()
            try:
                first, _, last = spec.partition("-")
                if first == "":                     # bytes=-N, the last N
                    start = max(0, total - int(last))
                else:
                    start = int(first)
                    if last:
                        end = min(total - 1, int(last))
                partial = start <= end < total
            except ValueError:
                partial = False
            if not partial or start >= total:
                # An unsatisfiable range is a 416 with the real length, not a
                # silent whole-body reply that the client cannot interpret.
                self.send_response(416)
                self.send_header("Content-Range", "bytes */%d" % total)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
        body = data[start:end + 1] if partial else data
        self.send_response(206 if partial else 200)
        self.send_header("Content-Type", content_type)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(len(body)))
        if partial:
            self.send_header("Content-Range",
                             "bytes %d-%d/%d" % (start, end, total))
        self.end_headers()
        if self.command != "HEAD":
            self._write_body(body)

    def _write_body(self, body):
        """Write a response body, tolerating a client that walked away.

        HMP-5.5-R2 WP C asked for server-side exceptions. This is the one that
        was there: a media element routinely CANCELS a request -- Chrome opens
        one, learns the length, aborts it and re-asks with a byte range -- and
        every cancellation raised BrokenPipeError out of `wfile.write`,
        printing a traceback and taking the connection's thread down with it.
        It is not an error. It is what media clients do.
        """
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True

    def log_message(self, fmt, *args):          # quieter console
        return

    def _send(self, code, body, content_type="application/json"):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, indent=1).encode()
        elif isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        # No external resource is ever loaded, so say so.
        self.send_header("Content-Security-Policy",
                         "default-src 'self' 'unsafe-inline' data: blob:")
        self.end_headers()
        self._write_body(body)

    # Routes that WRITE. A GET that writes is still a write, and
    # /api/famistudio-export creates a file, so it is covered too.
    WRITING_ROUTES = ("/api/import", "/api/famistudio-export")

    def _reject_foreign_request(self):
        """Refuse a write that cannot show it came from this server."""
        host = self.headers.get("Host", "")
        origin = self.headers.get("Origin")
        if not host_is_loopback(host):
            self._send(403, {
                "error": "this server answers only to a loopback host name",
                "detail": "Host was %r" % host,
                "action": "open http://127.0.0.1:%d/ rather than reaching it "
                          "by another name" % self.server.server_address[1],
            })
            return True
        if not origin_is_self(origin, host):
            self._send(403, {
                "error": "the request came from another origin",
                "detail": "Origin was %r" % origin,
                "action": "import from NMT Studio's own page. A page on "
                          "another site cannot write files through this "
                          "endpoint.",
            })
            return True
        return False

    def do_POST(self):
        """Uploads. `multipart/form-data` from the page's file input and its
        drop target; a single raw body is also accepted so the endpoint can be
        exercised without a browser."""
        parsed = urllib.parse.urlparse(self.path)
        query = urllib.parse.parse_qs(parsed.query)
        refusal = self._reject_foreign_request()
        if refusal:
            return refusal
        if parsed.path != "/api/import":
            return self._send(404, {"error": "no such route",
                                    "route": parsed.path})
        try:
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0:
                raise ImportRejected("no file was sent",
                                     "choose a .nmt or .nmtinst file")
            if length > MAX_UPLOAD_BYTES * 8:
                raise ImportRejected(
                    "the upload is larger than this endpoint accepts",
                    "import compositions and libraries, which are text")
            body = self.rfile.read(length)
            content_type = self.headers.get("Content-Type") or ""
            if content_type.startswith("multipart/form-data"):
                uploads = _parse_multipart(body, content_type)
            else:
                name = query.get("filename", [""])[0]
                if not name:
                    raise ImportRejected(
                        "a raw upload needs ?filename=",
                        "or send multipart/form-data, which carries the name")
                uploads = [(name, body)]
            if not uploads:
                raise ImportRejected("no file parts were found",
                                     "attach at least one file")
            overwrite = query.get("overwrite", ["0"])[0] in ("1", "true",
                                                             "yes")
            return self._send(200, import_files(uploads,
                                                overwrite=overwrite))
        except ImportRejected as exc:
            return self._send(400, {"error": exc.reason,
                                    "action": exc.action})
        except Exception as exc:                            # noqa: BLE001
            return self._send(500, {"error": "the import failed",
                                    "detail": str(exc)})

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        query = urllib.parse.parse_qs(parsed.query)
        route = parsed.path
        try:
            if route == "/":
                return self._send(200, PAGE, "text/html; charset=utf-8")
            if route == "/api/list":
                return self._send(200, {"compositions": compositions(),
                                        "revisions": revisions(),
                                        "auditions": auditions()})
            if route == "/api/inspect":
                return self._send(200, inspect(query["src"][0]))
            if route == "/api/qualify":
                return self._send(200, qualification(query["src"][0]))
            if route == "/api/analysis":
                return self._send(200, musical_analysis(query["src"][0]))
            if route == "/api/audition-plan":
                return self._send(200, audition_plan(
                    query["a"][0], query["b"][0],
                    kind=query.get("kind", [None])[0],
                    bar=query.get("bar", [None])[0],
                    to_bar=query.get("to_bar", [None])[0],
                    mode=query.get("mode", [None])[0],
                    preroll=query.get("preroll", [None])[0],
                    postroll=query.get("postroll", [None])[0],
                    loops=query.get("loops", ["2"])[0]))
            if route == "/api/compare-revisions":
                anchors = []
                for pair in query.get("anchors", []):
                    for item in pair.split(","):
                        if ":" in item:
                            left, right = item.split(":", 1)
                            anchors.append((int(left), int(right)))
                return self._send(200, revision_comparison(
                    query["a"][0], query["b"][0],
                    mode=query.get("mode", [None])[0],
                    anchors=anchors or None))
            if route == "/api/compare":
                return self._send(200, compare_revisions(query["a"][0],
                                                         query["b"][0]))
            if route == "/api/export":
                fmt = query.get("format", ["wav"])[0]
                loops = max(1, min(8, int(query.get("loops", ["1"])[0])))
                solo = query.get("solo", [None])[0] or None
                data, content_type, filename, notes = export_bytes(
                    query["src"][0], fmt, loops=loops, solo=solo)
                self.send_response(200)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(data)))
                # The header that makes a browser SAVE rather than play it.
                self.send_header("Content-Disposition",
                                 'attachment; filename="%s"' % filename)
                # HMP-5.5-R2 WP C. The page downloads through `fetch` and must
                # name the file itself; parsing Content-Disposition in
                # JavaScript is error-prone and this is unambiguous.
                self.send_header("X-NMT-Filename", filename)
                self.send_header("Access-Control-Expose-Headers",
                                 "X-NMT-Filename, X-NMT-Note")
                if notes:
                    self.send_header("X-NMT-Note", " | ".join(notes))
                self.end_headers()
                return self._write_body(data)
            if route == "/api/export-formats":
                return self._send(200, {
                    "formats": {k: {"content_type": v[0], "suffix": v[1],
                                    "purpose": v[2]}
                                for k, v in EXPORT_FORMATS.items()},
                    "channels": [c for c in playback.CHANNELS if c != "dmc"],
                })
            if route == "/api/famistudio-export":
                if self._reject_foreign_request():
                    return None
                return self._send(200,
                                  famistudio_export(query["src"][0]))
            if route == "/api/promotion-check":
                return self._send(200, promotion_check(query["src"][0],
                                                       query["returned"][0]))
            if route == "/api/ab":
                # WP H: one file containing A then B, for switching between
                # revisions without re-rendering. Marked as an audition
                # artifact: it is two compositions spliced for listening and
                # is not either one's audio.
                first, _ = render_audio(query["a"][0],
                                        loops=int(query.get("loops",
                                                            ["1"])[0]))
                second, _ = render_audio(query["b"][0],
                                         loops=int(query.get("loops",
                                                             ["1"])[0]))
                gap = b"\x00\x00" * int(first.rate * first.channels * 0.75)
                import io
                import wave as wave_mod
                buffer = io.BytesIO()
                with wave_mod.open(buffer, "wb") as out:
                    out.setnchannels(first.channels)
                    out.setsampwidth(2)
                    out.setframerate(first.rate)
                    out.writeframes(first.samples + gap + second.samples)
                return self._send_media(buffer.getvalue(), "audio/wav")
            if route == "/api/audio":
                mute = [c for c in query.get("mute", [""])[0].split(",") if c]
                loops = max(1, min(8, int(query.get("loops", ["1"])[0])))
                return self._send_media(
                    audio_wav(query["src"][0], mute=mute, loops=loops),
                    "audio/wav")
            return self._send(404, {"error": "no such route", "route": route})
        except ImportRejected as exc:
            return self._send(400, {"error": exc.reason,
                                    "action": exc.action})
        except KeyError as exc:
            return self._send(400, {
                "error": "unknown composition",
                "detail": str(exc),
                "hint": "the studio serves only the compositions in "
                        "/api/list",
            })
        except (mml.MMLError, ir.IRError) as exc:
            return self._send(400, {"error": "the composition does not "
                                             "compile", "detail": str(exc)})
        except (produce.ProduceError, playback.PlaybackError) as exc:
            return self._send(503, {"error": "playback is unavailable",
                                    "detail": str(exc)})


def _parse_multipart(body, content_type):
    """The file parts of a multipart/form-data body.

    Written here rather than with `cgi`, which was removed from the standard
    library in Python 3.13 and would have been a dependency on a module that
    no longer exists. `email` parses MIME and is still in the library, which is
    what this uses.
    """
    import email
    header = "Content-Type: %s\r\nMIME-Version: 1.0\r\n\r\n" % content_type
    message = email.message_from_bytes(header.encode() + body)
    uploads = []
    if not message.is_multipart():
        raise ImportRejected("the upload is not multipart/form-data",
                             "attach the file with a file input")
    for part in message.walk():
        if part.is_multipart():
            continue
        filename = part.get_filename()
        if not filename:
            continue
        payload = part.get_payload(decode=True)
        if payload is None:
            continue
        uploads.append((filename, payload))
    return uploads


class Server(socketserver.ThreadingMixIn, HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def serve(host=DEFAULT_HOST, port=DEFAULT_PORT, background=False):
    httpd = Server((host, port), Handler)
    if background:
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        return httpd, thread
    return httpd, None


# The whole interface. One file, no external asset, no framework. Deliberately
# plain: HMP-5 WP D asks for readability and rapid auditioning over decoration,
# and every byte of this has to work offline on a machine that has only Python.
PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>NMT Studio</title>
<style>
 :root{--bg:#14161c;--panel:#1d2029;--line:#2c3140;--ink:#e6e8ee;--dim:#949bb0;
       --p1:#5ec8f2;--p2:#9b8cf2;--tri:#5ee2a0;--noi:#f2a65e;--warn:#f26a5e}
 *{box-sizing:border-box}
 body{margin:0;background:var(--bg);color:var(--ink);
      font:14px/1.5 ui-sans-serif,-apple-system,"Segoe UI",Helvetica,sans-serif}
 header{display:flex;align-items:baseline;gap:14px;padding:12px 18px;
        border-bottom:1px solid var(--line);background:var(--panel)}
 h1{font-size:16px;margin:0;letter-spacing:.02em}
 .tag{color:var(--dim);font-size:12px}
 main{display:grid;grid-template-columns:260px 1fr;gap:0;height:calc(100vh - 49px)}
 aside{border-right:1px solid var(--line);overflow:auto;background:var(--panel)}
 aside button{display:block;width:100%;text-align:left;padding:9px 14px;
   background:none;border:0;border-bottom:1px solid var(--line);
   color:var(--ink);cursor:pointer;font:inherit}
 aside button:hover{background:#252a36}
 aside button.on{background:#2d3444;box-shadow:inset 3px 0 0 var(--p1)}
 section{overflow:auto;padding:16px 18px}
 .row{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-bottom:12px}
 button.act{background:#2b3140;border:1px solid var(--line);color:var(--ink);
   padding:7px 14px;border-radius:5px;cursor:pointer;font:inherit}
 button.act:hover{background:#39415a}
 button.act[disabled]{opacity:.45;cursor:default}
 button.ch{min-width:84px}
 button.ch.muted{opacity:.4;text-decoration:line-through}
 button.ch.solo{outline:2px solid var(--p1)}
 .grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));
   gap:10px;margin-bottom:14px}
 .card{background:var(--panel);border:1px solid var(--line);border-radius:6px;
   padding:10px 12px}
 .card .k{color:var(--dim);font-size:11px;text-transform:uppercase;
   letter-spacing:.06em}
 .card .v{font-size:17px;margin-top:2px}
 table{border-collapse:collapse;width:100%;font-size:13px}
 th,td{text-align:left;padding:5px 8px;border-bottom:1px solid var(--line);
   vertical-align:top}
 th{color:var(--dim);font-weight:600;font-size:11px;text-transform:uppercase}
 .roll{background:#0f1116;border:1px solid var(--line);border-radius:6px;
   padding:8px;overflow-x:auto}
 .lane{position:relative;height:38px;margin-bottom:4px}
 .lane .name{position:absolute;left:0;top:10px;width:70px;color:var(--dim);
   font-size:11px}
 .lane .bars{position:absolute;left:76px;right:0;top:0;bottom:0;
   background:#131620;border-radius:3px}
 .n{position:absolute;height:7px;border-radius:2px;top:50%;
    transform:translateY(-50%)}
 .playhead{position:absolute;top:-3px;bottom:-3px;width:3px;
   background:#fff;box-shadow:0 0 6px 2px rgba(255,255,255,.55);
   border-radius:2px;z-index:4;pointer-events:none}
 .lane.focus .bars{background:#1b2130;box-shadow:0 0 0 1px var(--p1)}
 .lane.focus .name{color:var(--ink)}
 .n.hit{height:13px;outline:2px solid #fff;z-index:3}
 .marker{position:absolute;top:-2px;bottom:-2px;width:2px;
   background:var(--warn);z-index:2}
 .region{position:absolute;top:0;bottom:0;background:rgba(224,160,64,.16);
   border-left:2px solid var(--warn);z-index:1}
 .gridgroup{margin:10px 0}
 .bargrid{display:grid;grid-template-columns:repeat(8,1fr);gap:4px;
   margin-top:4px}
 .barcell{display:flex;flex-direction:column;align-items:flex-start;gap:2px;
   background:#171a22;border:1px solid var(--line);border-radius:4px;
   padding:5px 7px;cursor:pointer;color:var(--ink);font:inherit;
   text-align:left}
 .barcell:hover{border-color:var(--p1)}
 .barcell.on{outline:2px solid var(--p1)}
 .barcell.diff{border-color:var(--noi)}
 .act.off{opacity:.45;text-decoration:line-through}
 .barcell.diffaudible{background:#2a2016}
 .barcell.here{background:#1d2a34;border-color:#fff}
 .barcell .bn{font-size:11px;color:var(--dim)}
 .barcell .bc{font-size:14px}
 .auth-declared{color:var(--tri)}
 .auth-inferred{color:var(--ink)}
 .auth-ambiguous{color:var(--noi)}
 .auth-unavailable{color:var(--dim)}
 .sideA{border-left:3px solid var(--p1);padding-left:8px}
 .sideB{border-left:3px dashed var(--p2);padding-left:8px}
 .sidebadge{display:inline-block;min-width:18px;text-align:center;
   border-radius:3px;padding:1px 5px;font-weight:600}
 .sidebadge.a{background:var(--p1);color:#10131a}
 .sidebadge.b{background:var(--p2);color:#10131a;
   border:1px dashed #10131a}
 .diffrow.on{background:#232a36}
 .navcard{border:1px solid var(--warn);border-radius:6px;padding:10px 12px;
   margin-bottom:12px}
 .muted{color:var(--dim)}
 .bad{color:var(--warn)}
 .ok{color:var(--tri)}
 pre{white-space:pre-wrap;font-size:12px;color:var(--dim)}
 .pill{display:inline-block;padding:2px 8px;border-radius:999px;font-size:11px;
   border:1px solid var(--line)}
 audio{width:100%;margin-top:8px}
 #importbar{padding:10px 12px;border-bottom:1px solid var(--line)}
 #importbar button{width:100%}
 #drop{position:fixed;inset:0;background:rgba(20,24,34,.92);display:none;
   align-items:center;justify-content:center;z-index:50;font-size:18px;
   border:3px dashed var(--p1)}
 #drop.on{display:flex}
 .imp{font-size:12px;padding:6px 12px;border-bottom:1px solid var(--line)}
 .imp.bad{color:var(--warn)}
 .imp.good{color:var(--tri)}
 .tabs{display:flex;gap:4px;margin-bottom:12px;border-bottom:1px solid var(--line)}
 .tabs button{background:none;border:0;color:var(--dim);padding:7px 12px;
   cursor:pointer;font:inherit;border-bottom:2px solid transparent}
 .tabs button.on{color:var(--ink);border-bottom-color:var(--p1)}
</style></head><body>
<header>
  <h1>NMT Studio</h1>
  <span class="tag" id="prov">\u2014</span>
  <span class="tag" style="margin-left:auto" id="status">ready</span>
</header>
<div id="drop">Drop .nmt compositions, .nmtinst libraries and
  .nmtanalysis.json specifications to import</div>
<main>
  <aside>
    <div id="importbar">
      <button class="act" id="pick">\u2b06 Import composition\u2026</button>
      <input type="file" id="file" multiple
             accept=".nmt,.nmtinst,.txt,.json,.nmtanalysis.json"
             style="display:none">
      <p class="tag" id="droppy">or drop files anywhere \u2014 .nmt
        compositions, .nmtinst libraries, .nmtanalysis.json specifications,
        or FamiStudio Text (.txt). A composition, its instruments and its
        specification can arrive together.</p>
    </div>
    <div id="list"></div>
  </aside>
  <section id="work"><p class="muted">Choose a composition on the left.</p></section>
</main>
<script>
const $ = (s,r)=> (r||document).querySelector(s);
const COLOUR = {pulse1:'var(--p1)',pulse2:'var(--p2)',triangle:'var(--tri)',
                noise:'var(--noi)'};
const CHANNELS = ['pulse1','pulse2','triangle','noise'];
let current=null, info=null, muted=new Set(), soloed=null, tab='arrange',
    compareWith=null;
// HMP-5.5-R1 WP B. Where a finding sent us, and the bar index needed to turn
// its bar into a region. `navTarget` names the composition it belongs to, so
// a finding reached from the comparison view navigates to the RIGHT score
// rather than to whichever one happens to be open.
let navTarget=null, navBars=[], navBarsFor=null;
const NTSC_FPS = 60.0988;

function status(t,bad){ const e=$('#status'); e.textContent=t;
  e.className='tag'+(bad?' bad':''); }

async function api(path){
  const r = await fetch(path);
  const t = await r.text();
  let j; try{ j=JSON.parse(t);}catch(e){ throw new Error(t.slice(0,200)); }
  if(!r.ok) throw new Error(j.detail||j.error||'request failed');
  return j;
}

async function boot(select){
  const {compositions, revisions} = await api('/api/list');
  const list = $('#list'); list.innerHTML='';
  const add=(src,label,tag)=>{
    const b=document.createElement('button');
    b.textContent=label;
    if(tag){ const t=document.createElement('span');
      t.className='tag'; t.style.marginLeft='6px'; t.textContent=tag;
      b.appendChild(t); }
    b.onclick=()=>open_(src);
    b.dataset.src=src; list.appendChild(b);
  };
  compositions.forEach(src=>
    add(src, src.split('/').pop().replace(/\\.nmt$/,'')));
  if(revisions && revisions.length){
    const h=document.createElement('div');
    h.className='tag'; h.style.padding='8px 14px 4px';
    h.textContent='Imported revisions \\u2014 not sources';
    list.appendChild(h);
    revisions.forEach(src=>
      add(src, src.split('/').pop().replace(/\\.json$/,''), 'revision'));
  }
  const all = compositions.concat(revisions || []);
  const want = (select && all.includes(select)) ? select
             : (current && all.includes(current) ? current : all[0]);
  if(want) open_(want);
}

async function open_(src){
  current=src; muted=new Set(); soloed=null;
  [...document.querySelectorAll('aside button')].forEach(b=>
    b.classList.toggle('on', b.dataset.src===src));
  status('loading '+src);
  try{ info = await api('/api/inspect?src='+encodeURIComponent(src)); }
  catch(e){ status(e.message,true); $('#work').innerHTML=
    '<p class="bad">'+e.message+'</p>'; return; }
  const em = info.backends.emulator;
  $('#prov').textContent = em.available
    ? 'audio: EMULATOR-RENDERED' : 'audio unavailable: '+em.why_not;
  status('ready'); draw();
}

function muteList(){
  if(soloed) return CHANNELS.filter(c=>c!==soloed).concat(['dmc']);
  return [...muted];
}

function draw(){
  const w=$('#work'); const t=info;
  w.innerHTML = `
   <div class="tabs">
     ${['arrange','instruments','analysis','qualification','compare'].map(k=>
       `<button class="${k===tab?'on':''}" data-tab="${k}">${
        k==='arrange'?'Arrangement':k==='instruments'?'Instruments':
        k==='analysis'?'Analysis':
        k==='qualification'?'Qualification':'Compare'}</button>`).join('')}
   </div>
   <div class="row">
     <button class="act" id="play">\u25b6 Play</button>
     <button class="act" id="stop">\u25a0 Stop</button>
     <label class="tag">loops
       <select id="loops"><option>1</option><option>2</option><option>3</option>
       </select></label>
     <span class="tag">|</span>
     ${CHANNELS.map(c=>`<button class="act ch" data-ch="${c}">${
        c==='pulse1'?'Pulse 1':c==='pulse2'?'Pulse 2':
        c==='triangle'?'Triangle':'Noise'}</button>`).join('')}
     <button class="act" id="clear">All channels</button>
     <span class="tag" id="cursortime"></span>
   </div>
   <div class="row" id="exportrow">
     <span class="tag">Export</span>
     <button class="act" data-x="wav">WAV</button>
     <button class="act" data-x="nsf">NSF</button>
     <button class="act" data-x="fstext">FamiStudio Text</button>
     <button class="act" data-x="mp3">MP3</button>
     <button class="act" data-x="json">Qualification JSON</button>
     <span class="tag" id="xnote"></span>
   </div>
   <div id="player"></div>
   <div id="body"></div>`;
  w.querySelectorAll('[data-tab]').forEach(b=>b.onclick=()=>{
    tab=b.dataset.tab; draw(); });
  $('#play').onclick=play; $('#stop').onclick=stop;
  $('#clear').onclick=()=>{muted=new Set();soloed=null;draw();};
  w.querySelectorAll('[data-ch]').forEach(b=>{
    const c=b.dataset.ch;
    b.classList.toggle('muted', muted.has(c));
    b.classList.toggle('solo', soloed===c);
    b.onclick=(ev)=>{
      if(ev.shiftKey){ soloed = soloed===c?null:c; }
      else { soloed=null; muted.has(c)?muted.delete(c):muted.add(c); }
      draw();
    };
    b.title='click to mute, shift-click to solo';
  });
  w.querySelectorAll('[data-x]').forEach(b2=>
    b2.onclick=()=>exportAs(b2.dataset.x));
  reattachAudio();
  if(tab==='arrange') drawArrange();
  if(tab==='instruments') drawInstruments();
  if(tab==='analysis') drawAnalysis();
  if(tab==='qualification') drawQualification();
  if(tab==='compare') drawCompare();
}

async function navigateTo(src, target){
  navTarget = Object.assign({src: src}, target);
  tab = 'arrange';
  // The bar index belongs to ONE composition. Navigating from the comparison
  // view can mean navigating into the other one, whose bars are a different
  // length in frames, so the index is re-fetched rather than reused.
  if(src && navBarsFor !== src){
    try{
      const other = await api('/api/analysis?src='+encodeURIComponent(src));
      navBars = other.bars || [];
      navBarsFor = src;
    }catch(e){ navBars = []; navBarsFor = null; }
  }
  if(src && src !== current){ await open_(src); }   // open_ redraws
  else { draw(); }
  const roll = $('#roll');
  if(roll) roll.scrollIntoView({behavior:'smooth', block:'center'});
}

function clearNav(){ navTarget=null; draw(); }

function frameOfBar(bar){
  for(const row of navBars){ if(row.bar===bar) return row.frame; }
  return null;
}

// The region a finding occupies: its own bar, or up to its end if it declared
// one. A finding without a bar cannot be navigated to and does not offer the
// button in the first place.
function navRegion(t){
  const start = (t.frame!=null) ? t.frame : frameOfBar(t.bar);
  if(start==null) return null;
  let end = (t.end_frame!=null) ? t.end_frame : frameOfBar((t.bar||0)+1);
  if(end==null || end<=start){
    const next = frameOfBar((t.bar||0)+1), own = frameOfBar(t.bar||0);
    end = (next!=null && own!=null) ? start + (next-own) : start + 120;
  }
  return {start: start, end: end};
}

// AUDITIONING A REGION. The audio is rendered from FRAME ZERO -- the whole
// composition, exactly as playback produces it -- and only the LISTENING
// starts at the region. That is the point: instrument state, envelopes, the
// pitch of a held note and the loop are whatever the engine really made of
// them, because the engine really ran from the beginning. Starting a render
// in the middle would require inventing a runtime state, and an invented
// state is not evidence about the music.
function auditionRegion(where, t){
  const region = navRegion(t);
  if(!region){ status('this finding has no musical position', true); return; }
  const lead = Math.min(region.start, Math.round(2*NTSC_FPS));
  const from = (region.start - lead)/NTSC_FPS;
  const to = (region.end + Math.round(NTSC_FPS))/NTSC_FPS;
  startAudio({
    host: where,
    url: '/api/audio?src='+encodeURIComponent(t.src||current)+
         '&mute='+muteList().join(',')+'&loops=1',
    from: from, to: to,
    pending: 'rendering the whole composition, then listening from bar '+
             t.bar+'\u2026',
    ready: 'playing from '+from.toFixed(2)+'s to '+to.toFixed(2)+
           's. The render starts at the beginning of the piece, so every '+
           'envelope and instrument is in the state real playback would put '+
           'it in; only the listening starts here.',
  });
  status('auditioning bar '+t.bar);
}

function drawArrange(){
  // The cursor reads better in BARS than in frames, and the bar index comes
  // from the analysis endpoint. Fetched once per composition, in the
  // background: the roll is drawn immediately either way.
  if(navBarsFor !== current){
    api('/api/analysis?src='+encodeURIComponent(current)).then(a=>{
      navBars = a.bars || []; navBarsFor = current;
      if(audio) paintCursor(audio.currentTime);
    }).catch(()=>{});
  }
  const t=info.timeline, L=t.length_frames;
  const nav = (navTarget && (navTarget.src||current)===current) ? navTarget
                                                                : null;
  const region = nav ? navRegion(nav) : null;
  $('#body').innerHTML = `
    ${nav ? `<div class="navcard">
      <div class="row">
        <span class="pill warn">${esc(nav.severity||'finding')}</span>
        <span class="tag">bar ${nav.bar}${
          nav.beat!=null? ' beat '+(Math.round(nav.beat*100)/100):''}</span>
        <span class="tag">${esc(nav.channel||'all channels')}</span>
        <span class="tag">frame ${region? region.start : '—'}</span>
        <span class="tag">${esc(nav.finding_id||'')}</span>
      </div>
      <div class="v">${esc(nav.reason||'')}</div>
      <div class="row">
        <button class="act" id="navplay">▶ Audition this region</button>
        <button class="act" id="navclear">Clear</button>
      </div>
      <div id="navplayer"></div>
      <p class="tag">The highlighted events are the ones this finding is
        about. Bar and beat are the composition's own, counted from 1.</p>
    </div>` : ''}
    <div class="grid">
      <div class="card"><div class="k">Title</div><div class="v">${
        esc(info.title||'(untitled)')}</div></div>
      <div class="card"><div class="k">Length</div><div class="v">${
        info.seconds}s <span class="tag">${L} frames</span></div></div>
      <div class="card"><div class="k">Tempo</div><div class="v">${
        Math.round(info.tempo_bpm)} BPM <span class="tag">${
        esc(info.time_signature||'')}</span></div></div>
      <div class="card"><div class="k">Notes</div><div class="v">${
        info.total_notes}</div></div>
    </div>
    <div class="roll" id="roll">
      ${CHANNELS.map(c=>`
        <div class="lane"><div class="name">${
          c==='pulse1'?'Pulse 1':c==='pulse2'?'Pulse 2':
          c==='triangle'?'Triangle':'Noise'}</div>
          <div class="bars" data-lane="${c}"><div class="playhead"
            style="display:none"></div></div></div>`).join('')}
      <div class="tag">loop point at frame ${t.loop_frame}${
        t.phrases.length? ' \u00b7 '+t.phrases.length+' reusable phrase(s)':''}</div>
    </div>`;
  CHANNELS.forEach(c=>{
    const lane=$('[data-lane="'+c+'"]'); const notes=t.channels[c]||[];
    if(nav && nav.channel===c) lane.parentElement.classList.add('focus');
    const pitched=notes.filter(n=>!n.rest&&!n.percussive);
    const lo=Math.min(...pitched.map(n=>n.note),127);
    const hi=Math.max(...pitched.map(n=>n.note),0);
    notes.forEach(n=>{
      if(n.rest) return;
      const d=document.createElement('div'); d.className='n';
      d.style.left=(100*n.frame/L)+'%';
      d.style.width=Math.max(0.25,100*n.duration/L)+'%';
      d.style.background=COLOUR[c];
      if(n.percussive){ d.style.top='50%'; d.style.height='11px'; }
      else if(hi>lo){ d.style.top=(6+26*(1-(n.note-lo)/(hi-lo)))+'px';
                      d.style.transform='none'; }
      d.title=(n.percussive? 'noise period '+(n.note&15)
               : 'MIDI '+n.note)+' \u00b7 frame '+n.frame+
              ' \u00b7 '+n.duration+' frames'+
              (n.instrument? ' \u00b7 '+n.instrument:'');
      // The events this finding is about: anything sounding inside the
      // region, on the channel the finding names. A finding with no channel
      // highlights none of them rather than all of them -- claiming every
      // voice is implicated would be a louder claim than the finding makes.
      if(region && nav.channel===c &&
         n.frame < region.end && (n.frame + n.duration) > region.start){
        d.classList.add('hit');
      }
      lane.appendChild(d);
    });
    if(region){
      const band=document.createElement('div'); band.className='region';
      band.style.left=(100*region.start/L)+'%';
      band.style.width=Math.max(0.3,100*(region.end-region.start)/L)+'%';
      lane.appendChild(band);
      const mark=document.createElement('div'); mark.className='marker';
      mark.style.left=(100*region.start/L)+'%';
      lane.appendChild(mark);
    }
  });
  if(nav){
    $('#navclear').onclick = clearNav;
    $('#navplay').onclick = () => auditionRegion('#navplayer', nav);
  }
  // Opening this tab mid-playback must not lose the cursor: the roll was
  // just rebuilt, so the line is painted again at wherever the audio is.
  if(audio && !audio.paused) startCursor(audioSession);
  else if(audio) paintCursor(audio.currentTime);
}

async function drawInstruments(){
  let auds={}; try{ auds=(await api('/api/list')).auditions||{}; }catch(e){}
  $('#body').innerHTML = '<table><tr><th>Instrument</th><th>Wave</th>'+
    '<th>Volume</th><th>Duty</th><th>Pitch</th><th>Arpeggio</th>'+
    '<th>Audition</th></tr>'+
    info.instruments.map(i=>`<tr><td>${esc(i.name)}</td><td>${esc(i.wave)}</td>
      <td>${env(i.volume,i.volume_loop,i.volume_release)}</td>
      <td>${env(i.duty)}</td><td>${env(i.pitch)}</td>
      <td>${env(i.arpeggio)}</td><td>${auds[i.name]
        ? '<button class="act" data-aud="'+esc(auds[i.name])+'">\u25b6</button>'
        : '<span class="muted">\u2014</span>'}</td></tr>`).join('')+'</table>'+
    '<div id="audplayer"></div>'+
    '<p class="tag">A triangle instrument\u2019s volume envelope is a GATE, not a '+
    'level: the triangle has no volume control. A noise instrument\u2019s duty is '+
    'the mode bit.</p>'+
    '<p class="tag">An audition is generated from the instrument\u2019s own '+
    'definition and rendered through the SAME production path as a '+
    'composition, so what you hear here is what it sounds like in a piece.</p>';
  document.querySelectorAll('[data-aud]').forEach(b2=>
    b2.onclick=()=>playInto('#audplayer', b2.dataset.aud));
}

function env(values,loop,release){
  if(!values) return '<span class="muted">\u2014</span>';
  return '<code>'+values.join(' ')+'</code>'+
    (loop!=null? ' <span class="tag">loop '+loop+'</span>':'')+
    (release!=null? ' <span class="tag">release '+release+'</span>':'');
}

async function drawQualification(){
  $('#body').innerHTML='<p class="muted">measuring\u2026</p>';
  let q; try{ q=await api('/api/qualify?src='+encodeURIComponent(current)); }
  catch(e){ $('#body').innerHTML='<p class="bad">'+esc(e.message)+'</p>';return;}
  const measured = q.cpu && q.cpu.worst_cycles!=null;
  $('#body').innerHTML = `
    <div class="grid">
      <div class="card"><div class="k">Source</div><div class="v ok">validated</div></div>
      <div class="card"><div class="k">Compiler</div><div class="v ok">${esc(q.compiler)}</div></div>
      <div class="card"><div class="k">Data size</div><div class="v">${q.data_bytes} B</div></div>
      <div class="card"><div class="k">Instruments</div><div class="v">${q.instrument_count}</div></div>
      <div class="card"><div class="k">Peak CPU</div><div class="v">${
        measured? q.cpu.worst_cycles+' <span class="tag">/ '+q.cpu.hard_limit+'</span>'
                : '<span class="muted">not measured</span>'}</div></div>
      <div class="card"><div class="k">Bound class</div><div class="v">${
        measured? esc(q.cpu.bound_class||'\u2014') : '<span class="muted">\u2014</span>'}</div></div>
      <div class="card"><div class="k">Audio provenance</div><div class="v">
        <span class="pill">${esc(q.audio_provenance)}</span></div></div>
      <div class="card"><div class="k">Audible channels</div><div class="v ${
        q.silent_channels&&q.silent_channels.length?'bad':
          (q.audibility==='AUDIBLE'?'ok':'muted')
        }">${q.silent_channels&&q.silent_channels.length
              ? 'SILENT: '+esc(q.silent_channels.join(', '))
              : (q.audibility? esc(q.audibility)
                 : '<span class="muted">not measured</span>')
        }<div class="tag">expected: ${
          esc((q.expected_audible||[]).join(', ')||'none')}</div></div></div>
      <div class="card"><div class="k">Verdict</div><div class="v ${
        q.verdict==='NOT MEASURED'?'muted':(/REJECT/.test(q.verdict)?'bad':'ok')
        }">${esc(q.verdict)}</div></div>
    </div>
    <p class="tag">${esc(q.why||'')}</p>`;
}

// WP E. A SECTION IS NOT A CATEGORY. The select labelled "any section" used
// to filter by category, which meant a reader asking "what is wrong in the B
// section" was shown findings grouped by rule family instead. They are
// separate filters now, and a finding's section is the declared section its
// bar falls in.
let analysisFilter = {severity:'', channel:'', category:'', section:''};

async function drawAnalysis(){
  const body = $('#body');
  body.innerHTML = '<p class="muted">analysing\u2026</p>';
  let a; try{ a=await api('/api/analysis?src='+encodeURIComponent(current)); }
  catch(e){ body.innerHTML='<p class="bad">'+esc(e.message)+'</p>'; return; }
  navBars = a.bars || [];
  navBarsFor = current;
  if(a.specification_error){
    body.innerHTML='<div class="card"><div class="k">Analysis specification</div>'+
      '<div class="v bad">could not be read</div></div>'+
      '<p class="tag">'+esc(a.specification_error)+'</p>'+
      '<p class="tag">'+esc(a.note||'')+'</p>';
    return;
  }
  const sev = ['ERROR','INTENT VIOLATION','WARNING','ADVISORY','INCONCLUSIVE',
               'PASS','NOT APPLICABLE'];
  const counts = a.totals.by_severity||{};
  const channels = Array.from(new Set((a.findings||[]).map(f=>f.channel)
                                     .filter(Boolean))).sort();
  const categories = Array.from(new Set((a.findings||[]).map(f=>f.category)
                                       .filter(Boolean))).sort();
  const sections = Array.from(new Set((a.findings||[]).map(f=>f.section)
                                     .filter(Boolean))).sort();
  const cov = a.coverage||{};
  const harm = cov.harmonic||{};
  const spec = cov.specification||{};
  const cls = s => s==='ERROR'||s==='INTENT VIOLATION' ? 'bad'
                 : s==='WARNING' ? 'warn' : s==='PASS' ? 'ok' : 'muted';
  body.innerHTML = `
    <div class="cards">
      <div class="card"><div class="k">Verdict</div>
        <div class="v ${counts['ERROR']||counts['INTENT VIOLATION']?'bad':
          (counts['WARNING']?'warn':'ok')}">${esc(a.verdict)}</div>
        <div class="tag">not artistic approval</div></div>
      <div class="card"><div class="k">Specification</div>
        <div class="v">${a.intent&&a.intent.present?'loaded':'none'}</div>
        <div class="tag">${esc((a.intent&&a.intent.source)||'')}</div></div>
      <div class="card"><div class="k">Documented exceptions</div>
        <div class="v">${a.exceptions_applied||0}</div>
        <div class="tag">still shown below</div></div>
      <div class="card"><div class="k">Analysed in</div>
        <div class="v">${a.seconds!=null?a.seconds+' s':'\u2014'}</div></div>
    </div>
    <div class="cards">
      <div class="card"><div class="k">Harmony classified</div>
        <div class="v">${harm.classified!=null
          ? harm.classified+' of '+harm.units+(harm.percent_classified!=null
            ? ' \u00b7 '+harm.percent_classified+'%' : '')
          : '\u2014'}</div>
        <div class="tag">${harm.unclassified!=null
          ? harm.unclassified+' unit(s) could not be classified' : ''}</div></div>
      <div class="card"><div class="k">Bars examined</div>
        <div class="v">${cov.bars!=null?cov.bars:'\u2014'}</div>
        <div class="tag">${(cov.pitched_channels||[]).join(', ')}</div></div>
      <div class="card"><div class="k">Checks unavailable</div>
        <div class="v">${(cov.unavailable_categories||[]).length}</div>
        <div class="tag">named below, never silent</div></div>
      <div class="card"><div class="k">Intentions</div>
        <div class="v ${spec.status==='approved'?'ok':
          spec.status==='proposed'?'warn':'muted'}">${
          esc(spec.intentions||'none declared')}</div>
        <div class="tag">${esc(spec.status||'absent')}</div></div>
    </div>
    ${spec.note? '<p class="tag">'+esc(spec.note)+'</p>':''}
    ${harm.denominator_note? '<p class="tag">'+esc(harm.denominator_note)+
      '</p>':''}
    <div class="row">
      <span class="tag">filter</span>
      <select id="fsev"><option value="">any severity</option>${
        sev.filter(s=>counts[s]).map(s=>'<option'+
          (analysisFilter.severity===s?' selected':'')+'>'+s+'</option>'
        ).join('')}</select>
      <select id="fchan"><option value="">any channel</option>${
        channels.map(c=>'<option'+(analysisFilter.channel===c?' selected':'')+
          '>'+esc(c)+'</option>').join('')}</select>
      <select id="fcat"><option value="">any category</option>${
        categories.map(c=>'<option'+(analysisFilter.category===c?' selected':'')
          +'>'+esc(c)+'</option>').join('')}</select>
      <select id="fsect"><option value="">any section</option>${
        sections.map(c=>'<option'+(analysisFilter.section===c?' selected':'')
          +'>'+esc(c)+'</option>').join('')}</select>
      <button class="act" id="areport">Export report</button>
      <button class="act" id="ajson">Export JSON</button>
    </div>
    <div id="alist"></div>
    <div id="aextra"></div>`;

  const render = () => {
    const rows = (a.findings||[]).filter(f=>
      (!analysisFilter.severity || f.severity===analysisFilter.severity) &&
      (!analysisFilter.channel  || f.channel===analysisFilter.channel) &&
      (!analysisFilter.category || f.category===analysisFilter.category) &&
      (!analysisFilter.section  || f.section===analysisFilter.section));
    $('#alist').innerHTML = rows.length ? rows.map(f=>`
      <div class="finding">
        <div class="row">
          <span class="pill ${cls(f.severity)}">${esc(f.severity)}</span>
          <span class="tag">${esc(f.where||'')}</span>
          <span class="tag">${esc(f.category||'')}</span>
          <span class="tag">${esc(f.confidence||'')} confidence</span>
          <span class="tag">${esc(f.finding_id)}</span>
        </div>
        <div class="v">${esc(f.reason)}</div>
        ${(f.evidence||[]).map(e=>'<div class="tag">\u2013 '+esc(e)+
          '</div>').join('')}
        ${f.source_location&&f.source_location.line
          ? '<div class="tag">written at line '+esc(f.source_location.line)+
            (f.source_location.pattern?' in pattern '+
              esc(f.source_location.pattern):'')+'</div>' : ''}
        ${f.remedy ? '<div class="tag">SUGGESTION, not a finding: '+
          esc(f.remedy)+'</div>' : ''}
        ${f.exception ? '<div class="tag">documented exception: '+
          esc(f.exception.reason||'')+'</div>' : ''}
        ${f.bar ? '<div class="row"><button class="act" data-nav="'+
          rows.indexOf(f)+'">Go to bar '+f.bar+
          (f.beat!=null? ' beat '+(Math.round(f.beat*100)/100):'')+
          (f.channel? ' \u00b7 '+esc(f.channel):'')+'</button>'+
          '<button class="act" data-hear="'+rows.indexOf(f)+
          '">\u25b6 Audition region</button></div>'+
          '<div id="hear'+rows.indexOf(f)+'"></div>' : ''}
      </div>`).join('') : '<p class="muted">nothing matches this filter.</p>';
    $('#alist').querySelectorAll('button[data-nav]').forEach(b=>{
      b.onclick = () => navigateTo(current, rows[+b.dataset.nav]);
    });
    $('#alist').querySelectorAll('button[data-hear]').forEach(b=>{
      // Auditioning from the findings list, without leaving it. Same region,
      // same whole-composition render.
      b.onclick = () => auditionRegion('#hear'+b.dataset.hear,
        Object.assign({src: current}, rows[+b.dataset.hear]));
    });
  };
  render();
  $('#fsev').onchange = e => { analysisFilter.severity=e.target.value;
                               render(); };
  $('#fchan').onchange = e => { analysisFilter.channel=e.target.value;
                                render(); };
  $('#fcat').onchange = e => { analysisFilter.category=e.target.value;
                               render(); };
  $('#fsect').onchange = e => { analysisFilter.section=e.target.value;
                                render(); };
  $('#areport').onclick = () => downloadText(current+'.analysis.txt',
                                             analysisText(a));
  $('#ajson').onclick = () => downloadText(current+'.analysis.json',
                                           JSON.stringify(a,null,2));

  const skipped = a.checks_not_applicable||[];
  const lims = a.limitations||[];
  const cats = cov.categories||{};
  const catNames = Object.keys(cats).sort();
  const secs = cov.sections||[];
  $('#aextra').innerHTML =
    (catNames.length ? '<h3>What was examined</h3><table><tr>'+
      '<th>Category</th><th>Findings</th><th>Actionable</th><th>Passed</th>'+
      '</tr>'+catNames.map(k=>'<tr><td>'+esc(k)+'</td><td>'+
      cats[k].findings+'</td><td>'+cats[k].actionable+'</td><td>'+
      cats[k]['pass']+'</td></tr>').join('')+'</table>'+
      '<p class="tag">A category with no findings had nothing to report. '+
      'That is not the same as not having been examined, and it is not the '+
      'same as a category that could not run \u2014 those are named below.'+
      '</p>' : '') +
    (secs.length ? '<h3>By section</h3><table><tr><th>Section</th>'+
      '<th>Bars</th><th>Findings</th><th>Actionable</th></tr>'+
      secs.map(r=>'<tr><td>'+esc(r.section)+(r.declared?'':
        ' <span class="tag">not declared</span>')+'</td><td>'+
        (r.from_bar!=null? r.from_bar+'\u2013'+(r.to_bar!=null?r.to_bar:'')
                         : '\u2014')+
        '</td><td>'+r.findings+'</td><td>'+r.actionable+'</td></tr>'
      ).join('')+'</table>' : '') +
    (skipped.length ? '<h3>Checks that could not run</h3>'+skipped.map(s=>
      '<div class="tag">'+esc(s.check)+' \u2014 '+esc(s.because)+'</div>'
      ).join('') : '') +
    (lims.length ? '<h3>Limitations</h3>'+lims.map(l=>
      '<div class="tag">'+esc(l)+'</div>').join('') : '') +
    '<p class="tag">'+esc(a.scope||'')+'</p>';
}

function analysisText(a){
  const cov = a.coverage||{}, harm = cov.harmonic||{}, sp = cov.specification||{};
  const lines = ['MUSICAL ANALYSIS - '+(a.asset_id||a.source),
                 'Verdict: '+a.verdict, 'This is not artistic approval.', '',
                 'COVERAGE',
                 '  harmony classified   '+(harm.classified!=null
                   ? harm.classified+' of '+harm.units+' unit(s)'
                     +(harm.percent_classified!=null
                       ? '  ('+harm.percent_classified+'%)':'')
                   : 'not measured'),
                 '  unclassified units   '+(harm.unclassified!=null
                   ? harm.unclassified : '-'),
                 '  bars examined        '+(cov.bars!=null?cov.bars:'-'),
                 '  declared intentions  '+(sp.intentions||'none declared'),
                 '  ' + (sp.note||''), ''];
  (cov.sections||[]).forEach(r=>lines.push('  section '+r.section+
    '  bars '+(r.from_bar!=null? r.from_bar+'-'+r.to_bar : '-')+
    '  '+r.findings+' finding(s), '+r.actionable+' actionable'));
  lines.push('');
  (a.findings||[]).forEach(f=>{
    lines.push(f.severity+'  '+(f.where||'')+'  '+f.finding_id);
    lines.push('    '+f.reason);
    (f.evidence||[]).forEach(e=>lines.push('      - '+e));
    if(f.remedy) lines.push('    SUGGESTION, not a finding: '+f.remedy);
  });
  (a.checks_not_applicable||[]).forEach(s=>
    lines.push('NOT RUN  '+s.check+' - '+s.because));
  (a.limitations||[]).forEach(l=>lines.push('LIMITATION  '+l));
  return lines.join(String.fromCharCode(10));
}

function downloadText(name, text){
  const blob = new Blob([text], {type:'text/plain'});
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url; link.download = name; link.click();
  URL.revokeObjectURL(url);
}


// ------------------------------------------- HMP-5.5-R1 WP C: the analysis
// comparison, in the interface. `/api/compare` has carried this payload since
// HMP-5.5; nothing read it. Findings are shown as RESOLVED, INTRODUCED and
// UNCHANGED -- never as a count that could be read as a score -- beside the
// three musical differences: structure, harmony and theme.
function cmpFindingRows(list, side, src){
  if(!list.length) return '<p class="muted">none.</p>';
  return list.map((f,i)=>`
    <div class="finding">
      <div class="row">
        <span class="pill ${f.severity==='ERROR'||f.severity==='INTENT VIOLATION'
          ?'bad':f.severity==='WARNING'?'warn':'muted'}">${esc(f.severity)}</span>
        <span class="tag">${esc(f.where||'')}</span>
        <span class="tag">${esc(f.finding_id)}</span>
        <span class="tag">in ${esc(side==='U'?'B':side)}</span>
      </div>
      <div class="v">${esc(f.reason)}</div>
      ${f.bar? '<div class="row"><button class="act" data-cmpnav="'+side+':'+i+
        '">Go to bar '+f.bar+' in '+esc(side==='U'?'B':side)+
        '</button></div>':''}
    </div>`).join('');
}

function analysisCompare(c){
  const a = c.analysis||{};
  if(a.unavailable){
    return '<h3>Analysis comparison</h3><p class="bad">'+
      esc(a.unavailable)+'</p>';
  }
  const st = a.structural||{rows:[]}, h = a.harmonic||{rows:[]},
        th = a.thematic||{motifs:[]};
  const diffTable = rows => '<table><tr><th>Property</th><th>A</th><th>B</th>'+
    '</tr>'+rows.map(r=>'<tr'+(r.changed?' style="color:var(--warn)"':'')+
      '><td>'+esc(r.field)+'</td><td>'+esc(String(r.a))+'</td><td>'+
      esc(String(r.b))+'</td></tr>').join('')+'</table>';
  return `
    <h3>Analysis comparison</h3>
    <div class="grid">
      <div class="card"><div class="k">Verdict A</div><div class="v">${
        esc((a.verdicts||{}).a||'\u2014')}</div></div>
      <div class="card"><div class="k">Verdict B</div><div class="v">${
        esc((a.verdicts||{}).b||'\u2014')}</div></div>
    </div>
    <p class="tag">${esc(a.note||'')}</p>
    <h3>Findings resolved in B</h3>
    ${cmpFindingRows(a.resolved||[], 'A', c.a)}
    <h3>Findings introduced in B</h3>
    ${cmpFindingRows(a.introduced||[], 'B', c.b)}
    <h3>Findings unchanged</h3>
    ${cmpFindingRows(a.unchanged||[], 'U', c.b)}
    <h3>Structural differences</h3>
    ${diffTable(st.rows||[])}
    <h3>Harmonic differences</h3>
    ${diffTable(h.rows||[])}
    ${(h.changed_chords||[]).length? '<table><tr><th>Bar</th><th>Beat</th>'+
      '<th>A reads</th><th>B reads</th></tr>'+h.changed_chords.map(r=>
      '<tr><td>'+r.bar+'</td><td>'+r.beat+'</td><td>'+esc(String(r.a))+
      '</td><td>'+esc(String(r.b))+'</td></tr>').join('')+'</table>'+
      '<p class="tag">'+(h.changed_total>h.changed_chords.length
        ? h.changed_total+' changed readings in all; the first '+
          h.changed_chords.length+' are shown. ' : '')+esc(h.note||'')+'</p>'
      : '<p class="ok">Every chord reads the same in both.</p>'}
    <h3>Thematic differences</h3>
    ${(th.motifs||[]).length? th.motifs.map(m=>`
      <div class="finding">
        <div class="row"><span class="tag">${esc(m.motif_id)}</span>
          <span class="tag">${m.a.length} statement(s) in A</span>
          <span class="tag">${m.b.length} in B</span></div>
        <div class="tag">kept: ${m.kept.length? esc(m.kept.join(', ')):'none'}</div>
        <div class="tag">only in A: ${m.lost.length? esc(m.lost.join(', ')):'none'}</div>
        <div class="tag">only in B: ${m.gained.length? esc(m.gained.join(', ')):'none'}</div>
      </div>`).join('')+'<p class="tag">'+esc(th.note||'')+'</p>'
      : '<p class="muted">no motif is declared for either composition, so '+
        'no thematic comparison is offered.</p>'}
    <p class="tag">${esc(a.musical_note||'')}</p>`;
}

// A finding from the comparison belongs to ONE of the two compositions, and
// navigating to the other one would point at the wrong bar of the wrong
// score. The side is carried through so the right one is opened.
function wireCompareNav(c){
  const a = c.analysis||{};
  // Three lists, three keys. A resolved finding exists only in A, so that is
  // where it can be looked at; an introduced or unchanged one is in B. They
  // are kept apart because each list is rendered with its OWN indices, and
  // merging them would send the second list's buttons to the first list's
  // findings.
  const sides = {A: {src: c.a, list: a.resolved||[]},
                 B: {src: c.b, list: a.introduced||[]},
                 U: {src: c.b, list: a.unchanged||[]}};
  document.querySelectorAll('button[data-cmpnav]').forEach(b=>{
    const parts = b.dataset.cmpnav.split(':');
    const side = sides[parts[0]];
    if(!side) return;
    b.onclick = () => navigateTo(side.src, side.list[+parts[1]]);
  });
}

// ------------------------------------------- WP H: blind listening
// WHAT THIS IS FOR. Expectation bias: knowing which candidate is "the fixed
// one" changes what a listener hears. So the two are put behind neutral
// labels, assigned at random, and everything that would give the game away is
// hidden -- filenames, titles, editorial descriptions, approval status,
// analysis verdicts, CPU and storage measurements.
//
// WHAT THIS IS NOT. §H.3: "Blind listening is a workflow for reducing
// expectation bias. It does not need to provide adversarial secrecy against a
// user inspecting application internals." The payload is still in the page.
// The point is that the INTERFACE does not tell you, so a listener who wants
// to listen can.
//
// A preference is a preference. §H.3 again: it is never reported as an
// objective quality score, and the record says so in those words.
let blind = null;

function blindStart(){
  if(!cmpPayload){ status('load a comparison first', true); return; }
  // Random assignment, so that "Version 1" is not always A.
  const firstIsA = Math.random() < 0.5;
  blind = {
    map: firstIsA ? {one:'a', two:'b'} : {one:'b', two:'a'},
    revealed: false, choice: null, notes: '', passes: 0,
  };
  if(cmp) cmp.blind = blind;
  cmpRender();
  status('blind listening: the two candidates are behind neutral labels');
}

function blindEnd(){
  blind = null;
  if(cmp) cmp.blind = null;
  cmpRender();
}

function blindSideOf(label){
  return blind ? blind.map[label] : (label === 'one' ? 'a' : 'b');
}

function blindLabelOf(side){
  if(!blind) return side.toUpperCase();
  return blind.map.one === side ? 'Version 1' : 'Version 2';
}

function blindPanel(){
  const chosen = blind.choice;
  return `
    <div class="cards">
      <div class="card"><div class="k">Blind listening</div>
        <div class="v">two versions, unlabelled</div>
        <div class="tag">assigned at random when you started</div></div>
      <div class="card"><div class="k">Your preference</div>
        <div class="v">${chosen? esc(chosen) : 'not yet stated'}</div>
        <div class="tag">${blind.revealed? 'identities revealed'
          : 'identities concealed'}</div></div>
      <div class="card"><div class="k">Listening passes</div>
        <div class="v">${blind.passes}</div></div>
    </div>
    <p class="tag">Filenames, titles, revision notes, approval status,
      analysis verdicts and every CPU or storage figure are hidden until you
      reveal. Channel selection and volume are identical for both, and
      neither is altered in tempo or pitch.</p>
    <div class="row">
      <button class="act${cmp && cmp.active===blindSideOf('one')?' on':''}"
        id="blind1">Version 1</button>
      <button class="act${cmp && cmp.active===blindSideOf('two')?' on':''}"
        id="blind2">Version 2</button>
      <button class="act" id="blindswap">\u21c4 Switch</button>
      <span class="tag">|</span>
      <button class="act" id="blindplay">${cmp && cmp.playing? '\u23f8 Pause'
        : '\u25b6 Play'}</button>
      <button class="act" id="blindstop">\u25a0 Stop</button>
      <button class="act" id="blindagain">\u21ba Another pass</button>
      <span class="tag" id="blindpos"></span>
    </div>
    <div class="row">
      <span class="tag">I prefer</span>
      <button class="act${chosen==='Version 1'?' on':''}" id="pick1">
        Version 1</button>
      <button class="act${chosen==='Version 2'?' on':''}" id="pick2">
        Version 2</button>
      <button class="act${chosen==='no meaningful preference'?' on':''}"
        id="picknone">no meaningful preference</button>
      <button class="act${chosen==='another listening pass'?' on':''}"
        id="pickmore">I want another pass</button>
    </div>
    <div class="row">
      <input id="blindnotes" placeholder="listening notes, written before
        anything is revealed" style="flex:1;min-width:260px"
        value="${esc(blind.notes||'')}">
      <button class="act" id="blindreveal"${chosen? '' : ' disabled'}>
        Reveal identities</button>
      <button class="act" id="blindexit">Leave blind mode</button>
    </div>
    ${blind.revealed? `
      <div class="finding">
        <div class="row">
          <span class="tag">Version 1 was</span>
          <span class="sidebadge ${blindSideOf('one')}">${
            blindSideOf('one').toUpperCase()}</span>
          <span class="tag">${esc(cmpPayload[blindSideOf('one')].title ||
            cmpPayload[blindSideOf('one')].source)}</span>
        </div>
        <div class="row">
          <span class="tag">Version 2 was</span>
          <span class="sidebadge ${blindSideOf('two')}">${
            blindSideOf('two').toUpperCase()}</span>
          <span class="tag">${esc(cmpPayload[blindSideOf('two')].title ||
            cmpPayload[blindSideOf('two')].source)}</span>
        </div>
        <div class="v">You preferred ${esc(chosen||'')}${
          chosen==='Version 1'||chosen==='Version 2'
            ? ' \u2014 ' + esc(cmpPayload[blindSideOf(
                chosen==='Version 1'?'one':'two')].source) : ''}</div>
        ${blind.notes? '<div class="tag">Your notes: '+esc(blind.notes)+
          '</div>':''}
        <p class="tag">A preference is a preference. It is not an objective
          quality score, and nothing here converts it into one (\u00a7H.3).</p>
        <div class="row">
          <button class="act" id="blindrecord">Add this to the review
            record</button>
        </div>
      </div>` : '<p class="tag">State a preference to reveal which was which. '+
        'Write your notes first if you want them on the record.</p>'}`;
}

function blindWire(){
  if(!blind) return;
  const refresh = () => { blind.notes = ($('#blindnotes')||{}).value || '';
                          cmpRender(); };
  $('#blind1').onclick = () => { cmpSwitch(blindSideOf('one')); cmpRender(); };
  $('#blind2').onclick = () => { cmpSwitch(blindSideOf('two')); cmpRender(); };
  $('#blindswap').onclick = () => { cmpSwitch(null); cmpRender(); };
  $('#blindplay').onclick = () => {
    if(!cmp || !cmp.prepared){ status('prepare the comparison first', true);
                               return; }
    if(cmp.playing) cmpPause(); else cmpStart(cmp.offset);
    cmpRender();
  };
  $('#blindstop').onclick = () => { cmpStop(); cmpRender(); };
  $('#blindagain').onclick = () => {
    blind.notes = ($('#blindnotes')||{}).value || '';
    blind.passes += 1; cmpStart(0); cmpRender(); };
  $('#pick1').onclick = () => { blind.notes = ($('#blindnotes')||{}).value||'';
                                blind.choice = 'Version 1'; cmpRender(); };
  $('#pick2').onclick = () => { blind.notes = ($('#blindnotes')||{}).value||'';
                                blind.choice = 'Version 2'; cmpRender(); };
  $('#picknone').onclick = () => {
    blind.notes = ($('#blindnotes')||{}).value || '';
    blind.choice = 'no meaningful preference'; cmpRender(); };
  $('#pickmore').onclick = () => {
    blind.notes = ($('#blindnotes')||{}).value || '';
    blind.choice = 'another listening pass'; cmpRender(); };
  $('#blindnotes').onchange = refresh;
  $('#blindreveal').onclick = () => {
    if(!blind.choice){ status('state a preference first', true); return; }
    blind.notes = ($('#blindnotes')||{}).value || '';
    blind.revealed = true; cmpRender(); };
  $('#blindexit').onclick = blindEnd;
  const record = $('#blindrecord');
  if(record){
    record.onclick = () => {
      const side = blind.choice === 'Version 1' ? blindSideOf('one')
                 : blind.choice === 'Version 2' ? blindSideOf('two') : '';
      reviewEntries.push({
        kind: 'observation', bar: null, side: side,
        text: 'Blind listening over ' + (blind.passes + 1) + ' pass(es): ' +
          blind.choice + (blind.notes? ' \u2014 ' + blind.notes : '') +
          '. A preference, not a quality score.'});
      blindEnd();
      status('added to the review record');
    };
  }
}

// ------------------------------------------ WP G: notes and review records
// TWO DOCUMENTS, SHOWN APART. A composer's note explains an intention; the
// comparison reports what is in the music. §G.1 keeps them separate, so the
// notes panel never suppresses a finding and never adds one -- it says which
// findings a note accounts for, which described changes were not found, and
// which findings nobody described.
function cmpNotes(notes, side){
  if(!notes || !notes.present){
    return '<p class="tag">' + esc((notes && notes.note) || 'no revision '+
      'notes for this candidate.') + '</p>';
  }
  const fresh = notes.freshness || {};
  const rec = notes.reconciliation || {totals:{}};
  const stale = fresh.state === 'outdated' || fresh.identity_matches === false;
  return `
    <div class="finding${stale? ' ' : ''}">
      <div class="row">
        <span class="sidebadge ${side}">${side.toUpperCase()}</span>
        <span class="tag">revision ${esc(notes.revision_id||'')}</span>
        <span class="pill ${notes.status==='approved'?'ok':'muted'}">${
          esc(notes.status||'')}</span>
        ${notes.parent_revision? '<span class="tag">from '+
          esc(notes.parent_revision)+'</span>':''}
        <span class="pill ${fresh.state==='current'?'ok':
          fresh.state==='outdated'?'bad':'warn'}">${esc(fresh.state||'')}</span>
      </div>
      <div class="tag">${esc(fresh.because||'')}</div>
      ${fresh.identity_note? '<div class="bad">'+esc(fresh.identity_note)+
        '</div>':''}
      <table><tr><th>Bar</th><th>Channel</th><th>The composer says</th>
        <th>Intent</th><th>Found</th></tr>
        ${(rec.corroborated||[]).map(c=>`<tr>
          <td>${c.bar}</td><td>${esc(c.channel||'\u2014')}</td>
          <td>${esc(c.description||'')}</td><td>${esc(c.intent||'')}</td>
          <td class="ok">${c.detected.length} difference(s) here</td></tr>`
        ).join('')}
        ${(rec.undetected||[]).map(c=>`<tr>
          <td>${c.bar}</td><td>${esc(c.channel||'\u2014')}</td>
          <td>${esc(c.description||'')}</td><td>${esc(c.intent||'')}</td>
          <td class="warn">not found by the comparison</td></tr>`).join('')}
      </table>
      ${(rec.undetected||[]).length? '<p class="tag">A described change the '+
        'comparison did not find was either not implemented or is of a kind '+
        'this comparison does not detect. Neither is asserted here.</p>' : ''}
      ${(rec.unexplained||[]).length? '<p class="tag">'+
        rec.unexplained.length+' detected difference(s) are not described in '+
        'these notes. That is often one edit heard in several bars.</p>' : ''}
      <p class="tag">${esc(rec.note||'')}</p>
    </div>`;
}

// --- the Executive's own record ---------------------------------------
// §G.2. A judgement, recorded for return to the composer. Nothing reads it
// back and acts on it: the application never combines preferred passages and
// never generates a consolidated arrangement.
let reviewEntries = [];

function cmpReviewPanel(){
  const c = cmpPayload;
  if(!c) return '';
  return `
    <h3>Executive review record</h3>
    <div class="row">
      <span class="tag">decision</span>
      <select id="revdecision">
        <option value="undecided">undecided</option>
        <option value="prefer_a">prefer A</option>
        <option value="prefer_b">prefer B</option>
        <option value="no_preference">no meaningful preference</option>
        <option value="needs_another_pass">another listening pass</option>
        <option value="accept">accept</option>
        <option value="reject">reject</option>
      </select>
      <span class="tag">about</span>
      <select id="revside">
        <option value="">neither in particular</option>
        <option value="a">A \u2014 ${esc(c.a.title||c.a.source)}</option>
        <option value="b">B \u2014 ${esc(c.b.title||c.b.source)}</option>
      </select>
    </div>
    <div class="row">
      <select id="revkind">
        <option value="observation">observation</option>
        <option value="preferred_passage">preferred passage</option>
        <option value="requested_refinement">requested refinement</option>
        <option value="undecided">undecided finding</option>
      </select>
      <input id="revbar" type="number" min="1" placeholder="bar"
             style="width:72px">
      <input id="revtext" placeholder="what you heard, in your own words"
             style="flex:1;min-width:220px">
      <button class="act" id="revadd">Add</button>
    </div>
    <div id="revlist"></div>
    <div class="row">
      <button class="act" id="revexport">Export review record (JSON)</button>
      <button class="act" id="revexporttext">Export as text</button>
      <button class="act" id="revclear">Clear</button>
      <span class="tag">the record is yours to return to the Music
        Composition Agent; nothing here acts on it</span>
    </div>`;
}

function cmpReviewList(){
  const host = $('#revlist');
  if(!host) return;
  host.innerHTML = reviewEntries.length
    ? '<table><tr><th>Kind</th><th>Where</th><th>Side</th><th>Note</th>'+
      '<th></th></tr>' + reviewEntries.map((e,i)=>`<tr>
        <td>${esc(e.kind)}</td><td>${e.bar? 'bar '+e.bar : '\u2014'}</td>
        <td>${e.side? '<span class="sidebadge '+e.side+'">'+
          e.side.toUpperCase()+'</span>' : '\u2014'}</td>
        <td>${esc(e.text)}</td>
        <td><button class="act" data-revdel="${i}">remove</button></td>
      </tr>`).join('') + '</table>'
    : '<p class="tag">nothing recorded yet.</p>';
  host.querySelectorAll('button[data-revdel]').forEach(b=>{
    b.onclick = () => { reviewEntries.splice(+b.dataset.revdel, 1);
                        cmpReviewList(); };
  });
}

function cmpReviewRecord(){
  const c = cmpPayload;
  const decision = ($('#revdecision')||{}).value || 'undecided';
  const side = ($('#revside')||{}).value || '';
  const pick = side === 'a' ? c.a.source : side === 'b' ? c.b.source : null;
  return {
    schema_version: 1,
    kind: 'executive_review_record',
    group_id: (c.a.group_id || c.a.asset_id || 'group'),
    recorded: new Date().toISOString().slice(0,10),
    reviewer: 'Executive',
    decision: decision,
    preferred_revision: pick,
    revisions: [
      {label: 'A', source: c.a.source, asset_id: c.a.asset_id,
       title: c.a.title},
      {label: 'B', source: c.b.source, asset_id: c.b.asset_id,
       title: c.b.title}],
    alignment: c.alignment,
    differences_at_review: (c.differences||[]).filter(d=>d.audible).length,
    entries: reviewEntries.slice(),
    preferred_passages: reviewEntries.filter(e=>
      e.kind === 'preferred_passage'),
    observations: reviewEntries.filter(e=>e.kind === 'observation'),
    requested_refinements: reviewEntries.filter(e=>
      e.kind === 'requested_refinement'),
    undecided: reviewEntries.filter(e=>e.kind === 'undecided'),
    note: 'An artistic judgement, recorded for return to the Music ' +
      'Composition Agent. It is NOT an objective quality score, and nothing ' +
      'in this toolkit combines preferred passages or generates a ' +
      'consolidated arrangement from it.',
  };
}

function cmpReviewText(record){
  const lines = ['EXECUTIVE REVIEW RECORD', '='.repeat(40),
    'Group:    ' + record.group_id, 'Recorded: ' + record.recorded,
    'Decision: ' + record.decision,
    'Preferred revision: ' + (record.preferred_revision || 'none stated'),
    '', 'CANDIDATES'];
  record.revisions.forEach(r=>lines.push('  ' + r.label + '  ' + r.source +
    '  (' + (r.asset_id||'') + ')'));
  lines.push('', 'ALIGNMENT  ' + record.alignment.mode + ' ' +
    (record.alignment.shift_bars>0?'+':'') + record.alignment.shift_bars +
    ' bar(s), confidence ' + record.alignment.confidence);
  lines.push('DIFFERENCES AT REVIEW  ' + record.differences_at_review, '');
  [['PREFERRED PASSAGES','preferred_passages'],
   ['OBSERVATIONS','observations'],
   ['REQUESTED REFINEMENTS','requested_refinements'],
   ['UNDECIDED','undecided']].forEach(pair=>{
    const items = record[pair[1]] || [];
    if(!items.length) return;
    lines.push(pair[0], '-'.repeat(40));
    items.forEach(e=>lines.push('  ' + (e.bar? 'bar '+e.bar : '      ') +
      '  ' + (e.side? '['+e.side.toUpperCase()+'] ' : '') + e.text));
    lines.push('');
  });
  lines.push(record.note);
  return lines.join(String.fromCharCode(10));
}

function cmpWireReview(){
  const add = $('#revadd');
  if(!add) return;
  add.onclick = () => {
    const text = ($('#revtext').value || '').trim();
    if(!text){ status('write what you heard first', true); return; }
    reviewEntries.push({kind: $('#revkind').value,
                        bar: +$('#revbar').value || null,
                        side: ($('#revside')||{}).value || '',
                        text: text});
    $('#revtext').value = '';
    cmpReviewList();
  };
  $('#revclear').onclick = () => { reviewEntries = []; cmpReviewList(); };
  $('#revexport').onclick = () => {
    const record = cmpReviewRecord();
    downloadText((record.group_id || 'review') + '_review.json',
                 JSON.stringify(record, null, 2));
  };
  $('#revexporttext').onclick = () => {
    const record = cmpReviewRecord();
    downloadText((record.group_id || 'review') + '_review.txt',
                 cmpReviewText(record));
  };
  cmpReviewList();
}

// ------------------------------------------- WP F: focused audition
// A SEQUENCE OF REGIONS, PLAYED IN TURN. Each step names a side and a pair of
// frames inside a render that already exists. Nothing is re-rendered, nothing
// is stitched: §F.4 forbids reconstructing a musical state by starting the
// compiler at the chosen measure, so an audition is a region of a render that
// began at frame zero and carries whatever state real playback produced.
//
// The sequence carries a TOKEN. A step belonging to a cancelled sequence --
// because Stop was pressed, or another audition started -- does nothing when
// its timer fires, which is how the "stale scheduled audio" of §B.1 is
// prevented in the one place where this interface schedules anything.
let cmpSeqToken = 0;

function cmpAuditionSteps(plan, repeat){
  const atBar = k => k !== 'loop seam' &&
    k !== 'transition into the loop' &&
    k !== 'transition out of the introduction';
  const a = {side:'a', from: plan.a.start_seconds, to: plan.a.end_seconds,
             label: 'A ' + plan.a.kind +
               ((plan.a.bar && atBar(plan.a.kind))? ' bar '+plan.a.bar : '')};
  const b = {side:'b', from: plan.b.start_seconds, to: plan.b.end_seconds,
             label: 'B ' + plan.b.kind +
               ((plan.b.bar && atBar(plan.b.kind))? ' bar '+plan.b.bar : '')};
  if(repeat === 'ab') return [a, b];
  if(repeat === 'aba') return [a, b, a];
  if(repeat === 'a') return [a];
  if(repeat === 'b') return [b];
  return [a, b];                     // the default pass
}

function cmpAudition(plan, repeat, gapSeconds, loopForever){
  if(!cmp || !cmp.prepared){ status('prepare the comparison first', true);
                             return; }
  const steps = cmpAuditionSteps(plan, repeat);
  const token = ++cmpSeqToken;
  cmp.sequence = {token: token, steps: steps, index: -1,
                  gap: (gapSeconds==null? 0.4 : gapSeconds),
                  loop: !!loopForever, plan: plan, repeat: repeat};
  cmpSeqAdvance(token);
}

function cmpSeqAdvance(token){
  if(!cmp || !cmp.sequence || cmp.sequence.token !== token) return;
  const seq = cmp.sequence;
  seq.index += 1;
  if(seq.index >= seq.steps.length){
    if(seq.loop){ seq.index = 0; }
    else {
      cmp.limit = null;
      cmpPause();
      status('audition complete');
      cmpPaint();
      return;
    }
  }
  const step = seq.steps[seq.index];
  cmpSwitch(step.side, 'immediate');
  cmp.limit = {to: step.to, token: token};
  cmpStart(step.from);
  status('auditioning ' + step.label + ' \u2014 ' + step.from.toFixed(2) +
         's to ' + step.to.toFixed(2) + 's');
  cmpPaint();
}

// Called from the animation frame: the position is checked against the
// region's end on the audio clock, not by a timer running beside it.
function cmpCheckLimit(){
  if(!cmp || !cmp.limit || !cmp.sequence) return;
  if(cmp.limit.token !== cmp.sequence.token) return;
  if(cmpPosition() < cmp.limit.to) return;
  const token = cmp.sequence.token;
  const gap = cmp.sequence.gap;
  cmp.limit = null;
  cmpPause();
  window.setTimeout(function(){ cmpSeqAdvance(token); },
                    Math.max(0, gap * 1000));
}

function cmpCancelSequence(){
  cmpSeqToken += 1;
  if(cmp){ cmp.sequence = null; cmp.limit = null; }
}

// --- channel comparison ------------------------------------------------
// §F.3: the same mute or solo configuration applies to BOTH revisions. It is
// applied by RE-RENDERING through the qualified backend, not by muting a
// channel in the browser -- an isolated channel has to come from the emulator
// or it is not the isolation the toolkit qualified. §I.3's warning applies
// here too: isolated channels do not sum to the mix.
async function cmpSetChannels(channel, solo){
  if(solo){ soloed = (soloed === channel) ? null : channel; }
  else {
    if(muted.has(channel)) muted.delete(channel); else muted.add(channel);
  }
  const host = $('#cmptransport');
  if(host) host.innerHTML = '<p class="tag">re-rendering both candidates '+
    'with the same channel selection\u2026</p>';
  cmpCancelSequence();
  if(cmpPayload){ await cmpPrepareAndPaint(); }
}

async function cmpAuditionFromUi(){
  if(!cmpPayload){ status('load a comparison first', true); return; }
  const kind = $('#audkind').value;
  const bar = +$('#audbar').value || 1;
  const to = +$('#audto').value || '';
  const repeat = $('#audrepeat').value;
  const gap = +$('#audgap').value;
  const host = $('#audnote');
  host.innerHTML = '<p class="tag">working out the region\u2026</p>';
  let plan;
  try{
    plan = await api('/api/audition-plan?a='+
      encodeURIComponent(cmpPayload.a.source)+'&b='+
      encodeURIComponent(cmpPayload.b.source)+
      '&kind='+encodeURIComponent(kind)+'&bar='+bar+
      (to? '&to_bar='+to : '')+
      '&preroll='+(+$('#audpre').value)+
      '&postroll='+(+$('#audpost').value)+
      '&mode='+encodeURIComponent($('#cmpmode').value)+'&loops='+
      (($('#cmploops') && $('#cmploops').value) || 2));
  }catch(e){
    host.innerHTML = '<p class="bad">'+esc(e.message)+'</p>';
    return;
  }
  cmpPayload.channel_roles = plan.channel_roles;
  const needed = Math.max(plan.a.loops_required, plan.b.loops_required);
  const have = +(($('#cmploops') && $('#cmploops').value) || 2);
  if(needed > have){
    host.innerHTML = '<p class="bad">this audition needs a render of '+
      needed+' loop(s) and the prepared pair has '+have+'. Raise "loops" and '+
      'load the comparison again.</p>';
    return;
  }
  host.innerHTML = `
    <div class="finding">
      <div class="row">
        <span class="sidebadge a">A</span>
        <span class="tag">bar ${plan.a.bar==null?'\u2014':plan.a.bar} \u00b7
          frames ${plan.a.start_frame}\u2013${plan.a.end_frame} \u00b7
          ${plan.a.start_seconds}s\u2013${plan.a.end_seconds}s${
          plan.a.crosses_the_seam? ' \u00b7 crosses the loop seam':''}</span>
        <span class="sidebadge b">B</span>
        <span class="tag">bar ${plan.b.bar==null?'\u2014':plan.b.bar} \u00b7
          frames ${plan.b.start_frame}\u2013${plan.b.end_frame} \u00b7
          ${plan.b.start_seconds}s\u2013${plan.b.end_seconds}s${
          plan.b.crosses_the_seam? ' \u00b7 crosses the loop seam':''}</span>
      </div>
      ${plan.a.evidence.map(e=>'<div class="tag">\u2013 '+esc(e)+
        '</div>').join('')}
      <div class="tag">${esc(plan.note)}</div>
    </div>`;
  cmpAudition(plan, repeat, gap, $('#audloop').checked);
}

// ------------------------------------------- WP D: the harmonic bar grid
// A cell says what is in the bar and ON WHOSE AUTHORITY. Section D.2 forbids
// inventing a chord to fill the grid, so an empty cell is a real answer and
// looks like one. A/B identity is carried by a letter and a border style as
// well as by colour, because section 6 requires it to survive colour-blind
// reading.
function cmpGrid(grid, side){
  if(!grid) return '';
  const groups = [];
  let current = null;
  grid.cells.forEach(cell=>{
    const key = cell.membership + '|' + (cell.section || '');
    if(!current || current.key !== key){
      current = {key: key, membership: cell.membership,
                 section: cell.section, cells: []};
      groups.push(current);
    }
    current.cells.push(cell);
  });
  return groups.map(group=>`
    <div class="gridgroup">
      <div class="k">${group.membership === 'introduction'
        ? 'INTRODUCTION' : 'REPEATING BODY'}${group.section
        ? ' \u00b7 section ' + esc(group.section) : ''}</div>
      <div class="bargrid">${group.cells.map(cell=>`
        <button class="barcell${cell.difference? ' diff':''}${
          cell.difference_audible? ' diffaudible':''}"
          data-side="${side}" data-bar="${cell.bar}"
          title="${esc(cmpCellTitle(cell))}">
          <span class="bn">${cell.bar < 10 ? '0' : ''}${cell.bar}${
            cell.difference? ' \u25c6' : ''}</span>
          <span class="bc auth-${cell.authority}">${
            cell.chord ? esc(cell.chord) : '\u2014'}</span>
        </button>`).join('')}</div>
    </div>`).join('');
}

function cmpCellTitle(cell){
  const lines = ['bar ' + cell.bar + ', ' + cell.membership];
  lines.push(cell.chord ? ('chord ' + cell.chord + ' (' + cell.authority + ')')
                        : 'no chord reading: ' + cell.authority);
  if(cell.sounding.length) lines.push('sounding ' + cell.sounding.join(' '));
  if(cell.alternatives.length)
    lines.push('also reads as ' + cell.alternatives.join(', '));
  if(cell.section) lines.push('section ' + cell.section);
  if(cell.paired_bar) lines.push('paired with bar ' + cell.paired_bar);
  if(cell.difference)
    lines.push(cell.difference_count + ' difference(s): ' +
               cell.difference_categories.join(', ') +
               (cell.difference_channels.length
                ? ' on ' + cell.difference_channels.join(', ') : ''));
  return lines.join(String.fromCharCode(10));
}

function cmpDiffTable(payload){
  const rows = (payload.differences||[]).filter(d=>d.audible);
  if(!rows.length) return '<p class="ok">No audible musical differences at ' +
    'this alignment.</p>';
  return '<table><tr><th>Location</th><th>Channel</th><th>Category</th>' +
    '<th>A</th><th>B</th><th></th></tr>' + rows.map((d,i)=>`
      <tr class="diffrow" data-diff="${i}">
        <td>${esc(d.where)}</td>
        <td>${esc(d.channel||'\u2014')}</td>
        <td>${esc(d.category)}</td>
        <td>${esc(d.left)}</td>
        <td>${esc(d.right)}</td>
        <td><button class="act" data-go="${i}">Go</button></td>
      </tr>`).join('') + '</table>';
}

function cmpEdits(payload){
  const edits = payload.source_modifications || [];
  const shared = edits.filter(e=>e.heard_in_bars > 1);
  if(!shared.length) return '';
  return '<h3>One edit, several bars</h3>' + shared.map(e=>
    '<div class="tag">' + esc(e.side.toUpperCase()) + ' line ' + e.line +
    ' in pattern ' + esc(e.pattern) + ' \u2014 heard in bars ' +
    e.occurrences.join(', ') + ' (' + esc(e.categories.join(', ')) + ')' +
    '</div>').join('') +
    '<p class="tag">A pattern is played more than once, so one source edit ' +
    'is heard in every bar that plays it. These are listed together so a ' +
    'count of differences is not mistaken for a count of decisions.</p>';
}

// ======================================================================
// HMP-5.6 WP B: the comparison transport
//
// TWO REVISIONS, ONE CLOCK. The requirement that decides the architecture is
// B.1's list of what must not happen: cumulative drift, simultaneous
// unintended playback, stale scheduled audio, repeated initialization,
// unbounded memory, audio alive after Stop, desynchronisation after seeking.
// Two <audio> elements cannot satisfy the first of those -- each carries its
// own clock, and two clocks that start together end apart.
//
// So both candidates are DECODED ONCE into AudioBuffers and played through
// one AudioContext. Both sources are started with the same `when`, from the
// same offset, on the same clock: A and B cannot drift relative to each other
// because there is nothing for them to drift against. Switching is a gain
// change, not a transport change -- the music never stops, and the position
// is identical across a switch by construction rather than by estimate.
//
// THE AUDIO IS NOT SYNTHESISED HERE. Each buffer is a WAV rendered by the
// qualified emulator backend from compiled production data (section 2.5); the
// browser decodes it and nothing more.
const SWITCH_RAMP = 0.012;     // seconds. See the note in the interface: this
                               // ramp exists to stop a click at the crossover
                               // and is NEVER part of an exported render.
let cmp = null;

function cmpReset(){
  if(cmp && cmp.raf) cancelAnimationFrame(cmp.raf);
  if(cmp && cmp.sources){
    Object.keys(cmp.sources).forEach(k=>{
      const node = cmp.sources[k];
      if(node){ try{ node.onended=null; node.stop(); }catch(e){}
                try{ node.disconnect(); }catch(e){} }
    });
  }
  if(cmp && cmp.ctx){ try{ cmp.ctx.close(); }catch(e){} }
  cmp = null;
}

function cmpState(){
  return cmp || {prepared:false, playing:false, active:'a'};
}

// A READ-ONLY SNAPSHOT, ON PURPOSE. The page's state lives in `let` bindings,
// which a Marionette sandbox cannot see -- so a Firefox control could read
// nothing about playback and would be reduced to asserting that a button
// exists, which is exactly the kind of evidence HMP-5.5-R2 established is
// worthless. This exposes state and nothing else: there is no way to start,
// stop or switch anything through it, so a control still has to press the
// real controls to make anything happen.
window.nmtCompare = function(){
  // Blind mode is independent of the transport: a listener can enter it
  // before preparing playback, and a control has to be able to see that.
  const blindState = blind
    ? {enabled: true, revealed: blind.revealed, choice: blind.choice,
       passes: blind.passes, labels: ['Version 1', 'Version 2']}
    : {enabled: false};
  if(!cmp) return {prepared:false, blind: blindState};
  return {
    prepared: cmp.prepared, playing: cmp.playing, active: cmp.active,
    loop: cmp.loop, offset: cmp.offset, position: cmpPosition(),
    switchMode: cmp.switchMode,
    loopStart: cmpLoopStart(), loopEnd: cmpLoopEnd(),
    contextTime: cmp.ctx ? cmp.ctx.currentTime : null,
    contextState: cmp.ctx ? cmp.ctx.state : null,
    liveSources: ['a','b'].filter(function(k){
      return !!(cmp.sources && cmp.sources[k]); }).length,
    // Guarded at every field: the snapshot may be read at any instant,
    // including while the pair is still decoding, and a diagnostic hook that
    // throws is worse than none.
    gains: (cmp.gains && cmp.gains.a && cmp.gains.b)
           ? {a: cmp.gains.a.gain.value, b: cmp.gains.b.gain.value} : null,
    durations: {a: (cmp.buffers && cmp.buffers.a) ? cmp.buffers.a.duration
                                                  : null,
                b: (cmp.buffers && cmp.buffers.b) ? cmp.buffers.b.duration
                                                  : null},
    measured: cmp.measured,
    bar: cmp.payload ? cmpBarAt(cmpPosition(), cmp.active) : null,
    revisions: cmp.payload ? {a: cmp.payload.a.source,
                              b: cmp.payload.b.source} : null,
    blind: blind ? {enabled: true, revealed: blind.revealed,
                    choice: blind.choice, passes: blind.passes,
                    labels: ['Version 1', 'Version 2']}
                 : {enabled: false},
    limit: cmp.limit ? cmp.limit.to : null,
    sequence: cmp.sequence ? {
      repeat: cmp.sequence.repeat, index: cmp.sequence.index,
      steps: cmp.sequence.steps.length, gap: cmp.sequence.gap,
      step: (cmp.sequence.steps[cmp.sequence.index] || {}).label || null,
      side: (cmp.sequence.steps[cmp.sequence.index] || {}).side || null,
      from: (cmp.sequence.steps[cmp.sequence.index] || {}).from,
      to: (cmp.sequence.steps[cmp.sequence.index] || {}).to,
    } : null,
    channels: {muted: Array.from(muted), soloed: soloed},
  };
};

// --- preparing -------------------------------------------------------
async function cmpPrepare(payload){
  cmpReset();
  const t0 = performance.now();
  const ctx = new (window.AudioContext || window.webkitAudioContext)();
  const state = {
    ctx: ctx, payload: payload, buffers: {}, sources: {}, gains: {},
    active: 'a', playing: false, loop: false, offset: 0, startedAt: 0,
    raf: 0, prepared: false, switchMode: 'immediate', pending: null,
    measured: {}, blind: null, muteSet: new Set(muted), solo: soloed,
  };
  cmp = state;
  const fetchOne = async (side) => {
    const url = payload.audio[side] + '&mute=' + muteList().join(',') +
      '&loops=' + (($('#cmploops') && $('#cmploops').value) || 2);
    const started = performance.now();
    const reply = await fetch(url, {cache:'force-cache'});
    if(!reply.ok) throw new Error('could not render revision ' +
      side.toUpperCase() + ' (HTTP ' + reply.status + ')');
    const bytes = await reply.arrayBuffer();
    const decoded = await ctx.decodeAudioData(bytes);
    state.buffers[side] = decoded;
    state.measured['render_' + side + '_ms'] =
      Math.round(performance.now() - started);
    state.measured['seconds_' + side] = Math.round(decoded.duration*1000)/1000;
    return decoded;
  };
  await Promise.all([fetchOne('a'), fetchOne('b')]);
  ['a','b'].forEach(side=>{
    const gain = ctx.createGain();
    gain.gain.value = (side === state.active) ? 1 : 0;
    gain.connect(ctx.destination);
    state.gains[side] = gain;
  });
  state.prepared = true;
  state.measured.prepare_ms = Math.round(performance.now() - t0);
  return state;
}

// --- the shared clock -------------------------------------------------
function cmpPosition(){
  if(!cmp || !cmp.prepared) return 0;
  if(!cmp.playing) return cmp.offset;
  const raw = cmp.offset + (cmp.ctx.currentTime - cmp.startedAt);
  const span = cmpLoopEnd() - cmpLoopStart();
  if(cmp.loop && span > 0 && raw >= cmpLoopEnd()){
    return cmpLoopStart() + ((raw - cmpLoopStart()) % span);
  }
  return raw;
}

function cmpTimeline(side){
  const which = side || (cmp ? cmp.active : 'a');
  return (cmp && cmp.payload) ? cmp.payload[which] : null;
}

function cmpLoopStart(){
  const meta = cmpTimeline();
  if(!meta) return 0;
  const grid = cmp.payload['grid_' + cmp.active];
  const bar = grid ? grid.loop_bar : 1;
  const cell = grid && grid.cells[bar-1];
  return cell ? cell.first_frame / NTSC_FPS : 0;
}

function cmpLoopEnd(){
  const meta = cmpTimeline();
  return meta ? meta.length_frames / NTSC_FPS : 0;
}

// --- transport --------------------------------------------------------
function cmpStart(offset){
  if(!cmp || !cmp.prepared) return;
  const t0 = performance.now();
  cmpStopSources();
  const ctx = cmp.ctx;
  if(ctx.state === 'suspended') ctx.resume();
  const when = ctx.currentTime + 0.05;        // one scheduling margin, shared
  cmp.offset = Math.max(0, Math.min(offset==null? cmp.offset : offset,
                                    cmpLoopEnd() - 0.05));
  ['a','b'].forEach(side=>{
    const source = ctx.createBufferSource();
    source.buffer = cmp.buffers[side];
    if(cmp.loop){
      source.loop = true;
      source.loopStart = cmpLoopStart();
      source.loopEnd = cmpLoopEnd();
    }
    source.connect(cmp.gains[side]);
    // THE SAME `when`, THE SAME OFFSET, FOR BOTH. This line is the whole
    // synchronisation guarantee.
    source.start(when, cmp.offset);
    source.onended = () => { if(cmp && cmp.sources[side] === source &&
                                !cmp.loop) cmpEnded(); };
    cmp.sources[side] = source;
  });
  cmp.startedAt = when;
  cmp.playing = true;
  cmp.measured.start_ms = Math.round(performance.now() - t0);
  cmpTick();
  cmpPaint();
}

function cmpStopSources(){
  if(!cmp) return;
  ['a','b'].forEach(side=>{
    const node = cmp.sources[side];
    if(node){
      try{ node.onended = null; node.stop(); }catch(e){}
      try{ node.disconnect(); }catch(e){}
    }
    cmp.sources[side] = null;
  });
}

function cmpEnded(){
  if(!cmp) return;
  cmp.playing = false;
  cmp.offset = 0;
  cmpStopSources();
  if(cmp.raf){ cancelAnimationFrame(cmp.raf); cmp.raf = 0; }
  cmpPaint();
}

function cmpPause(){
  if(!cmp || !cmp.playing) return;
  cmp.offset = cmpPosition();
  cmp.playing = false;
  cmpStopSources();
  if(cmp.raf){ cancelAnimationFrame(cmp.raf); cmp.raf = 0; }
  cmpPaint();
}

function cmpStop(){
  if(!cmp) return;
  cmpCancelSequence();
  cmp.playing = false;
  cmp.offset = 0;
  cmpStopSources();
  if(cmp.raf){ cancelAnimationFrame(cmp.raf); cmp.raf = 0; }
  cmpPaint();
}

function cmpSeek(seconds){
  if(!cmp) return;
  const was = cmp.playing;
  cmp.offset = Math.max(0, seconds);
  if(was) cmpStart(cmp.offset); else { cmpStopSources(); cmpPaint(); }
}

// --- switching ---------------------------------------------------------
function cmpSwitch(side, mode){
  if(!cmp || !cmp.prepared) return;
  const t0 = performance.now();
  const target = side || (cmp.active === 'a' ? 'b' : 'a');
  const when = cmpSwitchTime(mode || cmp.switchMode);
  ['a','b'].forEach(which=>{
    const gain = cmp.gains[which].gain;
    const value = (which === target) ? 1 : 0;
    gain.cancelScheduledValues(when);
    gain.setValueAtTime(gain.value, when);
    gain.linearRampToValueAtTime(value, when + SWITCH_RAMP);
  });
  cmp.active = target;
  cmp.measured.switch_ms = Math.round((performance.now() - t0) * 100) / 100;
  cmp.measured.switch_scheduled_in_ms =
    Math.round((when - cmp.ctx.currentTime) * 1000);
  cmpPaint();
  return cmp.measured.switch_ms;
}

function cmpSwitchTime(mode){
  const now = cmp.ctx.currentTime;
  if(!cmp.playing || mode === 'immediate') return now;
  const meta = cmpTimeline();
  const bpm = (meta && meta.tempo_bpm) || 120;
  const beat = 60 / bpm;
  const sig = ((meta && meta.time_signature) || '4/4').split('/');
  const beatsPerBar = Math.max(1, parseInt(sig[0], 10) || 4);
  const position = cmpPosition();
  const unit = (mode === 'measure') ? beat * beatsPerBar : beat;
  const next = Math.ceil((position + 0.001) / unit) * unit;
  return now + Math.max(0, next - position);
}

// --- the cursor, over the grid ------------------------------------------
function cmpTick(){
  if(!cmp) return;
  if(cmp.raf) cancelAnimationFrame(cmp.raf);
  const step = () => {
    if(!cmp || !cmp.playing){ if(cmp) cmp.raf = 0; return; }
    cmpPaintPosition();
    cmpCheckLimit();
    cmp.raf = requestAnimationFrame(step);
  };
  cmp.raf = requestAnimationFrame(step);
}

window.nmtSwitchBoundary = function(mode){
  if(!cmp || !cmp.prepared) return null;
  var when = cmpSwitchTime(mode || cmp.switchMode);
  return {in_seconds: when - cmp.ctx.currentTime,
          lands_at: cmpPosition() + (when - cmp.ctx.currentTime)};
};

function cmpBarAt(seconds, side){
  const grid = cmp && cmp.payload['grid_' + (side || cmp.active)];
  if(!grid) return null;
  const frame = seconds * NTSC_FPS;
  let found = null;
  for(const cell of grid.cells){
    if(cell.first_frame <= frame) found = cell.bar; else break;
  }
  return found;
}

// --------------------------------------------- the comparison, assembled
let cmpPayload = null, cmpSelection = null, cmpDiffIndex = -1;

async function cmpLoad(){
  const a = $('#revA').value, b = $('#revB').value;
  const mode = $('#cmpmode').value;
  const host = $('#cmpbody');
  if(a === b){
    host.innerHTML = '<p class="bad">A and B are the same composition. ' +
      'Choose two to compare.</p>';
    return;
  }
  cmpReset();
  compareWith = b;
  host.innerHTML = '<p class="muted">aligning, comparing and analysing\u2026'+
    '</p>';
  let payload;
  try{
    payload = await api('/api/compare-revisions?a='+encodeURIComponent(a)+
      '&b='+encodeURIComponent(b)+'&mode='+encodeURIComponent(mode));
  }catch(e){
    host.innerHTML = '<p class="bad">'+esc(e.message)+'</p>';
    return;
  }
  cmpPayload = payload;
  cmpDiffIndex = -1;
  cmpRender();
  host.querySelector('#cmpprepare').onclick = () => cmpPrepareAndPaint();
}

function cmpRender(){
  const c = cmpPayload;
  const al = c.alignment;
  const audible = (c.differences||[]).filter(d=>d.audible).length;
  if(blind){
    // Nothing that names, describes, qualifies or measures a candidate is
    // rendered while blind mode is on -- not the grids, not the differences,
    // not the notes, not the titles, and not the transport's own labels.
    $('#cmpbody').innerHTML = blindPanel();
    blindWire();
    return;
  }
  $('#cmpbody').innerHTML = `
    <div class="cards">
      <div class="card"><div class="k">Alignment</div>
        <div class="v">${esc(al.mode)}${al.shift_bars? ' ' +
          (al.shift_bars>0?'+':'') + al.shift_bars + ' bar(s)':''}</div>
        <div class="tag">confidence ${esc(al.confidence)}</div></div>
      <div class="card"><div class="k">Bars paired</div>
        <div class="v">${al.identical_bars} identical of ${
          al.pairs.length}</div>
        <div class="tag">${al.only_in_a.length} only in A \u00b7 ${
          al.only_in_b.length} only in B</div></div>
      <div class="card"><div class="k">Musical differences</div>
        <div class="v">${audible}</div>
        <div class="tag">${c.totals.differences} including
          non-audible</div></div>
      <div class="card"><div class="k">Source edits</div>
        <div class="v">${(c.source_modifications||[]).length}</div>
        <div class="tag">one edit can be heard in several bars</div></div>
    </div>
    ${al.evidence.map(e=>'<div class="tag">\u2013 '+esc(e)+'</div>').join('')}
    <div class="row" style="margin-top:10px">
      <button class="act" id="cmpprepare">Prepare comparison playback</button>
      <span class="tag" id="cmpnote">both candidates are rendered by the
        qualified emulator backend and decoded once</span>
    </div>
    <div id="cmptransport"></div>
    <div id="audnote"></div>
    <h3><span class="sidebadge a">A</span> ${esc(c.a.label||'A')} \u2014 ${
      esc(c.a.title||c.a.source)}</h3>
    <div class="sideA" id="gridA">${cmpGrid(c.grid_a,'a')}</div>
    <h3><span class="sidebadge b">B</span> ${esc(c.b.label||'B')} \u2014 ${
      esc(c.b.title||c.b.source)}</h3>
    <div class="sideB" id="gridB">${cmpGrid(c.grid_b,'b')}</div>
    <p class="tag">${esc(c.grid_a.note)} Coverage: A ${
      c.grid_a.coverage.classified||0} of ${c.grid_a.coverage.units||0}
      harmonic unit(s), B ${c.grid_b.coverage.classified||0} of ${
      c.grid_b.coverage.units||0}.</p>
    <h3>Musical differences</h3>
    ${cmpDiffTable(c)}
    ${cmpEdits(c)}
    <h3>Composer revision notes</h3>
    ${cmpNotes(c.notes_a, 'a')}
    ${cmpNotes(c.notes_b, 'b')}
    ${cmpReviewPanel()}
    <p class="tag">${esc(c.note)}</p>
    <p class="tag">${esc(c.preservation)}</p>`;
  cmpWireGrid();
  cmpWireReview();
}

function cmpWireGrid(){
  document.querySelectorAll('.barcell').forEach(button=>{
    button.onclick = () => cmpSelectBar(button.dataset.side,
                                        +button.dataset.bar);
  });
  document.querySelectorAll('button[data-go]').forEach(button=>{
    button.onclick = () => cmpGoToDifference(+button.dataset.go);
  });
}

function cmpSelectBar(side, bar){
  cmpSelection = {side: side, bar: bar};
  document.querySelectorAll('.barcell').forEach(b=>b.classList.toggle('on',
    b.dataset.side === side && +b.dataset.bar === bar));
  const grid = cmpPayload['grid_' + side];
  const cell = grid.cells[bar-1];
  if(cell && cmp && cmp.prepared){
    cmpSwitch(side, 'immediate');
    cmpSeek(cell.first_frame / NTSC_FPS);
    if(!cmp.playing) cmpStart(cell.first_frame / NTSC_FPS);
  }
  status('bar ' + bar + ' of ' + side.toUpperCase() +
         (cell && cell.chord ? ' \u00b7 ' + cell.chord + ' (' +
          cell.authority + ')' : ' \u00b7 no chord reading'));
}

function cmpGoToDifference(index){
  const rows = (cmpPayload.differences||[]).filter(d=>d.audible);
  if(!rows.length) return;
  cmpDiffIndex = (index + rows.length) % rows.length;
  const difference = rows[cmpDiffIndex];
  document.querySelectorAll('.diffrow').forEach(r=>r.classList.toggle('on',
    +r.dataset.diff === cmpDiffIndex));
  const side = difference.bar_a != null ? 'a' : 'b';
  const bar = difference.bar_a != null ? difference.bar_a : difference.bar_b;
  if(bar != null) cmpSelectBar(side, bar);
}

function cmpNextDifference(step){
  const rows = (cmpPayload && cmpPayload.differences || []).filter(
    d=>d.audible);
  if(!rows.length) return;
  cmpGoToDifference(cmpDiffIndex + (step||1));
}

async function cmpPrepareAndPaint(){
  const host = $('#cmptransport');
  host.innerHTML = '<p class="tag">rendering both candidates and decoding '+
    'them\u2026 this happens once per pair</p>';
  try{
    await cmpPrepare(cmpPayload);
  }catch(e){
    host.innerHTML = '<p class="bad">'+esc(e.message)+'</p>';
    return;
  }
  cmpPaint();
}

// --- the transport, drawn -------------------------------------------
function cmpPaint(){
  const host = $('#cmptransport');
  if(!host) return;
  if(!cmp || !cmp.prepared){ return; }
  const m = cmp.measured;
  host.innerHTML = `
    <div class="row">
      <button class="act" id="cmpplay">${cmp.playing? '\u23f8 Pause'
        : '\u25b6 Play'}</button>
      <button class="act" id="cmpstop">\u25a0 Stop</button>
      <button class="act" id="cmprestart">\u21ba Restart</button>
      <span class="tag">|</span>
      <button class="act${cmp.active==='a'?' on':''}" id="cmpA">
        <span class="sidebadge a">A</span></button>
      <button class="act${cmp.active==='b'?' on':''}" id="cmpB">
        <span class="sidebadge b">B</span></button>
      <button class="act" id="cmpswap">\u21c4 Switch</button>
      <span class="tag">at</span>
      <select id="cmpwhen">
        <option value="immediate">immediately</option>
        <option value="beat">the next beat</option>
        <option value="measure">the next measure</option>
      </select>
      <label class="tag"><input type="checkbox" id="cmploop"${
        cmp.loop?' checked':''}> loop</label>
      <span class="tag">|</span>
      <button class="act" id="cmpprev">\u25c0 difference</button>
      <button class="act" id="cmpnext">difference \u25b6</button>
    </div>
    <div class="row">
      <input type="range" id="cmpseek" min="0" max="${
        Math.round(cmpLoopEnd()*1000)}" value="${
        Math.round(cmpPosition()*1000)}" style="flex:1">
      <span class="tag" id="cmppos"></span>
    </div>
    <p class="tag">Hearing <span class="sidebadge ${cmp.active}">${
      cmp.active.toUpperCase()}</span> \u2014 both candidates play on one
      clock and one of them is muted, so the position is the same in both and
      cannot drift. Prepared in ${m.prepare_ms} ms (render A ${m.render_a_ms}
      ms, B ${m.render_b_ms} ms). A ${SWITCH_RAMP*1000} ms gain ramp at the
      crossover prevents a click; it exists only in this transport and is
      never part of an exported render.</p>
    <p class="tag">Keys: <b>space</b> play or pause, <b>x</b> switch,
      <b>a</b>/<b>b</b> choose a side, <b>,</b>/<b>.</b> previous or next
      difference, <b>l</b> loop, <b>s</b> stop.</p>
    <div class="row">
      <span class="tag">audition</span>
      <select id="audkind">
        <option value="changed measure">the measure</option>
        <option value="previous measure and the changed measure">with the
          measure before</option>
        <option value="changed measure and the following measure">with the
          measure after</option>
        <option value="changed phrase">the phrase</option>
        <option value="selected measures">a range of measures</option>
        <option value="transition out of the introduction">out of the
          introduction</option>
        <option value="loop seam">the loop seam</option>
      </select>
      <span class="tag">bar</span>
      <input id="audbar" type="number" min="1" style="width:68px" value="${
        cmpSelection? cmpSelection.bar : 1}">
      <span class="tag">to</span>
      <input id="audto" type="number" min="1" style="width:68px">
      <span class="tag">order</span>
      <select id="audrepeat">
        <option value="ab">A then B</option>
        <option value="aba">A then B then A</option>
        <option value="a">A alone</option>
        <option value="b">B alone</option>
      </select>
      <label class="tag">gap
        <input id="audgap" type="number" min="0" max="5" step="0.1"
               value="0.4" style="width:60px"> s</label>
      <label class="tag">pre
        <input id="audpre" type="number" min="0" max="8" step="0.5"
               value="2" style="width:56px"></label>
      <label class="tag">post
        <input id="audpost" type="number" min="0" max="8" step="0.5"
               value="2" style="width:56px"></label>
      <label class="tag"><input type="checkbox" id="audloop"> repeat</label>
      <button class="act" id="audgo">\u25b6 Audition</button>
      <button class="act" id="audstop">\u25a0 Cancel</button>
    </div>
    <div class="row">
      <span class="tag">both candidates:</span>
      ${CHANNELS.map(c=>`<button class="act ch${muted.has(c)?' off':''}${
        soloed===c?' on':''}" data-cmpch="${c}">${
        c==='pulse1'?'Pulse 1':c==='pulse2'?'Pulse 2':
        c==='triangle'?'Triangle':'Noise'}</button>`).join('')}
      <button class="act" id="cmpallch">All channels</button>
      <span class="tag" id="cmproles"></span>
    </div>`;
  $('#cmpplay').onclick = () => cmp.playing ? cmpPause()
    : cmpStart(cmp.offset);
  $('#cmpstop').onclick = cmpStop;
  $('#cmprestart').onclick = () => cmpStart(0);
  $('#cmpA').onclick = () => cmpSwitch('a');
  $('#cmpB').onclick = () => cmpSwitch('b');
  $('#cmpswap').onclick = () => cmpSwitch(null);
  $('#cmpwhen').onchange = e => { cmp.switchMode = e.target.value; };
  $('#cmpwhen').value = cmp.switchMode;
  $('#cmploop').onchange = e => {
    cmp.loop = e.target.checked;
    if(cmp.playing) cmpStart(cmpPosition());
  };
  $('#cmpprev').onclick = () => cmpNextDifference(-1);
  $('#cmpnext').onclick = () => cmpNextDifference(1);
  $('#cmpseek').oninput = e => cmpSeek((+e.target.value)/1000);
  $('#audgo').onclick = () => cmpAuditionFromUi();
  $('#audstop').onclick = () => { cmpCancelSequence(); cmpPause();
                                  status('audition cancelled'); };
  document.querySelectorAll('button[data-cmpch]').forEach(b=>{
    b.onclick = (event) => cmpSetChannels(b.dataset.cmpch, event.shiftKey);
    b.title = 'click to mute in BOTH candidates, shift-click to solo';
  });
  $('#cmpallch').onclick = async () => {
    muted = new Set(); soloed = null; await cmpPrepareAndPaint(); };
  const roles = $('#cmproles');
  if(roles && cmpPayload && cmpPayload.channel_roles){
    roles.textContent = Object.keys(cmpPayload.channel_roles).map(c=>
      c + ': ' + cmpPayload.channel_roles[c].shown).join(' \u00b7 ');
  }
  cmpPaintPosition();
}

function cmpPaintPosition(){
  if(!cmp || !cmp.prepared) return;
  const seconds = cmpPosition();
  const bar = cmpBarAt(seconds, cmp.active);
  const blindReadout = $('#blindpos');
  if(blindReadout){
    // Seconds only: a bar number plus a grid would identify the candidate.
    blindReadout.textContent = seconds.toFixed(1) + 's';
  }
  const readout = $('#cmppos');
  if(readout){
    readout.textContent = seconds.toFixed(2) + 's \u00b7 frame ' +
      Math.round(seconds*NTSC_FPS) + (bar? ' \u00b7 bar ' + bar : '');
  }
  const slider = $('#cmpseek');
  if(slider && document.activeElement !== slider){
    slider.value = Math.round(seconds*1000);
  }
  ['a','b'].forEach(side=>{
    const here = cmpBarAt(seconds, side);
    document.querySelectorAll('.barcell[data-side="'+side+'"]').forEach(b=>{
      b.classList.toggle('here', +b.dataset.bar === here);
    });
  });
}

// --- keyboard ---------------------------------------------------------
// Section B.3 asks for shortcuts and requires them not to interfere with
// text entry or the shortcuts that already exist. So they are ignored inside
// any input, select, textarea or contenteditable, and they act only when a
// comparison is actually prepared.
function cmpKeys(event){
  if(!cmp || !cmp.prepared) return;
  const typing = (node) => {
    const tag = (node && node.tagName || '').toLowerCase();
    return tag === 'input' || tag === 'select' || tag === 'textarea' ||
           (node && node.isContentEditable);
  };
  // Both the event's target AND the focused element: a shortcut that fires
  // while someone is typing is worse than no shortcut, and the guard should
  // not depend on how the event was delivered.
  if(typing(event.target) || typing(document.activeElement)) return;
  if(event.metaKey || event.ctrlKey || event.altKey) return;
  const key = event.key.toLowerCase();
  const handled = {
    ' ': () => cmp.playing ? cmpPause() : cmpStart(cmp.offset),
    'x': () => cmpSwitch(null),
    'a': () => cmpSwitch('a'),
    'b': () => cmpSwitch('b'),
    's': () => cmpStop(),
    'l': () => { cmp.loop = !cmp.loop; if(cmp.playing) cmpStart(cmpPosition());
                 cmpPaint(); },
    ',': () => cmpNextDifference(-1),
    '.': () => cmpNextDifference(1),
  }[key === 'spacebar' ? ' ' : key];
  if(handled){ event.preventDefault(); handled(); cmpPaint(); }
}
document.addEventListener('keydown', cmpKeys);

async function drawCompare(){
  const {compositions, revisions} = await api('/api/list');
  const all = compositions.concat(revisions||[]);
  const others = all.filter(c=>c!==current);
  if(!compareWith || !others.includes(compareWith)) compareWith = others[0];
  $('#body').innerHTML = `
    <h3>Revision comparison</h3>
    <div class="row">
      <span class="sidebadge a">A</span>
      <select id="revA">${all.map(c=>'<option'+(c===current?' selected':'')+
        '>'+esc(c)+'</option>').join('')}</select>
      <span class="sidebadge b">B</span>
      <select id="revB">${all.map(c=>'<option'+
        (c===compareWith?' selected':'')+'>'+esc(c)+'</option>').join('')}
      </select>
      <span class="tag">align by</span>
      <select id="cmpmode">
        <option value="musical position">musical position</option>
        <option value="absolute time">absolute time</option>
        <option value="loop-relative">loop-relative</option>
        <option value="section-relative">section-relative</option>
      </select>
      <label class="tag">loops
        <select id="cmploops"><option>1</option><option selected>2</option>
        <option>3</option></select></label>
      <button class="act" id="cmpload">Load comparison</button>
      <button class="act" id="blindgo">Blind test</button>
    </div>
    <div id="cmpbody"></div>
    <h3>Canonical representation</h3>
    <p class="tag">The semantic comparison below answers a different
      question: whether two canonical scores are equivalent frame by frame.
      It is the HMP-4 equivalence view and is kept unchanged.</p>
    <div class="row"><span class="tag">compare `+
    esc(current)+` with</span><select id="other">${
    others.map(c=>'<option'+(c===compareWith?' selected':'')+'>'+esc(c)+
      '</option>').join('')}</select>
      <button class="act" id="go">Compare representations</button></div>
    <div id="cmp"></div>`;
  $('#cmpload').onclick = () => cmpLoad();
  $('#blindgo').onclick = () => blindStart();
  $('#go').onclick=async()=>{
    compareWith=$('#other').value;
    $('#cmp').innerHTML='<p class="muted">comparing\u2026</p>';
    let c; try{ c=await api('/api/compare?a='+encodeURIComponent(current)+
      '&b='+encodeURIComponent(compareWith)); }
    catch(e){ $('#cmp').innerHTML='<p class="bad">'+esc(e.message)+'</p>';return;}
    $('#cmp').innerHTML = `
      <div class="grid">
        <div class="card"><div class="k">Equivalence</div><div class="v">${
          esc(c.equivalence)}</div></div>
        <div class="card"><div class="k">Duration</div><div class="v">${
          c.a_seconds}s \u2192 ${c.b_seconds}s</div></div>
        <div class="card"><div class="k">Data size</div><div class="v">${
          c.a_bytes} B \u2192 ${c.b_bytes} B</div></div>
      </div>
      <p class="tag">${esc(c.summary)}</p>
      <div class="row">
        <button class="act" id="pa">\u25b6 A: ${esc(c.a_title||c.a)}</button>
        <button class="act" id="pb">\u25b6 B: ${esc(c.b_title||c.b)}</button>
        <button class="act" id="pab">\u25b6 A then B</button>
      </div>
      <div id="abplayer"></div>
      ${c.material.length? '<table><tr><th>Material difference</th><th>A</th>'+
        '<th>B</th></tr>'+c.material.map(d=>'<tr><td>'+esc(d.field)+
        '</td><td>'+esc(String(d.left))+'</td><td>'+esc(String(d.right))+
        '</td></tr>').join('')+'</table>'
        : '<p class="ok">No material musical differences.</p>'}
      <p class="tag">${esc(c.note)}</p>
      ${analysisCompare(c)}`;
    wireCompareNav(c);
    $('#pa').onclick=()=>playInto('#abplayer',current);
    $('#pb').onclick=()=>playInto('#abplayer',compareWith);
    $('#pab').onclick=()=>{
      const loops=$('#loops')?$('#loops').value:1;
      startAudio({
        host: '#abplayer',
        url: '/api/ab?a='+encodeURIComponent(current)+
             '&b='+encodeURIComponent(compareWith)+'&loops='+loops,
        pending: 'rendering both\u2026',
        ready: 'A, then a short gap, then B. This combined file is an '+
               'audition artifact \u2014 it is not either composition\u2019s '+
               'audio.',
      });
    };
  };
}

// ----------------------------------------------------- one media session
// HMP-5.5-R2 WP A. THE DEFECT THIS REPLACES, measured before it was fixed:
// the region audition set `currentTime` inside a `canplay` handler, and a
// seek makes `canplay` fire again. Each firing rebuilt the player's DOM and
// seeked back to the start, so the element never advanced past bar 1 and the
// loop ran about 140 times a second -- 1,511 canplay/seek/timeupdate cycles
// in twelve seconds, `currentTime` pinned at 0.000, `play` never once fired.
// Both engines reproduced it.
//
// The rules that replace it:
//   * ONE session at a time, identified by a token. Every handler checks the
//     token, so a handler belonging to a cancelled audition can never touch
//     the element of the next one.
//   * Listeners are bound to an AbortController and ABORTED on teardown, so
//     a stale handler is not merely ignored, it is gone.
//   * The seek happens EXACTLY ONCE, from `loadedmetadata`, guarded by a
//     flag, and playback begins from `seeked` -- never from `canplay`.
//   * The DOM is built ONCE, up front, before anything loads. No handler
//     rebuilds it, so no handler can reset the element it is holding.
//   * A failure is SHOWN. `play()` rejections and media errors become a
//     sentence in the interface instead of an empty catch block.
let audio=null, audioCtl=null, audioSession=0;
let audioHost=null, audioNote=null;
let cursorRaf=0, cursorToken=0, cursorSeconds=0, cursorRegion=null;

function teardownAudio(){
  stopCursor();
  audioHost = null; audioNote = null;
  if(audioCtl){ audioCtl.abort(); audioCtl=null; }
  const el=audio; audio=null;
  if(el){
    try{ el.pause(); }catch(e){}
    // Dropping the source releases the decoded buffer. A rendered WAV is
    // twelve megabytes and leaving several of them attached to detached
    // elements is how a browser runs out of memory.
    try{ el.removeAttribute('src'); el.load(); }catch(e){}
    if(el.parentNode) el.parentNode.removeChild(el);
  }
}

function stop(){
  audioSession++;
  teardownAudio();
  cursorRegion=null;
  paintCursor(null);
}

function startAudio(opts){
  const token = ++audioSession;        // cancels every earlier session
  teardownAudio();
  const ctl = new AbortController(); audioCtl = ctl;
  const on = (el,type,fn)=>el.addEventListener(type,fn,{signal:ctl.signal});
  const host = $(opts.host);
  if(!host){ status('nowhere to put the player', true); return null; }
  host.innerHTML='';
  const el = document.createElement('audio');
  el.controls = true; el.preload = 'auto';
  const note = document.createElement('p'); note.className='tag';
  note.textContent = opts.pending || 'rendering\u2026';
  host.appendChild(el); host.appendChild(note);
  audio = el; audioHost = opts.host; audioNote = note;
  cursorRegion = (opts.from!=null && opts.to!=null)
    ? {from: opts.from, to: opts.to} : null;
  let seeked=false, began=false;
  const fail = (why)=>{
    if(token!==audioSession) return;
    note.className='bad';
    note.textContent = why;
    status(why, true);
  };
  const begin = ()=>{
    if(token!==audioSession || began) return;
    began = true;
    note.className='tag';
    note.textContent = opts.ready || '';
    const started = el.play();
    if(started && started.catch){
      started.catch(err=>fail('playback was refused by the browser: '+
        (err && err.message ? err.message : err)));
    }
  };
  on(el,'loadedmetadata',()=>{
    if(token!==audioSession) return;
    if(opts.from > 0){
      if(seeked) return;
      seeked = true;                   // EXACTLY ONCE per audition request
      try{ el.currentTime = opts.from; }
      catch(err){ fail('could not seek to the region: '+err.message); }
    } else {
      begin();
    }
  });
  on(el,'seeked',()=>{
    if(token!==audioSession) return;
    if(opts.from > 0 && !began){ begin(); }
    if(el.paused) paintCursor(el.currentTime);   // follow a manual seek
  });
  if(opts.to != null){
    on(el,'timeupdate',()=>{
      if(token!==audioSession) return;
      if(el.currentTime >= opts.to && !el.paused){
        el.pause();                    // PAUSE, never seek: a seek here is
        note.textContent = (opts.ready || '') +
          ' \u2014 reached the end of the region at '+opts.to.toFixed(2)+'s';
      }                                // what produced the original loop
    });
  }
  on(el,'play',()=>{ if(token===audioSession) startCursor(token); });
  on(el,'playing',()=>{ if(token===audioSession) startCursor(token); });
  on(el,'pause',()=>{ if(token===audioSession){ stopCursor();
                       paintCursor(el.currentTime); } });
  on(el,'ended',()=>{ if(token===audioSession){ stopCursor();
                       paintCursor(el.currentTime); } });
  on(el,'error',()=>{
    const code = el.error ? el.error.code : 0;
    fail('the audio could not be played (media error '+code+'). The server '+
         'may not have rendered it \u2014 is the playback backend built? '+
         'Run make gme.');
  });
  el.src = opts.url;
  el.load();
  return el;
}

// ------------------------------------------------- WP C: exporting a file
// WHAT THIS REPLACES. The export was an anchor pointed at `/api/export` with
// an empty `download` attribute, clicked and removed. Three things follow
// from that, and the Executive met all three in Chrome: the browser decides
// what the click means, so a `text/plain` response can be NAVIGATED to rather
// than saved and the session goes with it; an HTTP error arrives as a blank
// page or a silent nothing because no code ever looks at the status; and
// nothing bounds how many exports are in flight, so a click repeated while a
// multi-megabyte render is still being produced starts another one.
//
// So an export is now: ONE at a time, fetched so the status can be read,
// named by the server in a header of its own, handed to the browser as a blob
// the page revokes afterwards, and reported -- success or failure -- in a
// sentence. Nothing navigates, and playback is not touched.
let exporting = false;

async function exportAs(fmt){
  const note = $('#xnote');
  if(exporting){
    if(note) note.textContent = 'an export is already running \u2014 '+
      'waiting for it to finish';
    return;
  }
  exporting = true;
  const buttons = document.querySelectorAll('[data-x]');
  buttons.forEach(b=>{ b.disabled = true; });
  const loops = $('#loops') ? $('#loops').value : 1;
  const solo = soloed ? '&solo='+soloed : '';
  if(note) note.textContent = 'exporting '+fmt+'\u2026'+
    (fmt==='wav'||fmt==='mp3'
      ? ' ('+(soloed? soloed+' only, an audition artifact'
                    : loops+' loop(s) of the full arrangement')+')' : '');
  let href = null;
  try{
    const url='/api/export?src='+encodeURIComponent(current)+
      '&format='+encodeURIComponent(fmt)+'&loops='+loops+solo;
    const reply = await fetch(url, {cache:'no-store'});
    if(!reply.ok){
      let detail = 'HTTP '+reply.status;
      try{
        const body = await reply.json();
        detail = (body.error||detail)+(body.action? ' \u2014 '+body.action:'');
      }catch(e){}
      throw new Error(detail);
    }
    const name = reply.headers.get('X-NMT-Filename') ||
      (current.split('/').pop().replace(/[.][^.]*$/, '')+'.'+fmt);
    const blob = await reply.blob();
    if(!blob.size) throw new Error('the server returned an empty file');
    href = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = href; link.download = name; link.rel = 'noopener';
    link.style.display = 'none';
    document.body.appendChild(link);
    link.click();
    link.remove();
    if(note) note.textContent = 'downloaded '+name+' \u2014 '+
      Math.max(1, Math.round(blob.size/1024))+' kB'+
      (reply.headers.get('X-NMT-Note')
        ? ' \u00b7 '+reply.headers.get('X-NMT-Note') : '');
    status('exported '+name);
  }catch(err){
    const why = 'export failed: '+(err && err.message ? err.message : err);
    if(note) note.textContent = why;
    status(why, true);
  }finally{
    // An object URL holds the blob's bytes until it is revoked. A WAV is
    // twelve megabytes; several unreleased ones is a browser running out of
    // memory, which is the failure mode this whole work package is about.
    if(href) setTimeout(()=>URL.revokeObjectURL(href), 20000);
    exporting = false;
    document.querySelectorAll('[data-x]').forEach(b=>{ b.disabled = false; });
  }
}

// A REDRAW MUST NOT KILL PLAYBACK. `draw()` rebuilds the whole working area,
// including the element the player sits in, so switching tabs while something
// was playing detached the audio element: the sound carried on in a node that
// was no longer in the document, the controls vanished, and the cursor had
// nothing to draw on. Measured in Chrome -- `document.contains(audio)` false
// one second after pressing Play, because opening a tab had redrawn around
// it. So the live element is MOVED into the newly built host rather than
// abandoned, and if its own host is gone -- an audition's player lives in the
// findings list, which the Arrangement tab does not have -- it falls back to
// the transport row, which always exists.
function reattachAudio(){
  if(!audio) return;
  let host = audioHost ? $(audioHost) : null;
  if(!host){ host = $('#player'); audioHost = '#player'; }
  if(!host || audio.parentNode === host) return;
  host.innerHTML = '';
  host.appendChild(audio);
  if(audioNote) host.appendChild(audioNote);
}

// ------------------------------------------- WP B: the playback cursor
// A moving line is the only thing in this interface that answers "where am I
// in the music". It is driven by the audio element's OWN clock, not by a
// timer counting from when play was pressed: a timer and the audio drift
// apart within seconds, and then the line is confidently wrong.
function startCursor(token){
  if(cursorRaf && cursorToken===token) return;   // never two loops at once
  stopCursor();
  cursorToken = token;
  const step = ()=>{
    if(token!==audioSession || !audio){ cursorRaf=0; return; }
    paintCursor(audio.currentTime);
    cursorRaf = requestAnimationFrame(step);
  };
  cursorRaf = requestAnimationFrame(step);
}

function stopCursor(){
  if(cursorRaf){ cancelAnimationFrame(cursorRaf); cursorRaf=0; }
}

// Audio time -> the frame now sounding. Past the end of the piece the render
// is in its repeat, so the position folds back to the LOOP TARGET rather than
// to zero -- a composition whose loop point is bar 9 does not restart at bar
// 1, and a cursor that said it did would be describing different music.
function frameOfTime(seconds){
  const t = info && info.timeline ? info.timeline : null;
  if(!t || !t.length_frames) return null;
  let frame = seconds * NTSC_FPS;
  const loopAt = t.loop_frame || 0;
  const span = Math.max(1, t.length_frames - loopAt);
  if(frame >= t.length_frames){
    frame = loopAt + ((frame - t.length_frames) % span);
  }
  return frame;
}

function paintCursor(seconds){
  const t = info && info.timeline ? info.timeline : null;
  const heads = document.querySelectorAll('.playhead');
  const readout = $('#cursortime');
  if(seconds==null || !t || !t.length_frames){
    heads.forEach(h=>{ h.style.display='none'; });
    if(readout) readout.textContent='';
    cursorSeconds = 0;
    return;
  }
  cursorSeconds = seconds;
  const frame = frameOfTime(seconds);
  const pct = Math.max(0, Math.min(100, 100*frame/t.length_frames));
  heads.forEach(h=>{ h.style.display='block'; h.style.left = pct+'%'; });
  if(readout){
    const bar = barOfFrame(frame);
    readout.textContent = seconds.toFixed(2)+'s \u00b7 frame '+
      Math.round(frame)+(bar? ' \u00b7 bar '+bar : '')+
      (cursorRegion? ' \u00b7 region '+cursorRegion.from.toFixed(1)+
         '\u2013'+cursorRegion.to.toFixed(1)+'s' : '');
  }
}

function barOfFrame(frame){
  let found = null;
  for(const row of navBars){
    if(row.frame <= frame) found = row.bar; else break;
  }
  return found;
}

function playInto(where, src){
  const loops = $('#loops') ? $('#loops').value : 1;
  startAudio({
    host: where,
    url: '/api/audio?src='+encodeURIComponent(src)+
         '&mute='+muteList().join(',')+'&loops='+loops,
    pending: 'rendering '+src.split('/').pop()+'\u2026',
    ready: 'playing '+src.split('/').pop()+', '+loops+' loop(s)',
  });
  status('rendering '+src.split('/').pop()+'\u2026');
}

async function sendFiles(files, overwrite){
  if(!files || !files.length) return;
  const form = new FormData();
  [...files].forEach(f=>form.append('f', f, f.name));
  status('importing '+files.length+' file(s)\u2026');
  const r = await fetch('/api/import'+(overwrite?'?overwrite=1':''),
                        {method:'POST', body:form});
  const j = await r.json();
  if(!r.ok){
    // The one case worth a question rather than an error: the file exists.
    if(/already exist/.test(j.error||'')){
      if(confirm(j.error+'\\n\\nReplace it?')) return sendFiles(files, true);
      status('import cancelled'); return;
    }
    status(j.error||'import failed', true);
    alert((j.error||'import failed')+(j.action? '\\n\\n'+j.action : ''));
    return;
  }
  report(j);
  // Which composition to show. A specification arriving alone has no
  // composition to open, so the one it belongs to is opened instead -- which
  // is the composition whose analysis just changed.
  const spec = j.imported.filter(x=>x.what==='musical specification');
  const select = j.imported.filter(x=>x.ok &&
    (x.file.endsWith('.nmt') || x.revision)).map(x=>x.file)[0]
    || spec.map(x=>x.companion).filter(Boolean)[0];
  // A SPECIFICATION CHANGES THE ANALYSIS AND NOTHING ELSE. Landing on the
  // Arrangement tab after importing one would show a view that cannot have
  // changed, and leave the Executive to go and look for the effect.
  if(spec.length && spec.some(x=>x.ok)) tab='analysis';
  navTarget = null;
  await boot(select);
  if(spec.length) status(spec.length+' specification(s) imported \u2014 '+
                         'the analysis below was re-run');
}

function report(j){
  const host=$('#importbar');
  host.querySelectorAll('.imp').forEach(e=>e.remove());
  j.imported.forEach(r=>{
    const d=document.createElement('div');
    d.className='imp '+(r.ok?'good':'bad');
    // The name on one line, then the WHOLE diagnostic and its remedy. An
    // earlier version truncated the message to 70 characters, and because a
    // diagnostic leads with a file path that showed the path and nothing
    // else -- a display that hid the only useful part of the error.
    const head=document.createElement('div');
    head.textContent=(r.ok?'\u2713 ':'\u2717 ')+r.file.split('/').pop()+
      (r.ok? (r.title? ' \u2014 '+r.title+(r.revision? ' (revision)':'')
             : (r.definitions? ' \u2014 '+r.definitions.length+' instrument(s)':''))
           : '');
    d.appendChild(head);
    // A specification says what it declares and whether it belongs to the
    // composition beside it. Both matter: an accepted file that names another
    // work is accepted and WRONG, and saying so is the point of the check.
    if(r.ok && r.what==='musical specification'){
      const what=document.createElement('div');
      what.className='tag'; what.style.marginTop='3px';
      what.textContent=(r.asset_id? 'asset '+r.asset_id+' \u00b7 ':'')+
        (r.declares? r.declares.chords+' chord(s), '+r.declares.motifs+
          ' motif(s), '+r.declares.sections+' section(s)':'')+
        (r.note? ' \u00b7 '+r.note : '');
      d.appendChild(what);
    }
    if(!r.ok){
      const why=document.createElement('div');
      why.style.marginTop='3px';
      why.textContent=r.error||'unknown error';
      d.appendChild(why);
      if(r.action){
        const act=document.createElement('div');
        act.className='tag'; act.style.marginTop='3px';
        act.textContent=r.action;
        d.appendChild(act);
      }
    }
    host.appendChild(d);
  });
  status(j.accepted+' imported'+(j.rejected? ', '+j.rejected+' rejected':''),
         j.rejected>0);
}

function wireImport(){
  $('#pick').onclick=()=>$('#file').click();
  $('#file').onchange=e=>{ sendFiles(e.target.files); e.target.value=''; };
  const veil=$('#drop');
  let depth=0;
  window.addEventListener('dragenter',e=>{
    e.preventDefault(); depth++; veil.classList.add('on'); });
  window.addEventListener('dragover',e=>e.preventDefault());
  window.addEventListener('dragleave',e=>{
    depth--; if(depth<=0){ depth=0; veil.classList.remove('on'); } });
  window.addEventListener('drop',e=>{
    e.preventDefault(); depth=0; veil.classList.remove('on');
    sendFiles(e.dataTransfer.files);
  });
}

function play(){ playInto('#player', current); }
function esc(s){ return String(s==null?'':s).replace(/[&<>"]/g,
  c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c])); }
wireImport();
boot();
</script></body></html>
"""
