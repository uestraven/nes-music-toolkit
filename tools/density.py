#!/usr/bin/env python3
"""Report where a composition concentrates per-frame audio work.

WHY THIS EXISTS

Measuring one composition's CPU budget takes about five minutes: it compiles,
links four ROMs and emulates the song plus five loop passes. That is right for a
qualification gate and wrong for composing, because a Music Director revising a
bar needs to know in seconds whether the revision helped.

WHAT HMP-2 MEASURED, which is what this tool counts

The dearest frame in an arrangement is the one where several channels do
several things at once. Three independent ablations of `demo_battle` --
collapsing the drum kit to one instrument, halving its instrument changes, and
tying the harmony across bar lines -- each changed the measured peak by at most
7 cycles out of 3,897, because none of them changed how many channels attacked
on the same frame. Removing the noise channel, which did change it from four to
three, moved the peak from 3,533 to 3,137.

So three things are counted per frame, each of which costs the runtime real
work:

  * **note attacks** -- each one reloads an instrument's four envelope pointers
    and recomputes a period;
  * **phrase-reference starts** -- `@opcode_set_reference` falls through to
    `@read_byte`, so a channel beginning a reference does that dispatch AND the
    phrase's first row in the same frame;
  * **instrument changes** -- re-pointing the envelope set.

WHY THIS TOOL REPORTS NO CYCLE FIGURE

A first version did, from a straight line fitted to three measured points. It
was wrong in a way worth recording: it called `demo_wayfarer` over the hard
limit when that composition measures 2,861 cycles and passes. Attack count alone
does not explain the data -- `wayfarer`'s three-attack frame costs 2,582 while
`battle`'s three-attack frame costs 3,137, because the latter is also a phrase
boundary.

Fitting a model with one term per cost driver needs more measured points than
HMP-2 has, so this tool does not pretend to have one. It RANKS frames by the
work they ask for and leaves the cycles to `tools/cpu_budget.py`, which builds
and runs the ROM. Ranking is enough for its actual job: telling a composer
whether a revision reduced the concentration, and where the next worst frame is.

    python3 -I tools/density.py music/demo_battle.nmt
    python3 -I tools/density.py --compare old.nmt new.nmt
"""
import argparse
import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))

from nmt import ir, mml                                   # noqa: E402


def _load(source):
    source = pathlib.Path(source)
    if source.suffix == ".json":
        return ir.Score.from_json(source.read_text()), source
    return mml.parse_file(source), source


def _phrase_starts(score):
    """Absolute frames on which a channel begins a phrase REFERENCE.

    The first repetition at the loop point is NOT counted, because the emitter
    inlines it there so the loop jump lands on note data; it costs no
    `set_reference` dispatch. Counting it made this tool disagree with the
    emitter about the one frame the whole exercise is about.
    """
    out = {}
    for chan, items in score.channels.items():
        at = 0
        for item in items:
            if item.kind == "call":
                phrase = score.phrases["%s@%s" % (item.phrase, chan)]
                for r in range(item.repeat):
                    frame = at + r * phrase.length_frames
                    inlined = (score.loop_frame is not None
                               and frame == score.loop_frame and r == 0)
                    if not inlined:
                        out.setdefault(frame, []).append(chan)
            at += item.length_frames
    return out


def _hoisted_instruments(score):
    """Channels whose instrument selection sits BEFORE the loop label.

    The emitter hoists it when a channel uses exactly one instrument and the
    song loops from frame 0, so looping back does not re-select it. Those
    selections cost nothing at the seam and must not be counted there.
    """
    if score.loop_frame != 0:
        return set()
    out = set()
    flat = score.flatten()
    for chan, events in flat.items():
        used = {e.instrument for e in events if e.kind == "instrument"}
        first = next((e for e in events if e.kind == "instrument"), None)
        if len(used) == 1 and first is not None and first.frame == 0:
            out.add(chan)
    return out


def analyse(source):
    score, path = _load(source)
    flat = score.flatten()

    hoisted = _hoisted_instruments(score)
    attacks, changes = {}, {}
    for chan, events in flat.items():
        for ev in events:
            if ev.kind == "note":
                attacks.setdefault(ev.frame, []).append(chan)
            elif ev.kind == "instrument":
                # A hoisted selection sits before the loop label and costs
                # nothing on the frame it nominally occurs on.
                if chan in hoisted and ev.frame == score.loop_frame:
                    continue
                changes.setdefault(ev.frame, []).append(chan)
    starts = _phrase_starts(score)

    seam = score.loop_frame
    frames = sorted(set(attacks) | set(changes) | set(starts))
    rows = []
    for frame in frames:
        a = sorted(attacks.get(frame, []))
        s = sorted(starts.get(frame, []))
        c = sorted(changes.get(frame, []))
        # The rank is a WORK COUNT, not cycles: how many separate things the
        # runtime is asked to do on this frame. A phrase start is counted
        # because it costs an extra dispatch; whether it costs as much as an
        # attack is exactly what this tool declines to assert.
        rows.append({
            "frame": frame,
            "attacks": len(a),
            "attack_channels": a,
            "phrase_starts": len(s),
            "phrase_start_channels": s,
            "instrument_changes": len(c),
            "instrument_change_channels": c,
            "work_items": len(a) + len(s) + len(c),
            "is_loop_seam": seam is not None and frame == seam,
        })

    peak_attacks = max((r["attacks"] for r in rows), default=0)
    peak_work = max((r["work_items"] for r in rows), default=0)
    histogram = {}
    for r in rows:
        histogram[r["attacks"]] = histogram.get(r["attacks"], 0) + 1

    dearest = sorted(rows, key=lambda r: (-r["work_items"], r["frame"]))
    return {
        "source": path.as_posix(),
        "asset_id": score.asset_id,
        "title": score.title,
        "length_frames": score.length_frames,
        "loop_frame": score.loop_frame,
        "channels_used": sorted(k for k, v in flat.items() if v),
        "peak_coincident_attacks": peak_attacks,
        "peak_work_items": peak_work,
        "frames_at_peak_attacks": sum(1 for r in rows
                                      if r["attacks"] == peak_attacks),
        "attack_histogram": histogram,
        "dearest_frames": dearest[:10],
        "note": "A WORK COUNT, not a cycle figure. The authoritative CPU "
                "measurement is tools/cpu_budget.py, which builds and runs the "
                "ROM. See the module docstring for why no cycle estimate is "
                "offered.",
    }


def report(r, verbose=True):
    print("%s (%s)" % (r["asset_id"] or r["source"], r["title"]))
    print("  channels used             %s" % ", ".join(r["channels_used"]))
    print("  peak coincident attacks  %d, on %d frame(s)"
          % (r["peak_coincident_attacks"], r["frames_at_peak_attacks"]))
    print("  peak work items          %d" % r["peak_work_items"])
    print("  attack histogram         %s"
          % ", ".join("%d ch on %d frame(s)" % (k, v)
                      for k, v in sorted(r["attack_histogram"].items())))
    if verbose:
        print("  dearest frames (by work items):")
        for w in r["dearest_frames"][:6]:
            bits = []
            if w["attacks"]:
                bits.append("%d attack(s) [%s]"
                            % (w["attacks"], ",".join(w["attack_channels"])))
            if w["phrase_starts"]:
                bits.append("%d phrase start(s)" % w["phrase_starts"])
            if w["instrument_changes"]:
                bits.append("%d instrument change(s)"
                            % w["instrument_changes"])
            tail = "  [LOOP SEAM]" if w["is_loop_seam"] else ""
            print("    frame %5d  work %2d: %s%s"
                  % (w["frame"], w["work_items"], "; ".join(bits), tail))
    print("  %s" % r["note"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("sources", nargs="+")
    ap.add_argument("--compare", action="store_true",
                    help="treat the sources as before/after pairs")
    ap.add_argument("--json-out")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args()

    reports = [analyse(s) for s in args.sources]
    if args.compare and len(reports) == 2:
        a, b = reports
        print("%-28s %8s %8s %8s" % ("", "before", "after", "change"))
        for label, key in (("peak coincident attacks",
                            "peak_coincident_attacks"),
                           ("frames at peak", "frames_at_peak_attacks"),
                           ("peak work items", "peak_work_items")):
            delta = b[key] - a[key]
            print("%-28s %8d %8d %+8d" % (label, a[key], b[key], delta))
        print()
    for r in reports:
        report(r, verbose=not args.quiet)
        print()
    if args.json_out:
        out = ROOT / args.json_out
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(reports, indent=2, sort_keys=True))
        print("wrote %s" % out.relative_to(ROOT).as_posix())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
