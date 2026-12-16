> ## SUPERSEDED IN PART BY HMP-1
>
> This report's **architecture recommendation stands and was accepted**:
> Candidate D, our front end on the FamiStudio Sound Engine.
>
> Its **measured figures are superseded** by `docs/HMP1_CLOSURE.md` and
> `docs/BENCHMARKS.md`, and must not be compared with HMP-1's by arithmetic.
> The compiler that produced them encoded every note one frame too long -- a
> defect HMP-1's note-onset oracle found and fixed -- and its full-feature
> configuration had smooth vibrato on and volume slides off. HMP-1 §5.1 lists
> which figures moved and why.
>
> Its §7.2 CPU arithmetic is also superseded: it added the engine's documented
> 149-cycle far call to a window that already ended at a stack-pointer restore,
> counting one `jsr` twice. `docs/CPU_BUDGET.md` §2 replaces the arithmetic
> with one measurement of the whole audio service.

# HMP-0 — Technical Feasibility Report

**Hybrid Music Production System**
**Engineering agent:** Claude Code
**Date:** 16 December 2026
**Status:** submitted for Headquarters review

---

## 0. Recommendation

> ## PROCEED WITH CONDITIONS

Build the Hybrid Music Production System as a **hybrid architecture**
(HMP-0 §7 Candidate D): an original composition language, canonical
representation and compiler in the toolkit, targeting the **FamiStudio Sound
Engine** as the native NES runtime. Do not write a new playback engine.

The conditions are not stylistic. Four of them are resource findings that
block integration until Headquarters acts, and they are listed in §9 with what
each one needs. The two that matter most:

1. **The chosen runtime does not fit in the engine's remaining fixed-bank
   space.** It needs 2,743 bytes; bank 62's single free run is about 1,351 and
   bank 63 is ratified at zero remaining authorised capacity. The runtime must
   go in a switchable bank behind the far-call convention, and that needs an
   explicit architectural decision.
2. **A worst-case music frame does not fit the CPU budget that is actually
   available.** The measured stress arrangement costs 3,817 cycles plus 149
   for the far call, against 3,750 cycles of the future-system reservation
   that remains after M1-D.3 allocated 750 to collision. Ordinary material is
   comfortable — the median is 1,244 — but "ordinary" has to become a
   compiler-enforced bound rather than a hope.

Everything else in the mandate is feasible, and most of it is demonstrated
rather than argued: this report is accompanied by a working composition
language, a working compiler with two independent back ends, eleven benchmark
ROMs measured under the verification emulator, and audio rendered from the
real register traffic of the real ROMs.

---

## 1. What was actually done, and what each result is worth

HMP-0 §18 forbids labelling an untested assumption as a passed qualification,
so this section states the evidence class of everything that follows. The
classes are the host project's own.

| Class | Meaning | Used for |
|---|---|---|
| **[M]** measured | observed under the verification emulator in `tools/nesemu`, or read off `ld65`'s own map file | every ROM, RAM, CPU and stack figure in §5 |
| **[S]** source-verified | read out of the authoritative source of the thing being described | the engine audit in §3, the data formats in §6, licensing in §8 |
| **[U]** upstream-reported | stated by a third party's own documentation and not checked here | two figures in §5.4, each marked |
| **[E]** estimate | engineering judgement | §7's integration arithmetic, marked where it occurs |

**Nothing in this report is hardware-verified, and nothing has been run under
an independent emulator.** The verification emulator models the 6502
cycle-exactly, models MMC3, the PPU registers and NTSC frame timing, and
captures APU register traffic; it does **not** model APU analogue behaviour,
pixel rendering, or DMC DMA cycle stealing unless asked. Every claim here
inherits those limits.

Two capabilities were unavailable and both are recorded rather than worked
around:

* **The FamiStudio application could not be run.** The sandbox refused to
  execute the downloaded release binary. Everything about FamiStudio's data
  format and text format was therefore derived from its source, which is
  strong evidence about the format and is **not** evidence that FamiStudio
  accepts our output. §6.4 says exactly what this leaves unverified.
* **Pently's and GGSound's Python toolchains could not be run** for the same
  reason, so Candidate B is assessed from source and from measured code size
  only, with no playback measurement. §5.4.

---

## 2. Verification of the stated baseline

HMP-0 §3 asks that the engine identifiers be verified before being treated as
confirmed. They were.

| Claim | Result |
|---|---|
| Repository `github.com/uestraven/nes-jrpg-engine` available | **Confirmed.** Cloned read-only; `main` at `739d4720367582aea22d78f85a81190a595bdd1b`, committed 2026-12-16 07:53 UTC |
| Production ROM SHA-256 `9484ba8f…7e65` | **Confirmed, twice.** It is the hash of `release-m2f3-candidate/jrpg-engine-demo.nes` as committed, **and** a clean `make world` from the working tree reproduced it byte-identically |
| Completion tag `m2f3-complete` | **NOT CONFIRMED — the tag does not exist.** The remote carries `m2f1-complete`, `m2f2-complete` and `m2f2-r1-complete` and no `m2f3*` tag at all |
| Milestone M2-F.3 accepted | **Consistent with the repository's own records**, which describe M2-F.3 as closed and integrated into `main` |

The missing tag is reported because §3 asked for publication status to be
verified, not because it indicates a problem: the repository's own closure
convention has repeatedly prepared tags without creating them. It is a
Headquarters bookkeeping item.

**The engine baseline is unchanged by this work.** The clone is read-only and
was never written to; the build verification was performed on a separate copy
under `_engine_build/`, which is outside the toolkit repository and is not part
of any deliverable.

---

## 3. Work Package A — the existing audio architecture [S]

### 3.1 What exists

`src/hardware/apu/apu.s`, 294 lines, and it says what it is in its own header:
*"This is deliberately NOT a music engine: it is a four-step tone sequencer
whose only job is to prove each of the five native channels is reachable and
audible."* That assessment is accurate.

| Question | Answer |
|---|---|
| Audio initialisation | `apu_init`, called once from `reset`. Sets `$4017 = $40` (four-step sequencer, frame IRQ inhibited), `$4010 = 0` (DMC IRQ off), `$4015 = 0`, constant volume 0 on every channel, sweeps disabled |
| APU register handling | Direct stores. The `$4015` enable mask is shadowed in RAM (`enabled_mask`) because reading `$4015` returns status, not the mask |
| Music playback | **None.** No sequencer, no note data, no tempo |
| Sound effects | **None.** `apu_channel_test` plays a four-step diagnostic tone on one channel |
| Update frequency | `apu_tick` runs once per NMI, after the last PPU register write |
| Scheduling | NMI order is fixed: OAM DMA, queued VRAM writes, PPUCTRL/PPUMASK, scroll restore, counters, `input_poll`, `apu_tick` |
| Audio interfaces | `apu_init`, `apu_silence`, `apu_tone`, `apu_noise`, `apu_triangle`, `apu_dmc_start`, `apu_channel_test`, `apu_all_test`, `apu_tick` — declared in `src/engine.inc`. Only `apu_init`, `apu_silence` and `apu_tick` are declared in `src/world/world.inc`, i.e. visible to the production ROM |
| Audio RAM | `enabled_mask`, `audio_playing`, `audio_step`, `audio_timer`, `audio_channel` — 5 bytes, declared in `ram_world.s` under the comment "APU driver state, required by `apu_tick`, which the NMI calls" |
| Bank placement | `apu.s` assembles into `CODE` in fixed bank 63. `DMCSAMPLE` occupies 65 bytes at `$FF00` for a sample nothing plays; `apu.s` asserts its length and references it, so the segment must exist |
| Audio regression tests | The diagnostic ROM's audio screen and the channel-test paths are covered. **There is no music test, because there is no music** |

### 3.2 Constraints the existing architecture imposes

These are the ones that decide the architecture, each verified in the engine's
own sources or documents.

1. **The audio update cannot live in the NMI.** The animated-water MMC3 bank
   write must land inside vertical blank, and the measured remaining margin at
   that write is **109 cycles** at M2-F.3 (113/113/115/109 across four
   workloads, 1,308 observations, zero outside vblank). The engine's own
   feasibility assessment already states the conclusion: *"a typical NES
   driver's per-frame tick is hundreds of cycles, so arrangement A as stated
   does not fit — 111 is not enough."* Our measurements put the smallest
   candidate at 651 cycles and the recommended one at 1,244. The margin is a
   **sampled minimum and a cliff, not an allowance.**
2. **No switchable-bank code may be called from the NMI, and the NMI must not
   read through a PRG window.** Both hold today and both are what make an NMI
   during a far call harmless. The engine's handoff is explicit: *"An audio
   driver reading sequence data through window A would break the convention for
   everything."* A main-thread driver does not breach this; an NMI driver
   reading banked data would.
3. **Mapper IRQs, the APU frame IRQ and the DMC IRQ stay disabled.** A driver
   wanting the frame IRQ for tempo reopens invariant 7.
4. **`$2007` must never be read with the DMC enabled.** A DMC DMA collision
   causes three extra reads on the 2A03.
5. **`src/world/ram_world.s` is the only place the production ROM reserves
   RAM**, and new state must be declared there and documented in
   `PRODUCTION_MEMORY_MAP.md`.
6. **Code in a switchable bank may only execute while that bank is in window A
   (`$8000`)**, and the far-call convention is the only sanctioned way to get
   there. It costs **149 cycles** per call, 5 stack bytes per nesting level
   plus 10 once for an NMI, and 4 MMC3 writes.
7. **A far call is not safe from inside the streamer.** `column_metatile`,
   `row_metatile`, `world_palette_at` and `player_terrain_at` are mid-way
   through reading the tileset through window A.

### 3.3 What must not be duplicated

§6 asks that working audio functionality not be duplicated unnecessarily. The
only reusable piece is `apu_init`'s **silencing and interrupt-inhibiting
sequence**, which any driver needs and which is already correct. The tone
sequencer, the diagnostic tables and the DMC sample are diagnostic-ROM
functionality and have no production use. `src/runtime/text.s`-style reuse
does not apply here: there is nothing to reuse.

---

## 4. Work Package B — playback engine evaluation

### 4.1 The candidates as evaluated

| | Candidate A | Candidate B | Candidate C | Candidate D |
|---|---|---|---|---|
| | FamiStudio Sound Engine | GGSound / Pently | original engine | **hybrid** |
| Runtime | third party, MIT | third party, Unlicense / zlib | ours | **third party** |
| Front end | FamiStudio | FamiTracker txt / pentlyas | ours | **ours** |
| Measured here | **fully** | code size only | **fully** | **fully** — it is A's runtime with our front end |

Candidate D is not a fourth engine. It is the observation that the runtime and
the authoring front end are separable, and the measurements in §5 are
measurements of it: every benchmark marked `fs-*` runs the FamiStudio engine on
music data generated by **this toolkit's own compiler**, from this toolkit's own
composition language, with FamiStudio nowhere in the build.

### 4.2 Why Candidate A wins

**Zero page.** [M] The FamiStudio engine uses **8 bytes** of zero page.
GGSound uses **66**. The production engine has 90 free zero-page bytes and the
streamer has already taken what it needs of them; 66 would consume
three-quarters of what is left of the scarcest kind of RAM in the machine.
This single figure is close to decisive on its own.

**Configurability.** [S] `FAMISTUDIO_CFG_EXTERNAL = 1` moves the entire
configuration out of the vendored file, so the engine is never edited and an
upstream bump is a file replacement rather than a merge. The feature set is
twenty-odd independent switches, and the measurements in §5.2 show what each
group costs: the minimal configuration is 1,500 bytes and the recommended one
2,743.

**Feature completeness against §11.** [S/M] Every item HMP-0 §11 asks for is
present and was exercised: multi-channel sequencing, volume / duty / arpeggio /
pitch envelopes, vibrato, pitch slides, note release, instrument switching,
pattern repetition, tempo, looping, sound effects with priority, and music
channel interruption and restoration. Fading is the one gap and §7.4 says how
it is covered.

**It is FamiTone2's successor.** [S] The engine's own readme: *"This is
essentially a heavily modified version of FamiTone2 by Shiru."* Candidate B's
named incumbent is therefore evaluated through its descendant, which matters
because FamiTone2's canonical distribution was unreachable (§5.4).

### 4.3 Why Candidate C is not recommended

It was built and measured anyway, because §7 asks for the feasibility of an
original engine to be evaluated and an argument without a number is not an
evaluation. `bench/src/nmtc.s` — "NMT-C" — is 745 bytes of original 6502 plus a
192-byte period table, 4 bytes of zero page and 78 bytes of RAM, and it plays
two of the six benchmarks correctly. [M]

It is **deliberately a floor, not a product**: no vibrato, no pitch envelopes,
no slides, no note release, no channel volume track, no duty envelopes, no
sound effects, no DPCM, no PAL, no tempo changes. Its emitter **refuses** a
score using any of those rather than dropping events, which is why §5.3 can
state exactly which benchmarks are comparable.

What the floor establishes is the size of the prize. Against the FamiStudio
engine's minimal configuration, which is the nearest feature match and still
does more, a custom engine could save at most **557 bytes of PRG, 4 bytes of
zero page, 47 bytes of RAM and 122 cycles of median CPU**. [M] To reach the
recommended configuration's feature set it would have to add back sound
effects, vibrato, slides, release, the volume track and pitch envelopes — the
features that account for the 1,243-byte difference between the FamiStudio
engine's minimal and full configurations. The prize is smaller than the work.

Against that, the costs of owning a runtime are real and were paid in
miniature during this investigation: NMT-C shipped with two defects that took
measurement to find, and both are the kind that sound plausible.

* `nmtc_resolve_instrument` walks the instrument table with Y, and Y **is the
  stream cursor**. Every channel latched one pitch and held it for ever. The
  routine's header said Y was not preserved; that is only useful if the caller
  reads it.
* The envelope reader discriminated an output value from a jump with
  `cmp #$FF` followed by `bpl`, which reads the N flag of `A - $FF` — set for
  `A = $7F` as well as for every jump byte. A legitimate envelope value of 127
  would have been taken as a jump to index 127.

Neither would have been caught by listening. Both were caught by comparing the
period the ROM programmed against the frequency the score asked for, which is
now a test (`EmulatedPlaybackPitch`). A production engine would need that
discipline applied to vibrato, slides, release, sound-effect arbitration and
channel restoration as well — and the FamiStudio engine has had that applied
by its own users for years.

**NMT-C is retained as a measurement instrument and an architectural control,
not as a candidate for production.** It should not be deleted: it is the
evidence for this recommendation and the thing that would have to be re-run if
the recommendation were ever revisited.

### 4.4 Candidate D is the recommendation

Adopt the FamiStudio Sound Engine as the runtime and own everything above it.
This is already working. §6 is its specification and §5 its measurements.

---

## 5. Work Package G — comparative benchmarks [M]

Full method, reproduction instructions and raw data: `docs/BENCHMARKS.md` and
`build/bench/results.json`. Benchmark material is in `music/` and is original
to this project (§8.3).

### 5.1 How to read the table

Every figure is **measured**: the ROM/RAM columns come from `ld65`'s map file,
the cycle columns from instruction-level measurement under the verification
emulator over 600 frames per variant.

* **prg** — the playback engine's runtime code and its read-only tables
  (segments `AUDIOCODE` + `AUDIORO`). It excludes music data and the harness.
* **music** — the compiled music data for that scenario.
* **zp / ram** — zero page and general RAM claimed by the engine.
* **first** — the first `audio_update` call, which establishes every envelope
  and is dearer than any later one. Reported separately so it is never
  averaged into a steady-state figure, and pinned by a test.
* **median / p99 / worst** — steady state, first call excluded.
* **+6** — a caller pays 6 more cycles for the `jsr`. The null candidate
  measures 6 cycles for a bare `rts`, so 12 cycles is the floor for calling
  anything at all.

### 5.2 Results

| variant | scenario | prg | music | zp | ram | first | median | p99 | worst | stack |
|---|---|--:|--:|--:|--:|--:|--:|--:|--:|--:|
| `baseline` | null candidate | 2 | 0 | 0 | 0 | 6 | 6 | 6 | 6 | 4 |
| `fs-full-b1` | 1 four-channel melodic | 2,743 | 345 | 8 | 193 | 3,539 | **1,244** | 2,457 | 3,245 | 6 |
| `fs-full-b2` | 2 envelope changes | 2,743 | 397 | 8 | 193 | 3,552 | 1,695 | 2,530 | 3,318 | 6 |
| `fs-full-b3` | 3 patterns and loops | 2,743 | 440 | 8 | 193 | 3,056 | 1,257 | 1,892 | 2,023 | 6 |
| `fs-full-b4` | 4 vibrato and slides | 2,743 | 350 | 8 | 193 | 3,426 | 1,399 | 2,029 | 2,356 | 6 |
| `fs-full-b5-sfx` | 5 music + sound effects | 2,776 | 345 | 8 | 193 | 3,552 | 1,302 | 2,511 | 3,258 | 6 |
| `fs-full-b6` | 6 stress | 2,743 | 746 | 8 | 193 | **4,033** | 1,786 | 2,700 | **3,817** | 6 |
| `fs-min-b1` | 1, minimal features | 1,500 | 345 | 8 | 125 | 2,972 | 935 | 1,942 | 2,712 | 6 |
| `fs-nosfx-b1` | 1, no sound effects | 2,365 | 345 | 8 | 150 | 3,404 | 1,102 | 2,316 | 3,111 | 6 |
| `fs-dpcm-b1` | 1, DPCM compiled in | 2,848 | 345 | 8 | 193 | 3,623 | 1,260 | 2,559 | 3,258 | 6 |
| `nmtc-b1` | 1, floor engine | 943 | 184 | 4 | 78 | 2,126 | 813 | 1,317 | 2,394 | 6 |
| `nmtc-b3` | 3, floor engine | 943 | 324 | 4 | 78 | 1,756 | 651 | 1,106 | 1,114 | 6 |

Sound-effect data is 37 bytes for both effects together, in every build that
has them.

**Stack: 6 bytes, identical across every variant** — 4 of which are the
harness's own NMI entry and `pha`. No playback engine measured here uses more
than 2 bytes of stack beyond the call that entered it. Against the host
engine's 19-byte observed depth and its 15-byte-per-nesting-level budget, audio
is not a stack concern.

### 5.3 What the differences mean

**Features cost 1,243 bytes of PRG and 68 bytes of RAM.** `fs-min` to
`fs-full` is the whole difference between "notes and instruments" and "notes,
instruments, release, volume track, pitch track, slides, vibrato, smooth
vibrato, arpeggio, duty-cycle effect and two sound-effect streams".

**Sound effects cost 378 bytes of PRG, 43 bytes of RAM and 142 cycles of
median CPU** (`fs-nosfx-b1` to `fs-full-b1`), plus 37 bytes of data. Playing
an effect every 20 frames on top of the music added **58 cycles to the median
and 13 to the worst** (`fs-full-b1` to `fs-full-b5-sfx`) — concurrency is
nearly free once the streams exist, because the engine mixes them into an
output buffer it was going to write anyway.

**DPCM support costs 105 bytes of PRG and 16 cycles of median CPU**
(`fs-full-b1` to `fs-dpcm-b1`) — and that is the cheapest part of DPCM. §7.5
is why it is not recommended anyway.

**Pattern reuse made benchmark 3 the cheapest scenario, not the smallest.**
Its CPU figures are the lowest of any `fs-full` variant (p99 1,892, worst
2,023) because a repeated phrase re-attacks fewer distinct instruments. Its
data is the *largest* of the non-stress scenarios (440 bytes) and that is a
finding about our compiler, not about the engines: **NMT-IR v1 flattens
`@pattern` references at parse time**, so neither emitter can use the
engine's pattern-reference opcodes. Both engines support them. §11 makes
preserving pattern structure in the IR an HMP-1 requirement.

**The floor engine is comparable on two scenarios and refuses the rest.**
`nmtc-b1` against `fs-min-b1` is the only like-for-like comparison in the
table, and even there NMT-C does less.

### 5.4 Candidate B, measured as far as it could be

| | measured here | class |
|---|---|---|
| **GGSound** `ggsound.asm`, ca65, default configuration | **3,064 bytes code, 168 BSS, 66 zero page** | [M] assembled with the pinned `ca65`; sizes from `od65 --dump-segments` |
| **Pently** `pentlysound.s` (the sound-effect engine alone) | **382 bytes code, 18 BSS, 32 zero page** | [M] same method |
| **Pently** `pentlymusic.s` (the music engine) | not measurable | its assembly requires `obj/nes/pentlybss.inc`, generated by `tools/pentlybss.py`, and running it was blocked |
| **Pently** per-feature costs | 60 to 410 ROM bytes and 8 to 20 RAM bytes per feature group | [U] `pently/docs/usage.md` |
| **FamiTone2** | not obtained | `shiru.untergrund.net` presented an untrusted TLS certificate and verification was not bypassed. Evaluated through the FamiStudio engine, which its own readme describes as a heavily modified FamiTone2 |

GGSound's 66 bytes of zero page is the finding. Pently is a serious engine with
a genuinely good score language (§6.1 discusses it) and its music engine's
footprint remains unmeasured here; if the recommendation were ever revisited,
Pently is the alternative worth measuring properly, and doing so needs
authorisation to run its toolchain.

### 5.5 One behaviour worth recording before integration [M]

**With smooth vibrato enabled, the FamiStudio engine writes `$4017` during
playback**, alternating `$C0` and `$40` — 65 times in 500 frames on benchmark 1,
which uses no vibrato at all. The writes appear in every configuration with
`FAMISTUDIO_CFG_SMOOTH_VIBRATO = 1` and vanish in `fs-min-b1`, which has it off.

This does **not** breach the host engine's invariant 7: bit 6 is set in both
values, so the frame IRQ stays inhibited, and a test asserts that for every
`$4017` write in every benchmark ROM. What it does do is switch the APU frame
sequencer between four-step and five-step mode mid-playback, which changes the
rate at which hardware length counters and envelopes clock. Both engines set
the length-counter halt bit, so nothing in the measured material depends on it.
It is recorded because the host engine's `apu_init` writes `$4017` exactly once
and its contract does not currently anticipate anything else writing it.

---

## 6. Work Packages C and D — language, representation, interoperability

Full specifications: `docs/MUSIC_LANGUAGE.md` and `docs/FAMISTUDIO_INTEROP.md`.
The summary here is the architectural decision and the evidence for it.

### 6.1 The composition language: MML, extended

HMP-0 §8 asks that Music Macro Language, symbolic event notation and existing
tracker text formats be considered before anything is invented. They were, and
the conclusion is to **extend MML rather than invent a notation**:

* MML's core vocabulary — `c d e f g a b`, `r`, `o`, `l`, `v`, `<`, `>`, `[…]` —
  is already in the training distribution of every general language model.
  That is the single biggest factor in whether an AI agent writes correct music
  on the first attempt, and a new syntax starts with no such prior.
* **Pently's score language was the strongest existing alternative** and was
  read in full. It is better than MML at some things — LilyPond-style relative
  octaves, named chords, `notenames deutsch` — and it is inseparable from
  Pently's own engine and tempo model. Adopting it would mean adopting
  Candidate B. Its good ideas are adoptable individually and §11 proposes one.
* **FamiTracker text and FamiStudio text are machine formats, not authoring
  formats.** They are row-major, verbose, and position-significant; a diff
  between two revisions is unreadable and an agent generating one makes
  alignment errors. They are the right *interchange* format and the wrong
  *source* format, which is exactly how this architecture uses them.

The language is demonstrated, not proposed. The six benchmark scores in
`music/` are written in it; two of them were corrected by the compiler's own
diagnostics during this investigation, which is the evidence that matters:

* `music/bench1_quartet.nmt` asked the pulse channel for G1, and the compiler
  refused it with *"note MIDI 31 … needs an APU period of 2282 and the timer is
  eleven bits (maximum 2047)"*. The FamiStudio engine's shipped note table
  contains periods for notes the hardware cannot play and writes them without
  checking: the low byte lands, the high bits are dropped, and the note plays
  about two octaves wrong. That is silent corruption at the exact point where a
  composer would blame the engine.
* `music/bench6_stress.nmt` drifted to MIDI 19 on the triangle because relative
  octave shifts accumulate across bars. The compiler refused it and the fix was
  to restate the octave per phrase, which is now the documented idiom for
  generated music.

### 6.2 One canonical representation, and it should be the archival artifact

§8 asks whether one canonical intermediate representation should serve all
composition and export formats. **Yes**, and it is demonstrated: `nmt/ir.py`
defines NMT-IR, and `emit_famistudio.py`, `emit_nmtc.py` and `emit_fstext.py`
are all written against it and know nothing about the composition language.
Adding the NMT-C back end required no change to the front end.

The design decisions worth ratifying:

* **Absolute frame times, not durations.** A duration-chained representation
  makes one mis-encoded length shift everything after it and makes a revision
  diff unreadable.
* **The musical-time to frame-clock conversion happens once, in the IR, with a
  rational accumulator.** Every consumer then agrees on the frame number
  because none of them does the arithmetic again. A test asserts the error
  never exceeds half a frame over 64 beats.
* **Pitch is a MIDI note number.** A period is a channel-specific encoding and
  belongs in the emitter with the note table.
* **The IR is the archival artifact and the composition source is the
  authoring artifact.** Both are preserved; §15 of the mandate requires an
  identifiable asset ID, source revision and production artifact identity, and
  the IR carries the first two in its own header.

### 6.3 Known limitation of NMT-IR v1

**It flattens patterns.** `@pattern` and `[…]*n` are expanded during parsing,
so the IR is a flat event list and no emitter can reach either engine's
pattern-reference opcodes. This is measurable (§5.3) and is the first item of
HMP-1 scope.

### 6.4 FamiStudio interoperability: text format, one-way, partly unverified

The recommended interchange is the **FamiStudio Text format**, and the
recommended policy is an **authoritative source-format policy**: NMT-MML is the
source of truth, FamiStudio is a visual editing and audition tool, and a
round trip is supported for *what is heard* and not for *the editor's grid*.

| Capability | Status |
|---|---|
| NMT-IR → FamiStudio Text | **implemented**, `nmt/emit_fstext.py` |
| FamiStudio Text → NMT-IR | **not implemented.** HMP-4 |
| FamiStudio binary `.fms` project | **not implemented and not recommended.** §9 of the mandate forbids committing to an undocumented proprietary parser without demonstrating necessity, and nothing demonstrates it |
| FamiStudio CLI in the production path | **not required.** The toolkit emits engine data directly |
| Verified by opening a generated file in FamiStudio | **NO.** Running FamiStudio was blocked. This is the single largest unverified claim in the package |

The named lossy conversion is a **timing-grid loss, not a timing loss**: every
event is exported on the exact frame it was authored on, but FamiStudio's
editor grid is a `NoteLength` in frames plus a `Groove` chosen by an iterative
optimiser that this exporter does not reproduce, so the export declares
`NoteLength=1` and FamiStudio's displayed BPM reads as a one-frame grid.
Release events and channel arpeggio overrides have no direct Note attribute in
the format and are **dropped rather than approximated**.

---

## 7. Work Packages F and I — hardware features and integration

Full interface: `docs/INTEGRATION_CONTRACT.md`. The findings that bear on the
recommendation:

### 7.1 Where the runtime goes — the binding constraint [M + S]

| | bytes |
|---|--:|
| FamiStudio engine, recommended configuration | **2,743** |
| Bank 62 free, single contiguous run | **≈ 1,351** (6,841 of 8,192 non-fill at the accepted ROM) |
| Bank 63 free | **0 authorised.** Ratified at 83/83 with zero remaining capacity |
| Banks 2–61 | **491,520**, no code may execute from them without the far-call convention |

**The runtime does not fit in the fixed banks.** Nor does the minimal
configuration (1,500 against ≈1,351). Only the floor engine fits, at 943, and
§4.3 says why that is not the answer.

The recommended placement is therefore **one switchable bank holding the
runtime and the music data together**, entered once per frame through
`far_call` from the main loop. At 2,743 bytes of runtime plus 345–746 bytes per
track, one 8 KiB bank carries the engine and roughly seven tracks of the
benchmark material's density. This needs an explicit architectural decision
because:

* it draws one far call per frame, and the engine's own ledger records that
  *"one 149-cycle far call per frame already exceeds the unreserved margin"*;
* the engine's far-call convention is documented as a **scene-level** mechanism
  and has never been used per-frame;
* window A must be restored from `mmc3_banks + 6` on return, and the call must
  not be made from inside the streamer.

### 7.2 CPU budget — the second binding constraint [M + E]

Composing our measurements with the host engine's ledger. The host figures are
quoted from its own documents and are measurements there, not here.

| | cycles |
|--:|--:|
| Measured idle on the worst production frame | 4,644 |
| Less the future-system reservation | −4,500 |
| **Unreserved margin** | **144** |
| Reservation already allocated to collision (M1-D.3) | −750 |
| **Reservation available to audio** | **3,750** |

Against that, per frame:

| scenario | update [M] | + far call [E] | of 3,750 |
|---|--:|--:|--:|
| benchmark 1 median | 1,244 | 1,399 | 37% |
| benchmark 1 p99 | 2,457 | 2,612 | 70% |
| benchmark 1 worst | 3,245 | 3,400 | 91% |
| **benchmark 6 stress worst** | **3,817** | **3,972** | **106% — over** |
| benchmark 6 first call | 4,033 | 4,188 | 112% — over |

**Ordinary material fits and the deliberate worst case does not.** Benchmark 6
is a stress arrangement by construction — sixteenth notes on all four channels,
instrument changes on most beats, every envelope and effect at once — and
nothing says production music must look like that. But "production music will
be gentler" is a hope, and §12 of the mandate forbids presenting one as a
result.

The fix is available and is cheap, because the toolkit can already measure
what it compiles: **make the per-frame CPU cost a compiler-enforced property of
a track.** A composition whose worst frame exceeds an authorised budget is a
build error, with the offending frame named. That is HMP-1 scope and it is the
single most valuable thing the hybrid architecture buys that buying an engine
alone would not.

Two further notes, both from the host engine's own records:
* The first `famistudio_update` call establishes every envelope and is dearer
  than any later one. It happens inside a scene load, in forced blank, where
  there is no frame deadline — so it should be made there deliberately, and
  §7.3 of the integration contract says so.
* **Sampled cycle measurements are not an exhaustive worst case.** 600 frames
  per variant is a sample. The binding frame in the host engine has moved
  between milestones more than once.

### 7.3 Native channel support [M]

All five channels are reachable and four are exercised by the benchmarks.
Everything §11 asks for is present:

| Feature | Status |
|---|---|
| Pulse 1, Pulse 2, Triangle, Noise | **measured playing** in every benchmark |
| DPCM | compiles, priced, **not recommended** — §7.5 |
| Multi-channel sequencing | measured |
| Volume / duty / arpeggio envelopes | measured, benchmark 2 |
| Pitch envelopes, vibrato, pitch slides | measured, benchmark 4 |
| Note release | measured, benchmark 2 |
| Instrument switching | measured, benchmarks 2 and 6 |
| Pattern repetition, music looping | measured, benchmark 3 |
| Tempo changes | supported by the language; **not exercised by a benchmark** |
| **Music fading** | **not provided by the engine.** §7.4 |
| Sound effects, priority, interruption and restoration | measured, benchmark 5 |

### 7.4 Music fading is the one capability gap

The FamiStudio engine has no fade. §11 asks for it and the engine does not
provide it. Three options, in increasing cost:

1. **A channel-volume-track ramp written into the data.** Zero runtime cost,
   zero RAM, and it only fades at points the composer chose.
2. **A host-side attenuation applied to the engine's output buffer** before it
   reaches the APU. The engine already stages its writes in
   `famistudio_output_buf` when thread mode is on, so a post-pass is possible —
   but it would mean enabling `FAMISTUDIO_CFG_THREAD`, which we measured as
   unnecessary otherwise, and it touches the vendored file's data layout.
3. **A scene-level fade in the host engine**, matching the approved twelve-frame
   palette fade so audio and picture fade together.

**Option 3 is recommended** and is deferred to HMP-7, because the host engine's
transition presentation is owner-approved and locked and a fade that disagrees
with the picture would be a presentation change. Options 1 and 2 are available
without touching the engine if an earlier fade is needed.

### 7.5 DPCM: priced, and not recommended [M + S]

| Finding | |
|---|---|
| Cost to compile in | **105 bytes of PRG, 16 cycles of median CPU** [M] |
| Where a sample must live | `$4012` addresses `$C000`–`$FFC0` in 64-byte units, so a sample must be in a **fixed bank** [S] |
| Fixed-bank space available | bank 63: **zero authorised**; bank 62: one ≈1,351-byte run, which the runtime does not fit in either |
| MMC3 PRG mode | the engine uses mode 0, so `$C000`–`$FFFF` is always banks 62/63. Mode 1 would move the fixed window and is a mapper-contract change |
| `$2007` hazard | reading `$2007` with the DMC enabled causes three extra reads; the engine forbids it and a test asserts it never happens |
| `$4016` hazard | DPCM DMA can corrupt a controller read. `input_poll` runs in the NMI every frame |
| Idle 65 bytes | `DMCSAMPLE` at `$FF00` holds a diagnostic sample nothing plays. Reclaiming it is a bank-63 question and bank 63 has no authorised capacity |

**Recommendation: build with `FAMISTUDIO_CFG_DPCM_SUPPORT = 0`.** DPCM is not
blocked by the audio architecture; it is blocked by the fixed-bank ledger and
by two hazards that touch systems outside audio. If percussion needs more than
the noise channel can give, raise it as its own authorisation request with the
`$4016` and `$2007` interactions as the subject.

### 7.6 Audio continuity across scene transitions

Addressed in full in the integration contract. The short answer: the recommended
placement puts the music data and the runtime in the **same switchable bank**,
which is *not* the resource bank a scene load maps into window A — so a scene
load does not disturb audio state, and audio continues across a transition by
default rather than by arrangement. A battle theme is a scene property and gets
its own `music_play`; the engine's own feasibility assessment already identified
that as a clean boundary.

---

## 8. Licensing and third-party obligations [S]

Full detail: `docs/LICENSES.md`.

| Component | Licence | Obligation | Status |
|---|---|---|---|
| **FamiStudio Sound Engine** — vendored, unmodified | MIT, © 2019 BleuBleu | notice must travel with copies | `third_party/famistudio/LICENSE`, beside the code, listed in `docs/LICENSES.md`, asserted by a test |
| GGSound — read only | Unlicense (public domain) | none | not vendored |
| Pently — read only | zlib, © 2017 Damian Yerrick | notice; acknowledgment appreciated | not vendored |
| NES-MDB — read only | MIT, © 2018 Christopher Donahue | notice | not vendored; §10 |
| cc65 2.19 | zlib | notice | pinned by source tarball SHA-256, as the host engine does |
| **FamiStudio demo songs** | commercial soundtrack transcriptions | **must not be used** | **not vendored.** Two tests assert it |

**The one obligation that needs an explicit decision:** a released ROM is an
object-form distribution of MIT-licensed source. MIT imposes no condition on
the binary beyond the notice travelling with copies of the *software*, which
for a game means the notice belongs in the release package and, conventionally,
in the credits. That is a cheap obligation and the only one.

### 8.3 Original material

Every note in this repository is original to this project. The upstream
FamiStudio demo carries transcriptions of three commercial NES soundtracks;
none is vendored, referenced or used, and `HostArtifacts` asserts both that the
demo directory was not vendored and that no file under `music/`, `bench/`,
`nmt/`, `tools/` or `build/gen/` names any of them.

---

## 9. Authorisation requirements

Nothing in this list has been done. Each is a Headquarters decision.

| # | Requirement | Why | Blocks |
|--:|---|---|---|
| 1 | **A switchable bank for the audio runtime and its data**, plus authorisation for **one far call per frame from the main loop** | the runtime does not fit the fixed banks; the far-call convention is documented as scene-level | HMP-7 |
| 2 | **A draw on the future-system CPU reservation**: 1,399 cycles typical, with a bound to be set | 3,750 cycles remain after collision's 750; the stress case exceeds it | HMP-6 |
| 3 | **A permanent RAM allocation: 8 zero-page bytes and 193 general-RAM bytes** | zero page has 90 free and is the scarce kind; general RAM's surplus above the 512-byte reservation is 13 bytes and must not be touched, so this is a reservation draw | HMP-7 |
| 4 | **A per-track CPU budget**, to be enforced by the compiler | otherwise "production music will be gentler" is an assumption | HMP-1 |
| 5 | **Authorisation to run third-party toolchains** (FamiStudio, Pently, GGSound) in a controlled environment | FamiStudio round-trip verification and a proper Pently measurement both need it | HMP-4 |
| 6 | **A decision on DPCM** | recommended against; the decision is not ours | — |
| 7 | **A decision on music fading** | recommended as a scene-level HMP-7 item; it touches locked presentation | HMP-7 |
| 8 | **The `m2f3-complete` tag** | claimed in the mandate, absent from the repository | bookkeeping |

Not required: expansion audio (not authorised and not used), NVRAM (no
candidate wants any), CHR (no candidate uses any), new interrupt sources (none
enabled), stack-page reuse (6 bytes measured, nowhere near a concern).

---

## 10. Work Package J — NES-MDB

Full evaluation: `docs/NESMDB_EVALUATION.md`.

**Summary: adopt nothing, adapt one thing, reference the rest, reject two.**
NES-MDB is a research dataset and a Python 2 package with a compiled C
dependency it downloads at install time. It does not reduce the engineering
effort for composition, conversion or auditioning in any way this project
needs, and it must not become a production dependency.

| Component | Classification |
|---|---|
| `nesmdb/apu.py` register/bitfield decomposition tables | **Adapt** — pure data, MIT, and the one genuinely reusable artifact |
| NLM instruction-stream format | **Reference only** — a good model for a register-trace archival format |
| Expressive / separated score formats | **Reference only** — a useful sanity check on NMT-IR's dimensionality |
| MIDI format and the 24 Hz piano-roll formats | **Reject as a representation** — lossy, fixed-rate, and weaker than NMT-IR for every purpose here |
| The VGMPlay rendering path | **Reject** — a compiled C dependency fetched at install time, for a job our own renderer already does from the real ROM's register traffic |
| The dataset itself | **Reject as a production input** — 5,278 songs from 397 commercial games; HMP-0 §12 and the Work Package J instruction both forbid incorporating them |

---

## 11. Roadmap

§16 asks for the roadmap to be refined and for milestones to be combined where
appropriate. Two combinations are proposed and one milestone becomes
unnecessary.

| Milestone | Scope | Change from the mandate |
|---|---|---|
| **HMP-1** Language, representation and compiler | NMT-MML, NMT-IR v2 **with pattern structure preserved**, the FamiStudio back end, the validator, **and the per-frame CPU budget check** | **HMP-1 + HMP-3 combined.** They are one codebase and splitting them means specifying an interface between a compiler and itself |
| **HMP-2** Instrument and envelope system | instrument library, envelope authoring, sound-effect front end | unchanged |
| **HMP-4** FamiStudio interoperability | text import, **round-trip verification against the real application**, the supported-subset policy | unchanged; depends on authorisation 5 |
| **HMP-5** Audio preview and auditioning | the APU renderer hardened, NSF packaging, the review-artifact workflow, the asset-ID ledger | unchanged |
| **HMP-6** Native NES playback qualification | demonstration ROM, the measured per-frame budget, the register-level oracles, negative controls | unchanged; depends on authorisations 1 and 2 |
| **HMP-7** Engine integration | the interface in `docs/INTEGRATION_CONTRACT.md`, the banked placement, scene transitions, the fade | unchanged; depends on authorisations 1, 2, 3 and 7 |
| **HMP-8** Toolkit release | packaging, documentation, licence compliance | unchanged |
| ~~**HMP-3** Compiler and validation~~ | — | **folded into HMP-1** |

### 11.1 Recommended HMP-1 scope

1. **NMT-IR v2: preserve pattern structure.** The measured consequence of
   flattening is in §5.3 and both target engines support references.
2. **The per-frame CPU budget check.** Compile, run the result under the
   verification emulator, and fail the build when the worst frame exceeds the
   authorised budget, naming the frame. This is authorisation requirement 4
   becoming a tool.
3. **Harden the FamiStudio back end**: tempo changes, volume slides, the
   remaining effect opcodes, and a negative control per opcode.
4. **A register-level playback oracle.** `EmulatedPlaybackPitch` compares the
   period a ROM programmed against the frequency the score asked for, and it is
   what caught both NMT-C defects. Extend it to envelopes, duty, vibrato and
   slides, and make a deliberately broken emitter the control for each.
5. **Adopt one idea from Pently's score language**: LilyPond-style `relative`
   octave mode as an opt-in alternative to MML's `orelative`. It was the thing
   that would have prevented benchmark 6's octave drift, and it is a front-end
   change with no effect on the IR.
6. **Do not start HMP-7 work.** Integration is blocked on four authorisations.

---

## 12. Risks and unresolved questions

| Risk | Severity | Position |
|---|---|---|
| **The stress workload exceeds the available CPU reservation** | **high** | measured, §7.2. Mitigated by making the budget a compiler-enforced property; not mitigated today |
| **The runtime does not fit the fixed banks** | **high** | measured, §7.1. Needs authorisation 1 |
| **No FamiStudio round-trip has ever been performed** | **medium** | §6.4. The exporter follows the reader's own parsing rules field for field, which is evidence about the format and not about the application |
| **Sampled cycle measurements are not an exhaustive worst case** | medium | the host engine's own standing caution. 600 frames per variant is a sample |
| **Nothing has been verified under an independent emulator or on hardware** | medium | the host engine's Mesen container reports *"audio is not verified in the container: the audio device is a dummy"*, so even its qualified emulator cannot verify audio today. §13 |
| **The APU renderer is a model, not an emulator** | medium | it does not model the volume envelope generator, the sweep units, the length counters, DPCM output or any analogue behaviour. Both engines avoid all of those, so nothing measured here exercises them — but a future driver that used one would render wrongly and the renderer would not say so |
| **`$4017` is written during playback** | low | §5.5. Invariant 7 holds; the host contract does not anticipate it |
| Upstream FamiStudio changes | low | vendored at a pinned revision, unmodified, configured from outside, hash asserted by a test |

### 12.1 Unresolved questions

1. **What is the authorised per-frame audio CPU budget?** Everything in §7.2
   depends on the answer and it is not ours to set.
2. **Does FamiStudio open a file this toolkit generated?** Unanswerable here.
3. **Is one far call per frame acceptable?** The convention is documented as
   scene-level and has never run per-frame; 6,374 recorded calls are all at
   depth 1 and none is per-frame.
4. **What renders the authoritative production audio?** §13.
5. **What is the production music's actual density?** The gap between
   benchmark 1 and benchmark 6 is the gap between "comfortable" and "over
   budget", and no production track exists yet.

---

## 13. Work Package E — the auditioning gap, stated plainly

The mandate requires that the authoritative production preview represent the
actual NES playback implementation, and that a generic square-wave synthesiser
not be treated as proof of authentic playback. Four rungs, and where we are:

| Rung | What it is | Status |
|---|---|---|
| 1 Symbolic composition | the score | `music/*.nmt`, `nmt-cli.py report` |
| 2 Approximate synthesised preview | a host synthesiser reading the score | **deliberately not built.** It would be the thing §10 warns against |
| 3 **Native APU playback, modelled** | the real ROM's real register traffic, rendered by a documented APU model | **built and working.** `tools/apurender.py`, five WAVs and five MP3s in `build/audio/` |
| 4 Emulator-rendered production audio | a qualified emulator's own audio output | **NOT AVAILABLE** |

Rung 3 is a genuine step above rung 2 and is not rung 4. Change one byte of the
music data or one instruction of the driver and its output changes; it is
driven by what the engine actually wrote to `$4000`–`$4015`, cycle by cycle.
What it is not is an emulator's audio output.

**Rung 4 is blocked and the reason is in the host project's own reference
emulator contract:** *"Audio is not verified in the container: the audio device
is a dummy."* The pinned Mesen 2.1.1 harness cannot produce audio, and Mesen's
sandboxed Lua exposes no audio-sample API. So the qualified emulator the host
project uses for everything else cannot qualify audio.

Three ways forward, for HMP-5 to choose between:

1. **Qualify a second rendering tool** — an emulator with a documented WAV dump
   (FCEUX's `--soundrecord`, for instance), qualified the way Mesen was: a
   pinned version, a settings contract, and verified behaviour.
2. **Extend the Mesen container** to capture audio outside Lua, which means
   finding out whether Mesen 2.1.1 can do it at all.
3. **Harden the APU renderer** into a qualified model: add the envelope
   generator, the sweep units and the length counters, and validate it against
   a reference recording.

Option 1 is recommended as the cheapest route to rung 4, with option 3 retained
as the offline reviewing path. **Until one of them lands, no artifact from this
toolkit may be described as emulator-rendered production audio.**

The three artifacts that *are* available today:

* **WAV and MP3** from the real register traffic — `build/audio/*.wav`, `*.mp3`.
* **A standalone NES music ROM** — every `build/bench/*/*.nes` is one.
* **An NSF** — `build/audio/b1-famistudio.nsf`, 3,259 bytes, the same engine and
  the same data as the cartridge, playable in any chiptune player.

---

## 14. Acceptance criteria

| Criterion | Status |
|---|---|
| The existing engine audio implementation has been assessed | **Met** — §3, source-verified |
| Viable playback architectures have been compared | **Met** — §4, §5; eleven ROMs measured |
| A recommended architecture is supported by technical evidence | **Met** — §4.4, §5 |
| Memory, CPU, mapper and fixed-bank constraints are addressed | **Met, and two of them are not satisfied** — §7.1, §7.2. Reported as blocking, not resolved |
| AI-assisted musical composition is demonstrated to be feasible | **Met** — six original scores, compiler, two back ends, audible output |
| A realistic FamiStudio interoperability strategy is established | **Met with one unverified element** — §6.4 |
| Authentic playback auditioning is addressed | **Partially met** — §13. Rung 3 built; rung 4 blocked and the blocker named |
| Third-party licensing obligations are identified | **Met** — §8 |
| A credible implementation roadmap is provided | **Met** — §11 |
| The accepted engine baseline remains unchanged | **Met** — §2 |

### Mandatory requirements not satisfied

Stated explicitly as §18 requires:

1. **Fixed-bank placement of the runtime is not possible** within existing
   allocations. Needs authorisation 1.
2. **The worst measured music frame exceeds the CPU reservation available to
   audio.** Needs authorisation 2 and 4.
3. **Emulator-rendered production audio is not available.** The host project's
   own qualified emulator cannot render audio.

None of the three is a dead end; all three need a decision rather than more
investigation, which is why the recommendation is PROCEED WITH CONDITIONS and
not REVISE ARCHITECTURE.
