# HMP-5-R2.1 — Audibility verification and noise initialization

**Issuing authority:** Music Project Headquarters
**Engineering agent:** Claude Code
**Baseline:** HMP-5 `9c5507d` (tag `hmp5-complete`)
**Branch:** `hmp5-r2-instrument-initialization` — main not advanced, no tag, nothing published

This report is consolidated: it carries the figures HMP-5-R2 was asked for and
did not contain, and the R2.1 work. Measurements already completed are cited,
not repeated; §8 says exactly what was re-run and why.

---

## 1. Commit identities

| Commit | What it is |
|---|---|
| `9c5507d` | baseline, tag `hmp5-complete` — the unchanged production compiler every reproduction was measured against |
| `76f895f` | HMP-5-R2 — the compiler correction, the silent-channel gate, SC-01…SC-14 |
| `92d0bed` | HMP-5-R2 — audition manifest classifies intended silence from the score |
| `b468c01` | HMP-5-R2.1 — musical-activity verification, HMP-AUDIO-002 root cause, the restoration candidate |

---

## 2. The replacement musical-activity verification

HMP-5-R2 removed an attack-count check that fired on every healthy composition
in the repertoire: the engine wrote the pulse length-counter register **once**
in 400 frames of MUS-001-01 while the score attacks the melody dozens of times,
because rewriting the high period byte resets the sequencer and clicks.

**The replacement is not a new instrument.** `tools/oracle.py` already asks the
right question correctly — for every note the score attacks, did *anything* in
the APU change within one frame of the score's own frame number: period, volume,
duty, or the triangle's linear counter. That is re-articulation **observed**,
not inferred from one register the engine deliberately avoids writing, and
`tools/run_controls.py` already proves it discriminates.

What was missing was **where it was pointed**. The oracle ran over seven
diagnostic compositions and one demonstration. The other five demonstration
arrangements and **all three MUS-001-B arrangements had never had their musical
activity verified at all.**

`tools/verify_activity.py` (`make activity`, and a step in `make qualify`) runs
`note_onsets`, `pitches`, `rests` and `retrigger` per channel over every
composition in `music/`.

### The window is the whole composition

The oracle has traced 600 frames since HMP-1, which suited diagnostic
compositions that fit inside it. The production arrangements do not —
MUS-001-01 is 4,608 frames — and these checks **refuse to pass a note they
could not observe**: pointed at a prefix they report *"score frame 628 is past
the end of the 600-frame trace"* rather than quietly verifying an opening and
calling the arrangement checked. So the trace runs the whole composition. At
about 33 ms per frame that is roughly twenty minutes for the repertoire, which
is affordable for an answer that would otherwise cover the first ten seconds.

### Which check actually catches the defect

Run against the pre-correction compiler, the reproduction fixtures **FAIL**;
with the correction they **VERIFY**. The discriminating check is not the obvious
one:

| Check | On data whose channel selects no instrument |
|---|---|
| `note_onsets` | **PASSES** — the period still changes at every note; only the volume is wrong |
| `retrigger` | **FAILS** — *"the note at frame 30 re-attacks MIDI 62 with instrument 'harmony.warm', whose volume envelope starts at 7, and the ROM programmed volume 0"* |

That is why the check set is a set, and it is recorded so the next person does
not drop `retrigger` as redundant.

### A method fault found and corrected during this work

Pointed at the whole repertoire, `pitches` reported two approved compositions as
out of tune. Both were the checker's fault, not the music's:

| Composition | Reported | Actual cause |
|---|---|---|
| `mus001a_candC_p1`, pulse 2 | 1,204 cents out at frame 0 | `bell.chime` defines an **arpeggio envelope `[12, 7, 0]`** — exactly an octave on the first frame |
| `demo_dungeon`, triangle | 69 cents out at frame 288 | `bass.percussive` defines a **pitch envelope `[-24, -12, -5, -2, 0]`** sweeping into the note |

`check_pitches` compares the programmed period against the **bare note's**
pitch, so it is only valid where nothing is modulating pitch at the attack; the
oracle verifies those cases through its arpeggio and pitch-envelope checks.
`verify_activity` now skips `pitches` on a channel whose instruments define
either, and **reports the skip as NOT APPLICABLE with the reason** rather than
counting it as a pass. The guard is selective, not a blanket: `pitches` still
runs and passes on most channels.

This would have been the second time this work shipped a check that fires on
healthy compositions. It was caught by running the check over real material
before putting it in the gate, which is the only reason it was caught at all.

### Result

| Measure | Result |
|---|---|
| Compositions verified | **26 of 26** |
| Traces covering the whole composition | **26 of 26** — no prefix was accepted |
| Note onsets verified against the score | **3,094** |
| Checks passed | 362 |
| Checks reported NOT APPLICABLE, with the reason | 14 — channels whose instruments modulate pitch |
| Checks failed | **0** |

Record: `build/gen/activity.json`, also at
`docs/evidence/hmp5r2/activity.json`.

---

## 3. HMP-AUDIO-002 — root cause determination

**The defect is in Game Music Emu, the audition backend. The NSF image, the
vendored playback engine and the compiled music data are all correct.**

### How that was established

Black-box differential testing against the backend reached its limit: it
advances the track to 11,145 ms, reports no warning, behaves identically with
accuracy on and off, and emits digital zero. So the NSF images themselves were
**executed somewhere observable**.

`tools/nsf_to_rom.py` wraps an NSF in an MMC3 cartridge whose driver does what a
player does, from the specification: silences the APU, clears RAM to zero,
writes `$4015 = $0F`, calls INIT once with A = song and X = 0 for NTSC, and
calls PLAY once per frame off the NMI. The driver is hand-assembled and depends
on nothing in the project's build, so it cannot share whatever the NSF path
might have been doing wrong.

Result: the failing image and the one-byte-patched working image each produce
**1,115 APU writes**, and the sequences differ **at exactly one place and in
exactly the way the score requires** — at write 42 the failing image writes
`$400C = $F0` and `$400E = $00`, the rest the composer wrote, where the patched
image writes `$400C = $F4` and `$400E = $02`, a stroke. Every other write, on
every channel, is identical. **A conformant machine plays the failing image
correctly, and drives the pulse channels identically in both.**

### The reproduction is one byte

The two NSFs differ in two bytes. **Only one matters**: offset 3076, the
loop-inlined copy at the head of the noise channel's own stream. Patching the
phrase body at 3012 changes nothing; patching 3076 restores full playback,
peak 0 → 10,213.

| Byte at offset 3076 | Rendered peak |
|---|--:|
| `$00` (stop note) | **0** |
| `$01` | 10,213 |
| `$20` / `$21` / `$22` | 10,213 |
| `$40` | 10,185 |
| `$80` | 11,415 |
| `$FF` | **0** |

The same values at an unrelated data offset play normally, so the sensitivity is
to the position as well as the value.

**Characterisation:** Game Music Emu emits digital zero on *every* channel when
the first noise state a track programs is volume zero at period index 0
(`$400C = $F0` then `$400E = $00`) — what a rest on the first row of the noise
channel compiles to. A rest anywhere later in the same part plays correctly, so
it is the state at track start that matters, not the rest.

### Excluded

The compiler correction (data byte-identical before and after); the music data
(the cartridge passes full musical-activity verification); the engine (`nsf_entry.s`
is two jumps, to the same entry points the cartridge harness calls); the image
layout (both 3,135 bytes, identical load/init/play addresses); uninitialised RAM
(identical register traffic at seeds `0x5B`, `0x00`, `0xFF`); the accuracy
setting; silence trimming; and a backend diagnostic — `gme_warning()` returns
NULL.

### Why it was not fixed

The fault is in a **vendored third-party library**. HMP-4 §4 forbids modifying
the vendored engine without escalation and the same restraint applies to the
vendored audio backend: patching it would make every audio result in this
project depend on a local modification of the tool used to produce it.

**No safe compiler workaround exists.** The obvious one — do not emit a stop
note on the first row of a channel stream, since nothing is sounding at frame 0
— is **wrong for a looping song**: when the loop point is frame 0 that row is
also the loop target, something *is* sounding on every return to it, and
dropping the note-off would hold the previous note across the seam. It was
considered and rejected rather than shipped.

Full record, including what an upstream report would still need:
`docs/evidence/hmp5r2/HMP_AUDIO_002_ROOT_CAUSE.json`.

---

## 4. The MUS-001-01 restoration candidate

`music/mus001_01_periodI_intro_candidate.nmt`, asset `mus-001-01-intro`.

**The approved source is untouched** and remains byte-identical to the delivered
`../_mus001b/source/mus001_01_periodI.nmt`. The candidate carries its own asset
id so neither can be mistaken for the other and both qualify side by side.

**Not one note, pattern, instrument, tempo or harmony changes.** The four
channel blocks name the same patterns in the same order; the last group moves in
front of `$` instead of behind it.

```
approved    $ | A  A'  B  A'' trans      32 bars, loops as a whole
candidate   trans | $  A  A'  B  A''     4 bars once, then a 28-bar loop
```

It lands on **`loop_frame = 576`** — the exact configuration the escalation
reported as *"peak amplitude 0, silent"* — and every channel is now audible.
That makes it the most direct audition of the correction against real approved
material.

**It is a candidate, not a correction.** The approved arrangement's own header
records both that the earlier revision "renders to TOTAL SILENCE on all four
channels" *and* that the material "reads better" at the end, because it prepares
the opening statement instead of delaying it. That second judgement is the
composer's and may still be the right one. This file exists so the choice is
made on musical grounds rather than settled by a compiler defect. **Engineering
has no view on which is better and is not expressing one.**

| | Approved | Candidate |
|---|--:|--:|
| Loop frame | 0 | **576** |
| Length | 4,608 frames | 4,608 frames |
| Compiled data | 1,444 B | **1,435 B** (−9) |
| CPU, music only | 2,836 | **2,833** |
| CPU with SFX stress | 3,230 | **3,230** |
| Bound | PERIODIC | PERIODIC |
| Audible channels | AUDIBLE | AUDIBLE |
| Production qualified | yes | **yes** |

Restoring the introduction costs **nothing**: the same with-effects peak, three
cycles less on music alone, and nine bytes smaller — the four instrument selects
it now needs are more than paid for elsewhere.

---

## 5. Preservation

| Check | Result |
|---|---|
| Delivered package checksums | **39 of 39** entries in `../_mus001b/SHA256SUMS` verify OK |
| Approved sources in the repository | byte-identical to `../_mus001b/source/` for all three arrangements |
| Reference renders | unmodified; covered by the same checksum verification |
| Anything in the approved material modified | **no** |

Re-verified after the correction, the regression work and the requalification,
not only before them. Record: `docs/evidence/hmp5r2/PRESERVATION.json`.

---

## 6. Production verdicts, MUS-001-B

| Arrangement | CPU, music only | With SFX | Bound | Audible channels | Activity | **Verdict** |
|---|--:|--:|---|---|---|---|
| `mus-001-01` Period I | 2,836 | 3,230 | PERIODIC | AUDIBLE | VERIFIED | **PRODUCTION QUALIFIED** |
| `mus-001-02` Period II | 2,758 | 3,038 | PERIODIC | AUDIBLE | VERIFIED | **PRODUCTION QUALIFIED** |
| `mus-001-03` Period III | 2,969 | 3,194 | PERIODIC | AUDIBLE | VERIFIED | **PRODUCTION QUALIFIED** |

All three were unaffected by the instrument-initialization defect: their pulse-2
selections are written inside patterns, so their compiled data is byte-identical
before and after the correction. Period III has **no noise channel** by
composition, which the manifest classifies from the score rather than reporting
as a silent file.

---

## 7. Before-and-after CPU

Nine compositions remeasured from scratch at HMP-5-R2; no figure reused, because
the compiler had changed and every cached measurement's fingerprint changed with
it. The studio correctly reported `STALE` for the whole repertoire until it was
remeasured.

| Track | Identifier | Music only | With SFX | Previously recorded |
|---|---|--:|--:|---|
| Hearthlight | `demo-002-village` | 3,016 | 3,380 | matches |
| The Long Road | `demo-003-overworld` | 3,110 | 3,324 | matches |
| **Clash of Banners** | `demo-004-battle` | 3,086 | **3,443** | matches |
| What the River Took | `demo-005-character` | 2,782 | 3,173 | matches |
| Beneath the Vaults | `demo-006-dungeon` | 2,821 | 3,083 | matches |
| The Wayfarer's Road | `demo-001-wayfarer` | 2,582 | 2,861 | matches |
| Period I | `mus-001-01` | 2,836 | 3,230 | matches |
| Period II | `mus-001-02` | 2,758 | 3,038 | matches |
| Period III | `mus-001-03` | 2,969 | 3,194 | matches |
| *Restoration candidate* | `mus-001-01-intro` | 2,833 | 3,230 | *new* |

**All eighteen pre-existing figures agree to the cycle** with the records they
are compared against — the demonstrations with `HMP2_CLOSURE.md` and
`HMP4_R1_CLOSURE.md`, the MUS-001-B arrangements with the delivered
`technical/cpu/cpu_qualification.json`. That is the expected consequence of
byte-identical data and is a consistency check on the remeasurement, not a
substitute for it.

Fleet maximum **3,443 cycles**, `demo-004-battle` under sound-effect stress,
**57 cycles inside the 3,500 hard limit** — unchanged.

Records: `build/gen/cpu_hmp5r2_primary.json`, `build/gen/cpu_intro_candidate.json`,
`docs/evidence/hmp5r2/cpu_demos_gate.json`.

---

## 8. Assembled storage

| Measure | Result |
|---|---|
| Compiled data, all 25 existing compositions | **identical**, byte for byte, before and after the correction |
| Every emitter statistic, all 25 | **identical**, including `total_data_bytes` |
| Cost where a selection was previously dropped | **one byte** per selection |
| Cost of restoring an instrument at a non-zero loop point | **one byte**, only on channels that need it |
| Restoration candidate against the approved arrangement | **1,435 B against 1,444 B — nine bytes smaller** |

Reported sizes are assembled sizes: `tools/verify_accounting.py` compiles,
links, reads the `ld65` map and fails on any disagreement; the gate run confirms
reported and assembled agree to the byte, and refuses the over-budget control
(2,188 true against a 2,152 budget, which the pre-HMP-2-R1 arithmetic understated
as 2,116).

---

## 9. Existing repertoire compatibility

| Check | Scope | Result |
|---|---|---|
| Emitted assembly identical to pre-correction | 25 compositions | **25 of 25** |
| Silent-channel gate | 25 compositions | **PASSED**, 0 findings |
| Musical activity, whole composition | 26 compositions incl. the candidate | **VERIFIED**, 26 of 26 |
| CPU | 6 demonstrations + 3 MUS-001-B + candidate | all PERIODIC, all production-qualified |
| Interop round trip (format level — the gate does not run the application) | 6 compositions | FORMAT-VERIFIED, 0 failing |
| Audio fidelity | 6 demonstrations | FIDELITY CONFIRMED |
| Diagnostic composition `bench6_stress` | — | **REJECTED** at 4,216 cycles, as designed |

---

## 10. Negative controls

| Control | Required | Result |
|---|---|---|
| Silent-channel gate: a channel forced silent in the emulator, data untouched | reported, **and** the mix stays loud | **ok** — `complete_silence` on pulse 2; mix peak 5,418, 16.5 % of full scale |
| Silent-channel gate: intentional rests and an unused channel | no findings | **ok** |
| Silent-channel gate: an all-zero volume envelope | no findings | **ok** |
| Activity verification against the pre-correction compiler | must fail | **ok** — `retrigger` fails on both reproduction fixtures |
| Activity verification against the corrected compiler | must verify | **ok** |
| Regression suite against the pre-correction compiler | SC-02…SC-07, SC-08…SC-10 must fail | **ok**; SC-01, SC-11, SC-12, SC-13 pass by design |
| Playback oracles, negative controls | every control discriminating | **ok** |
| Audio fidelity controls | 4 of 4 detected | **ok**, 0 missed |
| Studio controls | 10 of 10 detected | **ok**, 0 missed |
| Interop negative controls | all detected | **ok** |
| Resource accounting budget control | refused | **ok** |

---

## 11. Regression totals and skips

| Run | Tests | Result | Skips |
|---|--:|---|--:|
| Baseline, HMP-5 `9c5507d` | 368 | OK | 0 |
| After the HMP-5-R2 correction | 398 | OK | **0** |
| After HMP-5-R2.1 | **404** | **OK** | **0** |

Thirty-six tests were added across R2 and R2.1, in `tests/test_hmp5r2.py`:
SC-01…SC-14 over compiled data and real playback, the zero-frame and
item-boundary mechanisms, the audibility gate's exemptions and its three
readings, the studio's exposure of the verdict, the musical-activity check set,
and the NSF container wrapper.

**A skipped test is not a passing one.** The HMP-5-R2 gate reported one skip
from a clean tree — nothing in the gate produced the imported revision that
`HostFamiStudioTextImport.test_an_ir_revision_builds_through_the_same_pipeline`
needs, which earlier runs had masked because `build/revisions/` still held one
from earlier work. The gate now produces it through the production
`studio.import_files` entry point (`tools/make_revision.py`), and the test
exercises rather than skips. Zero skips is measured, not assumed: the suite's
own skip report is empty in the run above.

Log: `docs/evidence/hmp5r2/regression_suite.log`.

---

## 12. Remaining qualification limitations

1. **HMP-AUDIO-002 — the audition path can misrepresent a composition as
   silent.** Recorded as an **open maintenance defect** in
   `docs/MAINTENANCE_DEFECTS.md`, not closed. A composition whose noise channel
   rests on its first row renders to digital zero through Game Music Emu while
   the cartridge plays it correctly. No composition in `music/` triggers it. The
   defect is in the vendored backend; fixing it is not authorized and no safe
   compiler workaround exists. **A reviewer auditioning such a composition would
   be shown silence for music that the production artifact plays** — though the
   silent-channel gate catches it first, which was measured: pointed at the
   reproduction fixture the gate returns SILENT_CHANNEL on all three channels.
2. **FamiStudio interoperability is split, and this report previously stated it
   wrongly.** The correct position, which `docs/FAMISTUDIO_COMPATIBILITY.md`
   has carried accurately since HMP-4-R1:
   - the **round trip this gate runs** is FORMAT-VERIFIED — it checks the
     canonical representation against FamiStudio's own documented reader and
     does not run the application;
   - the application **has never been run in this engineering environment**
     (GLIBC 2.33 and 2.34 against a host at 2.26, no .NET 8 runtime,
     installation requires root — `docs/evidence/hmp4/WP_A_BLOCKED.json`);
   - **authoring direction is APPLICATION-VERIFIED** for three directions, from
     artifacts FamiStudio 4.5.5 produced in an external run on 2026-12-18 —
     including playback equivalence, exactly for `demo_village` at 1,657 APU
     writes each with not one differing. The FamiStudio-authored direction is
     APPLICATION-VERIFIED **provisional**, because our own periodicity detector
     classifies its bound as SAMPLED;
   - **per-feature rows remain FORMAT-VERIFIED**, because one composition's
     round trip does not qualify each feature individually.

   Earlier drafts of this report, and the gate's closing banner, said
   "FORMAT-VERIFIED only: the application has not been executed". That was
   stale from before the external run and **understated the qualification**.
   Both are corrected, and `tests/test_hmp5r2.py` now pins the banner so the
   claim cannot drift back.
3. **`pitches` is NOT APPLICABLE on channels whose instruments modulate pitch.**
   Where an arpeggio or pitch envelope moves the pitch at the attack, the
   programmed period is legitimately not the bare note's, and this verification
   reports the skip rather than claiming a pass. Those cases remain covered by
   the oracle's dedicated arpeggio and pitch-envelope checks over the diagnostic
   compositions, and are **not** covered over the production repertoire.
4. **Attack counting is not available from this engine's register traffic.** The
   engine avoids rewriting the high period byte, so the length-counter register
   is not a record of re-articulation. Re-articulation is verified through
   `retrigger` — the envelope restart — instead, which is a different and
   narrower claim than counting attacks.
5. **No hardware verification.** Everything here is emulator-rendered or
   register-level. The provenance ladder's top rung is unclaimed, as it has been
   since HMP-0.
6. **The restoration candidate is unaccepted artistic material.** It is
   qualified technically and carries no Executive acceptance.

---

## 13. Evidence

| Record | What it holds |
|---|---|
| `docs/HMP5_R2_CORRECTION.md` | the HMP-5-R2 correction report |
| `docs/evidence/hmp5r2/WP_A_ROOT_CAUSE.json` | reproductions, candidate-patch assessment, scope |
| `docs/evidence/hmp5r2/WP_C_REGRESSION.json` | coverage map, discrimination run, method faults |
| `docs/evidence/hmp5r2/HMP_AUDIO_002_ROOT_CAUSE.json` | the backend defect, in full |
| `docs/evidence/hmp5r2/PRESERVATION.json` | checksums before and after |
| `build/gen/activity.json` | musical activity, every composition |
| `build/gen/audibility.json`, `audibility_controls.json` | the silent-channel gate and its controls |
| `build/gen/cpu_intro_candidate.json` | the restoration candidate's CPU qualification |
| `build/hmp5r2/audio002/` | the HMP-AUDIO-002 images, patched variants and wrappers |
| `build/hmp5r2/auditions/` | corrected MUS-001-B renders with manifest |
| `docs/MAINTENANCE_DEFECTS.md` | the open maintenance defect register |
| `docs/evidence/hmp5r2/CLOSURE_PRESERVATION.json` | SHA-256 of every record this work is accepted on, and both MUS-001-01 candidates preserved independently |
