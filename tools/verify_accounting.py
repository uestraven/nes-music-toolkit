#!/usr/bin/env python3
"""Check every reported byte count against the ASSEMBLED segment size.

HMP-2-R1 §2 makes assembled or linked segment sizes the independent accounting
authority, and it does so because the reported figures were wrong twice over:

  * each instrument record is `.word v, a, d, p` — four SIXTEEN-BIT envelope
    pointers, so **eight** bytes, and it was counted as four. That halved every
    instrument-table figure in the capacity model and in the deduplication
    savings;
  * the emitter's `total_data_bytes` counted only phrases, channels and
    envelopes, omitting the header, the song record, the instrument table, the
    sample stub and the tempo envelope — 58 bytes for a four-instrument song,
    which is 14% of it.

Neither was detectable from the compiler's own numbers, because the compiler
was the thing that was wrong. ld65 is not: it reports the size of the segment
it actually produced. So this tool compiles, links, reads the map, and compares.

A disagreement is a FAILURE, not a warning. A size figure that nobody has
checked against an assembler is an estimate, and HMP-2-R1 §2 asks for exactly
that distinction to stop being blurred.

    python3 -I tools/verify_accounting.py
"""
import argparse
import json
import pathlib
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT))

import benchlib                                              # noqa: E402
from nmt import collection, emit_famistudio as fs, mml       # noqa: E402

PY = [sys.executable, "-I"]

SONGS = ["music/demo_village.nmt", "music/demo_overworld.nmt",
         "music/demo_battle.nmt", "music/demo_character.nmt",
         "music/demo_dungeon.nmt", "music/demo_wayfarer.nmt",
         "music/bench1_quartet.nmt", "music/bench3_patterns.nmt",
         "music/bench7_expression.nmt"]


class AccountingError(Exception):
    pass


def _link(name, source_text):
    """Assemble and link one music-data source, returning its segment sizes."""
    gen = ROOT / "build/gen/accounting"
    gen.mkdir(parents=True, exist_ok=True)
    path = gen / ("%s.s" % name)
    path.write_text(source_text)
    proc = subprocess.run(
        PY + ["tools/build_bench.py", "--name", "acct-%s" % name,
              "--include-dir", "third_party/famistudio",
              "--source", "bench/src/header.s",
              "--source", "bench/src/harness.s",
              "--source", str(path.relative_to(ROOT)),
              "--define", "BENCH_NO_SFX=1",
              "--source", "bench/src/shim_famistudio.s"],
        cwd=ROOT, capture_output=True, text=True)
    if proc.returncode != 0:
        raise AccountingError("link failed for %s:\n%s%s"
                              % (name, proc.stdout, proc.stderr))
    mapfile = ROOT / "build/bench" / ("acct-%s" % name) / ("acct-%s.map" % name)
    segments, _exports = benchlib.parse_map(mapfile)
    return segments


def check_song(source, verbose=True):
    score = mml.parse_file(ROOT / source)
    emitter = fs.FamiStudioEmitter(score, name="bench")
    text = emitter.emit()
    name = pathlib.Path(source).stem.replace("_", "-")
    segments = _link(name, text)
    assembled = segments.get("MUSICDATA", {}).get("size", 0)
    reported = emitter.stats["total_data_bytes"]
    row = {
        "source": source,
        "instruments": len(score.instruments),
        "reported": reported,
        "assembled": assembled,
        "difference": reported - assembled,
        "breakdown": {
            "phrases": emitter.stats["phrase_bytes"],
            "channels": emitter.stats["channel_bytes"],
            "envelopes": emitter.stats["envelope_bytes"],
            "instrument_table": emitter.stats["instrument_table_bytes"],
            "fixed_overhead": emitter.stats["fixed_overhead_bytes"],
        },
    }
    if verbose:
        print("  %-30s reported %5d  assembled %5d  %s"
              % (pathlib.Path(source).stem, reported, assembled,
                 "OK" if reported == assembled
                 else "MISMATCH %+d" % (reported - assembled)))
    if reported != assembled:
        raise AccountingError(
            "%s: the compiler reports %d bytes of music data and ld65 "
            "assembled %d (%+d). The assembled size is the authority. "
            "Breakdown: %s"
            % (source, reported, assembled, reported - assembled,
               row["breakdown"]))
    return row


def check_collection(sources, name="acctcoll", verbose=True):
    # The collection must be NAMED `bench`, because it exports
    # `music_data_<name>` and the benchmark shim imports `music_data_bench`.
    # `name` only distinguishes the link directory.
    coll = collection.build([ROOT / s for s in sources], name="bench")
    text = coll.emit()
    segments = _link(name, text)
    assembled = segments.get("MUSICDATA", {}).get("size", 0)
    reported = coll.stats["total_data_bytes"]
    if verbose:
        print("  %-30s reported %5d  assembled %5d  %s"
              % ("collection of %d" % len(sources), reported, assembled,
                 "OK" if reported == assembled
                 else "MISMATCH %+d" % (reported - assembled)))
    if reported != assembled:
        raise AccountingError(
            "collection %r: the compiler reports %d bytes and ld65 assembled "
            "%d (%+d). Songs %d, instruments %d, instrument table %d, song "
            "table %d"
            % (name, reported, assembled, reported - assembled,
               coll.stats["songs"], coll.stats["instruments"],
               coll.stats["instrument_table_bytes"],
               coll.stats["song_table_bytes"]))
    return {
        "sources": list(sources),
        "songs": coll.stats["songs"],
        "instruments": coll.stats["instruments"],
        "reported": reported,
        "assembled": assembled,
        "difference": reported - assembled,
    }


def check_instrument_record_size(verbose=True):
    """Prove the eight-byte instrument record from the assembler.

    Two otherwise identical songs differing only in instrument count must
    differ in assembled size by exactly `INSTRUMENT_RECORD_BYTES` per extra
    instrument, plus whatever envelopes the extra instrument interns. The
    envelopes are held equal by giving the second instrument the SAME envelopes
    as the first, which the envelope pool then shares, leaving the record size
    as the only difference.
    """
    one = ('@instrument A\n  wave = pulse\n  volume = 9 8 7\nend\n'
           'PULSE1: @A o4 c4 d4\n')
    two = ('@instrument A\n  wave = pulse\n  volume = 9 8 7\nend\n'
           '@instrument B\n  wave = pulse\n  volume = 9 8 7\nend\n'
           'PULSE1: @A o4 c4 @B d4\n')
    sizes = []
    for n, text in (("inst1", one), ("inst2", two)):
        score = mml.parse_string(text, source="<accounting>",
                                 search_root=str(ROOT))
        emitter = fs.FamiStudioEmitter(score, name="bench")
        segments = _link(n, emitter.emit())
        sizes.append(segments.get("MUSICDATA", {}).get("size", 0))
    delta = sizes[1] - sizes[0]
    if verbose:
        print("  %-30s one instrument %d, two %d, delta %d"
              % ("instrument record size", sizes[0], sizes[1], delta))
    # The second song also carries one extra instrument-select byte in its
    # channel stream, so the delta is the record size plus one.
    expected = fs.INSTRUMENT_RECORD_BYTES + 1
    if delta != expected:
        raise AccountingError(
            "adding one instrument with identical envelopes changed the "
            "assembled size by %d bytes; the instrument record is declared as "
            "%d bytes and the extra instrument-select byte makes %d"
            % (delta, fs.INSTRUMENT_RECORD_BYTES, expected))
    return {"one_instrument": sizes[0], "two_instruments": sizes[1],
            "delta": delta, "instrument_record_bytes":
                fs.INSTRUMENT_RECORD_BYTES}


def check_budget_rejection(verbose=True):
    """A collection whose TRUE size exceeds its budget must be refused.

    HMP-2-R1 §2 asks for a negative control showing that an otherwise
    underestimated collection is rejected once its real size is counted. The
    budget is set between the old understated figure and the true one, so this
    test passes only while the accounting is correct: with the pre-R1
    arithmetic the same collection measured smaller and slipped through.
    """
    sources = [ROOT / s for s in SONGS[:5]]
    coll = collection.Collection(name="budgetprobe")
    for src in sources:
        coll.add_file(src)
    true_size = collection.Collection(name="sizing")
    for src in sources:
        true_size.add_file(src)
    true_size.emit()
    actual = true_size.stats["total_data_bytes"]

    # What the pre-R1 arithmetic would have reported: four bytes per
    # instrument instead of eight, and no fixed overhead counted per song.
    understated = actual - (fs.INSTRUMENT_RECORD_BYTES // 2) \
        * true_size.stats["instruments"]
    budget = (actual + understated) // 2
    if not (understated <= budget < actual):
        raise AccountingError(
            "the probe budget %d does not sit between the understated figure "
            "%d and the true size %d, so this control proves nothing"
            % (budget, understated, actual))

    coll.data_budget_bytes = budget
    try:
        coll.emit()
    except collection.CollectionError as exc:
        if verbose:
            print("  %-30s refused at a %d-byte budget (true size %d, the "
                  "pre-R1 arithmetic would have reported %d)"
                  % ("budget rejection", budget, actual, understated))
        return {"budget": budget, "true_size": actual,
                "understated_size": understated, "refused": True,
                "message": str(exc)}
    raise AccountingError(
        "a collection of %d bytes was accepted against a %d-byte budget; with "
        "the pre-R1 accounting it would have measured %d and slipped through, "
        "which is the defect this control exists to catch"
        % (actual, budget, understated))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json-out")
    args = ap.parse_args()
    report = {"songs": [], "collections": []}
    print("reported byte counts against ASSEMBLED segment sizes")
    try:
        for source in SONGS:
            report["songs"].append(check_song(source))
        report["collections"].append(check_collection(SONGS[:5]))
        report["collections"].append(check_collection(
            SONGS[:2], name="acctpair"))
        report["instrument_record"] = check_instrument_record_size()
        report["budget_control"] = check_budget_rejection()
    except AccountingError as exc:
        print("\nACCOUNTING VERIFICATION FAILED:\n%s" % exc)
        return 1
    if args.json_out:
        out = ROOT / args.json_out
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, indent=2, sort_keys=True))
        print("wrote %s" % out.relative_to(ROOT).as_posix())
    print("\n%d song(s) and %d collection(s) agree with the assembler to the "
          "byte; the instrument record is %d bytes; the budget control refused "
          "an over-budget collection"
          % (len(report["songs"]), len(report["collections"]),
             fs.INSTRUMENT_RECORD_BYTES))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
