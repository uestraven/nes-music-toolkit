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
`median`, `p99` and `worst` are steady state, with the caller's `jsr` included
-- see `docs/CPU_BUDGET.md` §2 for the accounting and why HMP-0's had to be
reconciled.

**These figures are HMP-1's and must not be compared with HMP-0's by
arithmetic.** HMP-0's were measured on a compiler that encoded every note one
frame too long, and its full-feature configuration had smooth vibrato on and
volume slides off. `docs/HMP1_CLOSURE.md` §5.1 lists which figures moved and
why.

Two placements are measured. **flat** puts the runtime in a fixed bank and
calls it directly, which is HMP-0's configuration. **banked** puts the runtime
and the music data in one switchable bank behind a far-call trampoline, which
is the placement HMP-0 recommended and HMP-1 §9 asks to be investigated; its
figure is the WHOLE audio-service cost with nothing excluded.

| variant | place | prg | music | zp | ram | median | p99 | worst | stack |
|---|---|--:|--:|--:|--:|--:|--:|--:|--:|
| `fs-full-b1` | flat | 2,757 | 342 | 8 | 201 | 1,305 | 2,731 | 3,038 | 6 |
| `fs-full-b2` | flat | 2,757 | 394 | 8 | 201 | 1,725 | 2,751 | 3,499 | 6 |
| `fs-full-b3` | flat | 2,757 | 417 | 8 | 201 | 1,314 | 2,250 | 2,583 | 6 |
| `fs-full-b4` | flat | 2,757 | 331 | 8 | 201 | 1,456 | 2,082 | 2,638 | 6 |
| `fs-full-b5-sfx` | flat | 2,790 | 342 | 8 | 201 | 1,318 | 2,838 | 3,141 | 6 |
| `fs-full-b6` | flat | 2,757 | 678 | 8 | 201 | 1,790 | 2,884 | 4,120 | 6 |
| `fs-full-b7` | flat | 2,757 | 214 | 8 | 201 | 1,376 | 2,390 | 2,782 | 6 |
| `fs-full-b8` | flat | 2,757 | 144 | 8 | 201 | 1,149 | 2,183 | 3,053 | 6 |
| `fs-full-demo` | flat | 2,757 | 460 | 8 | 201 | 1,425 | 2,260 | 2,459 | 6 |
| `fs-min-b1` | flat | 1,500 | 342 | 8 | 125 | 941 | 2,250 | 2,537 | 6 |
| `fs-nosfx-b1` | flat | 2,381 | 342 | 8 | 158 | 1,162 | 2,592 | 2,899 | 6 |
| `fs-dpcm-b1` | flat | 2,862 | 342 | 8 | 201 | 1,306 | 2,756 | 3,063 | 6 |
| `fs-smoothvib-b1` | flat | 2,855 | 342 | 8 | 201 | 1,317 | 2,793 | 3,069 | 6 |
| **`banked-b1`** | **banked** | 2,757 | 342 | 8 | 201 | **1,428** | 2,855 | 3,162 | **11** |
| `banked-b6` | banked | 2,757 | 678 | 8 | 201 | 1,914 | 3,008 | 4,238 | 11 |
| **`banked-demo`** | **banked** | 2,757 | 460 | 8 | 201 | **1,548** | 2,383 | 2,582 | **11** |
| `banked-demo-sfx` | banked | 2,790 | 460 | 8 | 201 | 1,606 | 2,410 | 2,699 | 11 |
| `nmtc-b1` | flat | 943 | 184 | 4 | 78 | 819 | 1,323 | 2,400 | 6 |
| `nmtc-b3` | flat | 943 | 340 | 4 | 78 | 657 | 1,112 | 2,030 | 6 |

### 4.0 Superseded HMP-0 table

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
| Full feature set over minimal (`fs-min-b1` → `fs-full-b1`) | +1,257 | +76 | +364 |
| Sound effects (`fs-nosfx-b1` → `fs-full-b1`) | +376 | +43 | +143 |
| Playing effects concurrently (`fs-full-b1` → `fs-full-b5-sfx`) | +33 | 0 | +13 |
| DPCM support (`fs-full-b1` → `fs-dpcm-b1`) | +105 | 0 | +1 |
| **Smooth vibrato** (`fs-full-b1` → `fs-smoothvib-b1`) | **+98** | 0 | **+12** |
| **Banking** (`fs-full-b1` → `banked-b1`) | +41 fixed, +3 zp, +8 ram | | **+123** |
| Floor engine against minimal (`fs-min-b1` → `nmtc-b1`) | −557 | −47 | −122 |

### 4.1a Pattern reuse, measured

| | flattened | structured | saving |
|---|--:|--:|--:|
| `bench3_patterns` | 445 | **417** | 28 bytes, 6% |
| `bench8_relative` | 184 | **144** | 40 bytes, 22% |
| `demo_wayfarer` | 505 | **460** | 45 bytes, 9% |

A reference is four bytes against a phrase of eight to sixteen rows, so the
saving grows with repetition. A test asserts the structured form is smaller
than the flattened one, so the references cannot quietly stop being emitted.

### 4.2 Hardware-contract checks, every ROM

| Check | Result |
|---|---|
| Accesses to `$4018`–`$401F` or `$4020`–`$5FFF` | **0** |
| Mapper IRQ enable writes | **0** |
| `$4017` writes that enable the frame IRQ | **0** — every write has bit 6 set |
| PRG-RAM writes | **0** |
| `$2007` reads with the DMC enabled | **0** |
| Undocumented opcodes executed | **0** — the emulator raises on the first one |

### 4.3 Smooth vibrato is OFF, and the reason is qualification

With `FAMISTUDIO_CFG_SMOOTH_VIBRATO = 1` the engine changes the pulse period's
high bits through the **sweep unit** rather than by writing `$4003`, and writes
`$4017` twice per change to clock it. Two measured consequences: the `$4003`
register shadow goes stale, so a register-level oracle reads a pitch up to two
octaves wrong; and the same staleness reaches the APU renderer, so the review
audio is wrong for exactly those notes. Benchmark 1's fourth note read as 238
Hz against the 523 Hz the score asks for, **and the note was correct — the
observation was not.**

It is therefore off by default, which also removes the `$4017` writes the host
engine's contract does not anticipate. Priced at **+98 bytes of PRG and +12
median cycles** and kept measurable with `-D BENCH_SMOOTH_VIBRATO=1`.

### 4.4 The harness waits past vertical blank before updating

Vertical blank begins at scanline 241, so an update started immediately after
the NMI straddles the frame boundary and finishes in frame N or N+1 depending
on how dear it is. Measured: the per-frame counter stalled and then
double-stepped at the three dearest frames of the demonstration composition,
and an oracle sampling at frame boundaries read an envelope one frame late for
exactly those. Polling `$2002` for the end of vertical blank cannot work --
reading it clears the flag -- so the harness uses a calibrated delay, which
costs the harness time and never the measured routine. With it the counter
advances by exactly one in 1,195 of 1,200 frames and the other five are boot.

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
