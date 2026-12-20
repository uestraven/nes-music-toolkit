#!/usr/bin/env python3
"""`nmt` -- the toolkit's host-side command line.

    nmt compile   SOURCE.nmt -o OUT.json        composition -> canonical IR
    nmt validate  SOURCE.nmt|IR.json            parse and check, report only
    nmt famistudio IR.json -o OUT.s             IR -> FamiStudio engine data
    nmt fstext    IR.json -o OUT.txt            IR -> FamiStudio text format
    nmt report    IR.json                       human-readable score summary

    nmt play      SOURCE.nmt                    compile and audition it
    nmt render    SOURCE.nmt -o OUT.wav         compile and render to audio
    nmt inspect   SOURCE.nmt                    structure, instruments, status
    nmt studio                                  open NMT Studio in a browser
    nmt compare-revisions A.nmt B.nmt           musical comparison, as text
    nmt review A.nmt B.nmt -o review.html       portable HTML review package
"""
import argparse
import json
import pathlib
import sys

from . import (ir, mml, emit_famistudio, emit_fstext, import_fstext, compare,
               playback, produce)


def _load(path):
    p = pathlib.Path(path)
    if p.suffix == ".json":
        return ir.Score.from_json(p.read_text())
    return mml.parse_file(p)


def _analyze(args):
    """`nmt analyze` -- musical analysis, independent of runtime qualification.

    Exits non-zero only on an ERROR or an INTENT VIOLATION. A WARNING is a
    recommendation to review and an ADVISORY is informational, so neither
    fails a build: section 4 keeps musical-intent acceptance separate from the
    production runtime verdict, and a composer should not have a pipeline
    broken by an opinion about voice leading.
    """
    from . import analysis, intent as intent_mod
    try:
        report, details = analysis.analyse(args.source,
                                           intent_path=args.intent,
                                           per_bar=args.per_bar)
    except intent_mod.IntentError as exc:
        sys.stderr.write("%s\n" % exc)
        return 2
    if args.json_out:
        out = pathlib.Path(args.json_out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(analysis.to_json(report, details))
        print("wrote %s" % out)
    if args.quiet:
        print("%s  %s" % (report.verdict, args.source))
    else:
        print(report.to_text())
        print(_coverage_text(details.get("coverage") or {}))
        if not details["intent"]["present"]:
            print("\nNo analysis specification was found beside this "
                  "composition.\nIntent-dependent checks did not run and are "
                  "listed above by name.")
    totals = report.totals()["by_severity"]
    return 1 if (totals["ERROR"] or totals["INTENT VIOLATION"]) else 0


def _coverage_text(coverage):
    """What was examined, over what total (HMP-5.5-R1 WP E).

    Printed under every analysis because a verdict without a denominator
    invites a reader to assume the whole piece was classified.
    """
    if not coverage:
        return ""
    harm = coverage.get("harmonic") or {}
    spec = coverage.get("specification") or {}
    lines = ["COVERAGE", "-" * 40]
    if harm.get("units"):
        lines.append("  harmony classified      %d of %d unit(s)%s"
                     % (harm.get("classified", 0), harm["units"],
                        "" if harm.get("percent_classified") is None
                        else "  (%.1f%%)" % harm["percent_classified"]))
        lines.append("  unclassified units      %d"
                     % harm.get("unclassified", 0))
    lines.append("  bars examined           %s" % coverage.get("bars", "-"))
    lines.append("  pitched voices          %s"
                 % ", ".join(coverage.get("pitched_channels") or ["-"]))
    lines.append("  checks unavailable      %d"
                 % len(coverage.get("unavailable_categories") or []))
    lines.append("  declared intentions     %s"
                 % spec.get("intentions", "none declared"))
    for row in coverage.get("sections") or []:
        lines.append("    %-14s bars %-9s %d finding(s), %d actionable"
                     % (row["section"],
                        "%s-%s" % (row.get("from_bar"), row.get("to_bar"))
                        if row.get("from_bar") else "-",
                        row["findings"], row["actionable"]))
    lines.append("")
    lines.append("  " + (spec.get("note") or ""))
    lines.append("  " + (coverage.get("note") or ""))
    return "\n".join(lines)


def _analyze_series(args):
    """`nmt analyze-series` -- several compositions, and what they share."""
    from . import analysis
    reports, comparison = analysis.analyse_series(args.sources)
    for source, entry in reports.items():
        print("%-46s %s" % (source, entry["report"].verdict))
    print("")
    for row in comparison["arrangements"]:
        print("  %-22s key=%-10s bars=%-4s tempo=%-6s channels=%s"
              % (row["asset_id"] or row["source"], row["key"] or "-",
                 row["bars"], row["declared_tempo"] or "-",
                 ",".join(row["channels_used"])))
    if args.json_out:
        out = pathlib.Path(args.json_out)
        out.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "comparison": comparison,
            "analyses": {s: json.loads(analysis.to_json(e["report"],
                                                        e["details"]))
                         for s, e in reports.items()},
        }
        out.write_text(json.dumps(payload, indent=2, default=str) + "\n")
        print("\nwrote %s" % out)
    failed = any(e["report"].totals()["by_severity"]["ERROR"]
                 or e["report"].totals()["by_severity"]["INTENT VIOLATION"]
                 for e in reports.values())
    return 1 if failed else 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="nmt")
    sub = ap.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("compile")
    c.add_argument("source")
    c.add_argument("-o", "--out", required=True)
    c.add_argument("--asset-id")
    c.add_argument("--source-revision", default="")

    v = sub.add_parser("validate")
    v.add_argument("source")

    f = sub.add_parser("famistudio")
    f.add_argument("source")
    f.add_argument("-o", "--out", required=True)
    f.add_argument("--name", default="bench")
    f.add_argument("--minimal", action="store_true")
    f.add_argument("--dpcm", action="store_true")

    t = sub.add_parser("fstext")
    t.add_argument("source")
    t.add_argument("-o", "--out", required=True)

    r = sub.add_parser("report")
    r.add_argument("source")

    i = sub.add_parser("import-fstext",
                       help="FamiStudio Text -> canonical IR (strict)")
    i.add_argument("source")
    i.add_argument("-o", "--out", required=True)
    i.add_argument("--allow-lossy", action="store_true",
                   help="record unsupported features as losses instead of "
                        "refusing; must be asked for deliberately")
    i.add_argument("--max-timing-error", type=int, default=0,
                   help="frames of groove quantization to tolerate")
    i.add_argument("--from-application", metavar="VERSION",
                   help="the file came back from a real run of the "
                        "application, e.g. 'FamiStudio 4.5.5'. Records "
                        "provenance only; it never upgrades what is claimed "
                        "about the conversion itself")
    i.add_argument("--json-out", help="write the conversion diagnostics report")

    pl = sub.add_parser("play", help="compile a composition and audition it")
    pl.add_argument("source")
    pl.add_argument("--loops", type=int, default=1,
                    help="how many times to play the loop")
    pl.add_argument("--loop", action="store_true",
                    help="keep looping (a long finite audition)")
    pl.add_argument("--mute", action="append", default=[],
                    metavar="CHANNEL",
                    help="silence a channel: pulse1, pulse2, triangle, noise")
    pl.add_argument("--solo", metavar="CHANNEL",
                    help="play only this channel")
    pl.add_argument("--rebuild", action="store_true",
                    help="ignore the cached playback artifact")
    pl.add_argument("--keep", metavar="OUT.wav",
                    help="also keep the rendered audio here")

    rn = sub.add_parser("render", help="render a composition to audio")
    rn.add_argument("source")
    rn.add_argument("-o", "--output", required=True)
    rn.add_argument("--loops", type=int, default=1)
    rn.add_argument("--mute", action="append", default=[], metavar="CHANNEL")
    rn.add_argument("--solo", metavar="CHANNEL")
    rn.add_argument("--rate", type=int, default=44100)
    rn.add_argument("--fade-ms", type=int, default=None,
                    help="listening fade for this export only; it does not "
                         "change the composition")
    rn.add_argument("--rebuild", action="store_true")
    rn.add_argument("--json-out")

    ins = sub.add_parser("inspect", help="structure, instruments and status")
    ins.add_argument("source")
    ins.add_argument("--json-out")

    cv = sub.add_parser("compare-revisions",
                        help="musical comparison of two candidates")
    cv.add_argument("a")
    cv.add_argument("b")
    cv.add_argument("--mode", default="musical position",
                    choices=("musical position", "absolute time",
                             "loop-relative", "section-relative"))
    cv.add_argument("--anchor", action="append", dest="anchors",
                    help="a manual anchor as BAR_IN_A:BAR_IN_B; repeatable")
    cv.add_argument("--grid", action="store_true",
                    help="also print both harmonic bar grids")
    cv.add_argument("--json-out")

    rv = sub.add_parser("review",
                        help="build a portable HTML review package")
    rv.add_argument("sources", nargs="+",
                    help="two or more candidate compositions")
    rv.add_argument("-o", "--output", required=True)
    rv.add_argument("--profile", default="standard",
                    choices=("standard", "detailed", "archival"))
    rv.add_argument("--loops", type=int, default=2,
                    help="passes to render; two or more are needed for a "
                         "loop-seam audition")
    rv.add_argument("--title")
    rv.add_argument("--group-id")
    rv.add_argument("--label", action="append", dest="labels",
                    help="a neutral label per candidate, in order")
    rv.add_argument("--json-out")

    st = sub.add_parser("studio", help="open NMT Studio")
    st.add_argument("--port", type=int, default=None)
    st.add_argument("--no-browser", action="store_true")

    d = sub.add_parser("compare",
                       help="semantic comparison of two canonical scores")
    d.add_argument("left")
    d.add_argument("right")
    d.add_argument("--frame-tolerance", type=int, default=0)
    d.add_argument("--json-out")

    an = sub.add_parser("analyze",
                        help="musical structure analysis of a composition")
    an.add_argument("source")
    an.add_argument("--intent",
                    help="an analysis specification; the companion "
                         ".nmtanalysis.json beside the composition is used "
                         "automatically when present")
    an.add_argument("--json-out")
    an.add_argument("--per-bar", type=int, default=1,
                    help="harmonic readings per bar (default one)")
    an.add_argument("--quiet", action="store_true",
                    help="print only the verdict line")

    ans = sub.add_parser("analyze-series",
                         help="analyse several compositions and compare them")
    ans.add_argument("sources", nargs="+")
    ans.add_argument("--json-out")

    args = ap.parse_args(argv)

    if args.cmd == "analyze":
        return _analyze(args)
    if args.cmd == "analyze-series":
        return _analyze_series(args)
    if args.cmd == "import-fstext":
        return _import_fstext(args)
    if args.cmd == "compare":
        return _compare(args)
    if args.cmd == "compare-revisions":
        return _compare_revisions(args)
    if args.cmd == "review":
        return _review(args)
    if args.cmd == "studio":
        return _studio(args)
    if args.cmd in ("play", "render", "inspect"):
        try:
            return {"play": _play, "render": _render,
                    "inspect": _inspect}[args.cmd](args)
        except (produce.ProduceError, playback.PlaybackError) as exc:
            sys.stderr.write("error: %s\n" % exc)
            return 2

    try:
        score = _load(args.source)
    except (mml.MMLError, ir.IRError) as exc:
        sys.stderr.write("error: %s\n" % exc)
        return 2

    if args.cmd == "compile":
        if args.asset_id:
            score.asset_id = args.asset_id
        score.source_revision = args.source_revision
        pathlib.Path(args.out).write_text(score.to_json())
        print("%s: %d frames, %d instruments, channels %s"
              % (args.out, score.length_frames, len(score.instruments),
                 ",".join(sorted(score.channels))))
    elif args.cmd == "validate":
        print("OK: %s parses and validates" % args.source)
        _report(score)
    elif args.cmd == "famistudio":
        kwargs = dict(name=args.name, dpcm_support=args.dpcm)
        if args.minimal:
            kwargs.update(use_volume_track=False, use_release_notes=False,
                          use_duty_effect=False, use_vibrato=False,
                          use_arpeggio=False, use_slide=False)
        try:
            text = emit_famistudio.emit(score, **kwargs)
        except emit_famistudio.EmitError as exc:
            sys.stderr.write("error: %s\n" % exc)
            return 2
        pathlib.Path(args.out).write_text(text)
        print("%s: %d bytes of assembly source" % (args.out, len(text)))
    elif args.cmd == "fstext":
        pathlib.Path(args.out).write_text(emit_fstext.emit(score))
        print("%s written" % args.out)
    elif args.cmd == "report":
        _report(score)
    return 0


def _compare_revisions(args):
    """`nmt compare-revisions` -- the musical comparison, as text.

    The same alignment, differences and grids the Studio and the portable
    package show, without either. Exits 0 whatever it finds: a difference is
    not a defect, and artistic selection belongs to the Executive.
    """
    from . import revisions as revisions_mod
    anchors = []
    for item in (args.anchors or []):
        left, _, right = item.partition(":")
        if not right:
            sys.stderr.write("an anchor is BAR_IN_A:BAR_IN_B, for example "
                             "5:9\n")
            return 2
        anchors.append((int(left), int(right)))
    try:
        a = revisions_mod.Revision.load(args.a, label="A")
        b = revisions_mod.Revision.load(args.b, label="B")
        payload = revisions_mod.compare_pair(
            a, b, mode=args.mode, anchors=anchors or None, grids=args.grid)
    except revisions_mod.RevisionError as exc:
        sys.stderr.write("%s\n" % exc)
        return 2

    alignment = payload["alignment"]
    print("A  %-52s %s" % (args.a, payload["a"]["asset_id"] or ""))
    print("B  %-52s %s" % (args.b, payload["b"]["asset_id"] or ""))
    print("")
    print("ALIGNMENT  %s %+d bar(s), confidence %s"
          % (alignment["mode"], alignment["shift_bars"],
             alignment["confidence"]))
    for line in alignment["evidence"]:
        print("    - %s" % line)
    print("    %d of %d paired bar(s) identical; %d only in A, %d only in B"
          % (alignment["identical_bars"], len(alignment["pairs"]),
             len(alignment["only_in_a"]), len(alignment["only_in_b"])))
    print("")
    audible = [d for d in payload["differences"] if d["audible"]]
    print("MUSICAL DIFFERENCES  %d audible of %d"
          % (len(audible), payload["totals"]["differences"]))
    if audible:
        print("  %-16s %-10s %-30s %-22s %s"
              % ("WHERE", "CHANNEL", "CATEGORY", "A", "B"))
        for difference in audible:
            print("  %-16s %-10s %-30s %-22s %s"
                  % (difference["where"], difference["channel"] or "-",
                     difference["category"][:30], difference["left"][:22],
                     difference["right"][:30]))
    edits = [e for e in payload["source_modifications"]
             if e["heard_in_bars"] > 1]
    if edits:
        print("")
        print("ONE EDIT, SEVERAL BARS")
        for edit in edits:
            print("  %s line %-4s in %-14s heard in bars %s"
                  % (edit["side"].upper(), edit["line"], edit["pattern"],
                     ", ".join(str(b) for b in edit["occurrences"])))
    if args.grid:
        for side in ("a", "b"):
            grid = payload.get("grid_" + side)
            if not grid:
                continue
            print("")
            print("GRID %s  %s" % (side.upper(), grid["label"]))
            for cell in grid["cells"]:
                print("  bar %2d  %-8s %-12s %-13s %s"
                      % (cell["bar"], cell["chord"] or "--",
                         cell["authority"], cell["membership"],
                         ("difference: " + ", ".join(
                             cell["difference_categories"]))
                         if cell["difference"] else ""))
            coverage = grid["coverage"]
            print("  %s of %s harmonic unit(s) classified"
                  % (coverage.get("classified"), coverage.get("units")))
    print("")
    print(payload["note"])
    print(payload["preservation"])
    if args.json_out:
        out = pathlib.Path(args.json_out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(payload, indent=2, default=str) + "\n")
        print("wrote %s" % out)
    return 0


def _review(args):
    """`nmt review` -- a portable HTML review package, without the Studio.

    Everything the package contains comes from the same qualified pipeline the
    Studio plays through: the compiler, the NSF, and Game Music Emu. Nothing
    is synthesised and nothing is retimed.
    """
    from . import package as package_mod
    try:
        report = package_mod.write(
            args.sources, out=args.output, profile=args.profile,
            loops=args.loops, title=args.title, group_id=args.group_id,
            labels=args.labels)
    except package_mod.PackageError as exc:
        sys.stderr.write("%s\n" % exc)
        return 2
    print("wrote %s" % report["path"])
    print("  %.2f MB, %s profile, %d candidate(s), audio %.1f MB"
          % (report["megabytes"], report["profile"],
             len(report["revisions"]), report["audio_bytes"] / 1048576))
    for revision in report["revisions"]:
        print("  %-14s %-44s %s"
              % (revision["label"], revision["source"],
                 ", ".join(sorted(revision["audio"]))))
    for pair in report["pairs"]:
        print("  %s against %s: %d audible difference(s), aligned by %s %+d "
              "bar(s)" % (pair["a"], pair["b"], pair["audible"],
                          pair["alignment"], pair["shift_bars"]))
    print("  sha256 %s" % report["sha256"])
    print("  %s" % report["offline"])
    if args.json_out:
        out = pathlib.Path(args.json_out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, indent=2) + "\n")
        print("  report: %s" % out)
    return 0


def _studio(args):
    """Open NMT Studio.

    Bound to loopback. The browser is what plays the audio, which is why this
    is a served page rather than a desktop toolkit: no audio library has to
    exist anywhere in the stack.
    """
    from . import studio
    port = args.port or studio.DEFAULT_PORT
    url = "http://%s:%d/" % (studio.DEFAULT_HOST, port)
    state = playback.available_backends()
    if not state["emulator"]["available"]:
        print("warning: the emulator playback backend is not built, so "
              "nothing will be audible.")
        print("         run `make gme` first. %s"
              % state["emulator"]["why_not"])
    httpd, _thread = studio.serve(port=port)
    print("NMT Studio on %s" % url)
    print("  serving %d composition(s) from music/"
          % len(studio.compositions()))
    print("  bound to %s only -- not reachable from other machines"
          % studio.DEFAULT_HOST)
    print("  press Ctrl-C to stop")
    if not args.no_browser:
        from . import platform as plat
        plat.open_browser(url)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")
    finally:
        httpd.server_close()
    return 0


def _channels_to_mute(args):
    """--solo and --mute resolved into the set of channels to silence."""
    names = [c for c in playback.CHANNELS if c != "dmc"]
    if getattr(args, "solo", None):
        if args.solo not in names:
            raise playback.PlaybackError(
                "unknown channel %r; choose from %s"
                % (args.solo, ", ".join(names)))
        # DMC is muted too: it should be silent anyway, and soloing a channel
        # means that channel alone.
        return [c for c in playback.CHANNELS if c != args.solo]
    for channel in args.mute:
        if channel not in names:
            raise playback.PlaybackError(
                "unknown channel %r; choose from %s"
                % (channel, ", ".join(names)))
    return list(args.mute)


def _play(args):
    loops = 30 if args.loop else args.loops
    render, info, played, why_not = produce.play(
        args.source, loops=loops, mute=_channels_to_mute(args),
        force=args.rebuild, keep=args.keep)
    print("%s: %.1f s, %s, artifact %s"
          % (args.source, render.seconds, render.provenance,
             "cached" if info["cached"] else "rebuilt"))
    for note in render.notes:
        print("  %s" % note)
    if played:
        print("  played through the host audio device")
    else:
        print("  NOT PLAYED: %s" % why_not)
        print("  the audio was rendered and kept; auditioning on this host "
              "cannot be confirmed")
    return 0 if played else 3


def _render(args):
    render, info = produce.render(
        args.source, loops=args.loops, mute=_channels_to_mute(args),
        rate=args.rate, force=args.rebuild, fade_msec=args.fade_ms)
    path = render.write_wav(args.output)
    print("%s: %.1f s, %d Hz, %s"
          % (path, render.seconds, render.rate, render.provenance))
    for note in render.notes:
        print("  %s" % note)
    if args.json_out:
        report = render.report()
        report["cache"] = {"reused": info["cached"], "key": info["key"]}
        pathlib.Path(args.json_out).write_text(
            json.dumps(report, indent=2) + "\n")
        print("  wrote %s" % args.json_out)
    return 0


def _inspect(args):
    score = _load(args.source)
    flat = score.flatten()
    notes = sum(1 for evs in flat.values() for e in evs if e.kind == "note")
    report = {
        "source": str(args.source),
        "asset_id": score.asset_id,
        "title": score.title,
        "author": score.author,
        "revision": score.source_revision,
        "tempo_bpm": score.tempo_bpm,
        "time_signature": score.time_signature,
        "key": score.key,
        "length_frames": score.length_frames,
        "loop_frame": score.loop_frame,
        "seconds": round(score.length_frames / playback.NTSC_FPS, 3),
        "total_notes": notes,
        "channels": sorted(k for k, v in flat.items() if v),
        "instruments": [i.name for i in score.instruments],
        "phrases": sorted(score.phrases),
        "backends": playback.available_backends(),
    }
    print("%s -- %s" % (report["title"] or "(untitled)",
                        report["asset_id"] or "(no asset id)"))
    print("  tempo           %s BPM, %s" % (report["tempo_bpm"],
                                            report["time_signature"]))
    print("  length          %d frames, %.2f s (loop at %d)"
          % (report["length_frames"], report["seconds"],
             report["loop_frame"]))
    print("  notes           %d across %s"
          % (notes, ", ".join(report["channels"])))
    print("  instruments     %d: %s" % (len(report["instruments"]),
                                        ", ".join(report["instruments"])))
    if report["phrases"]:
        print("  phrases         %d reusable" % len(report["phrases"]))
    for name, state in report["backends"].items():
        print("  backend %-8s %s (%s)"
              % (name, "available" if state["available"] else "UNAVAILABLE",
                 state["why_not"] or state["provenance"]))
    if args.json_out:
        pathlib.Path(args.json_out).write_text(
            json.dumps(report, indent=2) + "\n")
        print("  wrote %s" % args.json_out)
    return 0


def _import_fstext(args):
    """Import FamiStudio Text, strict by default (HMP-4 section 7)."""
    try:
        result = import_fstext.import_file(
            args.source, lossy=args.allow_lossy,
            max_timing_error_frames=args.max_timing_error,
            application_source=args.from_application)
    except import_fstext.ImportRefused as exc:
        sys.stderr.write("REFUSED: %s\n" % exc.diagnostic)
        sys.stderr.write(
            "This is the strict production import mode. Re-run with "
            "--allow-lossy to record the loss and continue, which is a "
            "deliberate choice and is reported.\n")
        return 2
    except (import_fstext.ImportError_, ir.IRError) as exc:
        sys.stderr.write("error: %s\n" % exc)
        return 2
    pathlib.Path(args.out).write_text(result.score.to_json())
    print("%s: %s, %d frames, %d instrument(s), channels %s"
          % (args.out, result.classification, result.score.length_frames,
             len(result.score.instruments),
             ",".join(sorted(result.score.channels))))
    print("  APPLICATION QUALIFICATION: %s"
          % result.report()["application_qualification"])
    if result.losses:
        print("  %d recorded loss(es) under --allow-lossy:" % len(result.losses))
        for loss in result.losses:
            print("    %s" % loss)
    if result.stats.get("groove_uniform") is False:
        print("  groove %s is uneven; maximum timing error %d frame(s)"
              % (result.stats.get("groove"),
                 result.stats.get("max_timing_error_frames", 0)))
    if args.json_out:
        pathlib.Path(args.json_out).write_text(
            json.dumps(result.report(), indent=2, sort_keys=True))
        print("  wrote %s" % args.json_out)
    return 0


def _compare(args):
    """Semantic comparison; exit 1 on a material difference."""
    try:
        left, right = _load(args.left), _load(args.right)
    except (mml.MMLError, ir.IRError) as exc:
        sys.stderr.write("error: %s\n" % exc)
        return 2
    if right.channels and left.phrases:
        left = left.flat_score()
    report = compare.compare(left, right,
                             frame_tolerance=args.frame_tolerance)
    print("equivalence: %s" % report["equivalence"])
    print("  %s" % report["summary"])
    for group, label in (("material_differences", "MATERIAL"),
                         ("tolerated_differences", "tolerated"),
                         ("cosmetic_differences", "cosmetic")):
        for d in report[group][:12]:
            print("  %-10s %-9s @%-6s %s.%s: %r vs %r"
                  % (label, d["channel"] or "-", d["frame"], d["kind"],
                     d["field"], d["left"], d["right"]))
    print("  PLAYBACK equivalence is not established here: it requires "
          "comparing register traffic from two built ROMs.")
    if args.json_out:
        pathlib.Path(args.json_out).write_text(
            json.dumps(report, indent=2, sort_keys=True))
        print("  wrote %s" % args.json_out)
    return 1 if report["material_differences"] else 0


def _report(score):
    print("  title           %s" % (score.title or "(untitled)"))
    print("  asset_id        %s" % (score.asset_id or "(none)"))
    print("  tempo           %g BPM, %s, %d ticks/beat"
          % (score.tempo_bpm, score.time_signature, score.ticks_per_beat))
    print("  length          %d frames (%.2f s at 60.0988 Hz)"
          % (score.length_frames, score.length_frames / ir.NTSC_FRAME_HZ))
    print("  loop            %s"
          % ("frame %d" % score.loop_frame if score.loop_frame is not None
             else "none (plays once)"))
    stats = getattr(score, "compile_stats", {}) or {}
    if "frame_grid" in stats:
        g = stats["frame_grid"]
        print("  frame grid      ON: %g BPM requested, %g BPM realised "
              "(%d frames per beat)"
              % (g["requested_bpm"], g["realised_bpm"], g["frames_per_beat"]))
    for warning in stats.get("warnings", []):
        print("  WARNING         %s" % warning)
    print("  phrases         %d" % len(score.phrases))
    for key in sorted(score.phrases):
        p = score.phrases[key]
        uses = sum(i.repeat for items in score.channels.values()
                   for i in items
                   if i.kind == "call" and "%s@%s" % (i.phrase, p.channel) == key)
        print("    %-22s %-9s %4d frames, %2d events, used %d time(s)"
              % (p.name, p.channel, p.length_frames, len(p.events), uses))
    if "reuse" in stats:
        r = stats["reuse"]
        total = r["call_frames"] + r["inline_frames"]
        share = (100.0 * r["call_frames"] / total) if total else 0.0
        print("  reuse           %d call(s) over %d phrase(s); %.0f%% of "
              "channel-frames come from a phrase"
              % (r["calls"], r["phrases"], share))
    print("  instruments     %d" % len(score.instruments))
    for inst in score.instruments:
        bits = []
        for field in ("volume", "duty", "arpeggio", "pitch"):
            env = getattr(inst, field)
            if env:
                bits.append("%s[%d]" % (field, len(env.values)))
        print("    %-16s %-9s %s" % (inst.name, inst.wave,
                                     " ".join(bits) or "(no envelopes)"))
    flat = score.flatten()
    for chan in ir.CHANNELS:
        evs = flat.get(chan)
        if not evs:
            continue
        kinds = {}
        for e in evs:
            kinds[e.kind] = kinds.get(e.kind, 0) + 1
        items = score.channels.get(chan, [])
        shape = "%d item(s): %d call, %d inline" % (
            len(items), sum(1 for i in items if i.kind == "call"),
            sum(1 for i in items if i.kind == "events"))
        print("  %-10s %4d events  %s"
              % (chan, len(evs),
                 " ".join("%s=%d" % kv for kv in sorted(kinds.items()))))
        print("  %-10s %s" % ("", shape))


if __name__ == "__main__":
    raise SystemExit(main())
