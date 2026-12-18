# Proposed repository architecture

**Work Package H.** The structure below is the one this repository already
has, extended with what HMP-1 onwards will need. Where the current layout is
provisional, it says so.

---

## 1. Layout

```
nes-music-toolkit/
├── README.md
├── Makefile                      [HMP-1] the one entry point for every build
├── docs/
│   ├── HMP0_FEASIBILITY_REPORT.md
│   ├── MUSIC_LANGUAGE.md         the composition language specification
│   ├── FAMISTUDIO_INTEROP.md     the interchange policy
│   ├── FAMISTUDIO_COMPATIBILITY.md   [HMP-4] the interchange matrix
│   ├── FAMISTUDIO_SFX_INTEROP.md [HMP-4] effects: unsupported, and why
│   ├── HMP4_R1_CLOSURE.md        [HMP-4] the current milestone report
│   ├── INTEGRATION_CONTRACT.md   the proposed engine interface
│   ├── BENCHMARKS.md             method, results, reproduction
│   ├── NESMDB_EVALUATION.md
│   ├── LICENSES.md
│   ├── HMP1_CLOSURE.md           the HMP-1 milestone report
│   ├── CANONICAL_REPRESENTATION.md   NMT-IR v2
│   ├── COMPATIBILITY_MATRIX.md   language / IR / runtime support
│   ├── CPU_BUDGET.md             the production CPU profile and its accounting
│   ├── BANK_ARCHITECTURE.md      the switchable-bank placement, measured
│   ├── evidence/                 baselines and recorded artifact identities
│   └── decisions/                [HMP-2] numbered decision records
├── music/                        COMPOSITION SOURCE — the authoring artifact
│   └── *.nmt
├── instruments/                  [HMP-2] shared instrument library
├── sfx/                          [HMP-2] sound-effect sources
├── nmt/                          the host-side library
│   ├── ir.py                     NMT-IR, the canonical representation
│   ├── mml.py                    the composition language front end
│   ├── emit_famistudio.py        production back end
│   ├── emit_nmtc.py              floor-engine back end + period tables
│   ├── emit_fstext.py            FamiStudio Text interchange, out
│   ├── import_fstext.py          [HMP-4] FamiStudio Text interchange, in
│   ├── compare.py                [HMP-4] semantic equivalence
│   └── cli.py
├── nmt-cli.py                    launcher; hyphenated so it cannot be imported
├── bench/                        benchmark and demonstration programs
│   ├── cfg/{bench,banked,nsf}.cfg  linker configurations; `banked` is the
│   │                               production placement
│   └── src/                      harness, header, shims, trampoline, NMT-C,
│                                 SFX data
├── tools/                        host-side tooling
│   ├── nesemu/                   vendored verification emulator
│   ├── benchlib.py               map parsing and cycle profiling
│   ├── oracle.py                 register-level playback oracles
│   ├── cpu_budget.py             the production CPU gate
│   ├── run_controls.py           negative controls for the oracles
│   ├── build_bench.py            assemble + link one ROM
│   ├── run_benchmarks.py         build and measure everything
│   ├── apurender.py              register trace -> WAV
│   ├── make_nsf.py               NSF packaging
│   ├── make_artifacts.py         the hashed review package
│   ├── verify_accounting.py      [HMP-2-R1] ld65 as the size authority
│   ├── verify_collection_boundary.py  [HMP-2-R1] the 18-song ceiling
│   ├── roundtrip.py              [HMP-4] export, reimport, compare
│   ├── interop_controls.py       [HMP-4] interchange negative controls
│   ├── qualify_imported.py       [HMP-4] imported music vs the gate
│   └── make_external_package.py  [HMP-4] the external qualification package
├── third_party/                  vendored dependencies, one directory each
│   └── famistudio/{famistudio_ca65.s, NoteTables/, LICENSE, VENDORED.md}
├── tests/
│   ├── test_toolkit.py           HMP-0 coverage, retained
│   ├── test_hmp1.py              HMP-1 coverage
│   ├── test_hmp2.py              HMP-2 coverage
│   ├── test_hmp4.py              [HMP-4] interoperability coverage
│   └── run_tests.py
└── build/                        GENERATED. Never committed
    ├── gen/                      compiled IR and emitted assembly
    ├── bench/<name>/             ROM, map, dbg, objects
    ├── nsf/<name>/
    ├── artifacts/<name>/         the hashed review package per composition
    └── audio/                    WAV, MP3, NSF review artifacts
```

### 1.1 Mapping to the mandate's §13 list

| §13 asks for | Where |
|---|---|
| Composition source files | `music/` |
| Instrument definitions | inline in `music/` today; `instruments/` from HMP-2 |
| Canonical music representation | `nmt/ir.py`, serialised to `build/gen/*.json` |
| Compiler | `nmt/mml.py` + `nmt/cli.py` |
| Exporters | `nmt/emit_*.py` |
| Playback engine | `third_party/famistudio/` (production), `bench/src/nmtc.s` (floor) |
| Audio preview tools | `tools/apurender.py`, `tools/make_nsf.py` |
| Demonstration programs | `bench/` — every benchmark ROM is a standalone music ROM |
| Automated tests | `tests/` |
| Documentation | `docs/` |
| Third-party dependencies | `third_party/`, one directory each with `LICENSE` and `VENDORED.md` |
| Generated production assets | `build/`, never committed |

---

## 2. Rules the layout enforces

### 2.1 Source and generated are never in the same directory

`music/` holds what a human or an agent wrote. `build/` holds everything a tool
produced. Nothing in `build/` is committed and nothing outside it is generated,
with **one deliberate exception**: `bench/src/nmtc_tables.inc` is generated by
`nmt/emit_nmtc.py` and lives beside the engine that includes it, because ca65's
include path is simpler than the alternative. It is regenerated by
`tools/run_benchmarks.py` on every run, so it cannot go stale — but it is the
one file where "regenerating assets is a build" applies, and the host project's
own lesson is that running a test suite after regenerating tables but before
relinking compares new tables against an old ROM.

### 2.2 The vendored engine is never edited

`FAMISTUDIO_CFG_EXTERNAL = 1` moves the whole configuration into
`bench/src/shim_famistudio.s`, so the vendored file stays byte-identical to
upstream and an upstream bump is a file replacement rather than a merge. A test
asserts its SHA-256.

**Every directory under `third_party/` carries a `LICENSE` and a `VENDORED.md`**
recording the upstream URL, the exact revision, the retrieval date, the licence
and whether the file was modified. A test asserts both files exist for every
vendored component.

### 2.3 Zero runtime dependencies

The toolkit needs **the Python standard library and the pinned cc65, and
nothing else**. No `numpy`, no `pillow`, no package index. That is not an
accident and it is worth defending: it makes the build offline-capable, makes
the toolkit installable on a machine with no network, and removes a whole class
of "it worked last month" failure. `ffmpeg` is used for optional MP3 review
copies and is **not required** — the WAV is the artifact.

The host engine's build has the same property (pure stdlib generators) and it is
why reproducing its ROM here needed nothing but the toolchain.

### 2.4 One place per definition

The host project has found four separate defects caused by a second copy of one
piece of logic — the palette oracle, `tile_path`, `bench_labels`, and the RNG
acceptance ladder. The toolkit adopts the rule:

* **the period table is generated from the formula**, not transcribed, so the
  table and the comment explaining it cannot drift;
* **the tick-to-frame conversion happens once, in `ir.FrameClock`.** An earlier
  draft of `mml.py` had a second copy in a tempo pre-scan; it was deleted,
  because it would have needed its own copies of the note-length arithmetic,
  patterns, repeat blocks and the `l` default — a second copy of the one piece
  of arithmetic the whole representation depends on;
* **the note-table cross-check is a test**, not a comment.

---

## 3. Build, determinism and artifact identity

### 3.1 Determinism

| Requirement | How |
|---|---|
| Generators depend only on committed files | no timestamp, path, hostname or build counter reaches any artifact |
| No post-processing | the ROM `ld65` writes is the ROM that ships |
| Fixed enumeration order | every emitter iterates sorted or declaration order |
| Verified | `HostArtifacts` rebuilds the null candidate and compares SHA-256 |

**Known exception:** the `.dbg` file records source mtimes. It is a build
intermediate, ships in nothing, and is excluded from any determinism claim.

### 3.2 Pinned dependencies

| Dependency | Pin |
|---|---|
| cc65 | **2.19**, by source-tarball SHA-256 `157b8051…de77`, the host engine's own pin. `ca65 --version` reports `V2.18` because the release archive carries no git metadata; the tarball hash is the authoritative identity |
| FamiStudio Sound Engine | revision `5695ff65d22acbc40f862c5142a643e5ccb8c9bc`, file SHA-256 asserted by a test |
| Verification emulator | vendored from the host engine at `739d4720…` |
| Python | 3.11 or later, standard library only |

### 3.3 Artifact identity

Every build prints the SHA-256 of what it produced. For HMP-5, each approved
track gets a manifest carrying **asset ID, composition source revision, IR hash,
engine data hash, ROM hash and toolchain identity** — the mandate §15
requirement that an approved track have an identifiable asset ID, source
revision and production artifact identity. `#ASSET_ID` already exists in the
language and flows into the IR.

### 3.4 Music format versioning

`#FORMAT` in the source and `nmt_ir_version` in the IR. A foreign version is
**refused, not guessed at**: an IR file from a future toolkit must be migrated
deliberately. Migration scripts belong in `nmt/migrations/` from the first
version bump.

---

## 4. Continuous integration

Proposed for HMP-1, modelled on the host engine's tiers because the lesson there
was expensive:

| Target | Contents | Use |
|---|---|---|
| `make test-quick` | host tests only; no ROM builds, no emulation | the development loop |
| `make test` | everything, zero skips | the gate |
| `make bench` | build and measure all benchmark variants | before quoting a figure |
| `make validate` | a complete second build, compared byte for byte | determinism |
| `make audio` | render WAV, MP3 and NSF review artifacts | auditioning |

**A gate run reports zero skips.** The current suite skips the emulated tests
when the benchmark ROMs are absent and names each skip, so a gate run that
forgot to build cannot be mistaken for a passing one. Measured: 46 tests, about
165 seconds, zero skips after `run_benchmarks.py`.

**Serialise builds against verification runs.** Never rebuild a ROM while a
measurement is reading it; the host project invalidated two full suite runs that
way.

---

## 5. Cross-platform development

| | |
|---|---|
| Host tools | pure Python 3, `pathlib` throughout, no shell invocation except `ca65`/`ld65`/`ffmpeg` |
| Toolchain | cc65 2.19 builds on Linux, macOS and Windows from the same tarball |
| Paths | the launcher resolves the repository root from `__file__`; no tool depends on the working directory |
| `python3 -I` | used throughout. It isolates the interpreter from the current directory and from `PYTHONPATH`, which is why `nmt-cli.py` puts the repository root on `sys.path` itself |
| Line endings | the repository is text-only outside `third_party/.../NoteTables` and `build/` |

Not tested on macOS or Windows in HMP-0. Nothing in the code is
platform-specific, which is a claim about the code and not a measurement.

---

## 6. Relationship to the game engine

**The toolkit does not depend on the NES JRPG Engine and must not.** The mandate
requires it be reusable in future NES projects, so:

* no engine source is vendored. The verification emulator is the one piece of
  engine-derived code here, and it is a general NES model with no game content
  in it;
* the benchmark harness **mirrors** the engine's banking contract rather than
  including its headers, so a different host with a different mapper needs a
  different `bench.cfg` and nothing else;
* the integration contract is a **proposal in this repository**, not a
  dependency. The engine-side trampoline is engine-side code and belongs in the
  engine when HMP-7 is authorised;
* nothing references the game's maps, characters, battle system or narrative.

What the toolkit does depend on is the **NES hardware contract** — NTSC timing,
the APU register layout, the eleven-bit timer, MMC3's window layout. Those are
properties of the console.

### 6.1 The one piece of engine-derived code

`tools/nesemu/` is taken unmodified from the engine repository, where it is the
M0-qualified verification model. For HMP-8 it should be extracted into a shared
package rather than copied, so a fix in one place reaches both. Until then the
copy is recorded here and its provenance is in `README.md`.
