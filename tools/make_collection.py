#!/usr/bin/env python3
"""Compile several compositions into one multi-song production collection.

HMP-2 section 10. The index map is printed and written out, because the index
is the game's contract with the data and an out-of-range index plays nothing at
all and reports nothing -- see nmt/collection.py for the trace of the runtime's
own arithmetic.

    python3 -I tools/make_collection.py --name soundtrack \\
        --out build/gen/soundtrack.s music/demo_*.nmt
"""
import argparse
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from nmt import collection, instrument as inst_mod   # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("sources", nargs="+")
    ap.add_argument("--name", default="collection")
    ap.add_argument("--out", required=True)
    ap.add_argument("--json-out")
    ap.add_argument("--library", default="instruments")
    args = ap.parse_args()

    library = inst_mod.Library.load(ROOT / args.library)
    coll = collection.Collection(name=args.name)
    for src in args.sources:
        coll.add_file(ROOT / src, library=library)

    try:
        text = coll.emit()
    except collection.CollectionError as exc:
        sys.stderr.write("error: %s\n" % exc)
        return 2

    out = ROOT / args.out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text)

    stats = coll.stats
    savings = coll.savings()
    print("collection %r: %d song(s), %d shared instrument(s), "
          "%d envelope(s), %d bytes"
          % (stats["name"], stats["songs"], stats["instruments"],
             stats["envelopes"], stats["total_data_bytes"]))
    print("  %-4s %-22s %-28s %7s %8s" % ("idx", "song id", "title", "frames",
                                          "bytes"))
    for song_id, info in sorted(stats["per_song"].items(),
                                key=lambda kv: kv[1]["index"]):
        print("  %-4d %-22s %-28s %7d %8d"
              % (info["index"], song_id, info["title"][:28],
                 info["length_frames"],
                 info["phrase_bytes"] + info["channel_bytes"]))
    print("  separate builds would be %d bytes; sharing saved %d (%.1f%%)"
          % (savings["separate_total_bytes"], savings["saved_bytes"],
             savings["saved_percent"]))
    print("  wrote %s" % out.relative_to(ROOT).as_posix())

    if args.json_out:
        doc = dict(stats)
        doc["savings"] = savings
        path = ROOT / args.json_out
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(doc, indent=2, sort_keys=True))
        print("  wrote %s" % path.relative_to(ROOT).as_posix())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
