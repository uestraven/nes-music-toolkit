# nes-music-toolkit

A reusable Hybrid Music Production System for the NES: a text composition
language an AI agent can write, a canonical representation, a compiler that
targets a real NES playback engine, and the measurement and auditioning tools
to prove what it produced.

**Status: HMP-0, a feasibility milestone.** This repository is the HMP-0
submission. It contains working software, measured results and a recommendation
— and **no production engine integration**, which HMP-0 §19 does not authorise.

> **Start here:** [`docs/HMP0_FEASIBILITY_REPORT.md`](docs/HMP0_FEASIBILITY_REPORT.md)
> — the recommendation is PROCEED WITH CONDITIONS, and the conditions are four
> resource findings that need Headquarters decisions.

---

## What works today

```bash
# Check a composition. Diagnostics carry file, line and column.
python3 -I nmt-cli.py validate music/bench1_quartet.nmt

# Composition -> canonical representation
python3 -I nmt-cli.py compile music/bench1_quartet.nmt -o build/gen/b1.json

# Canonical representation -> FamiStudio Sound Engine data (ca65)
python3 -I nmt-cli.py famistudio build/gen/b1.json -o build/gen/b1.s --name bench

# Canonical representation -> FamiStudio Text, for visual editing
python3 -I nmt-cli.py fstext build/gen/b1.json -o build/gen/b1.txt

# Build and measure every benchmark variant
python3 -I tools/run_benchmarks.py

# Render the REAL ROM's REAL register traffic to WAV
python3 -I tools/apurender.py build/bench/fs-full-b1/fs-full-b1.nes \
    -o build/audio/fs-full-b1.wav --frames 420

# Tests. A gate run reports zero skips.
python3 -I tests/run_tests.py
```

Requires Python 3.11+ and cc65 2.19 at `~/.local/cc65-2.19`
(`docs/BENCHMARKS.md` §7 has the pinned install). **Nothing else** — no package
index, no native libraries. `ffmpeg` is optional, for MP3 review copies.

---

## The architecture, in one paragraph

The toolkit owns the **front end** — the composition language, the canonical
representation, the compiler and the validators — and uses the **FamiStudio
Sound Engine** as the native NES runtime, vendored unmodified and configured
from outside. FamiStudio itself is not in the build path: the compiler emits the
sound engine's data format directly. FamiStudio the application is a visual
editing and auditioning convenience reached through the FamiStudio Text format.
This is HMP-0 §7's Candidate D, and it was chosen over writing a playback engine
because an original engine was also built and measured, and the measurements say
the prize is smaller than the work.

---

## Repository map

| Path | What |
|---|---|
| `docs/` | the HMP-0 deliverables. Start with the feasibility report |
| `music/` | **composition source.** Six original diagnostic scores |
| `nmt/` | the host library: IR, parser, three emitters, CLI |
| `bench/` | benchmark and demonstration programs, and the NMT-C floor engine |
| `tools/` | build driver, cycle profiler, APU renderer, NSF packager, vendored emulator |
| `third_party/` | vendored dependencies, each with its licence and provenance |
| `tests/` | 46 tests, about 165 s, zero skips after a benchmark run |
| `build/` | **generated. Never committed** |

### Documents

| Document | Covers |
|---|---|
| [HMP0_FEASIBILITY_REPORT](docs/HMP0_FEASIBILITY_REPORT.md) | the recommendation, the engine audit, the comparison, the resource assessment, the roadmap, the risks |
| [MUSIC_LANGUAGE](docs/MUSIC_LANGUAGE.md) | the composition language specification |
| [BENCHMARKS](docs/BENCHMARKS.md) | method, results, and how to reproduce every figure |
| [FAMISTUDIO_INTEROP](docs/FAMISTUDIO_INTEROP.md) | the interoperability assessment and the supported subset |
| [INTEGRATION_CONTRACT](docs/INTEGRATION_CONTRACT.md) | the proposed engine interface. **Designed, not implemented** |
| [REPOSITORY_ARCHITECTURE](docs/REPOSITORY_ARCHITECTURE.md) | this layout, and the rules it enforces |
| [NESMDB_EVALUATION](docs/NESMDB_EVALUATION.md) | Work Package J |
| [LICENSES](docs/LICENSES.md) | third-party licences and redistribution obligations |

---

## Headline measurements

Measured under the verification emulator and read off `ld65`'s map file. Full
table and method in [`docs/BENCHMARKS.md`](docs/BENCHMARKS.md).

| | PRG | zero page | RAM | median CPU/frame | worst |
|---|--:|--:|--:|--:|--:|
| FamiStudio engine, recommended configuration | 2,743 | **8** | 193 | **1,244** | 3,817 |
| FamiStudio engine, minimal configuration | 1,500 | 8 | 125 | 935 | 2,712 |
| GGSound, default configuration | 3,064 | **66** | 168 | not measured | — |
| NMT-C, the original floor engine | 943 | 4 | 78 | 813 | 2,394 |

Music data is 345–746 bytes per track. Stack use is 6 bytes for every engine
measured.

---

## Four things to know before relying on anything here

1. **Nothing is hardware-verified, and nothing has been run under an independent
   emulator.** Every figure comes from the purpose-built verification emulator
   or from the linker. The emulator does not model APU analogue behaviour.
2. **No file this toolkit generated has ever been opened by FamiStudio.**
   Running the application was blocked in the HMP-0 environment. The text
   exporter follows FamiStudio's own reader field for field, which is evidence
   about the format and not about the application.
3. **The recommended runtime does not fit the game engine's remaining
   fixed-bank space**, and the deliberate worst-case benchmark exceeds the CPU
   reservation available to audio. Both are measured, both are reported as
   blocking, and neither is resolved.
4. **Emulator-rendered production audio is not available.** The game engine's
   own pinned emulator records that its audio device is a dummy. What exists is
   one rung below: the real ROM's real register traffic rendered by a
   documented APU model.

---

## Provenance

`tools/nesemu/` is the NES JRPG Engine's own verification emulator, copied
unmodified from `739d4720367582aea22d78f85a81190a595bdd1b`. It is the project
owner's code, not a third-party dependency. It is copied rather than shared
because the toolkit must not depend on the engine repository; HMP-8 should
extract it into a shared package.

The engine repository was inspected **read-only** throughout HMP-0 and is
unchanged. Its accepted production ROM `9484ba8f…7e65` was reproduced
byte-identically from a clean build on a separate copy, which confirms both the
hash and the pinned toolchain.

All music in this repository is original to this project. No commercial game
soundtrack or extracted asset is used anywhere, and two tests enforce it.
