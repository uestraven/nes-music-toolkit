# HMP-5-R2 — Instrument initialization and silent channel correction

**Issuing authority:** Music Project Headquarters
**Engineering agent:** Claude Code
**Baseline:** HMP-5 `9c5507d` (tag `hmp5-complete`)
**Escalation:** `ESCALATION_silent_channel_defect.md`, MUS-001-B review package

The defect is confirmed, reproduced against the unchanged production compiler,
and corrected. **The root cause is broader than the escalation states and the
supplied candidate patch would not have resolved every reported failure.**

---

## 1. Root cause

**An events item of zero frames encoded to nothing at all.**

A channel-level `@instrument` compiles to an events item whose length is zero —
`nmt/mml.py` emits an item whenever it has events, whatever the length — and
`nmt/emit_famistudio.py` drove its emission from `for f in range(frames)`, which
does not execute when `frames` is 0. Every event in such an item was discarded
silently, with no diagnostic.

A channel that never selects an instrument plays nothing. That is the whole
failure: a composition compiled, validated, and rendered to a WAV of the correct
length while one channel — or all four — was silent.

### Why it was invisible for twelve compositions

`_encode_channel` contained a **hoist**: it emitted a select *before* the loop
label when three conditions all held — the loop point was frame 0, the channel
used exactly one instrument, and that instrument was selected at frame 0. The
hoist exists as an optimisation (looping back need not re-select, and an
instrument change is taken off the loop seam, which is the most expensive frame
in a looping song). It was also, accidentally, **the only path that emitted a
select at all**. Every composition in the repertoire happens to fit it.

### The part the escalation did not reach

The zero-frame item is only the **degenerate case**. `_build_lane` allocates
`frames + 1` entries and deliberately keeps an event at `frame == frames` —
`if f > frames: continue` admits it — but `for f in range(frames)` never read
the last entry. **An event sitting on the boundary an item shares with the next
was dropped at every item length, not only at zero.**

This was found by SC-05, which was written from the escalation's own description
of MUS-001-03, *failed after the first round of correction*, and is the reason
the correction is at the item boundary rather than at the zero-length special
case. A channel that rests a bar and then selects puts its selection at frame
120 of a 120-frame item, and the first round would still have lost it.

### A third fault, not in the escalation at all

A channel that changes instrument **after** a non-zero loop point holds the last
instrument of the pass when it jumps back, not the one the score has in effect
at the loop frame. The engine keeps the selection in RAM across the jump. Every
pass after the first therefore played the **wrong voice** — audible rather than
silent, and so harder to notice than the defect that was reported. SC-07 holds
this shape.

---

## 2. The candidate patch, assessed

The escalation supplied no patch file; §6 of the escalation is the candidate. It
proposes emitting the initial select unconditionally when a channel's first
instrument event is at frame 0, keeping the hoist as a suppression optimisation.

**Correct in direction, incomplete in scope.** The direction — the hoist is an
optimisation that was doing load-bearing work — is right, and is the shape of
the correction made. The condition is not. Three measured failures are outside
it:

| Not fixed by §6 | Why | Measured by |
|---|---|---|
| A **second** channel-level selection | dropped for the same reason as the first. On F2 the patch restores `harmony.warm` and still loses `pad.strings`: total silence becomes the **wrong instrument** | SC-03, SC-04, SC-06 |
| A selection **not at frame 0** | the patch's condition does not hold, and the channel still selects nothing. This is MUS-001-03's partial-silence shape | SC-05 |
| The instrument held on a **loop return** | §6 does not address it at all | SC-07 |

---

## 3. The correction

`nmt/emit_famistudio.py`, three changes, all in the emitter. **No composition
was modified. The engine was not modified.**

1. **The boundary frame belongs to the item's stream.** `_encode_events` now
   emits the state-setting prefix for frame `frames` after its row loop. This is
   exactly right rather than merely expedient: every state opcode *falls through*
   to `@read_byte` instead of ending the row — which is what lets one row carry a
   selection and then a note — so the engine applies it and reads straight on
   into the next item's first row in the same update. It occupies **no row**, so
   a phrase reference's length counter is unchanged. The zero-frame item is this
   case with an empty row loop.

2. **The instrument is restored at the loop label when, and only when, it must
   be.** If the instrument in effect at the loop frame differs from the one the
   stream ends holding, *and* the score does not re-select at the loop frame
   itself, one select byte is emitted under the loop label. When the score does
   re-select there — the common shape, since a loop usually starts a section and
   a section usually names its instrument — no byte is emitted and the only
   requirement is that the select not be *suppressed* against state the loop
   path invalidates. The seam cost is unchanged in that case.

3. **Suppression is tracked honestly.** A `selected` state carries across item
   boundaries, which are reached only in sequence — and is re-established at the
   loop label, which is also reached from the end of the stream. Whatever a
   phrase leaves selected now follows it out of the call, so a later item cannot
   suppress a select against a stale answer.

Two refusals were added where the engine cannot express what the data would ask
of it, converting a silent miscompile into a diagnostic that names the fix:

- a phrase that compiles to **zero rows** (`famistudio_chn_ref_len` is
  decremented and tested, so a zero wraps to 255 and the channel runs away);
- a phrase that selects an instrument **at its very last frame**, where the
  reference's row counter has already expired and the bytes can never be read.
  The call site cannot emit them either, because under a repeated call the state
  must take effect *between* repetitions.

Neither refusal fires on anything in the repertoire.

### What the correction cost

| Measure | Result |
|---|---|
| Compositions changed | **none** |
| Emitted assembly, all 25 compositions in `music/` | **byte-identical** to the pre-correction compiler |
| Every emitter statistic, all 25 compositions | **identical**, including `total_data_bytes` |
| Emitted assembly, the inline-selection control fixture | **byte-identical** |
| Cost where a selection was previously dropped | **one byte** per selection |
| Cost where an instrument must be restored at a loop | **one byte**, on channels that need it |

Verified by emitting every composition from a clean worktree at `9c5507d` and
from the corrected tree and comparing file by file.

---

## 4. The reproductions

All against the **unchanged** production compiler.

| Escalation row | Fixture | What the compiled data did |
|---|---|---|
| MUS-001-01 first revision — play-once introduction, loop at bar 5, **total silence on all four channels** | `f1_nonzero_loop.nmt`, loop frame 120 | no select on **either** channel; both streams open `.byte $41, $08` — a set-reference with nothing selected |
| MUS-001-02 first revision — channel-level selections on PULSE2, **silent for the whole piece** | `f2_two_instruments.nmt`, loop frame 0 | PULSE1 (one instrument, frame 0) got `.byte $80` from the hoist; PULSE2 got **no select byte anywhere** |
| MUS-001-03 first revision — PULSE2 **silent for bars 1–8**, audible from bar 9 | SC-05 and SC-06 | a selection after a rest lands at `frame == the rest item's length` and was dropped, while a selection inside a pattern is compiled into the phrase body and survives. Those two facts together are the reported partial silence |
| Control — the same music with the selections written inside patterns | `f3_inline_control.nmt` | **not a failure**, and must not become one |

Isolated channel peaks, pulse 1 / pulse 2, both passes, 11025 Hz — measured by
swapping the pre-correction compiler in and back out and comparing byte for
byte:

| Fixture | Before | After |
|---|---|---|
| `f1_nonzero_loop` | **0 / 0** — nothing at all | 5384 / 5663 |
| `f2_two_instruments` | 5448 / **0** — the mix conceals it | 5396 / 5669 |
| `f3_inline_control` (control) | 5430 / 5718 | **5430 / 5718** — unchanged, and byte-identical |

### The approved sources are, in part, workarounds

MUS-001-01's own header records that an earlier revision opened with four
play-once introduction bars and a loop marker at bar 5, that it "compiles and
validates cleanly and renders to TOTAL SILENCE on all four channels", and that
the material was moved to the end of the loop instead.

WP B forbids modifying compositions to accommodate compiler defects. These were
modified before the correction existed. **No change has been made to them**:
restoring the composer's intended introduction is an artistic change to approved
material and is not authorized here. It is reported so that the Executive can
ask for it if they wish. With the correction in place a non-zero loop point now
compiles and renders correctly — SC-02 holds exactly that shape on all four
channels.

---

## 5. The permanent silent-channel gate (WP D)

A whole-song peak amplitude cannot see a failed channel, because the channels
that still work fill the meter. **Measured:** with PULSE2 entirely silent,
`sc11_pulses_audible` still peaks at **5418**, 16.5 % of full scale. A mix-level
check passes it.

The gate therefore compares **three independent readings** and reports where
they disagree. `nmt/audibility.py` holds the comparison and the exemptions and
has no emulator, no audio library and no filesystem in it, so it can be tested
against hand-written inputs.

| Reading | Where | What it answers |
|---|---|---|
| 1. The canonical score | `audibility.expect` | which frames should have something sounding, and when quiet is intended |
| 2. Runtime APU register traffic | `tools/cpu_budget.py` | did the engine ever drive this channel at a non-zero level |
| 3. **The channel rendered alone** | `tools/verify_audibility.py` | would a listener hear it |

Reading 2 lives where **production acceptance is decided**:
`production_qualified` now requires it, so a silent channel withholds acceptance
however comfortable the cycle budget. It is free at that point — the profiling
run already played the real data through the real engine — and it needs no audio
backend, which that measurement must not depend on. Reading 3 is a separate gate
step, run by `make audibility` and by `make qualify`. **Both must pass; neither
substitutes for the other**, and each report states which reading it took.

Detection covers complete silence, partial silence (a run of blocks where the
score says notes sound and the isolated channel is below the floor), a channel
that **disappears after the loop seam** (the same material compared across two
rendered passes), and a channel the engine never drives.

### What is not a defect

A gate that cries about intended silence gets switched off, and then it protects
nothing. Each exemption is decided from the **score**, before any measurement is
looked at, so a measurement never has to argue its way out of a false
accusation: an unused channel; a section the composition rests through; an
instrument whose volume envelope is all zeroes; the triangle, which has no
volume of its own and is gated by its envelope; and the frames after a release.

### The gate's own negative controls

Run before the gate, because a check nobody has seen fail is not evidence.

| Control | Required | Result |
|---|---|---|
| a channel forced silent in the emulator, data untouched | reported, **and** the mix stays loud | **ok** — `complete_silence` on pulse2, mix peak 5418 |
| intentional rests and an unused channel | no findings | **ok** |
| an instrument whose volume envelope is zero throughout | no findings | **ok** |

### Comparison is blockwise, deliberately

One block is one second of NTSC frames. A frame-exact comparison of expected
against rendered sound would have to model the attack ramp, the release tail,
the one-frame lag between a register write and the sample it affects, and the
engine's own envelope — four places to be wrong, and HMP-5 was wrong in several
of them before. A block asks a question none of that can change the answer to:
over this whole second, in which the score says a note sounds, did **any** sound
come out?

### There is no attack-count check

WP D asks for missing attacks to be detected. The obvious reading — count writes
to the register that loads the length counter, the APU's own record of a
re-articulation — **does not work against this engine, and was measured not to**:
over 400 frames of MUS-001-01 the engine wrote `$4003` **once** while the score
attacks the melody dozens of times, because rewriting the high period byte
resets the pulse sequencer and clicks. A check built on trigger counts reported
**every healthy composition in the repertoire**. It was removed, the reason is
recorded in the module, and the trigger count is still reported as evidence
rather than as a verdict. A channel that stops re-articulating stops sounding
between its notes, which the blockwise rendered reading sees as partial silence.

---

## 6. Regression coverage (WP C)

`tests/test_hmp5r2.py`, fixtures in `tests/fixtures/hmp5r2/`. Both readings are
exercised: the compiled data, and **actual runtime playback** through the real
NSF, one channel at a time.

**The suite was run against the pre-correction compiler** — taken from a clean
worktree at `9c5507d`, copied over `nmt/emit_famistudio.py`, then restored and
compared byte for byte — because a regression test that has never been seen to
fail is not evidence that it would fail.

| Failed before the correction | Passed before, by design |
|---|---|
| SC-02, SC-03, SC-04, SC-05, SC-06, SC-07 (data) | SC-01, SC-11, SC-12, SC-13 — the cases the hoist already covered. Their job is to prove the correction did not disturb them |
| SC-08 (all four channels), SC-09 (both pulses), SC-10 (runtime) | the gate's own silenced-channel control — it tests the gate, not the compiler |

Full coverage map and the three method faults found and corrected during this
work: `docs/evidence/hmp5r2/WP_C_REGRESSION.json`.

The whole suite is **398 tests, OK, zero skips** — 368 before this work, 30
added here. A skipped test is not a passing one, and §8.3 records the one skip
the clean gate found and how it was closed.

---

## 7. A separate defect, found by the gate on its first run

A noise phrase whose **first row is a rest** renders the entire NSF silent —
every sample digital zero, on every channel. `r4 n2 n2 n2 |` fails;
`n2 n2 n2 r4 |`, the same bar with the rest last, peaks at 10213.

**It is reported, not corrected.** The compiled data is byte-identical before
and after this correction, so the correction neither caused it nor masks it; the
same data plays correctly through the **ROM** harness (146 update calls in 150
frames, worst 3137 cycles, `$4015 = $0F`, noise registers driven normally) and
fails only through the NSF path; and HMP-4 §4 forbids modifying the vendored
engine without escalation. Game Music Emu reports no warning for either file.

**No approved composition is affected.** All 25 compositions in `music/` pass the
gate, MUS-001-01 among them — whose noise part also opens on a rest and which is
audible on all four channels — so the trigger is narrower than "a leading rest"
alone. Full record, including everything excluded:
`docs/evidence/hmp5r2/DEFECT_noise_leading_rest.json`.

---

## 8. Requalification (WP E)

No CPU figure was reused. **The compiler has changed**, so every cached
measurement's fingerprint changed with it, and the studio correctly reported
`STALE` for the entire repertoire until it was remeasured.

### 8.1 CPU, remeasured from scratch

Nine compositions, each rebuilt and reprofiled: the whole song plus further loop
passes for periodicity, then three sound-effect stress periods (17, 23, 31
frames, coprime with common bar lengths so an effect lands at a different phase
each pass). The maximum across all passes is what the verdict uses.

| Track | Identifier | Music only | With SFX stress | Bound | Audible | Previously recorded |
|---|---|--:|--:|---|---|---|
| Hearthlight | `demo-002-village` | 3,016 | 3,380 | PERIODIC | AUDIBLE | matches |
| The Long Road | `demo-003-overworld` | 3,110 | 3,324 | PERIODIC | AUDIBLE | matches |
| **Clash of Banners** | `demo-004-battle` | 3,086 | **3,443** | PERIODIC | AUDIBLE | matches |
| What the River Took | `demo-005-character` | 2,782 | 3,173 | PERIODIC | AUDIBLE | matches |
| Beneath the Vaults | `demo-006-dungeon` | 2,821 | 3,083 | PERIODIC | AUDIBLE | matches |
| The Wayfarer's Road | `demo-001-wayfarer` | 2,582 | 2,861 | PERIODIC | AUDIBLE | matches |
| Period I | `mus-001-01` | 2,836 | 3,230 | PERIODIC | AUDIBLE | matches |
| Period II | `mus-001-02` | 2,758 | 3,038 | PERIODIC | AUDIBLE | matches |
| Period III | `mus-001-03` | 2,969 | 3,194 | PERIODIC | AUDIBLE | matches |

**All eighteen figures agree with the records they are compared against to the
cycle** — the six demonstration arrangements with `docs/HMP2_CLOSURE.md` and
`docs/HMP4_R1_CLOSURE.md`, the three MUS-001-B arrangements with the delivered
`technical/cpu/cpu_qualification.json`. That is the expected result and not a
reused one: the compiled data is byte-identical, so the engine executes the same
bytes, and the agreement is a consistency check on the remeasurement rather than
a substitute for it.

Every composition is **PERIODIC** and **production-qualified**. The fleet
maximum is **3,443 cycles**, `demo-004-battle` under sound-effect stress, **57
cycles inside the 3,500 hard limit** — unchanged, and still the tightest margin
in the set.

Record: `build/gen/cpu_hmp5r2_primary.json`.

### 8.2 Everything else

| Measure | Result |
|---|---|
| Compiled data size, 25 compositions | **identical**, every emitter statistic |
| Instrument selection behaviour | recorded for every composition in `docs/evidence/hmp5r2/instrument_selection_repertoire.txt` |
| Runtime register traffic | every channel with audible notes driven at a non-zero level, all nine |
| Audible channel activity, isolated | **25 of 25** compositions pass the gate |
| Loop continuity | SC-09 and SC-10; and the periodicity each CPU measurement establishes over three passes |
| Production bound classification | PERIODIC for all nine; `PRODUCTION_BOUNDS` unchanged |
| Regression suite | **398 tests, OK, zero skips** (368 before; 30 are new) |

### 8.3 The comprehensive gate

`make qualify`, from a clean tree, serial, every step under the build lock:
Game Music Emu rebuilt from the vendored source, everything recompiled, then
every qualification step in order.

| Step | Result |
|---|---|
| Host compile — music, instruments, SFX, collection, capacity | ok |
| Benchmarks and playback oracles | ok |
| Negative controls, playback | every control **DISCRIMINATING** |
| Laboratory ROM and verification | ok |
| SFX harness and qualification | ok |
| Resource accounting | reported and assembled sizes **agree to the byte**; the over-budget control is **refused** (2,188 true against a 2,152 budget, which the pre-HMP-2-R1 arithmetic understated as 2,116) |
| Collection boundary | **pass** |
| CPU budget, six demonstrations | all **ACCEPTED**, all **PERIODIC**, fleet maximum **3,443** |
| **Audibility controls** | all three **ok** |
| **Silent-channel gate, 25 compositions** | **PASSED** — 25 of 25 AUDIBLE, zero findings |
| Interop round trip, six compositions | **FORMAT-VERIFIED**, 0 failing |
| Interop negative controls | all detected |
| Imported music qualification | ok |
| External qualification package | ok |
| Instrument auditions | ok |
| Audio fidelity, six demonstrations | **FIDELITY CONFIRMED** on all six |
| Audio fidelity controls | **4 of 4 detected**, 0 missed — including "isolation does nothing" and "broken loop seam" |
| Channel isolation | every channel **present in the mix and removed when muted**; every channel **repeats across the loop seam**; DMC silent throughout |
| Studio controls | **10 of 10 detected**, 0 missed |
| Exports, distribution, performance, artifacts, previews, review | ok |
| Diagnostic composition `bench6_stress` | **REJECTED** at 4,216 cycles, **as expected** — the deliberately over-budget arrangement must fail |

**One skip was reported, and it has been closed.** The clean tree exposed that
nothing in the gate produced the imported *revision* that
`HostFamiStudioTextImport.test_an_ir_revision_builds_through_the_same_pipeline`
needs, so it skipped — invisibly on every earlier run, because
`build/revisions/` still held one from earlier work. That is exactly what a
clean serial gate is for. The tests in that class correctly delete the revisions
they create, so the gate now produces one itself, through the production
`studio.import_files` entry point rather than a private helper:
`tools/make_revision.py`, run as a gate step for the same reason the isolated
and faded exports exist. The test now exercises rather than skips.

The gate's measurements were not repeated to close it. Nothing between the gate
and the fix touched production code, a composition, or an instrument library,
and a fixture that was absent cannot have changed a figure; repeating ninety
minutes of measurement to turn one SKIP into one PASS would have produced no new
evidence. What was re-run is named above the result it supports.

---

## 9. Evidence

| Record | What it holds |
|---|---|
| `docs/evidence/hmp5r2/PRESERVATION.json` | SHA-256 of every approved source, delivered NSF and reference render; 39 of 39 delivered checksums verify |
| `docs/evidence/hmp5r2/WP_A_ROOT_CAUSE.json` | the reproductions, the candidate-patch assessment, the scope of the correction |
| `docs/evidence/hmp5r2/WP_C_REGRESSION.json` | the coverage map, the discrimination run, the method faults |
| `docs/evidence/hmp5r2/DEFECT_noise_leading_rest.json` | the separate defect |
| `build/gen/audibility.json`, `build/gen/audibility_controls.json` | the gate and its controls |
| `build/hmp5r2/auditions/` | corrected MUS-001-B renders, full mix and each channel alone, with `MANIFEST.json` (also at `docs/evidence/hmp5r2/auditions_MANIFEST.json`) |

### Reading the audition set

Fifteen renders: a two-loop full mix of each arrangement, and each channel
rendered alone with the others muted **inside the emulator**, so the music data
is untouched and every other channel's timing is unchanged.

**These three arrangements were not affected by the defect.** Their compiled
data is byte-identical before and after the correction, because their pulse-2
selections are written inside patterns rather than at the channel. The renders
exist so the corrected build can be auditioned directly instead of taken on
trust.

One solo render is digital zero: `mus001_03_periodIII_noise_only.wav`. **Period
III has no noise channel** — the composition does not use it, the delivered
review package says so in as many words, and the manifest classifies it from the
score rather than flagging it. Every channel the score intends to be heard is
audible in isolation, in all three arrangements:

| | pulse 1 | pulse 2 | triangle | noise |
|---|--:|--:|--:|--:|
| Period I | 5,719 | 10,950 | 7,361 | 1,882 |
| Period II | 10,791 | 5,884 | 6,033 | 1,883 |
| Period III | 6,796 | 5,909 | 5,914 | *not used* |
