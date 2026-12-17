#!/usr/bin/env python3
"""Measured soundtrack storage capacity planning.

HMP-2 section 11 asks for a realistic storage model for a 15-25 hour NES JRPG,
and says in terms: "Do not assume that short diagnostic compositions accurately
represent full-length RPG music" and "Use actual compiled artifacts rather than
theoretical compression estimates."

So every figure here is produced by COMPILING. The per-track sizes come from
the fourteen compositions that exist, split into the diagnostic benchmarks and
the five demonstration arrangements, and reported separately -- because the
benchmarks were written to stress one feature each and are NOT representative
of production music, which is exactly the assumption section 11 forbids.

THE THREE HARD LIMITS, each derived rather than assumed
======================================================

  * **8,192 bytes per PRG bank.** MMC3 switches 8 KiB windows.
  * **18 songs per collection.** `famistudio_music_play` computes the song
    record offset as `14 * index + 5` and, in a five-channel build, leaves it in
    the Y register alone. Index 18 needs 257 and wraps. See
    `nmt/collection.py` for the trace.
  * **The runtime must be reachable from wherever it is called.** The 2,757-byte
    runtime lives in a FIXED bank in every configuration measured so far, so it
    is paid once, not once per bank. A design that put it in a switchable bank
    would pay it per bank, and that cost is modelled here as the alternative so
    the saving is visible.

WHAT THIS IS NOT
================

These are PLANNING SCENARIOS at 30, 50, 75 and 100 tracks, not approved
soundtrack counts, and no mapper change, bank reservation or engine allocation
is proposed or authorised by any of it (HMP-2 sections 11 and 22).
"""
import argparse
import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT))

from nmt import collection, mml, emit_famistudio, sfx as sfx_mod  # noqa: E402

BANK_BYTES = 8192
RUNTIME_BYTES = 2757            # measured, HMP-1; AUDIOCODE + AUDIORO
RUNTIME_ZP = 8
RUNTIME_RAM = 201
TRAMPOLINE_BYTES = 41

SCENARIOS = (30, 50, 75, 100)

# The five arrangements are the representative production material; the
# diagnostics are kept separate and never used to drive a projection.
DEMONSTRATIONS = [
    "music/demo_village.nmt",
    "music/demo_overworld.nmt",
    "music/demo_battle.nmt",
    "music/demo_character.nmt",
    "music/demo_dungeon.nmt",
    "music/demo_wayfarer.nmt",
]
DIAGNOSTICS = [
    "music/bench1_quartet.nmt",
    "music/bench2_envelopes.nmt",
    "music/bench3_patterns.nmt",
    "music/bench4_vibrato.nmt",
    "music/bench6_stress.nmt",
    "music/bench7_expression.nmt",
    "music/bench8_relative.nmt",
]


def measure(paths):
    """Compile each composition on its own and record what it costs."""
    out = []
    for path in paths:
        score = mml.parse_file(ROOT / path)
        emitter = emit_famistudio.FamiStudioEmitter(score, name="probe")
        emitter.emit()
        out.append({
            "source": path,
            "title": score.title,
            "length_frames": score.length_frames,
            "seconds": round(score.length_frames / 60.0988, 1),
            "instruments": len(score.instruments),
            "phrases": len(score.phrases),
            "phrase_bytes": emitter.stats["phrase_bytes"],
            "channel_bytes": emitter.stats["channel_bytes"],
            "envelope_bytes": emitter.stats["envelope_bytes"],
            "total_data_bytes": emitter.stats["total_data_bytes"],
        })
    return out


def _stats(values):
    ordered = sorted(values)
    n = len(ordered)
    return {
        "count": n,
        "min": ordered[0],
        "median": ordered[n // 2],
        "mean": round(sum(ordered) / n, 1),
        "max": ordered[-1],
    }


def build_model():
    demos = measure(DEMONSTRATIONS)
    diags = measure(DIAGNOSTICS)

    # The real collection of the five arrangements, compiled, so the sharing
    # figures are observed rather than extrapolated.
    coll = collection.build(DEMONSTRATIONS[:5], name="capacity_probe")
    savings = coll.savings()

    sfx_catalog = sfx_mod.SfxLibrary.load(ROOT / "sfx").catalog()
    sfx_bytes = sfx_catalog["total_stream_bytes"] + sfx_catalog["table_bytes"]

    demo_sizes = [d["total_data_bytes"] for d in demos]
    per_track_separate = _stats(demo_sizes)

    # The marginal cost of one more track INSIDE a collection: the collection's
    # size minus what the songs would cost separately tells how much of each
    # track's data was shared, and the per-track figure that follows is the one
    # a projection should use.
    in_collection_per_track = round(
        savings["collection_total_bytes"] / savings["songs"], 1)

    model = {
        "measured_per_track": {
            "demonstrations_standalone": per_track_separate,
            "demonstrations_in_one_collection_per_track":
                in_collection_per_track,
            "diagnostics_standalone": _stats(
                [d["total_data_bytes"] for d in diags]),
            "note": "The diagnostics are reported for completeness and are "
                    "NOT used in any projection: each was written to stress "
                    "one language feature and bench6 is deliberately "
                    "over-budget, so they are not representative of production "
                    "music. HMP-2 section 11 explicitly forbids assuming they "
                    "are.",
        },
        "measured_sharing": savings,
        "sound_effects": {
            "effects": sfx_catalog["count"],
            "stream_bytes": sfx_catalog["total_stream_bytes"],
            "table_bytes": sfx_catalog["table_bytes"],
            "total_bytes": sfx_bytes,
        },
        "limits": {
            "bank_bytes": BANK_BYTES,
            "runtime_bytes": RUNTIME_BYTES,
            "runtime_zeropage_bytes": RUNTIME_ZP,
            "runtime_ram_bytes": RUNTIME_RAM,
            "trampoline_bytes": TRAMPOLINE_BYTES,
            "max_songs_per_collection":
                collection.MAX_SONGS_PER_COLLECTION,
            "song_record_bytes": collection.SONG_RECORD_BYTES,
            "collection_header_bytes": collection.COLLECTION_HEADER_BYTES,
        },
        "compositions": {"demonstrations": demos, "diagnostics": diags},
    }

    # ---- single bank ----------------------------------------------------
    per_track = in_collection_per_track
    free_in_data_bank = BANK_BYTES
    model["single_bank"] = {
        "assumption": "the runtime is in a FIXED bank, as measured in every "
                      "configuration so far, so a data bank carries only "
                      "music, effects and the song table",
        "bank_bytes": BANK_BYTES,
        "sound_effects_bytes": sfx_bytes,
        "bytes_for_music": free_in_data_bank - sfx_bytes,
        "tracks_by_size": int((free_in_data_bank - sfx_bytes) // per_track),
        "tracks_by_song_limit": collection.MAX_SONGS_PER_COLLECTION,
        "binding_limit": None,
    }
    by_size = model["single_bank"]["tracks_by_size"]
    by_count = collection.MAX_SONGS_PER_COLLECTION
    model["single_bank"]["tracks"] = min(by_size, by_count)
    model["single_bank"]["binding_limit"] = (
        "the 18-song index ceiling" if by_count < by_size
        else "the 8 KiB bank size")

    # ---- the alternative where the runtime is duplicated ----------------
    model["runtime_duplication"] = {
        "if_runtime_sits_in_each_data_bank": {
            "bytes_lost_per_bank": RUNTIME_BYTES,
            "bytes_for_music_per_bank": BANK_BYTES - RUNTIME_BYTES - sfx_bytes,
            "tracks_per_bank": int((BANK_BYTES - RUNTIME_BYTES - sfx_bytes)
                                   // per_track),
        },
        "measured_alternative": "the runtime is in a fixed bank and is paid "
                                "once. The far-call trampoline costs %d bytes "
                                "of fixed-bank space and %d cycles per frame, "
                                "measured at HMP-1."
                                % (TRAMPOLINE_BYTES, 123),
    }

    # ---- scenarios -------------------------------------------------------
    scenarios = []
    for tracks in SCENARIOS:
        collections_needed = -(-tracks // collection.MAX_SONGS_PER_COLLECTION)
        music_bytes = int(round(tracks * per_track))
        # Each collection carries its own header, song table and instrument
        # table; the per-track figure already includes a share of those, so the
        # bank count is driven by bytes and by the per-collection song ceiling
        # together.
        banks_by_bytes = -(-(music_bytes + sfx_bytes) // BANK_BYTES)
        banks = max(banks_by_bytes, collections_needed)
        scenarios.append({
            "tracks": tracks,
            "projected_music_bytes": music_bytes,
            "projected_music_kib": round(music_bytes / 1024.0, 1),
            "collections_needed": collections_needed,
            "banks_by_bytes": banks_by_bytes,
            "banks_required": banks,
            "bank_kib": round(banks * BANK_BYTES / 1024.0, 1),
            "bytes_free_in_last_bank":
                banks * BANK_BYTES - music_bytes - sfx_bytes,
            "binding_limit": ("the 18-song index ceiling"
                              if collections_needed > banks_by_bytes
                              else "total data size"),
            "projected_minutes": round(
                tracks * (sum(d["seconds"] for d in demos) / len(demos)) / 60.0,
                1),
        })
    model["scenarios"] = scenarios
    model["projection_basis"] = (
        "Projections use %g bytes per track, which is the MEASURED mean of the "
        "five demonstration arrangements compiled together as one collection "
        "(%d bytes for %d songs). Standalone they measure %s bytes "
        "(min/median/max), so a soundtrack built as separate blobs would need "
        "about %.0f%% more space than these figures show."
        % (per_track, savings["collection_total_bytes"], savings["songs"],
           "%d/%d/%d" % (per_track_separate["min"],
                         per_track_separate["median"],
                         per_track_separate["max"]),
           100.0 * savings["saved_bytes"] / savings["collection_total_bytes"]))
    model["length_caveat"] = (
        "The five arrangements average %.0f seconds. Full-length RPG cues are "
        "commonly two to four times that, and a track's compiled size grows "
        "with its DISTINCT material rather than with its duration -- a longer "
        "cue built from the same bars costs almost nothing more, while one "
        "that develops costs proportionally. A planning multiplier of 2x to 3x "
        "on the per-track figure is therefore prudent for cues intended to run "
        "two minutes or more, and that multiplier is a JUDGEMENT, not a "
        "measurement: nothing in this repository has measured a four-minute "
        "composition."
        % (sum(d["seconds"] for d in demos) / len(demos)))
    return model


def report(model):
    print("MEASURED PER-TRACK SIZE (compiled, not estimated)")
    s = model["measured_per_track"]["demonstrations_standalone"]
    print("  five arrangements standalone   min %d, median %d, mean %.1f, "
          "max %d bytes" % (s["min"], s["median"], s["mean"], s["max"]))
    print("  the same five as a collection  %.1f bytes per track"
          % model["measured_per_track"]
                 ["demonstrations_in_one_collection_per_track"])
    d = model["measured_per_track"]["diagnostics_standalone"]
    print("  diagnostics (not projected)    min %d, median %d, max %d bytes"
          % (d["min"], d["median"], d["max"]))
    print()
    sh = model["measured_sharing"]
    print("MEASURED SHARING over %d songs" % sh["songs"])
    print("  separate builds    %d bytes" % sh["separate_total_bytes"])
    print("  one collection     %d bytes  (%d saved, %.1f%%)"
          % (sh["collection_total_bytes"], sh["saved_bytes"],
             sh["saved_percent"]))
    print("  envelope sharing   %d bytes saved" % sh["envelope_bytes_saved"])
    print("  instruments merged %d records"
          % sh["instrument_records_deduplicated"])
    print()
    sb = model["single_bank"]
    print("SINGLE 8 KiB BANK")
    print("  sound effects      %d bytes (%d effects)"
          % (sb["sound_effects_bytes"], model["sound_effects"]["effects"]))
    print("  tracks by size     %d" % sb["tracks_by_size"])
    print("  tracks by index    %d" % sb["tracks_by_song_limit"])
    print("  CAPACITY           %d tracks, limited by %s"
          % (sb["tracks"], sb["binding_limit"]))
    print()
    print("PLANNING SCENARIOS (not approved soundtrack counts)")
    print("  %6s %10s %8s %8s %7s  %s"
          % ("tracks", "music KiB", "colls", "banks", "min", "binding limit"))
    for s in model["scenarios"]:
        print("  %6d %10.1f %8d %8d %7.1f  %s"
              % (s["tracks"], s["projected_music_kib"],
                 s["collections_needed"], s["banks_required"],
                 s["projected_minutes"], s["binding_limit"]))
    print()
    print("BASIS")
    print("  %s" % model["projection_basis"])
    print()
    print("CAVEAT")
    print("  %s" % model["length_caveat"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json-out")
    args = ap.parse_args()
    model = build_model()
    report(model)
    if args.json_out:
        out = ROOT / args.json_out
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(model, indent=2, sort_keys=True))
        print("\nwrote %s" % out.relative_to(ROOT).as_posix())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
