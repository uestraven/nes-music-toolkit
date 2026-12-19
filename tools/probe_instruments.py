#!/usr/bin/env python3
"""Report, per channel, which instrument the COMPILED DATA selects and where.

This reads the emitted assembly rather than the score, because the question
HMP-5-R2 exists to answer is not "what does the composition say" but "what did
the compiler actually put in the stream". A channel-level `@instrument` used to
compile to nothing at all, and nothing in the score would have told you.

Two readings are produced for each channel:

  expected  the instrument the SCORE has in effect, derived from the flattened
            event list -- at frame 0, at the loop frame, and at the end.
  emitted   every instrument-select opcode in the channel's own stream, with
            the label it sits under, so a selection that is missing or sits on
            the wrong side of the loop label is visible.

A select opcode is `$80 | (index << 1)`, i.e. an even byte with bit 7 set and
bit 0 clear. Bit 0 set is an empty-run count instead, so the two are
distinguished here exactly as the engine distinguishes them.

Usage: probe_instruments.py <composition.nmt|score.json> [...]
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from nmt import emit_famistudio as emit_fs   # noqa: E402
from nmt import ir, mml                      # noqa: E402

CHANNELS = ("pulse1", "pulse2", "triangle", "noise", "dpcm")


def load(path):
    if path.endswith(".json"):
        return ir.Score.from_json(open(path).read())
    return mml.parse_file(path)


def selects_in(text, chan, prefix="fsd", song=0):
    """Every select opcode in one channel's stream, with its current label.

    The stream runs from `<prefix>_song<n>_<chan>:` to the next channel label
    or the end of the data; phrase bodies live under their own labels and are
    reported separately by `phrase_selects`.
    """
    head = "%s_song%d_%s:" % (prefix, song, chan)
    lines = text.splitlines()
    try:
        start = next(i for i, l in enumerate(lines) if l.strip() == head)
    except StopIteration:
        return None
    out = []
    label = head.rstrip(":")
    for line in lines[start + 1:]:
        s = line.strip()
        if s.endswith(":") and not s.startswith(";"):
            name = s[:-1]
            if name.startswith("%s_song%d_" % (prefix, song)) \
                    and not name.startswith(head[:-1]):
                break                      # the next channel's stream
            if not name.startswith(head[:-1]):
                break                      # phrase or envelope table
            label = name
            continue
        m = re.match(r"\.byte\s+(.*)$", s)
        if not m:
            if s.startswith(".word") or not s or s.startswith(";"):
                continue
            continue
        for tok in m.group(1).split(","):
            tok = tok.strip()
            if not tok.startswith("$"):
                continue
            val = int(tok[1:], 16)
            if val & 0x80 and not (val & 0x01):
                out.append((label, (val & 0x7F) >> 1))
    return out


def phrase_selects(text, chan, prefix="fsd"):
    """Selects inside each phrase body this channel can reference.

    A phrase is compiled once under its own label, so an instrument written
    INSIDE a pattern lands here and not in the channel stream. Both placements
    are legitimate and the two readings together are what tells you whether a
    channel selects at all.
    """
    lines = text.splitlines()
    out = {}
    label = None
    for line in lines:
        s = line.strip()
        if s.endswith(":") and not s.startswith(";"):
            name = s[:-1]
            label = name if name.startswith("%s_phrase_" % prefix) \
                and name.endswith("_" + chan) else None
            continue
        if label is None:
            continue
        m = re.match(r"\.byte\s+(.*)$", s)
        if not m:
            continue
        for tok in m.group(1).split(","):
            tok = tok.strip()
            if tok.startswith("$"):
                val = int(tok[1:], 16)
                if val & 0x80 and not (val & 0x01):
                    out.setdefault(label, []).append((val & 0x7F) >> 1)
    return out


def expected(score, chan):
    flat = [e for e in score.flatten().get(chan, []) if e.kind == "instrument"]
    at = {}
    for name, frame in (("frame_0", 0),
                        ("loop_frame", score.loop_frame),
                        ("end", score.length_frames)):
        if frame is None:
            at[name] = None
            continue
        held = None
        for e in flat:
            if e.frame <= frame:
                held = e.instrument
        at[name] = held
    at["selections"] = [(e.frame, e.instrument) for e in flat]
    return at


def main(argv):
    if not argv:
        print(__doc__.strip())
        return 2
    bad = 0
    for path in argv:
        score = load(path)
        text = emit_fs.emit(score)
        names = [i.name for i in score.instruments]
        print("== %s  loop_frame=%s length=%d"
              % (path, score.loop_frame, score.length_frames))
        for chan in CHANNELS:
            if not score.channels.get(chan):
                continue
            exp = expected(score, chan)
            got = selects_in(text, chan)
            emitted = [(lbl, names[idx] if idx < len(names) else "?%d" % idx)
                       for lbl, idx in (got or [])]
            print("   %-8s score: %s" % (chan, exp["selections"]))
            print("   %-8s held:  frame0=%s loop=%s end=%s"
                  % ("", exp["frame_0"], exp["loop_frame"], exp["end"]))
            print("   %-8s data:  %s" % ("", emitted))
            inphrase = phrase_selects(text, chan)
            if inphrase:
                print("   %-8s phrase:%s" % ("", {
                    k.replace("fsd_phrase_", ""):
                        [names[i] if i < len(names) else "?%d" % i for i in v]
                    for k, v in inphrase.items()}))
            if exp["selections"] and not emitted and not inphrase:
                print("   %-8s ** NO SELECT EMITTED **" % "")
                bad += 1
        print()
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
