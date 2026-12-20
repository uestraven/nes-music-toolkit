# HMP-5.5 — consolidated review package

**Submitted for:** Headquarters and Executive review
**Engineering agent:** Claude Code
**Date:** 2026-12-20

---

## 1. Implementation summary

A musical structure analysis and composition quality assurance system for the
NES Music Toolkit. It establishes whether a composition conforms to its
**declared musical intentions** — which is a different question from whether it
compiles, plays and fits the hardware, and is kept separate from it throughout.

Twelve work packages, twelve new modules, two new CLI verbs, one new NMT Studio
tab, four Make targets, thirty diagnostic controls, thirty fixtures and eight
documents. Nothing it produces reaches the NES.

**What it does:** reads a composition's authored tick stream alongside the
canonical representation; compares it against an optional, versioned intent
specification; and reports findings with the bar, beat, channel, source line and
evidence each rests on.

**What it refuses to do:** modify music, approve music, compute a CPU verdict
from musical complexity, or draw an emotional conclusion.

---

## 2. Source revision and baseline identities

| | |
|---|---|
| Baseline | `7cb337a`, tag **`hmp5-r2.1-complete`** |
| Submitted revision | `062eeb6` *(plus this document)* |
| Branch | `hmp5-r2-instrument-initialization` |
| main | **not advanced** — still `7cb337a` |
| Milestone tag | **not created** |
| Remote publication | **none** |

Commits, oldest first:

```
0101cfa  WP A foundation: authored-time analysis representation
5522d7d  WP A and WP B: intent specification, chords, chord-tone reading
e19bb99  WP C: findings vocabulary, voice leading, suspensions, cadences
9240aae  WP D: register, accompaniment consistency and the NES timer
2c7442c  WP E: loop and section transition analysis
81c601e  WP F and WP G: musical time, metadata, and motif identity
3e4a988  WP H and WP I: progressions, arrangement balance, CPU correlation
e7c19bb  WP J and WP L: the analyzer in the tools, and the Watermill study
e9fcf6a  WP K: thirty discriminating controls, and four gaps they found
c11471e  section 9: the seven documentation deliverables
062eeb6  submission manifest and audio-assisted performance
```

Compiler and runtime identities are unchanged from the baseline and recorded in
`docs/evidence/hmp55/BASELINE_INVENTORY.json`.

---

## 3. Updated NMT Studio distribution

The Studio gains an **Analysis** tab beside Arrangement, Instruments,
Qualification and Compare. All previously accepted playback, import, export and
revision-comparison functionality is preserved — the HMP-5 studio tests pass
unchanged.

| Capability | Where |
|---|---|
| analyse the selected composition | Analysis tab, `/api/analysis` |
| load an accompanying specification | automatic, by companion filename |
| findings grouped by category and severity | Analysis tab |
| filter by channel, section, severity | three dropdowns |
| navigate from a finding to its location | `Inspect location` |
| audition the affected region | existing playback controls |
| explain the detected condition | evidence lines on every finding |
| remedies shown **separately** from findings | labelled `SUGGESTION, not a finding` |
| export human- and machine-readable reports | `Export report`, `Export JSON` |
| revision comparison deltas | Compare tab |

**Read-only with respect to musical content. There is no correction button**, and
§J.4 authorises none.

Build the distribution with `make distribution`; the gate exercised it.

---

## 4. Musical intent schema

`.nmtanalysis.json`, schema version 1. Documented field-by-field in
`docs/MUSICAL_INTENT_SPECIFICATION.md`, implemented in `nmt/intent.py`.

Partial specifications are first-class: a file declaring only a key enables only
the checks a key supports, and every check that needed a missing declaration is
reported NOT APPLICABLE **by name**.

---

## 5. Example analysis specifications

| File | Illustrates |
|---|---|
| `music/mus001_01_periodI.nmtanalysis.json` | a full specification: key, meter, tempo, form with sections, channel roles, harmonic vocabulary, a progression, a motif declared by scale degrees |
| `music/mus001_02_periodII.nmtanalysis.json` | two named progressions, one of them a retrograde |
| `music/mus001_03_periodIII.nmtanalysis.json` | a minor-mode reinterpretation, and a channel declared `unused` |
| `music/demo_dungeon.nmtanalysis.json` | a **documented exception**, and a deliberate absence of a key |
| `tests/fixtures/hmp55/*.nmtanalysis.json` | charts and exceptions carrying injected faults |

**The three MUS-001-B specifications are PROPOSED, not approved.** Each was
derived by engineering from the arrangement's own header comments and says so in
its `notes`. They await confirmation by the Executive and the Music Composition
Agent.

---

## 6. Musical analysis reports

Per-composition reports for all 26 compositions in `build/analysis/` — a `.json`
and a `.txt` each. The three Watermill arrangements are discussed in
`docs/MUS001_MUSICAL_ANALYSIS.md`.

| Arrangement | Verdict | Errors | Violations | Warnings |
|---|---|--:|--:|--:|
| `mus-001-01` Period I | NO PROBLEMS DETECTED, REFINEMENTS NOTED | 0 | 0 | 0 |
| `mus-001-02` Period II | NO PROBLEMS DETECTED, REFINEMENTS NOTED | 0 | 0 | 0 |
| `mus-001-03` Period III | NO PROBLEMS DETECTED, REFINEMENTS NOTED | 0 | 0 | 0 |

**A clean verdict is not approval.** §2.10 is explicit, and the reports say so on
their own first line.

---

## 7. Introduction restoration comparison

`music/mus001_01_periodI_intro_candidate.nmt`, asset `mus-001-01-intro`,
analysed as a separate work alongside the approved arrangement.

| | Approved | Candidate |
|---|--:|--:|
| Loop point | bar 1 | **bar 5** |
| Transitions into the body | 1 | **2** |
| Royal Road | bars 17–20 | bars 21–24 |
| Motif statements | 6 | 6 |
| Compiled data | 1,444 B | **1,435 B** |
| CPU with SFX stress | 3,230 | **3,230** |
| Analysis verdict | no problems detected | no problems detected |

It is the only composition in the repertoire with a non-zero loop point, and so
the only one with two transitions into its body — bar 4 to bar 5 once, and bar 32
to bar 5 on every pass. Both are analysed independently and neither raises a
finding.

**Engineering offers no view on which is better.** The approved arrangement's own
header argues the material reads better at the end, and that judgement is the
composer's.

---

## 8. Cross-period motif analysis

The theme's identity is **scale degrees 3-2-1-6**, not its interval sequence.
Periods I and II state it as E5 D5 C5 A4, intervals (−2,−2,−3); Period III as
D♯5 D5 C5 G♯4, intervals (−1,−2,−4). The intervals do not survive; the degrees
do.

| Arrangement | Statements | Where | Transformation |
|---|--:|---|---|
| Period I | 6 | bars 1, 5, 9, 13, 23, 25 | exact repetition, all high confidence |
| Period II | 4 | bars 1, 5, 9, 25 | exact repetition, all high confidence |
| Period III | 2 | bars 1, 5 | rhythmic augmentation, then modal alteration |

Each agrees with the arrangement's own documentation. Period II is the sharpest:
its header says the motif is stated at bars 1, 5, 9, 25 "and its CONTOUR returns
at 7 and 23", and the analyzer reports exactly those four and **declines** bars 7
and 23 — independently reproducing the composer's distinction between a
statement and a contour return, which is what §G.3 demands.

Royal Road occurrences: Period I bars 17–20 (variant, 1 of 4 chords extended),
Period II bars 17–20 (interrupted — bar 17 unreadable), Period III bars 5–8
(variant, minor mode). Full detail in `docs/MOTIF_ANALYSIS.md` and
`docs/MUS001_MUSICAL_ANALYSIS.md`.

---

## 9. Regression results

| Run | Tests | Result | Skips |
|---|--:|---|--:|
| Baseline `hmp5-r2.1-complete` | 407 | OK | 0 |
| **HMP-5.5 final, inside the clean gate** | **529** | **OK** | **0** |

122 of those are in `tests/test_hmp55.py`. The control harness is exercised from
the suite, so a control that stops discriminating fails the suite rather than
waiting for someone to run `make analyze-controls`.

### The clean serial gate

`make qualify` from a clean tree, exit **0**. Every step under the build lock,
Game Music Emu rebuilt from vendored source.

| Step | Result |
|---|---|
| **Analysis controls** | **30 of 30 discriminating** |
| **Musical analysis, 26 compositions** | 26 WARNING, 101 ADVISORY, 3 INCONCLUSIVE, 134 PASS, 12 NOT APPLICABLE; slowest 0.087 s, median 0.013 s |
| Musical activity, 26 compositions | **VERIFIED**, 26 of 26 |
| Silent-channel gate, 26 compositions | **AUDIBLE**, 26 of 26 |
| Audibility controls | 3 of 3 ok |
| Playback negative controls | 13 of 13 discriminating |
| CPU budget, six demonstrations | all ACCEPTED, all PERIODIC |
| Audio fidelity | CONFIRMED on all six; 4 of 4 controls detected |
| Studio controls | 10 of 10 detected |
| Interop round trip | FORMAT-VERIFIED, 0 failing |
| Resource accounting | agrees to the byte; over-budget control refused |
| `bench6_stress` | **REJECTED** at 4,216 cycles, **as expected** |

---

## 10. Negative-control results

| Set | Result |
|---|---|
| Musical analysis, MA-01…MA-30 | **30 of 30 discriminating** — 25 detection, 5 acceptance |
| Audibility gate | 3 of 3 |
| Playback oracles | 13 of 13 |
| Audio fidelity | 4 of 4 detected, 0 missed |
| Studio | 10 of 10 detected |
| Interop | all detected |
| Resource accounting | refused the over-budget collection |

Each analysis control names the finding it expects, so none can pass because
another rule fired. MA-14 and MA-15 are satisfied by the **compiler** refusing
the fixture during parsing, recorded as the compiler's result.

Four controls failed on first run and found three real gaps in the analyzer —
the declared bass was never examined (MA-06), a seventh substitution read as an
exact progression match (MA-23), and an exactly-duplicated lead-in was missed by
a strictly-greater test (MA-11) — plus one bad fixture of my own (MA-07).
Details in `docs/MUSICAL_ANALYSIS_CONTROLS.md`.

---

## 11. False-positive assessment

Measured per §K.2, not assumed.

| | |
|---|--:|
| Compositions analysed | 26 |
| With actionable findings | 11 |
| **Approved MUS-001-B arrangements with any warning** | **0** |
| Demonstrations with any warning | 1 of 6 |

The remaining warnings are in `bench*` diagnostic material — deliberately
synthetic stress compositions — and MUS-001-A candidate sketches. A WARNING is
not necessarily a defect: §2.4 permits intentional dissonance and stylistic
deviation.

**Five thresholds were corrected during this work because they fired on healthy
music**, each recorded in the module it affects with the measurement that
prompted it. None was tuned to make the Watermill arrangements pass, which §K.2
forbids; every change was prompted by a check reporting music that was not
wrong.

---

## 12. Host performance measurements

| Measure | Result | §6 target |
|---|---|---|
| Score-only analysis, slowest of 26 | **0.087 s** | within one second — **met** |
| Score-only analysis, median | **0.013 s** | — |
| Studio analysis endpoint | 0.006–0.07 s | playback stays responsive — met |
| Audio-assisted analysis, per arrangement | **0.78–1.15 s** | permitted to run separately — met |
| Cache invalidation | composition, instrument libraries including directory imports, specification, **and the analyzer modules** | all relevant dependencies — met |

Environment: Linux 5.10, Python 3.15, cc65 2.19 (`ca65`/`ld65` self-report
V2.18), Game Music Emu 0.6.3 vendored. Records:
`docs/evidence/hmp55/analysis_repertoire.json`, `audio_performance.json`.

---

## 13. Production output compatibility

| Check | Result |
|---|---|
| NES PRG ROM / CHR ROM / RAM / zero page | **0 bytes** |
| NES runtime CPU | **0 cycles** |
| NES mapper resources | **none** |
| Emitted assembly, all 26 compositions, analysis on vs off | **byte-identical** (control MA-30) |
| Production compiler replaced or modified in its musical semantics | **no** |

One pre-existing compiler defect was **fixed**: `Score.flat_score()` destroyed
the item boundary a non-zero loop point requires, so comparing the restoration
candidate failed validation. Repaired with the split `ir.py`'s v1 loader already
applies. Emitted output unchanged on every composition.

---

## 14. Source and artifact preservation manifests

`docs/evidence/hmp55/SUBMISSION_MANIFEST.json` — SHA-256, size and role for
every approved source, instrument library, analysis specification, analyzer
module, tool and document.

| Check | Result |
|---|---|
| Approved MUS-001-B sources byte-identical to the delivered package | **yes, all three** |
| Instrument libraries modified | **none** |
| Reference renders modified | **none** |
| Restoration candidate preserved independently | yes, separate asset id |
| Alternative arrangements composed | **none** |
| Revisions promoted to artistic acceptance | **none** |

---

## 15. Known limitations

1. Fragmented motif statements are not found; MUS-001-03 documents one at bars
   13–14.
2. Ornamented statements are not found.
3. Chromatically altered statements are not claimed — degrees cannot be read,
   and interval-only inference there is what §G.3 warns against.
4. Thin textures do not spell chords: 13–38% of harmonic units in the MUS-001-B
   arrangements produced no reading, and a progression can hide there.
5. A missing third leaves a chord's quality undetermined; neither reading is
   asserted.
6. Isolated channel energy is not prominence in the mix — the NES mixer is
   non-linear and masking cannot be read from channels measured separately.
7. **HMP-AUDIO-002 remains an open maintenance defect.** Audio-derived figures
   for an affected composition carry a qualification warning.
8. Prose is never interpreted, so an intention stated only in a comment is
   unverified — and the report says so.
9. No emotional or aesthetic conclusion is drawn.
10. The analyzer is calibrated against 26 compositions, which is a small corpus.
11. The three MUS-001-B specifications are PROPOSED and await confirmation.
12. **AC-22 is PENDING** — reserved exclusively to the Executive.

---

## 16. Operating instructions

```
nmt analyze music/MUS-001-01.nmt
nmt analyze music/MUS-001-01.nmt --intent music/MUS-001-01.nmtanalysis.json
nmt analyze music/MUS-001-01.nmt --json-out build/analysis/MUS-001-01.json
nmt analyze-series music/mus001_01_periodI.nmt \
                   music/mus001_02_periodII.nmt \
                   music/mus001_03_periodIII.nmt

make analyze-controls      # the thirty controls
make analyze-repertoire    # every composition, plus the false-positive picture
make qualify-analysis      # both
nmt studio                 # then open the Analysis tab
```

A composition needs no specification. Put `x.nmtanalysis.json` beside `x.nmt`
and it is picked up automatically. `nmt analyze` exits non-zero only on an ERROR
or an INTENT VIOLATION. Full guidance: `docs/NMT_STUDIO_USER_GUIDE.md` and
`docs/MUSICAL_INTENT_SPECIFICATION.md`.

---

## 17. Final engineering recommendation

**The system is complete against AC-01 to AC-21 and ready for Executive
validation of AC-22.** I recommend acceptance of the engineering work, with four
things on the record.

**First, the analyzer's own reliability is the finding I would most want carried
forward.** Seven checks written during HMP-5-R2.1 and HMP-5.5 reported healthy
approved music as defective, and every one was caught by running the new check
over known-good compositions before trusting it — not by reasoning about it. No
check in this project has been trustworthy until it was calibrated against real
music, and a new rule should be assumed wrong until the repertoire says
otherwise. That is a working practice, not a one-off.

**Second, the MUS-001-B specifications need a composer's eye.** They are
engineering's reading of the arrangements' own headers. Where they are wrong the
analyzer will report the music as violating an intention it never had, which is
the most damaging error this system can make. Confirming them is a small task
with a large payoff.

**Third, the clean verdicts on all three arrangements say less than they
appear to.** They mean the analyzer found nothing it can state as an
inconsistency. Three limitations bound that: fragmented statements are invisible,
13–38% of harmonic units could not be spelled, and nothing in prose was checked.
A clean report is an absence of detected problems and nothing more.

**Fourth, HMP-AUDIO-002 is still open** and governs the audition path, not
production. It should be scheduled rather than left to be rediscovered.

No integration, tagging or publication is requested. main remains at `7cb337a`.
