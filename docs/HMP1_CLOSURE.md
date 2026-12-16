# HMP-1 — Closure Report

**Music Language, Canonical Representation and Compiler**
**Engineering agent:** Claude Code
**Date:** 16 December 2026
**Branch:** `hmp1-language-and-compiler`
**Status:** submitted for Headquarters review

---

## 0. Verdict

**HMP-1 is complete.** Every work package was executed, every acceptance
criterion in §15 of the assignment is met, and the deliverables are listed in
§9 below.

The milestone's most valuable output is not the feature list. It is that
**five real defects were found and fixed**, four of them by instruments this
milestone was asked to build, and one of them had shipped in HMP-0 and was
invisible to HMP-0's own tests:

| # | Defect | Found by |
|--:|---|---|
| 1 | **Every note was one frame too long.** An empty-run byte covers N+1 frames, not N; HMP-0's emitter treated it as N, so a score with fifteen-frame notes played at sixteen — about 6.7% slow. HMP-0's pitch oracle passed throughout, because the pitches were right | the **note-onset oracle**, on its first run |
| 2 | **Pitch slides did not slide.** The slide step is in PERIOD units with an inverted sign; it was computed in semitones scaled by 16, so the engine's "stop when the offset crosses zero" test fired on the first frame and the note snapped to its target | the **slide oracle** |
| 3 | **The non-looping terminator hung the ROM.** `@opcode_end_song` falls through to the next byte, and a loop pointed back at it spins for ever inside one update | the **`loop_replaced_by_end` negative control**, which could not discriminate because the ROM it built never got past the first frame |
| 4 | **LilyPond relative-octave mode drifted an octave per bar** — 60, 84, 96, 108, 120 on a figure that should have returned to 60 | a **regression test** written against the figure's intended pitches |
| 5 | **A zero-duration event at a channel's extent was dropped.** A bare `^` release after the final note vanished | a **language test** for the bare-release form |

Every one was found by something built for this milestone, and none would have
been found by listening: a uniformly late score, a slide that arrives
instantly, a hung ROM in a control build, a melody an octave high and a missing
release all sound like plausible music or like somebody else's bug.

Two further findings are measurement artifacts rather than defects, and both
changed the harness rather than the compiler:

* the audio update ran **immediately after the NMI**, which straddled the frame
  boundary, so on the three dearest frames of the demonstration composition the
  per-frame counter stalled and then double-stepped and an oracle sampling at
  frame boundaries read an envelope one frame late. §5.3;
* the banked build makes its **first update inside boot**, under the
  initialisation scheduling contract, and that update was **not counted**. The
  banked build was therefore one score frame ahead of the flat one, which the
  "both placements play the same music" test caught by showing the second note
  where the flat build showed the first. Counting it makes the counter mean
  exactly "score frames played" in both placements.

---

## 1. Baseline and provenance

| | |
|---|---|
| HMP-0 starting revision | `80919c3411a1ff74031a33ff0ff7cf6fba191d22`, working tree clean |
| HMP-0 regression baseline | 46 tests, 0 failures, 0 skips |
| HMP-1 branch | `hmp1-language-and-compiler` |
| Artifact identities at the start | `docs/evidence/HMP0_BASELINE.md` |
| NES JRPG Engine | **read-only throughout; unmodified** |
| Toolchain | cc65 2.19, tarball SHA-256 `157b8051…de77` |
| Vendored runtime | FamiStudio `5695ff65…`, file SHA-256 `e126a8f3…71fe`, **unmodified**, asserted by a test |

**Reproducibility of the accepted HMP-0 evidence is preserved in the honest
sense and not in the literal one.** The HMP-0 report's figures were measured on
a compiler that encoded every note one frame too long; reproducing them exactly
would mean preserving the defect. The HMP-0 baseline document records the
starting revision and every artifact hash, so any HMP-0 figure can be
reproduced by checking that revision out. Every figure in HMP-1's documents is
re-measured and is not comparable with HMP-0's by arithmetic — §5.1 lists which
figures moved and why.

---

## 2. Work Package A — NMT-MML v2

Specification: `docs/MUSIC_LANGUAGE.md`. Implementation: `nmt/mml.py`.

Every item §4 of the assignment lists is supported, and the full table of what
each layer does with each feature is `docs/COMPATIBILITY_MATRIX.md`.

**Added in v2:** note release (`c2^8` and a bare `^`), volume slides (`v4:8`),
LilyPond-style relative octaves (`#OCTAVE_MODE relative`), and a frame grid
(`#FRAME_GRID on`).

**The relative octave mode was adopted and it does improve AI authoring
reliability**, which §4 asked be established rather than assumed:
`music/bench8_relative.nmt` is benchmark 1's melody written with **no octave
command at all** and compiles to the same MIDI notes — 60, 64, 67, 72, 71, 67,
64, 62 — repeating exactly, so **one phrase serves all four bars**. In `mml`
mode the same figure needs `>c<` in the middle and the HMP-0 stress benchmark
is the record of what happens when that drifts.

**Existing HMP-0 composition behaviour is preserved.** Every HMP-0 score still
compiles, and a test pins that benchmark 1 produces the same frames, durations
and pitches it did at HMP-0.

**Unsupported effects produce an explicit error.** The IR's event kinds are a
closed set with a per-channel support table, and each back end refuses a kind
it does not implement by name. `emit_nmtc.py` is the worked example: it refuses
six features, which is how `docs/BENCHMARKS.md` can state exactly which
benchmarks are comparable between the two engines.

**Diagnostics carry file, line and column, and say what to do.** The two that
earned their keep during HMP-1:

```
music/x.nmt:12:4: 5 is not a valid note length: lengths are 1, 2, 4, 8, 16, 32
or 64, optionally dotted, or %N for an explicit tick count. A digit after a
note letter is its LENGTH -- if you meant octave 5, write o5 before the note,
or use < and > to step the octave down and up.
```

```
  WARNING  #FRAME_GRID is on and the realised tempo is 33 frames per beat, but
           the shortest unit this score uses is 6 tick(s) of 48 per beat, which
           is 4.125 frames -- not a whole number. Phrases will be specialised
           instead of shared. Tempos that divide cleanly nearby: 112.7 BPM
           (32 frames/beat), ...
```

The second is what turned the demonstration composition's percussion part from
five specialised phrases into two.

---

## 3. Work Package B — NMT-IR v2

Specification: `docs/CANONICAL_REPRESENTATION.md`. Implementation: `nmt/ir.py`.

| Mandatory property | How |
|---|---|
| Explicit channel ownership | a phrase is keyed `name@channel`; a call naming a phrase not defined for its channel is refused with the list of what is |
| Deterministic musical timing | one `FrameClock` with a rational accumulator over absolute tick positions; a test bounds the error at half a frame over 64 beats |
| Stable instrument references | by NAME, not index, so adding an instrument shifts nothing |
| **Preserved pattern structure** | a channel is a timeline of items; an item is inline events or a **call** |
| Reusable phrase representation | `Phrase`, in local frames, de-duplicated **by content** |
| Versioned serialisation | `nmt_ir_version: 2`; any other version is refused except v1, which migrates |
| Validated event ordering | per phrase and per item, with the frame numbers in the message |
| Explicit loop semantics | an absolute frame, **validated to fall on an item boundary** |
| Deterministic compilation | every emitter iterates sorted or declaration order; a test hashes two compilations of the same score |

**Patterns are not flattened during parsing.** The measurable consequence is in
§5.2.

**Migration strategy, and the honest statement of its limit.** `migrate_v1`
loads a v1 document, turns each channel into one inline item, splits it at the
loop point so the loop still lands on a boundary, and **records in the score's
own notes that pattern structure was not recovered** — because it was discarded
when the v1 file was written and cannot be invented back. A v1 file recompiled
from its **composition source** regains its structure; a v1 JSON migrated in
place does not. Recompiling is the recommended path and takes one command.

**Breaking changes are documented** in `docs/CANONICAL_REPRESENTATION.md` §4.2.
The only one that affected existing code is that `channels` holds items rather
than events; `flatten()` is the v1 view and four HMP-0 tests were updated to
read through it, with the assertions unchanged.

---

## 4. Work Package C — the FamiStudio back end

Implementation: `nmt/emit_famistudio.py`. Compatibility matrix:
`docs/COMPATIBILITY_MATRIX.md`.

| Requirement | Status |
|---|---|
| Correct note encoding | **corrected** — defect 1, the empty-row accounting |
| Instrument envelope encoding | yes, including the release-pointer and pitch-type lead bytes |
| **Native pattern reference and reuse** | **yes** — `$41 <rows> <address>`, with the row count produced by the encoder because `famistudio_chn_ref_len` counts data-reading frames and not frames |
| Correct tempo changes | **yes, as note durations** — in FamiStudio tempo mode the tempo IS the durations, and on NTSC the engine's tempo envelope only skips or doubles a frame for the other region, so nothing is emitted and nothing is lost. A test asserts a tempo change shortens the later notes and emits no tempo opcode |
| Supported effect opcode coverage | release, volume track, volume slides, duty effect, vibrato, pitch slides, arpeggio overrides — **pitch slides corrected**, defect 2 |
| Valid loop generation | **corrected** — defect 3, the non-looping terminator |
| Channel compatibility validation | in the IR, so every consumer agrees |
| Resource limit checks | instruments, reference rows, empty-run chunking, the 11-bit timer, envelope ranges, slide steps, an optional data budget |
| Pointer and index bounds checks | `docs/COMPATIBILITY_MATRIX.md` §4 |
| Deterministic output | asserted by a test |
| Clear failure for unsupported features | by name, for every feature and every disabled build flag |

**The vendored runtime is unmodified** and configured entirely from outside; a
test asserts its SHA-256.

**One runtime feature was turned OFF on qualification grounds, and it is worth
Headquarters' attention.** `FAMISTUDIO_CFG_SMOOTH_VIBRATO` changes the pulse
period's high bits through the **sweep unit** rather than by writing `$4003`:
it sets the low byte to `$FF` or `$00`, enables a one-shot sweep, clocks it by
writing `$4017` twice, and restores the low byte. Two measured consequences:

* the `$4003` register shadow goes stale, so a register-level oracle reads a
  pitch up to two octaves wrong — benchmark 1's fourth note read as 238 Hz
  against the 523 Hz the score asks for, **and the note was correct; the
  observation was not**;
* the same staleness reaches the APU renderer, so the review audio was wrong
  for exactly those notes.

Modelling the sweep unit in both tools would fix the observation. Turning the
feature off fixes the observation **and** removes the `$4017` writes, which the
host engine's `apu_init` performs exactly once and whose contract does not
anticipate anything else writing it. HMP-1 §8 asks for playback correctness to
be qualified; a feature nothing can observe cannot be qualified. Priced at **98
bytes of PRG and 12 median cycles**, and `-D BENCH_SMOOTH_VIBRATO=1` keeps it
measurable.

**No claim of FamiStudio application compatibility is made.** §6 of the
assignment forbids it until application-level verification has been performed,
and it has not: running the application was blocked in HMP-0 and was not
attempted in HMP-1.

---

## 5. Measurements

Full method and results: `docs/BENCHMARKS.md`, `docs/CPU_BUDGET.md`,
`docs/BANK_ARCHITECTURE.md`. Raw data: `build/bench/results.json`,
`build/bench/cpu_budget.json`.

### 5.1 Which HMP-0 figures moved, and why

| Figure | HMP-0 | HMP-1 | Why |
|---|--:|--:|---|
| Runtime PRG, full configuration | 2,743 | 2,757 | volume slides enabled, smooth vibrato disabled |
| Runtime RAM | 193 | 201 | volume-slide state |
| Benchmark 1 music data | 345 | 342 | the corrected empty-row accounting |
| Benchmark 3 music data | 440 | **417** | pattern references |
| Benchmark 1 median, flat | 1,244 | 1,305 | **two changes at once**: volume-slide processing per frame, and HMP-1 includes the caller's 6-cycle `jsr` where HMP-0 did not. The comparable windows are 1,244 and 1,299 |
| **Playback tempo** | 6.7% slow | **correct** | defect 1 |

**No HMP-1 figure may be compared with an HMP-0 figure by arithmetic.** They
were measured on different compilers and, for the tempo, on a compiler that was
wrong.

### 5.2 What pattern structure bought

| | flattened | structured | saving |
|---|--:|--:|--:|
| `bench3_patterns` data | 445 | **417** | 28 bytes, 6% |
| `bench8_relative` data | 184 | **144** | 40 bytes, 22% |
| `demo_wayfarer` data | 505 | **460** | 45 bytes, 9% |

The saving is modest and it is the right size: a four-byte reference against a
phrase of eight to sixteen rows. It grows with repetition — `bench8_relative`
repeats one phrase four times and saves 22% — and a test asserts the structured
form is smaller than the flattened form, so the references cannot quietly stop
being emitted.

**The frame grid is what makes reuse possible at all.** Under a non-grid tempo
the absolute-position rounding differs between repetitions, so they compile to
different bytes and are specialised. `bench3_patterns` at 132 BPM produced 14
phrases; at the grid's 133.55 BPM it produces 9, with `bass_walk` used eight
times and `beat_bar` five.

### 5.3 The harness change, and why a measurement tool needed fixing

Vertical blank begins at scanline 241, about 92% of the way through a frame,
leaving roughly 2,300 CPU cycles before the frame rolls over — and an audio
update costs 1,300 to 3,000. Running the update immediately after the NMI
therefore finished inside frame N on a cheap frame and inside frame N+1 on a
dear one. Measured on the demonstration composition, the per-frame counter
stalled and then double-stepped at frames **484, 836 and 1028** — the loop
seam, the slide, and a four-attack bar, i.e. **exactly the three dearest
frames** — and an oracle sampling at frame boundaries read an envelope one
frame late for precisely those.

Polling `$2002` for the end of vertical blank **cannot work**: reading `$2002`
clears the vblank flag, so the second read returns zero whether or not vertical
blank is over. That version assembled, ran, and changed nothing. A calibrated
delay is the only option a polling loop has on this hardware, and it is
adequate because it costs the harness time and never the measured routine. With
it, the counter advances by exactly one in 1,195 of 1,200 frames and the other
five are boot.

It is also the more faithful placement: the integration contract puts
`audio_update` immediately after the host engine's `water_tick`, which runs
just after `wait_frame` returns inside vertical blank.

### 5.4 The boot update is counted

The banked service makes its first update inside `bench_audio_init`, in forced
blank, because it is the dearest update of the run and the integration contract
puts it where there is no frame deadline. That update was not counted, so the
banked build was one score frame ahead of the flat one for every oracle --
caught by the test that asserts the two placements play the same music, which
found the second note where the first should have been.

`bench_frames` now means "score frames played" in both placements, which is
what every oracle reads it as. The lesson is narrow and worth keeping: **a
counter an oracle treats as a clock must be incremented by every event it is
meant to count, including the ones that happen before the main loop starts.**

---

## 6. Work Package D — CPU budget enforcement

Method, accounting and results: `docs/CPU_BUDGET.md`. Implementation:
`tools/cpu_budget.py`.

**The six-cycle discrepancy is reconciled.** HMP-0 measured a window that
excluded the caller's `jsr` and then added the engine's documented 149-cycle far
call, which already contains a `jsr` of its own — so one `jsr` was counted
twice and another omitted. HMP-1 replaces the arithmetic with **one
measurement** of the whole service, from the main loop's `jsr` through both MMC3
bank maps, the runtime's update, any sound-effect streams and every return. The
6 cycles are added explicitly, once, from a single constant that both the
budget gate and the benchmark runner read, and a test asserts they agree.

**Coverage is the whole song plus two further passes through its loop**, and
the class of the bound is reported: **PERIODIC** when the per-frame cost series
of loop pass 2 is identical to pass 3, which makes the maximum over one pass the
maximum over all time for the looping section. That is a measured periodicity,
not a proof about the engine's state space, and it is labelled as one. Three
passes are needed rather than two because pass 1 may legitimately differ while
the envelopes settle.

**Sound-effect interaction** is covered by re-running with effects every 17, 23
and 31 frames, so an effect lands at a different phase each time.

**Initialisation is reported separately and not judged against the per-frame
limit**, under the initialisation scheduling contract: the integration makes
that call inside a scene load, in forced blank.

**The gate works in both directions.** `demo_wayfarer` is **ACCEPTED** at 2,861
cycles including sound effects, inside the 3,000 preferred target; the
deliberately over-budget `bench6_stress` is REJECTED with the offending frame
and the musical events on it named, the production profile exits non-zero, and
the diagnostic profile compiles it and marks the artifacts NON-PRODUCTION.

**No engine CPU reservation draw is made or implied.** The 3,750 figure is
quoted as reported.

---

## 7. Work Package E — playback correctness oracles

Implementation: `tools/oracle.py`. Controls: `tools/run_controls.py`.

Fourteen checks — pitch, note onset, duration, rests, volume envelopes,
instrument switching, duty envelopes, arpeggios, vibrato, pitch slides, tempo,
pattern reuse, song loops, note release and channel silencing — run over seven
compositions and make **35,131 assertions with zero failures**.

**The separation HMP-1 §8 asks for is structural, not a promise.** Expectations
come from the IR; observations come from the ROM's APU register traffic; the
two readers share no code. That separation is what caught defect 1 on its first
run, after HMP-0's pitch oracle had passed over it for a whole milestone.

**Register observation has a real blind spot and it is reported rather than
hidden.** Re-attacking the same pitch with an instrument whose envelopes are all
constant changes no register, so the second note is indistinguishable from the
first being held. Benchmark 1's triangle part is exactly that; those onsets are
counted as **unobservable** and `Trace.unobservable_onsets` records them, so the
suite reports its own coverage instead of implying it checked everything.

**Fourteen negative controls, all fourteen discriminating and targeted.** Each
names the checks that must fail and the checks that must still pass, and the
driver reports three distinct failure modes rather than one: a must-fail check
that passed (not discriminating), a must-pass check that failed (not targeted),
and a patch that changed no output byte (stale). Three controls were themselves
wrong when first written and the driver said so:

* `off_by_one_empty_rows` was NOT TARGETED because the pitch oracle also failed
  — which is a property of the suite worth recording, not a flaw: the pitch
  oracle samples at the score's own frame numbers, so uniformly late music
  presents the previous note's pitch there;
* `phrase_references_aliased` was NOT PROVEN because it ran on a score with one
  phrase per channel, where aliasing every reference to the first is a no-op;
* `slide_step_zeroed` was NOT DISCRIMINATING because the slide oracle defined
  the origin as "whatever was observed first", which with a zero step is the
  target — so the oracle concluded the slide had already arrived.

A test applies every control's patch to the current sources and asserts it
still changes the output, so a control cannot quietly go stale.

---

## 7a. Work Package G — original musical material

**The HMP-0 diagnostic compositions are preserved unchanged in intent.** HMP-0's
six benchmark *scenarios* were carried by five composition files plus one
scenario that reuses benchmark 1's music with sound effects over it; all six
survive, and benchmark 1 compiles to the same frames, durations and pitches it
did at HMP-0, which a test pins.

Three compositions were added, each to exercise features HMP-1 introduced:

| Composition | Exercises |
|---|---|
| `bench7_expression.nmt` | note release (`^8`), volume slides (`v4:8`), a mid-score tempo change |
| `bench8_relative.nmt` | LilyPond relative octaves and the frame grid; benchmark 1's melody with no octave command at all |
| **`demo_wayfarer.nmt`** | the demonstration: four channels, melody / harmony / bass / percussion, reusable phrases, a clean loop, expressive instruments with release tails |

**"The Wayfarer's Road"** is eight bars in A minor, loops from the top, uses
five instruments, and compiles to a **460-byte `MUSICDATA` segment** -- 394
bytes of phrases, channel streams and envelopes plus the header, the instrument
table, the sample-list stub and the tempo envelope -- with **56 bytes in five
phrases called sixteen times**. It is **ACCEPTED** by the production CPU profile
at 2,861 cycles including sound effects, on a bound that is periodic over its
whole loop.

Two things about its construction are deliberate and both are findings:

* **`#FRAME_GRID` is on, at 112 BPM.** 32 frames per beat, which an eighth and a
  sixteenth both divide, so every bar is exactly 128 frames and one phrase
  serves every repetition of it. At 108 BPM the grid gives 33 frames per beat,
  an eighth is 16.5 frames, and the compiler warns that phrases will be
  specialised rather than shared — it did, and they were: five phrases instead
  of two.
* **The channels do not attack together.** The bass enters on the downbeat, the
  melody an eighth later, the harmony a quarter later and the percussion on the
  off-beats, so no frame carries more than two attacks. Benchmark 1 attacks all
  four on the downbeat and its loop seam measured 4,005 cycles — over the hard
  limit on its own.

It is **a technical and musical demonstration, not approved soundtrack canon**;
the Music Director retains responsibility for composition approval, and the
artifact manifest says so in those words.

## 7b. Work Package H — auditioning artifacts

`build/artifacts/demo_wayfarer/`, nine artifacts with a `MANIFEST.json` and a
`README.md`, every one hashed:

| Artifact | What it is |
|---|---|
| `demo_wayfarer.nmt` | editable composition source |
| `demo_wayfarer.ir.json` | serialised NMT-IR v2 — the archival artifact |
| `demo_wayfarer_famistudio.s` | compiled engine data, ca65 |
| `demo_wayfarer_famistudio.txt` | FamiStudio Text interchange, **generated, not round-trip verified** |
| `demo_wayfarer.nes` | standalone demonstration ROM, banked placement |
| `demo_wayfarer.nsf` | NSF, same engine and data as the ROM |
| `demo_wayfarer.wav` | **model-rendered** from the ROM's register traffic |
| `demo_wayfarer.mp3` | lossy review copy of the WAV |
| `demo_wayfarer_cpu_qualification.json` | the full CPU report |

**The rendering methodology is labelled on every artifact**, and a test asserts
that the audio ones say they are model-rendered and **deny being independently
emulator-rendered production audio, in those words**. The first version of that
test required the phrase "emulator-rendered" to be absent and therefore failed
on a label that correctly said "This is NOT independently emulator-rendered
production audio".

The authoritative production audio qualification gap remains assigned to HMP-5.

## 8. Work Package F — resource and bank architecture

Findings: `docs/BANK_ARCHITECTURE.md`. **Standalone qualification ROMs only.**

The approved direction is implemented and measured: the runtime and its music
data in one switchable bank, entered once per frame through a far-call
trampoline modelled on the engine's. **41 bytes of fixed bank**, 3 of zero page,
8 of general RAM, **+5 stack bytes** matching the engine's documented figure,
and **+123 cycles** per frame.

**Capacity, measured:** one 8 KiB bank leaves **5,398 bytes** for music data
after the runtime and the sound effects, which is about **thirteen tracks of
the demonstration composition's density** and all eight of this repository's
compositions twice over. A 30–60 minute demonstration game needs perhaps ten to
twenty tracks, so single-bank is adequate for the project's actual target.

Four options for a larger soundtrack are assessed and none is foreclosed: the
IR and the emitter carry **no bank concept at all**. Option C — runtime in
window A, data in window B — is technically available and **not recommended**,
because window B is the host engine's second resource window and the streamer
reads through it.

---

## 9. Deliverables

| # | Deliverable | Where |
|--:|---|---|
| 1 | Versioned NMT-MML specification | `docs/MUSIC_LANGUAGE.md` |
| 2 | NMT-IR v2 specification and implementation | `docs/CANONICAL_REPRESENTATION.md`, `nmt/ir.py` |
| 3 | Hardened FamiStudio compiler back end | `nmt/emit_famistudio.py`, `docs/COMPATIBILITY_MATRIX.md` |
| 4 | CPU budget validation implementation | `tools/cpu_budget.py`, `docs/CPU_BUDGET.md` |
| 5 | Musical playback qualification framework | `tools/oracle.py`, `tools/run_controls.py` |
| 6 | Updated diagnostic composition library | `music/` — eight compositions |
| 7 | Original musical demonstration and review artifacts | `music/demo_wayfarer.nmt`, `build/artifacts/demo_wayfarer/` |
| 8 | Resource and bank architecture findings | `docs/BANK_ARCHITECTURE.md` |
| 9 | Regression results and reproducible evidence | `tests/`, `docs/BENCHMARKS.md`, `docs/evidence/` |
| 10 | Consolidated closure report | this document |
| 11 | Recommended HMP-2 scope | §12 |

---

## 10. Acceptance criteria

| Criterion | Status |
|---|---|
| The composition language is documented and usable | **Met** — `docs/MUSIC_LANGUAGE.md`; eight compositions written in it, two of them corrected by its own diagnostics |
| Canonical representation versioning is implemented | **Met** — v2, with a v1 migration and documented breaking changes |
| Pattern structure survives compilation | **Met** — measured in §5.2, asserted by a test, and verified in playback by `check_phrase_reuse` |
| Supported musical features produce correct measured behaviour | **Met** — 35,131 oracle assertions, zero failures |
| Invalid and unsupported material is explicitly rejected | **Met** — by name, in the language, the IR and both back ends |
| CPU budget enforcement is functional | **Met** — `demo_wayfarer` ACCEPTED, `bench6_stress` REJECTED |
| Over-budget negative controls fail correctly | **Met** — the production profile exits non-zero on the stress arrangement |
| Original review material compiles and plays | **Met** — nine hashed artifacts, oracles pass on the demonstration ROM |
| Existing regression coverage is preserved | **Met** — all 46 HMP-0 tests retained; four updated for the v2 access path with assertions unchanged, one replaced with documented stronger coverage (§11) |
| Generated assets are reproducible | **Met** — deterministic emission asserted by a test; the null-candidate ROM rebuilt and hash-compared |
| Remaining qualification limitations are disclosed | **Met** — §11 |
| The NES JRPG Engine baseline remains unchanged | **Met** — read-only throughout; the clone is clean |

### 10.1 One replaced assertion, with its replacement coverage

HMP-0's `test_the_stress_workloads_first_call_is_dearer_than_every_later_one`
asserted that initialisation costs more than any steady frame. That was true at
HMP-0 — 4,033 against a steady worst of 3,817 — and is **no longer true**,
because HMP-1 found the loop seam, where every channel takes its jump and reads
its first row in one update.

The replacement, `..._is_reported_separately`, asserts that the first call
costs more than a typical frame *and* that the stress benchmark still exceeds
the hard limit, so it is still serving as the over-budget control. Together
with `tools/cpu_budget.py`, which reports and judges initialisation separately
— something HMP-0 did not do at all — the coverage is stronger, not weaker.

---

## 11. Remaining limitations, disclosed

1. **No FamiStudio application verification.** No file this toolkit generated
   has been opened by FamiStudio. The text exporter follows the format's own
   reader field for field, which is evidence about the format and not about the
   application. Compatibility is not claimed.
2. **Emulator-rendered production audio is still unavailable**, and the gap
   remains assigned to HMP-5. The WAV and MP3 are rendered by the host APU
   model from the ROM's own register traffic and are labelled as such in the
   artifact manifest, which a test checks.
3. **The APU model does not model the sweep unit, the hardware volume
   envelope, the length counters or DPCM.** Smooth vibrato is off partly
   because of the first of those; a future driver that used any of them would
   render wrongly and the renderer would not say so.
4. **Twenty onsets per benchmark are unobservable at register level.** Reported,
   bounded and attributed.
5. **`bench7_expression`'s CPU bound is SAMPLED, not PERIODIC**, so its verdict
   is provisional. Its loop passes 2 and 3 differ and the cause is not
   established.
6. **No concurrency measurement exists.** Every figure is the audio service
   running alone; composing it with the host engine's frame budget is
   arithmetic and is an estimate.
7. **PAL and dual-region are unimplemented** in the emitter, which would need
   FamiStudio's tempo-envelope optimiser.
8. **Sound effects are hand-authored** in the engine's stream format; a front
   end is HMP-2.
9. **Multi-song data blobs are unimplemented**, so the capacity figures in
   `docs/BANK_ARCHITECTURE.md` §3 are an upper bound — a real multi-song blob
   would share envelopes and be smaller.
10. **Nothing is hardware-verified and nothing has run under an independent
    emulator.**

---

## 12. Recommended HMP-2 scope

HMP-2 was "Instrument and envelope system". The work below is what HMP-1's
findings say it should contain, in dependency order.

1. **A sound-effect front end.** The one authoring gap left. Effects are
   currently hand-written bytes in `bench/src/sfx_famistudio.s`, and the
   engine's arbitration — louder wins, per channel, per frame — means an
   effect's volume envelope is a *design* decision the Music Director should be
   making in the language, not a byte an engineer types.
2. **A shared instrument library** under `instruments/`, with `include`-style
   reuse across compositions. Five of the eight compositions define near
   identical instruments.
3. **Multi-song data blobs.** The engine's header already carries a song count
   and a per-song channel-pointer table. This shares envelopes between tracks
   and is the prerequisite for any real capacity figure.
4. **Instrument-level oracles and their controls.** The envelope checks
   currently anchor on one note per channel; extend them to every attack, and
   add a control per envelope type.
5. **Resolve `bench7_expression`'s SAMPLED bound.** Either find what is not
   periodic or establish that nothing is and the detector is too strict.
6. **A `Makefile`** with the tiers `docs/REPOSITORY_ARCHITECTURE.md` §4
   proposes. The commands exist; the entry point does not.
7. **Tuplets.** `%<ticks>` covers them arithmetically and is ugly; a `{…}` form
   is the obvious addition and it is a front-end change only.

**Not in HMP-2:** engine integration (HMP-7, and blocked on four
authorisations), authoritative audio rendering (HMP-5), FamiStudio
round-tripping (HMP-4), DPCM and expansion audio (not authorised), and
soundtrack canon (the Music Director's).

---

## 13. Authorisation requirements

Unchanged from HMP-0 §9, and none of them blocks HMP-2:

| # | Requirement | Blocks |
|--:|---|---|
| 1 | A switchable bank for the audio runtime and data, plus one far call per frame from the main loop | HMP-7 |
| 2 | A draw on the future-system CPU reservation | HMP-6 |
| 3 | A permanent RAM allocation: 11 zero-page bytes and 209 general-RAM bytes, as measured in the banked placement | HMP-7 |
| 4 | ~~A per-track CPU budget~~ | **satisfied** — Headquarters set it and the compiler enforces it |
| 5 | Authorisation to run third-party toolchains in a controlled environment | HMP-4 |
| 6 | A decision on DPCM | — |
| 7 | A decision on music fading | HMP-7 |
| 8 | The `m2f3-complete` tag | bookkeeping |

Requirement 3's figures are up from HMP-0's 8 and 193: the banked placement
adds 3 zero-page bytes and 8 general-RAM bytes for the trampoline's pointers
and MMC3 shadow, and volume-slide support adds 8 bytes of runtime state.
