#!/usr/bin/env python3
"""Build and measure every HMP-0 playback-engine benchmark, then report.

Every number this produces is EMULATION-MEASURED under the verification
emulator in tools/nesemu, or READ OFF ld65's own map file. Nothing here is an
estimate, and the report says which of the two each column is. Upstream-reported
and estimated figures live in the written report, never in this table.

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

import benchlib                                     # noqa: E402
sys.path.insert(0, str(ROOT))
from nmt import emit_nmtc, ir as nmt_ir              # noqa: E402

PY = [sys.executable, "-I"]

# Benchmark material. Scenario 5 reuses scenario 1's music deliberately: the
# whole point is to isolate the cost of a concurrent sound effect, and a
# different score underneath would confound it.
SCORES = {
    "b1-quartet": "music/bench1_quartet.nmt",
    "b2-envelopes": "music/bench2_envelopes.nmt",
    "b3-patterns": "music/bench3_patterns.nmt",
    "b4-vibrato": "music/bench4_vibrato.nmt",
    "b6-stress": "music/bench6_stress.nmt",
}

# (name, score key, emitter flags, assembler defines)
VARIANTS = [
    ("fs-full-b1", "b1-quartet", {}, []),
    ("fs-full-b2", "b2-envelopes", {}, []),
    ("fs-full-b3", "b3-patterns", {}, []),
    ("fs-full-b4", "b4-vibrato", {}, []),
    ("fs-full-b5-sfx", "b1-quartet", {}, ["BENCH_SFX_EVERY=20"]),
    ("fs-full-b6", "b6-stress", {}, []),
    ("fs-min-b1", "b1-quartet", {"minimal": True},
     ["BENCH_MINIMAL=1", "BENCH_NO_SFX=1"]),
    ("fs-nosfx-b1", "b1-quartet", {}, ["BENCH_NO_SFX=1"]),
    ("fs-dpcm-b1", "b1-quartet", {}, ["BENCH_DPCM=1"]),
]

# NMT-C can only play the scenarios that use no feature it implements. Its
# emitter REFUSES the others rather than dropping events, so this list is the
# answer to "which benchmarks are comparable", not a convenience.
NMTC_VARIANTS = [
    ("nmtc-b1", "b1-quartet"),
    ("nmtc-b3", "b3-patterns"),
]

FRAMES = 600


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


def emit_data(key, irp, flags):
    gen = ROOT / "build/gen"
    suffix = "min" if flags.get("minimal") else "full"
    target = gen / ("%s_%s_fs.s" % (key, suffix))
    cmd = PY + ["nmt-cli.py", "famistudio", str(irp), "-o", str(target),
                "--name", "bench"]
    if flags.get("minimal"):
        cmd.append("--minimal")
    run(cmd)
    return target


def build(name, data_s, defines, with_sfx=True):
    sources = ["bench/src/header.s", "bench/src/harness.s", str(data_s)]
    if with_sfx:
        sources.append("bench/src/sfx_famistudio.s")
    sources.append("bench/src/shim_famistudio.s")
    cmd = PY + ["tools/build_bench.py", "--name", name,
                "--include-dir", "third_party/famistudio"]
    for s in sources:
        cmd += ["--source", s]
    for d in defines:
        cmd += ["--define", d]
    run(cmd)
    return (ROOT / "build/bench" / name / (name + ".nes"),
            ROOT / "build/bench" / name / (name + ".map"))


def measure(rom, mapfile):
    segs, exports = benchlib.parse_map(mapfile)
    prof, machine = benchlib.profile_rom(rom, exports["bench_audio_update"],
                                         FRAMES)
    if prof.nmi_during_update:
        raise SystemExit(
            "%s: %d measured windows were interrupted by an NMI; the harness "
            "is meant to make that impossible, so the figures would be wrong"
            % (rom, prof.nmi_during_update))
    steady = prof.samples[1:]        # exclude the first call: see the report
    return {
        "rom_sha256": hashlib.sha256(pathlib.Path(rom).read_bytes()).hexdigest(),
        "rom_bytes": pathlib.Path(rom).stat().st_size,
        "segments": {k: v["size"] for k, v in segs.items()},
        "prg_runtime_bytes": segs.get("AUDIOCODE", {}).get("size", 0)
        + segs.get("AUDIORO", {}).get("size", 0),
        "music_data_bytes": segs.get("MUSICDATA", {}).get("size", 0),
        "sfx_data_bytes": segs.get("SFXDATA", {}).get("size", 0),
        "zeropage_bytes": segs.get("AUDIOZP", {}).get("size", 0),
        "ram_bytes": segs.get("AUDIORAM", {}).get("size", 0),
        "harness_zeropage_bytes": segs.get("ZEROPAGE", {}).get("size", 0),
        "harness_bss_bytes": segs.get("BSS", {}).get("size", 0),
        "cpu_first_call": prof.samples[0] if prof.samples else 0,
        "cpu_calls": len(prof.samples),
        "cpu_min": min(steady) if steady else 0,
        "cpu_median": sorted(steady)[len(steady) // 2] if steady else 0,
        "cpu_mean": round(sum(steady) / len(steady), 1) if steady else 0,
        "cpu_p95": sorted(steady)[int(0.95 * (len(steady) - 1))] if steady else 0,
        "cpu_p99": sorted(steady)[int(0.99 * (len(steady) - 1))] if steady else 0,
        "cpu_worst": max(steady) if steady else 0,
        "stack_bytes": 0xFF - prof.min_sp,
        "apu_writes": len(machine.apu_writes),
        "apu_registers": sorted({"$%04X" % a for _, a, _ in machine.apu_writes}),
        "frame_ctrl_writes": sorted(
            {"$%02X" % v for _, a, v in machine.apu_writes if a == 0x4017}),
        "forbidden_accesses": machine.violations,
        "prg_ram_writes": len(machine.prg_ram_writes),
        "ppudata_reads_with_dmc": len(machine.ppudata_reads_with_dmc),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="build/bench/results.json")
    args = ap.parse_args()

    results = {"frames_measured": FRAMES, "variants": {}}

    # The null candidate first: its figure is subtracted from every other.
    run(PY + ["tools/build_bench.py", "--name", "baseline",
              "--source", "bench/src/header.s",
              "--source", "bench/src/harness.s",
              "--source", "bench/src/shim_baseline.s"])
    base_rom = ROOT / "build/bench/baseline/baseline.nes"
    base_map = ROOT / "build/bench/baseline/baseline.map"
    results["baseline"] = measure(base_rom, base_map)

    irs = compile_scores()
    for name, score_key, flags, defines in VARIANTS:
        data_s = emit_data(score_key, irs[score_key], flags)
        with_sfx = "BENCH_NO_SFX=1" not in defines
        rom, mapfile = build(name, data_s, defines, with_sfx=with_sfx)
        res = measure(rom, mapfile)
        res["score"] = score_key
        res["defines"] = defines
        results["variants"][name] = res
        print("%-16s prg=%-5d music=%-4d zp=%-3d ram=%-4d cpu med=%-5d "
              "p99=%-5d worst=%-5d stack=%d"
              % (name, res["prg_runtime_bytes"], res["music_data_bytes"],
                 res["zeropage_bytes"], res["ram_bytes"], res["cpu_median"],
                 res["cpu_p99"], res["cpu_worst"], res["stack_bytes"]))

    # ---- Candidate C: the floor engine --------------------------------
    tables = ROOT / "bench/src/nmtc_tables.inc"
    tables.write_text(emit_nmtc.emit_tables())
    for name, score_key in NMTC_VARIANTS:
        score = nmt_ir.Score.from_json(irs[score_key].read_text())
        data_s = ROOT / "build/gen" / ("%s_nmtc.s" % score_key)
        data_s.write_text(emit_nmtc.emit(score))
        cmd = PY + ["tools/build_bench.py", "--name", name,
                    "--source", "bench/src/header.s",
                    "--source", "bench/src/harness.s",
                    "--source", str(data_s),
                    "--source", "bench/src/nmtc.s",
                    "--source", "bench/src/shim_nmtc.s"]
        run(cmd)
        rom = ROOT / "build/bench" / name / (name + ".nes")
        mapfile = ROOT / "build/bench" / name / (name + ".map")
        res = measure(rom, mapfile)
        res["score"] = score_key
        res["defines"] = []
        results["variants"][name] = res
        print("%-16s prg=%-5d music=%-4d zp=%-3d ram=%-4d cpu med=%-5d "
              "p99=%-5d worst=%-5d stack=%d"
              % (name, res["prg_runtime_bytes"], res["music_data_bytes"],
                 res["zeropage_bytes"], res["ram_bytes"], res["cpu_median"],
                 res["cpu_p99"], res["cpu_worst"], res["stack_bytes"]))

    out = ROOT / args.out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(results, indent=2, sort_keys=True))
    print("\nwrote %s" % out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
