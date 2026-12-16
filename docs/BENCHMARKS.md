# HMP-0 benchmark method and results

Everything here is reproducible from this repository with no network access
once the pinned toolchain is installed. The raw data is
`build/bench/results.json`.

---

## 1. What is measured, and what each figure is worth

| Figure | Source | Class |
|---|---|---|
| PRG, music data, zero page, RAM | `ld65`'s own map file | **measured** (laid out) |
| CPU per `audio_update` call | instruction-level, verification emulator | **measured** |
| Stack depth | lowest stack pointer observed over the run | **measured** |
| APU register traffic | every write, with its CPU cycle | **measured** |
| Forbidden accesses, PRG-RAM writes, `$2007`-with-DMC reads | the emulator's own violation lists | **measured** |

**Not measured anywhere in this repository:** anything under an independent
emulator, anything on hardware, and any analogue audio property. The
verification emulator is taken unmodified from the NES JRPG Engine, where it is
the M0-qualified verification model. It models the 6502 cycle-exactly, MMC3,
the PPU registers and NTSC frame timing, and it captures APU writes. It does
**not** model APU analogue behaviour, pixel rendering, or DMC DMA cycle
stealing unless asked.

---

## 2. The harness

`bench/src/harness.s` is **identical for every candidate**, so a difference
between two measurements is a difference between two playback engines and
nothing else. It:

* boots an MMC3 cartridge the way the engine boots one — `$4017 = $40`,
  `$4010 = 0`, `$4015 = 0`, mapper IRQ disabled;
* maps bank 0 into window A and bank 1 into window B, as
  `world_configure_banks` does;
* arms the PPU NMI and **nothing else**. Rendering stays off: the subject is
  the audio update, and a rendering workload would only add noise. The engine's
  own rendering cost is a separately measured figure in its own ledger and the
  two are composed arithmetically in the feasibility report, never summed from
  one run;
* runs one `bench_audio_update` per frame **immediately after the NMI
  returns**, which guarantees about 29,700 cycles before the next one — so no
  measured window is ever interrupted by an NMI. A test asserts that it never
  was; if one ever is, every cycle figure here is wrong.

### 2.1 How a call is timed

`tools/benchlib.py` watches for the program counter reaching the routine's
first instruction, records the cycle count and the stack pointer, and closes
the sample when the stack pointer returns to where it was. This costs the
emulated machine nothing and perturbs the ROM in no way — no instrumentation is
added to any candidate.

The window runs from the routine's first instruction to the stack pointer being
restored, so it **includes the `rts` and excludes the caller's `jsr`**. The
null candidate measures exactly 6 cycles, which is the `rts`; a caller pays 6
more. Twelve cycles is therefore the floor for calling anything at all.

### 2.2 Why the first call is reported separately

The first `audio_update` establishes every envelope and is dearer than any
later one — 4,033 cycles against a steady worst of 3,817 on the stress
scenario. Averaging it in overstates the steady cost; including it in a "worst
case" describes initialisation rather than playback. It is reported in its own
column and a test pins the relationship rather than either number.

### 2.3 The benchmark cartridge

`bench/cfg/bench.cfg` mirrors the engine's banking contract: window A
switchable (R6), window B switchable (R7), `$C000` fixed, `$E000` fixed,
NES 2.0 header, mapper 4, NTSC. It differs in exactly two documented ways:
**64 KiB of PRG instead of 512 KiB** (bank count does not change a driver's
behaviour; per-bank figures are comparable, the total-capacity figure is not
and is never quoted) and **no PRG-NVRAM** (no candidate wants any, and the
header declaring none is the answer rather than a measurement).

RAM areas are split so that `ld65` reports each engine's zero-page and
general-RAM consumption separately from the harness's.

---

## 3. The material

Six scenarios, matching HMP-0 §12. **All six are original to this project.**

| # | Score | What it isolates |
|--:|---|---|
| 1 | `music/bench1_quartet.nmt` | four-channel melodic arrangement; one instrument per channel, flat volume, no effects. The control |
| 2 | `music/bench2_envelopes.nmt` | the same note count with multi-step volume, duty, arpeggio and pitch envelopes and repeated instrument switching. The difference from 1 is envelope processing |
| 3 | `music/bench3_patterns.nmt` | eight bars from three reusable phrases and a repeat block |
| 4 | `music/bench4_vibrato.nmt` | sustained notes with vibrato, plus portamento slides |
| 5 | scenario 1 **plus** a sound effect every 20 frames, alternating streams | concurrency. Reuses scenario 1's music deliberately: a different score underneath would confound it |
| 6 | `music/bench6_stress.nmt` | **a deliberate worst case**, not musical material: sixteenths on all four channels, instrument changes on most beats, every envelope and every effect at once |

The sound effects (`bench/src/sfx_famistudio.s`) are two original diagnostic
effects hand-authored in the engine's SFX stream format.

**No commercial game soundtrack or extracted asset is used anywhere.** The
upstream FamiStudio demo carries transcriptions of three commercial NES
soundtracks; none is vendored or referenced, and two tests assert it.

---

## 4. Results

600 frames per variant. `prg` is the runtime code and its read-only tables;
`first` is the first call; `median`, `p99` and `worst` are steady state.

| variant | prg | music | zp | ram | first | median | p99 | worst | stack |
|---|--:|--:|--:|--:|--:|--:|--:|--:|--:|
| `baseline` | 2 | 0 | 0 | 0 | 6 | 6 | 6 | 6 | 4 |
| `fs-full-b1` | 2,743 | 345 | 8 | 193 | 3,539 | 1,244 | 2,457 | 3,245 | 6 |
| `fs-full-b2` | 2,743 | 397 | 8 | 193 | 3,552 | 1,695 | 2,530 | 3,318 | 6 |
| `fs-full-b3` | 2,743 | 440 | 8 | 193 | 3,056 | 1,257 | 1,892 | 2,023 | 6 |
| `fs-full-b4` | 2,743 | 350 | 8 | 193 | 3,426 | 1,399 | 2,029 | 2,356 | 6 |
| `fs-full-b5-sfx` | 2,776 | 345 | 8 | 193 | 3,552 | 1,302 | 2,511 | 3,258 | 6 |
| `fs-full-b6` | 2,743 | 746 | 8 | 193 | 4,033 | 1,786 | 2,700 | 3,817 | 6 |
| `fs-min-b1` | 1,500 | 345 | 8 | 125 | 2,972 | 935 | 1,942 | 2,712 | 6 |
| `fs-nosfx-b1` | 2,365 | 345 | 8 | 150 | 3,404 | 1,102 | 2,316 | 3,111 | 6 |
| `fs-dpcm-b1` | 2,848 | 345 | 8 | 193 | 3,623 | 1,260 | 2,559 | 3,258 | 6 |
| `nmtc-b1` | 943 | 184 | 4 | 78 | 2,126 | 813 | 1,317 | 2,394 | 6 |
| `nmtc-b3` | 943 | 324 | 4 | 78 | 1,756 | 651 | 1,106 | 1,114 | 6 |

Sound-effect data is 37 bytes in every build that has it. The harness itself
uses 3 zero-page bytes and 2 BSS bytes in every variant.

### 4.1 Derived differences

| Comparison | PRG | RAM | median CPU |
|---|--:|--:|--:|
| Full feature set over minimal (`fs-min-b1` → `fs-full-b1`) | +1,243 | +68 | +309 |
| Sound effects (`fs-nosfx-b1` → `fs-full-b1`) | +378 | +43 | +142 |
| Playing effects concurrently (`fs-full-b1` → `fs-full-b5-sfx`) | +33 | 0 | +58 |
| DPCM support (`fs-full-b1` → `fs-dpcm-b1`) | +105 | 0 | +16 |
| Floor engine against minimal (`fs-min-b1` → `nmtc-b1`) | −557 | −47 | −122 |

### 4.2 Hardware-contract checks, every ROM

| Check | Result |
|---|---|
| Accesses to `$4018`–`$401F` or `$4020`–`$5FFF` | **0** |
| Mapper IRQ enable writes | **0** |
| `$4017` writes that enable the frame IRQ | **0** — every write has bit 6 set |
| PRG-RAM writes | **0** |
| `$2007` reads with the DMC enabled | **0** |
| Undocumented opcodes executed | **0** — the emulator raises on the first one |

### 4.3 One behaviour recorded for integration

With `FAMISTUDIO_CFG_SMOOTH_VIBRATO = 1`, the FamiStudio engine writes `$4017`
during playback, alternating `$C0` and `$40` — 65 times in 500 frames on
benchmark 1, which uses no vibrato. It vanishes in `fs-min-b1`, which has
smooth vibrato off. Invariant 7 is not breached (bit 6 is set in both values),
but the APU frame sequencer switches between four-step and five-step mode
mid-playback, and the host engine's `apu_init` writes `$4017` exactly once.

---

## 5. Comparability — read this before comparing anything

**`nmtc-*` against `fs-full-*` is not a valid comparison.** NMT-C implements no
vibrato, no pitch envelopes, no slides, no note release, no channel volume
track, no duty envelopes, no sound effects, no DPCM, no PAL and no tempo
changes. Its emitter **refuses** a score using any of those rather than dropping
events, which is why only two scenarios appear for it:

| scenario | NMT-C |
|---|---|
| 1 quartet | **playable** |
| 2 envelopes | refused — pitch envelope |
| 3 patterns | **playable** |
| 4 vibrato | refused — vibrato |
| 6 stress | refused — pitch envelope |

`nmtc-b1` against `fs-min-b1` is the only like-for-like row pair, and even
there NMT-C does less.

**Benchmark 3's data footprint is a finding about our compiler, not the
engines.** NMT-IR v1 flattens `@pattern` references at parse time, so neither
emitter uses either engine's pattern-reference opcodes. Both engines support
them.

**Benchmark 6 is a worst case by construction** and no figure from it may be
quoted as a production workload.

---

## 6. Candidate B, as far as it could be measured

Running Pently's and GGSound's Python toolchains was blocked by the sandbox, so
no playback measurement exists for either. What was measured is code size,
by assembling their sources with the pinned `ca65` and reading
`od65 --dump-segments`:

| | code | BSS | zero page | class |
|---|--:|--:|--:|---|
| GGSound `ggsound.asm`, ca65, default configuration | **3,064** | **168** | **66** | measured |
| Pently `pentlysound.s` — sound effects only | **382** | **18** | **32** | measured |
| Pently `pentlymusic.s` | — | — | — | not assemblable: needs `obj/nes/pentlybss.inc`, generated by a blocked tool |
| Pently per-feature costs | 60–410 ROM, 8–20 RAM per group | | | upstream-reported, `pently/docs/usage.md` |

FamiTone2 could not be obtained: `shiru.untergrund.net` presented an untrusted
TLS certificate and verification was not bypassed. It is evaluated through the
FamiStudio engine, whose own readme describes it as a heavily modified
FamiTone2.

---

## 7. Reproducing

```bash
# 1. Install the pinned toolchain exactly as the engine documents it.
mkdir -p /tmp/cc65-dl && cd /tmp/cc65-dl
curl -sL -o cc65-2.19.tar.gz \
    https://github.com/cc65/cc65/archive/refs/tags/V2.19.tar.gz
echo "157b8051aed7f534e5093471e734e7a95e509c577324099c3c81324ed9d0de77  cc65-2.19.tar.gz" \
    | sha256sum -c -
mkdir -p /tmp/cc65-src && tar -xzf cc65-2.19.tar.gz -C /tmp/cc65-src
cd /tmp/cc65-src/cc65-2.19
make -j8 PREFIX="$HOME/.local/cc65-2.19" && make install PREFIX="$HOME/.local/cc65-2.19"

# 2. Build and measure everything.
cd nes-music-toolkit
python3 -I tools/run_benchmarks.py

# 3. Render audio from the real register traffic.
python3 -I tools/apurender.py build/bench/fs-full-b1/fs-full-b1.nes \
    -o build/audio/fs-full-b1.wav --frames 420

# 4. Build an NSF review artifact.
python3 -I tools/make_nsf.py --name b1-famistudio \
    --include-dir third_party/famistudio \
    --source bench/src/nsf_entry.s \
    --source build/gen/b1-quartet_full_fs.s \
    --source bench/src/sfx_famistudio.s \
    --source bench/src/shim_famistudio.s \
    --title "Diagnostic 1: Quartet" -o build/audio/b1-famistudio.nsf

# 5. Run the tests. A gate run reports zero skips.
python3 -I tests/run_tests.py
```

`ca65 --version` on a correct build reports `ca65 V2.18 - N/A`: the release
tarball carries no git metadata for the version string. The authoritative
identity of the toolchain is the tarball hash, which is the convention the host
engine uses and the reason it is pinned above.

**Determinism.** Nothing is post-processed; no timestamp, path, hostname or
build counter reaches any artifact. `HostArtifacts` rebuilds the null candidate
and compares hashes. The one exception is the `.dbg` file, which records source
mtimes — it is a build intermediate and ships in nothing.
