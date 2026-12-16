#!/usr/bin/env python3
"""`nmt` -- the toolkit's host-side command line.

    nmt compile   SOURCE.nmt -o OUT.json        composition -> canonical IR
    nmt validate  SOURCE.nmt|IR.json            parse and check, report only
    nmt famistudio IR.json -o OUT.s             IR -> FamiStudio engine data
    nmt fstext    IR.json -o OUT.txt            IR -> FamiStudio text format
    nmt report    IR.json                       human-readable score summary
"""
import argparse
import json
import pathlib
import sys

from . import ir, mml, emit_famistudio, emit_fstext


def _load(path):
    p = pathlib.Path(path)
    if p.suffix == ".json":
        return ir.Score.from_json(p.read_text())
    return mml.parse_file(p)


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

    args = ap.parse_args(argv)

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
