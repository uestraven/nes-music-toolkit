#!/usr/bin/env python3
"""Measured soundtrack storage capacity planning.

HMP-2 §11 asks for a realistic storage model for a 15-25 hour NES JRPG and
forbids two shortcuts: assuming short diagnostic compositions represent
full-length music, and using theoretical compression estimates instead of
compiled artifacts. HMP-2-R1 §1 corrects a third: the model assumed the
playback runtime could occupy a fixed bank.

WHAT CHANGED AT HMP-2-R1, and why the earlier model was wrong
=============================================================

**Runtime placement.** The model took the runtime as living in a fixed bank and
therefore paid once. That is not available: HMP-0 ratified bank 63 at zero
remaining authorised capacity and found bank 62's largest free run to be about
1,351 bytes, against a 2,757-byte runtime. The runtime does not fit in either.
`docs/BANK_ARCHITECTURE.md` already said so, and this model contradicted a
document in the same repository.

The planning baseline is therefore the **demonstrated switchable-bank
arrangement** (Option B there): the runtime and its music data share one
switchable bank, entered once per frame through a 41-byte fixed-bank
trampoline, and the runtime is **duplicated into every audio bank**. That is
what `bench/cfg/banked.cfg` builds and what every CPU measurement in this
repository was taken against.

**Byte accounting.** Reported sizes were wrong twice: an instrument record is
four 16-bit pointers -- eight bytes, counted as four -- and the emitter's total
omitted the header, song record, instrument table, sample stub and tempo
envelope. Every figure below is now the full `MUSICDATA` segment size, checked
against ld65 by `tools/verify_accounting.py`.

FOUR PLACEMENTS, KEPT APART
===========================

  1. **Measured standalone** -- what this repository builds and measures.
  2. **Switchable bank, runtime duplicated** -- the planning baseline.
  3. **Hypothetical fixed-bank placement** -- what the old model assumed.
     Reported for comparison only; NOT available in the production engine.
  4. **Runtime in window A, data in window B** -- technically available,
     architecturally expensive, and requiring a Headquarters decision on
     window B ownership. Not modelled as a baseline.

No engine architecture change or resource allocation is proposed or authorised
by any of this (HMP-2-R1 §1).
"""
import argparse
import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT))

from nmt import (collection, emit_famistudio as fs, mml,        # noqa: E402
                 sfx as sfx_mod)

BANK_BYTES = 8192
RUNTIME_BYTES = 2757            # measured, HMP-1; AUDIOCODE + AUDIORO
RUNTIME_ZP = 8
RUNTIME_RAM = 201
TRAMPOLINE_BYTES = 41           # fixed bank, paid once
FAR_CALL_CYCLES = 123           # measured banking overhead per frame

# HMP-0's finding, which is why the runtime cannot be assumed into a fixed bank.
ENGINE_FIXED_BANK_FREE_RUN = 1351

SCENARIOS = (30, 50, 75, 100)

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
    """Compile each composition on its own and record the full segment size."""
    out = []
    for path in paths:
        score = mml.parse_file(ROOT / path)
        emitter = fs.FamiStudioEmitter(score, name="probe")
        emitter.emit()
        out.append({
            "source": path,
            "title": score.title,
            "length_frames": score.length_frames,
            "seconds": round(score.length_frames / 60.0988, 1),
            "instruments": len(score.instruments),
            "phrases": len(score.phrases),
            "stream_bytes": emitter.stats["stream_bytes"],
            "instrument_table_bytes": emitter.stats["instrument_table_bytes"],
            "fixed_overhead_bytes": emitter.stats["fixed_overhead_bytes"],
            "total_data_bytes": emitter.stats["total_data_bytes"],
        })
    return out


def _stats(values):
    ordered = sorted(values)
    n = len(ordered)
    return {"count": n, "min": ordered[0], "median": ordered[n // 2],
            "mean": round(sum(ordered) / n, 1), "max": ordered[-1]}


def marginal_per_track(sources):
    """The cost of ONE MORE track, measured by differencing real collections.

    A projection wants the marginal cost, not the average: the header,
    instrument table, sample stub and tempo envelope are paid once however many
    songs reference them, so dividing a collection's total by its song count
    understates every track after the first. This builds collections of
    1, 2, ... N songs and differences them.
    """
    totals = []
    for n in range(1, len(sources) + 1):
        coll = collection.build([ROOT / s for s in sources[:n]],
                               name="marginal")
        coll.emit()
        totals.append(coll.stats["total_data_bytes"])
    deltas = [b - a for a, b in zip(totals, totals[1:])]
    return {
        "cumulative_totals": totals,
        "marginal_bytes": deltas,
        "marginal_mean": round(sum(deltas) / len(deltas), 1) if deltas else 0,
        "marginal_max": max(deltas) if deltas else 0,
        "first_track_bytes": totals[0],
    }


def build_model():
    demos = measure(DEMONSTRATIONS)
    diags = measure(DIAGNOSTICS)

    coll = collection.build([ROOT / s for s in DEMONSTRATIONS[:5]],
                           name="capacity_probe")
    savings = coll.savings()
    marginal = marginal_per_track(DEMONSTRATIONS[:5])

    sfx_catalog = sfx_mod.SfxLibrary.load(ROOT / "sfx").catalog()
    sfx_bytes = sfx_catalog["total_stream_bytes"] + sfx_catalog["table_bytes"]

    # The marginal figure is what a projection must use. The mean of the
    # measured marginals is used, and the maximum is reported alongside so the
    # spread is visible rather than hidden behind an average.
    per_track = marginal["marginal_mean"]

    model = {
        "accounting_authority":
            "Every byte figure here is the full MUSICDATA segment size, "
            "checked against ld65 by tools/verify_accounting.py. An instrument "
            "record is 8 bytes (four 16-bit envelope pointers); the header, "
            "song record, sample stub and tempo envelope are counted.",
        "measured_per_track": {
            "demonstrations_standalone": _stats(
                [d["total_data_bytes"] for d in demos]),
            "marginal_in_a_collection": marginal,
            "diagnostics_standalone": _stats(
                [d["total_data_bytes"] for d in diags]),
            "note": "The diagnostics are reported for completeness and are "
                    "NOT used in any projection: each was written to stress "
                    "one language feature and bench6 is deliberately "
                    "over-budget. HMP-2 section 11 forbids assuming they "
                    "represent production music.",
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
            "far_call_cycles": FAR_CALL_CYCLES,
            "max_songs_per_collection": collection.MAX_SONGS_PER_COLLECTION,
            "song_record_bytes": collection.SONG_RECORD_BYTES,
            "collection_header_bytes": collection.COLLECTION_HEADER_BYTES,
            "instrument_record_bytes": collection.INSTRUMENT_RECORD_BYTES,
        },
        "compositions": {"demonstrations": demos, "diagnostics": diags},
    }

    # ---- placement 2: the planning baseline ------------------------------
    music_per_bank = BANK_BYTES - RUNTIME_BYTES - sfx_bytes
    by_size = int(music_per_bank // per_track)
    by_index = collection.MAX_SONGS_PER_COLLECTION
    model["baseline_switchable_bank"] = {
        "placement": "the runtime and its music data share one SWITCHABLE "
                     "bank, entered once per frame through a 41-byte "
                     "fixed-bank trampoline. The runtime is duplicated into "
                     "every audio bank. This is bench/cfg/banked.cfg and is "
                     "what every CPU measurement here was taken against.",
        "why": "HMP-0 ratified bank 63 at zero remaining authorised capacity "
               "and found bank 62's largest free run to be about %d bytes, "
               "against a %d-byte runtime. A fixed-bank placement is not "
               "available." % (ENGINE_FIXED_BANK_FREE_RUN, RUNTIME_BYTES),
        "bank_bytes": BANK_BYTES,
        "runtime_bytes_per_bank": RUNTIME_BYTES,
        "sound_effects_bytes_per_bank": sfx_bytes,
        "music_bytes_per_bank": music_per_bank,
        "tracks_per_bank_by_size": by_size,
        "tracks_per_bank_by_index_ceiling": by_index,
        "tracks_per_bank": min(by_size, by_index),
        "binding_limit": ("the 8 KiB bank size" if by_size < by_index
                          else "the 18-song index ceiling"),
        "fixed_bank_cost": "%d bytes for the trampoline, paid once"
                           % TRAMPOLINE_BYTES,
        "per_frame_cost": "%d cycles of banking overhead, measured"
                          % FAR_CALL_CYCLES,
    }

    # ---- placement 3: the hypothetical the old model assumed ---------------
    hypo_music = BANK_BYTES - sfx_bytes
    model["hypothetical_fixed_bank"] = {
        "status": "NOT AVAILABLE in the production engine. Reported only so "
                  "the difference from the baseline is visible, and because "
                  "the pre-R1 model used this as its baseline.",
        "music_bytes_per_bank": hypo_music,
        "tracks_per_bank_by_size": int(hypo_music // per_track),
        "tracks_per_bank": min(int(hypo_music // per_track), by_index),
        "overstatement_vs_baseline_bytes": hypo_music - music_per_bank,
    }

    # ---- placement 4: window B ------------------------------------------
    model["alternative_window_b"] = {
        "status": "Technically available, architecturally expensive, and "
                  "NOT RECOMMENDED without a Headquarters decision on window B "
                  "ownership. Not modelled as a baseline and not authorised.",
        "description": "The runtime executes from window A and dereferences "
                       "its sequence pointers into window B, so the data needs "
                       "no runtime duplication at all.",
        "conflict": "Window B is the host engine's second resource window: "
                    "world_configure_banks maps the map-data bank there for a "
                    "whole scene and the streamer reads through it. Audio data "
                    "there would put a bank switch inside a window the "
                    "streamer reads from.",
        "estimated_extra_cycles_per_frame": 30,
        "music_bytes_per_bank_if_pursued": BANK_BYTES,
    }

    # ---- scenarios, on the baseline --------------------------------------
    scenarios = []
    for tracks in SCENARIOS:
        collections_needed = -(-tracks // collection.MAX_SONGS_PER_COLLECTION)
        music_bytes = int(round(tracks * per_track))
        tracks_per_bank = model["baseline_switchable_bank"]["tracks_per_bank"]
        banks = max(-(-tracks // tracks_per_bank), collections_needed)
        scenarios.append({
            "tracks": tracks,
            "projected_music_bytes": music_bytes,
            "projected_music_kib": round(music_bytes / 1024.0, 1),
            "collections_needed": collections_needed,
            "banks_required": banks,
            "bank_kib": round(banks * BANK_BYTES / 1024.0, 1),
            "runtime_copies": banks,
            "runtime_bytes_total": banks * RUNTIME_BYTES,
            "sfx_copies": banks,
            "total_prg_bytes": banks * BANK_BYTES,
            "binding_limit": model["baseline_switchable_bank"]["binding_limit"],
            "projected_minutes": round(
                tracks * (sum(d["seconds"] for d in demos) / len(demos))
                / 60.0, 1),
        })
    model["scenarios"] = scenarios

    model["projection_basis"] = (
        "Projections use %g bytes per track, the measured MARGINAL cost of one "
        "more track inside a collection (%s bytes across the five "
        "arrangements, maximum %d). The marginal figure is used rather than an "
        "average because the header, instrument table, sample stub and tempo "
        "envelope are paid once however many songs reference them."
        % (per_track, "/".join(str(b) for b in marginal["marginal_bytes"]),
           marginal["marginal_max"]))
    model["length_caveat"] = (
        "The five arrangements average %.0f seconds. Full-length RPG cues "
        "commonly run two to four times that, and a track's compiled size "
        "grows with its DISTINCT material rather than with its duration. A "
        "planning multiplier of 2x to 3x is prudent for cues of two minutes or "
        "more, and that multiplier is a JUDGEMENT, not a measurement: nothing "
        "in this repository has compiled a cue longer than 26 seconds."
        % (sum(d["seconds"] for d in demos) / len(demos)))
    return model


def report(model):
    b = model["baseline_switchable_bank"]
    m = model["measured_per_track"]["marginal_in_a_collection"]
    print("ACCOUNTING AUTHORITY")
    print("  assembled MUSICDATA segment sizes, checked against ld65")
    print()
    print("MEASURED PER-TRACK SIZE")
    s = model["measured_per_track"]["demonstrations_standalone"]
    print("  six arrangements standalone    min %d, median %d, mean %.1f, max %d"
          % (s["min"], s["median"], s["mean"], s["max"]))
    print("  marginal inside a collection  %s bytes, mean %.1f, max %d"
          % ("/".join(str(x) for x in m["marginal_bytes"]),
             m["marginal_mean"], m["marginal_max"]))
    d = model["measured_per_track"]["diagnostics_standalone"]
    print("  diagnostics (not projected)   min %d, median %d, max %d"
          % (d["min"], d["median"], d["max"]))
    print()
    sh = model["measured_sharing"]
    print("MEASURED SHARING over %d songs" % sh["songs"])
    print("  separate builds   %d bytes" % sh["separate_total_bytes"])
    print("  one collection    %d bytes  (%d saved, %.1f%%)"
          % (sh["collection_total_bytes"], sh["saved_bytes"],
             sh["saved_percent"]))
    print("  instrument table  %d separate, %d shared"
          % (sh["instrument_table_bytes_separate"],
             sh["instrument_table_bytes_shared"]))
    print()
    print("PLANNING BASELINE: switchable bank, runtime duplicated per bank")
    print("  %s" % b["why"])
    print("  bank                   %d" % b["bank_bytes"])
    print("  less runtime           -%d" % b["runtime_bytes_per_bank"])
    print("  less sound effects     -%d" % b["sound_effects_bytes_per_bank"])
    print("  available for music     %d" % b["music_bytes_per_bank"])
    print("  tracks per bank         %d  (by size %d, by index ceiling %d)"
          % (b["tracks_per_bank"], b["tracks_per_bank_by_size"],
             b["tracks_per_bank_by_index_ceiling"]))
    print("  binding limit           %s" % b["binding_limit"])
    print("  fixed bank              %s" % b["fixed_bank_cost"])
    print("  per frame               %s" % b["per_frame_cost"])
    print()
    h = model["hypothetical_fixed_bank"]
    print("FOR COMPARISON ONLY -- hypothetical fixed-bank placement")
    print("  %s" % h["status"])
    print("  would allow %d tracks per bank, overstating the baseline by %d "
          "bytes of bank space"
          % (h["tracks_per_bank"], h["overstatement_vs_baseline_bytes"]))
    print()
    print("PLANNING SCENARIOS (not approved soundtrack counts)")
    print("  %6s %10s %7s %7s %12s %7s  %s"
          % ("tracks", "music KiB", "colls", "banks", "runtime KiB", "min",
             "binding limit"))
    for s in model["scenarios"]:
        print("  %6d %10.1f %7d %7d %12.1f %7.1f  %s"
              % (s["tracks"], s["projected_music_kib"],
                 s["collections_needed"], s["banks_required"],
                 s["runtime_bytes_total"] / 1024.0, s["projected_minutes"],
                 s["binding_limit"]))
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
