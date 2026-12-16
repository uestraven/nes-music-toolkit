#!/usr/bin/env python3
"""Build and measure every benchmark variant, then report.

Every number this produces is EMULATION-MEASURED under the verification
emulator in tools/nesemu, or READ OFF ld65's own map file. Nothing here is an
estimate, and the report says which of the two each column is. Upstream-reported
and estimated figures live in the written reports, never in this table.

Two placements are measured for every scenario:

  * **flat** -- the runtime in a fixed bank, called directly. This is HMP-0's
    configuration and exists so an HMP-1 figure can be compared with an HMP-0
    one.
  * **banked** -- the runtime and its music data in one switchable bank,
    entered through a far-call trampoline. This is the placement HMP-0
    recommended and HMP-1 section 9 asks to be investigated, and the figure it
    produces is the WHOLE audio-service cost with nothing excluded.

    python3 -I tools/run_benchmarks.py --out build/bench/results.json
"""
import argparse
import hashlib
import json
import pathlib
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT))

import benchlib                                     # noqa: E402
import oracle                                       # noqa: E402
from nmt import emit_nmtc, ir as nmt_ir, mml, emit_famistudio   # noqa: E402

PY = [sys.executable, "-I"]

SCORES = {
    "b1-quartet": "music/bench1_quartet.nmt",
    "b2-envelopes": "music/bench2_envelopes.nmt",
    "b3-patterns": "music/bench3_patterns.nmt",
    "b4-vibrato": "music/bench4_vibrato.nmt",
    "b6-stress": "music/bench6_stress.nmt",
    "b7-expression": "music/bench7_expression.nmt",
    "b8-relative": "music/bench8_relative.nmt",
    "demo-wayfarer": "music/demo_wayfarer.nmt",
}

# (variant name, score key, placement, assembler defines)
VARIANTS = [
    ("fs-full-b1", "b1-quartet", "flat", []),
    ("fs-full-b2", "b2-envelopes", "flat", []),
    ("fs-full-b3", "b3-patterns", "flat", []),
    ("fs-full-b4", "b4-vibrato", "flat", []),
    ("fs-full-b5-sfx", "b1-quartet", "flat", ["BENCH_SFX_EVERY=20"]),
    ("fs-full-b6", "b6-stress", "flat", []),
    ("fs-full-b7", "b7-expression", "flat", []),
    ("fs-full-b8", "b8-relative", "flat", []),
    ("fs-full-demo", "demo-wayfarer", "flat", []),
    ("fs-min-b1", "b1-quartet", "flat", ["BENCH_MINIMAL=1", "BENCH_NO_SFX=1"]),
    ("fs-nosfx-b1", "b1-quartet", "flat", ["BENCH_NO_SFX=1"]),
    ("fs-dpcm-b1", "b1-quartet", "flat", ["BENCH_DPCM=1"]),
    ("fs-smoothvib-b1", "b1-quartet", "flat", ["BENCH_SMOOTH_VIBRATO=1"]),
    ("banked-b1", "b1-quartet", "banked", []),
    ("banked-b6", "b6-stress", "banked", []),
    ("banked-demo", "demo-wayfarer", "banked", []),
    ("banked-demo-sfx", "demo-wayfarer", "banked", ["BENCH_SFX_EVERY=20"]),
]

# NMT-C can only play scenarios using no feature it implements. Its emitter
# REFUSES the others rather than dropping events, so this list is the answer to
# "which benchmarks are comparable", not a convenience.
NMTC_VARIANTS = [("nmtc-b1", "b1-quartet"), ("nmtc-b3", "b3-patterns")]

FRAMES = 600
CALLER_JSR_CYCLES = 6


def run(cmd):
    proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    if proc.returncode != 0:
        sys.stderr.write("FAILED: %s\n%s%s" % (" ".join(map(str, cmd)),
                                               proc.stdout, proc.stderr))
        raise SystemExit(proc.returncode)
    return proc.stdout


def compile_scores():
    out = {}
    gen = ROOT / "build/gen"
    gen.mkdir(parents=True, exist_ok=True)
    for key, src in SCORES.items():
        irp = gen / ("%s.json" % key)
        run(PY + ["nmt-cli.py", "compile", src, "-o", str(irp),
                  "--asset-id", key])
        out[key] = irp
    return out


def emit_data(key, irp, minimal=False):
    gen = ROOT / "build/gen"
    suffix = "min" if minimal else "full"
    target = gen / ("%s_%s_fs.s" % (key, suffix))
    cmd = PY + ["nmt-cli.py", "famistudio", str(irp), "-o", str(target),
                "--name", "bench"]
    if minimal:
        cmd.append("--minimal")
    run(cmd)
    return target


def build(name, data_s, defines, placement):
    sources = ["bench/src/header.s", "bench/src/harness.s"]
    if placement == "banked":
        sources += ["bench/src/farcall.s", "bench/src/shim_banked.s"]
    sources.append(str(data_s))
    with_sfx = "BENCH_NO_SFX=1" not in defines
    if with_sfx:
        sources.append("bench/src/sfx_famistudio.s")
    sources.append("bench/src/shim_famistudio.s")
    cmd = PY + ["tools/build_bench.py", "--name", name,
                "--include-dir", "third_party/famistudio"]
    if placement == "banked":
        cmd += ["--config", "bench/cfg/banked.cfg", "--define", "BENCH_BANKED=1"]
    for s in sources:
        cmd += ["--source", s]
    for d in defines:
        cmd += ["--define", d]
    run(cmd)
    out = ROOT / "build/bench" / name
    return out / (name + ".nes"), out / (name + ".map")


def measure(rom, mapfile, frames=FRAMES):
    segs, exports = benchlib.parse_map(mapfile)
    addr = exports.get("bench_audio_update") \
        or oracle._lookup_symbol(mapfile, "bench_audio_update")
    prof, machine = benchlib.profile_rom(rom, addr, frames)
    if prof.nmi_during_update:
        raise SystemExit(
            "%s: %d measured windows were interrupted by an NMI; the harness "
            "is meant to make that impossible, so the figures would be wrong"
            % (rom, prof.nmi_during_update))
    # The caller's `jsr` is added explicitly and exactly once. See
    # tools/cpu_budget.py for the full accounting and why HMP-0's figures had
    # to be reconciled.
    costs = [c + CALLER_JSR_CYCLES for c in prof.samples]
    steady = sorted(costs[1:]) or [0]
    runtime = (segs.get("AUDIOCODE", {}).get("size", 0)
               + segs.get("AUDIORO", {}).get("size", 0))
    return {
        "rom_sha256": hashlib.sha256(pathlib.Path(rom).read_bytes()).hexdigest(),
        "rom_bytes": pathlib.Path(rom).stat().st_size,
        "segments": {k: v["size"] for k, v in segs.items()},
        "prg_runtime_bytes": runtime,
        "trampoline_bytes": segs.get("TRAMPOLINE", {}).get("size", 0),
        "service_and_harness_bytes": segs.get("CODE", {}).get("size", 0),
        "music_data_bytes": segs.get("MUSICDATA", {}).get("size", 0),
        "sfx_data_bytes": segs.get("SFXDATA", {}).get("size", 0),
        "zeropage_bytes": segs.get("AUDIOZP", {}).get("size", 0),
        "ram_bytes": segs.get("AUDIORAM", {}).get("size", 0),
        "harness_zeropage_bytes": segs.get("ZEROPAGE", {}).get("size", 0),
        "harness_bss_bytes": segs.get("BSS", {}).get("size", 0),
        "cpu_first_call": costs[0] if costs else 0,
        "cpu_calls": len(steady),
        "cpu_min": steady[0],
        "cpu_median": steady[len(steady) // 2],
        "cpu_mean": round(sum(steady) / len(steady), 1),
        "cpu_p95": steady[int(0.95 * (len(steady) - 1))],
        "cpu_p99": steady[int(0.99 * (len(steady) - 1))],
        "cpu_worst": steady[-1],
        "stack_bytes": 0xFF - prof.min_sp,
        "apu_writes": len(machine.apu_writes),
        "apu_registers": sorted({"$%04X" % a for _, a, _ in machine.apu_writes}),
        "frame_ctrl_writes": sorted(
            {"$%02X" % v for _, a, v in machine.apu_writes if a == 0x4017}),
        "forbidden_accesses": machine.violations,
        "prg_ram_writes": len(machine.prg_ram_writes),
        "ppudata_reads_with_dmc": len(machine.ppudata_reads_with_dmc),
        "mapper_irq_enables": machine.mapper.irq_enable_writes,
    }


def compile_stats(score_key, irp):
    score = nmt_ir.Score.from_json(irp.read_text())
    emitter = emit_famistudio.FamiStudioEmitter(score, name="bench")
    emitter.emit()
    return {
        "length_frames": score.length_frames,
        "loop_frame": score.loop_frame,
        "phrases": len(score.phrases),
        "references": emitter.stats["references"],
        "phrase_bytes": emitter.stats["phrase_bytes"],
        "channel_bytes": emitter.stats["channel_bytes"],
        "envelope_bytes": emitter.stats["envelope_bytes"],
        "total_data_bytes": emitter.stats["total_data_bytes"],
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="build/bench/results.json")
    args = ap.parse_args()

    results = {"frames_measured": FRAMES, "variants": {}, "compile": {}}

    run(PY + ["tools/build_bench.py", "--name", "baseline",
              "--source", "bench/src/header.s",
              "--source", "bench/src/harness.s",
              "--source", "bench/src/shim_baseline.s"])
    results["baseline"] = measure(ROOT / "build/bench/baseline/baseline.nes",
                                  ROOT / "build/bench/baseline/baseline.map")

    irs = compile_scores()
    for key, irp in sorted(irs.items()):
        results["compile"][key] = compile_stats(key, irp)

    header = ("%-18s %-8s %6s %6s %4s %5s %6s %6s %6s %5s"
              % ("variant", "place", "prg", "music", "zp", "ram", "median",
                 "p99", "worst", "stack"))
    print(header)
    print("-" * len(header))
    for name, score_key, placement, defines in VARIANTS:
        data_s = emit_data(score_key, irs[score_key],
                           minimal="BENCH_MINIMAL=1" in defines)
        rom, mapfile = build(name, data_s, defines, placement)
        res = measure(rom, mapfile)
        res.update({"score": score_key, "placement": placement,
                    "defines": defines})
        results["variants"][name] = res
        print("%-18s %-8s %6d %6d %4d %5d %6d %6d %6d %5d"
              % (name, placement, res["prg_runtime_bytes"],
                 res["music_data_bytes"], res["zeropage_bytes"],
                 res["ram_bytes"], res["cpu_median"], res["cpu_p99"],
                 res["cpu_worst"], res["stack_bytes"]))

    tables = ROOT / "bench/src/nmtc_tables.inc"
    tables.write_text(emit_nmtc.emit_tables())
    for name, score_key in NMTC_VARIANTS:
        score = nmt_ir.Score.from_json(irs[score_key].read_text())
        data_s = ROOT / "build/gen" / ("%s_nmtc.s" % score_key)
        data_s.write_text(emit_nmtc.emit(score))
        run(PY + ["tools/build_bench.py", "--name", name,
                  "--source", "bench/src/header.s",
                  "--source", "bench/src/harness.s",
                  "--source", str(data_s),
                  "--source", "bench/src/nmtc.s",
                  "--source", "bench/src/shim_nmtc.s"])
        out = ROOT / "build/bench" / name
        res = measure(out / (name + ".nes"), out / (name + ".map"))
        res.update({"score": score_key, "placement": "flat", "defines": []})
        results["variants"][name] = res
        print("%-18s %-8s %6d %6d %4d %5d %6d %6d %6d %5d"
              % (name, "flat", res["prg_runtime_bytes"],
                 res["music_data_bytes"], res["zeropage_bytes"],
                 res["ram_bytes"], res["cpu_median"], res["cpu_p99"],
                 res["cpu_worst"], res["stack_bytes"]))

    out = ROOT / args.out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(results, indent=2, sort_keys=True))
    print("\nwrote %s" % out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
