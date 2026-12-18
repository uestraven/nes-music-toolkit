# nes-music-toolkit

A reusable Hybrid Music Production System for the NES: a text composition
language an AI agent can write, a canonical representation, a compiler that
targets a real NES playback engine, and the measurement and auditioning tools
to prove what it produced.

**Status: HMP-5 implementation complete — Executive validation pending.**
The language, the canonical representation, the compiler, the instrument and
sound design system, the CPU budget gate, FamiStudio interchange in both
directions, **emulator-rendered audio** and **NMT Studio** are implemented and
measured. There is still **no production engine integration**, which no
milestone authorises.

```sh
./install.sh                 # builds the playback backend, once
python3 nmt-cli.py studio    # open a .nmt, press Play
```

> **Start here:** [`docs/HMP5_CLOSURE.md`](docs/HMP5_CLOSURE.md) — what HMP-5
> delivered, what is measured, and what is honestly still pending.
> [`docs/NMT_STUDIO_USER_GUIDE.md`](docs/NMT_STUDIO_USER_GUIDE.md) is the
> Executive's operating guide.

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

# Build and measure every benchmark variant, flat and banked
python3 -I tools/run_benchmarks.py

# Qualify a composition against the production CPU profile.
# Exits non-zero if it exceeds the hard limit.
python3 -I tools/cpu_budget.py music/demo_wayfarer.nmt

# Produce the review artifacts, with a hashed manifest
python3 -I tools/make_artifacts.py music/demo_wayfarer.nmt

# Negative controls: break the compiler on purpose and check the oracles notice
python3 -I tools/run_controls.py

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
| [**HMP5_CLOSURE**](docs/HMP5_CLOSURE.md) | **the current state: NMT Studio, emulator-rendered audio, what is pending** |
| [NMT_STUDIO_USER_GUIDE](docs/NMT_STUDIO_USER_GUIDE.md) | how the Executive uses it |
| [NMT_STUDIO_INSTALLATION](docs/NMT_STUDIO_INSTALLATION.md) | install and launch, per platform |
| [NMT_STUDIO_ARCHITECTURE](docs/NMT_STUDIO_ARCHITECTURE.md) | module boundaries, and what each may not decide |
| [HMP5_PLAYBACK_ARCHITECTURE](docs/HMP5_PLAYBACK_ARCHITECTURE.md) | the backend evaluation, measured |
| [AUDIO_FIDELITY_QUALIFICATION](docs/AUDIO_FIDELITY_QUALIFICATION.md) | what the audio evidence establishes, and what it does not |
| [PLAYBACK_BACKENDS](docs/PLAYBACK_BACKENDS.md) | provenance, distribution duties, the NSF/engine boundary |
| [CHANNEL_ISOLATION](docs/CHANNEL_ISOLATION.md) | muting versus recompiling, and why it matters |
| [MUSIC_COMMISSIONING_WORKFLOW](docs/MUSIC_COMMISSIONING_WORKFLOW.md) | Music Agent to Executive, and the MUS-001 request |
| [HMP4_R1_CLOSURE](docs/HMP4_R1_CLOSURE.md) | interoperability, its nine defects, the application qualification |
| [HMP2_CLOSURE](docs/HMP2_CLOSURE.md) | what HMP-2 delivered, and the eight defects it found |
| [HMP2_R1_CORRECTION](docs/HMP2_R1_CORRECTION.md) | the resource accounting correction, and what the figures became |
| [HMP1_CLOSURE](docs/HMP1_CLOSURE.md) | what HMP-1 delivered, the defects it found, the HMP-2 scope |
| [HMP0_FEASIBILITY_REPORT](docs/HMP0_FEASIBILITY_REPORT.md) | the architecture decision, the engine audit, the comparison, the risks |
| [MUSIC_LANGUAGE](docs/MUSIC_LANGUAGE.md) | the composition language specification, v2 |
| [CANONICAL_REPRESENTATION](docs/CANONICAL_REPRESENTATION.md) | NMT-IR v2, and the v1 migration |
| [COMPATIBILITY_MATRIX](docs/COMPATIBILITY_MATRIX.md) | what each layer supports and what happens when one does not |
| [CPU_BUDGET](docs/CPU_BUDGET.md) | the production CPU profile, the accounting, the coverage classes |
| [BANK_ARCHITECTURE](docs/BANK_ARCHITECTURE.md) | the switchable-bank placement, measured, and the soundtrack capacity |
| [BENCHMARKS](docs/BENCHMARKS.md) | method, results, and how to reproduce every figure |
| [FAMISTUDIO_COMPATIBILITY](docs/FAMISTUDIO_COMPATIBILITY.md) | **the interchange matrix: what is format-verified, unsupported, or blocked** |
| [FAMISTUDIO_INTEROP](docs/FAMISTUDIO_INTEROP.md) | the interoperability policy and why the text format was chosen |
| [FAMISTUDIO_SFX_INTEROP](docs/FAMISTUDIO_SFX_INTEROP.md) | why sound effect interchange is unsupported in both directions |
| [SOUNDTRACK_CAPACITY](docs/SOUNDTRACK_CAPACITY.md) | how many tracks fit, measured, on the corrected bank model |
| [INSTRUMENT_FORMAT](docs/INSTRUMENT_FORMAT.md) | NMT-INST v1, and the five runtime capability findings |
| [SFX_FORMAT](docs/SFX_FORMAT.md) | NMT-SFX v1, traced from the runtime that consumes it |
| [INTEGRATION_CONTRACT](docs/INTEGRATION_CONTRACT.md) | the proposed engine interface. **Designed, not implemented** |
| [REPOSITORY_ARCHITECTURE](docs/REPOSITORY_ARCHITECTURE.md) | this layout, and the rules it enforces |
| [NESMDB_EVALUATION](docs/NESMDB_EVALUATION.md) | Work Package J |
| [LICENSES](docs/LICENSES.md) | third-party licences and redistribution obligations |

---

## Headline measurements

Measured under the verification emulator and read off `ld65`'s map file. Full
table and method in [`docs/BENCHMARKS.md`](docs/BENCHMARKS.md).

| | PRG | zero page | RAM | median service | worst |
|---|--:|--:|--:|--:|--:|
| **Banked placement, the production shape** | 2,757 + 41 trampoline | **8 + 3** | 201 + 8 | **1,548** | 2,582 |
| FamiStudio engine, flat, full configuration | 2,757 | 8 | 201 | 1,425 | 2,459 |
| FamiStudio engine, flat, minimal configuration | 1,500 | 8 | 125 | 941 | 2,537 |
| GGSound, default configuration | 3,064 | **66** | 168 | not measured | — |
| NMT-C, the original floor engine | 943 | 4 | 78 | 819 | 2,400 |

Music data is 144–678 bytes per track as the linker lays it out; one 8 KiB bank
leaves 5,398 bytes for it, about **eleven tracks** of the demonstration's
density. Stack use is 6
bytes flat and 11 banked.

**The demonstration composition is CPU-ACCEPTED**: 2,861 cycles on its worst
measured audio-service frame including sound effects, against a 3,000 preferred
target and a 3,500 hard limit, on a bound that is periodic over its whole loop.

---

## Qualification at a glance

| | |
|---|---|
| Regression suite | 103 tests, zero skips |
| Playback oracles | 14 checks × 7 compositions, **35,131 assertions, zero failures** |
| Negative controls | **14, all discriminating and targeted** |
| CPU budget | `demo_wayfarer` ACCEPTED; `bench6_stress` REJECTED as designed |
| Defects found and fixed in HMP-1 | **5**, one of which had shipped in HMP-0 |

## Four things to know before relying on anything here

1. **Nothing is hardware-verified, and nothing has been run under an independent
   emulator.** Every figure comes from the purpose-built verification emulator
   or from the linker. The emulator does not model APU analogue behaviour.
2. **No file this toolkit generated has ever been opened by FamiStudio.**
   Running the application was blocked in the HMP-0 environment. The text
   exporter follows FamiStudio's own reader field for field, which is evidence
   about the format and not about the application.
3. **The recommended runtime does not fit the game engine's remaining
   fixed-bank space.** The switchable-bank placement is built and measured and
   needs a Headquarters decision; the trampoline's fixed-bank cost is 41 bytes.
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
