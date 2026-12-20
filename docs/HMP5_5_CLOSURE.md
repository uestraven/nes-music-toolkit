# HMP-5.5 — consolidated engineering results

**Issuing authority:** Music Project Headquarters
**Engineering agent:** Claude Code
**Baseline:** `7cb337a`, tag `hmp5-r2.1-complete`
**Branch:** `hmp5-r2-instrument-initialization` — main not advanced, no milestone
tag, nothing published
**Status:** submitted for Headquarters and Executive review

---

## 1. What was built

A musical structure analysis system: twelve work packages, twelve new modules,
one new CLI verb pair, one new NMT Studio tab, thirty diagnostic controls and
eight documents.

| Module | Work package | Lines |
|---|---|--:|
| `nmt/analysis_model.py` | A — authored-time representation | 414 |
| `nmt/intent.py` | A — the specification | 687 |
| `nmt/harmony.py` | B — chords and chord-tone reading | 467 |
| `nmt/voice_leading.py` | C — voices, suspensions, cadences | 551 |
| `nmt/register.py` | D — register, accompaniment, the timer | 455 |
| `nmt/transitions.py` | E — loop and section seams | 462 |
| `nmt/timing.py` | F — musical time and metadata | 442 |
| `nmt/motifs.py` | G — thematic identity | 513 |
| `nmt/progressions.py` | H — harmony and the Royal Road | 495 |
| `nmt/arrangement.py` | I — balance and CPU correlation | 348 |
| `nmt/findings.py` | §4 — the reporting vocabulary | 371 |
| `nmt/analysis.py` | J — the orchestrator | 421 |

Tools: `tools/verify_analysis.py` (the thirty controls),
`tools/analyze_repertoire.py` (false-positive and performance measurement).
Make targets: `analyze`, `analyze-repertoire`, `analyze-controls`,
`qualify-analysis`.

---

## 2. Acceptance criteria

| ID | Criterion | Status |
|---|---|---|
| AC-01 | versioned musical intent specification | **met** — schema v1, `nmt/intent.py` |
| AC-02 | existing compositions remain compatible | **met** — 26 of 26 analyse; emitted bytes unchanged |
| AC-03 | harmonic chart analysis operational | **met** — inference plus declared-chart comparison |
| AC-04 | context-sensitive non-chord tone classification | **met** — MA-02; B over F major is a passing tone |
| AC-05 | voice-leading and suspension verification | **met** — six separate suspension checks |
| AC-06 | register and accompaniment consistency | **met** — MA-08, MA-09 |
| AC-07 | independent introduction and loop transition analysis | **met** — both seams found on the candidate |
| AC-08 | exact musical timing and synchronization checks | **met** — authored ticks, convention pinned to the parser |
| AC-09 | motif transformation recognition | **met** — MA-17 to MA-21 |
| AC-10 | Royal Road progression recognition | **met** — MA-22, MA-23 |
| AC-11 | NES arrangement and balance inspection | **met** — score and audio-derived |
| AC-12 | explainable findings with musical locations | **met** — evidence required on every actionable finding |
| AC-13 | NMT Studio analysis interface | **met** — Analysis tab |
| AC-14 | analysis report export | **met** — text and JSON, CLI and Studio |
| AC-15 | revision comparison | **met** — resolved / introduced / unchanged, no score |
| AC-16 | all required diagnostic controls discriminating | **met** — 30 of 30 |
| AC-17 | protected regression suite passes | **met** — see §6 |
| AC-18 | no additional NES resource consumption | **met** — MA-30, 0 bytes, 0 cycles |
| AC-19 | existing production compiler output preserved | **met** — byte-identical, all 26 |
| AC-20 | MUS-001-B retrospective analysis delivered | **met** — `MUS001_MUSICAL_ANALYSIS.md` |
| AC-21 | existing musical sources and renders preserved | **met** — sources byte-identical to the delivery |
| AC-22 | Executive application validation | **PENDING** — reserved to the Executive |

AC-22 is left pending deliberately. §10 reserves it exclusively to the Executive
and engineering does not mark it.

---

## 3. Resource consumption

| Resource | Authorised | Consumed |
|---|---|---|
| NES PRG ROM | 0 bytes | **0** |
| NES CHR ROM | 0 bytes | **0** |
| NES RAM | 0 bytes | **0** |
| NES zero page | 0 bytes | **0** |
| NES runtime CPU | 0 cycles | **0** |
| NES mapper resources | none | **none** |

Control MA-30 compiles all 26 compositions with and without analysis enabled and
compares the emitted assembly: byte-identical.

### Host performance

| Target (§6) | Measured |
|---|---|
| ordinary score-only analysis within one second | **slowest 0.088 s, median 0.013 s** across 26 compositions |
| repeated analysis reuses valid cached results | cache key implemented; see below |
| cache invalidation covers all relevant dependencies | composition, instrument libraries (including directory imports), specification, **and the analyzer modules** |
| NMT Studio playback remains responsive | analysis endpoint returns in 0.006–0.07 s |

**Audio-assisted analysis**, which §6 permits to run separately from immediate
score inspection: **0.78 s to 1.15 s** per arrangement for the full isolated
per-channel render and energy measurement, measured on the three MUS-001-B
arrangements. Record: `docs/evidence/hmp55/audio_performance.json`.

It is reported separately from the score-only figure on purpose. Score analysis
is what a composer runs constantly and audio analysis is what they run when they
want balance measured, and collapsing the two into one number would hide which
is which.

---

## 4. The MUS-001-B case study

All three arrangements and the restoration candidate: **zero errors, zero intent
violations, zero warnings.** Full report in `MUS001_MUSICAL_ANALYSIS.md`.

The results that carry weight are the ones that agree with the composers'
own documentation without having been told to:

| Arrangement | Documented | Found |
|---|---|---|
| Period I motif | "stated at bars 1, 5, 9, 13, 23 and 25" | exactly those six |
| Period II motif | "bars 1, 5, 9, 25 … CONTOUR returns at 7 and 23" | exactly 1, 5, 9, 25; **declined 7 and 23** |
| Period III motif | augmentation bars 1–4, own rhythm from bar 5 | augmented at 1, modal at 5 |
| Period I Royal Road | "17 F 18 G 19 Em 20 Am" | bars 17–20, on those degrees |
| Period II retrograde | bars 17–20 | bars 18–20 exactly; bar 17 unreadable → **interrupted** |

---

## 5. Controls and false positives

**30 of 30 controls discriminating** — 25 detection, 5 acceptance. Two (MA-14,
MA-15) are satisfied by the compiler refusing the fixture during parsing, which
is recorded as the compiler's result. Details in
`MUSICAL_ANALYSIS_CONTROLS.md`.

False positives on the existing repertoire, measured per §K.2:

| | |
|---|--:|
| Compositions | 26 |
| WARNING | 26 |
| ADVISORY | 101 |
| INCONCLUSIVE | 3 |
| PASS | 134 |
| NOT APPLICABLE | 12 |
| **Approved MUS-001-B arrangements with any warning** | **0** |
| Demonstrations with any warning | 1 of 6 |

The remaining warnings are in `bench*` diagnostic material and MUS-001-A
candidate sketches. A WARNING is not necessarily a defect — §2.4 permits
intentional dissonance and stylistic deviation.

---

## 6. Regression

| Run | Tests | Result | Skips |
|---|--:|---|--:|
| Baseline, `hmp5-r2.1-complete` | 407 | OK | 0 |
| HMP-5.5, after WP J and L | 521 | OK | 0 |
| **HMP-5.5 final, inside the clean gate** | **529** | **OK** | **0** |

`tests/test_hmp55.py` carries 122 tests. The control harness is exercised from
the suite, so a control that stops discriminating fails the suite rather than
waiting for someone to run `make analyze-controls`.

---

## 7. What was found in existing work

### A pre-existing compiler defect

`Score.flat_score()` collapsed each channel into a single item, leaving only the
boundaries 0 and the end, so `_validate_loop` rejected any flattened score whose
loop point fell elsewhere. The MUS-001-01 restoration candidate loops at frame
576 and is the first composition in this repertoire with a non-zero loop point,
so nothing had exercised the path: comparing it with the approved arrangement
failed validation.

Fixed with the same split the v1 loader already applies for the same reason.
Emitted output unchanged on every composition.

### Seven analyzer faults, all found against real material

This is the result most worth carrying forward. Every one of these would have
reported healthy approved music as defective, and every one was caught by running
a new check over known-good compositions before trusting it.

| Check | The fault | What it accused |
|---|---|---|
| attack counting (R2.1) | the engine writes `$4003` once in 400 frames | every healthy composition |
| `pitches` (R2.1) | ignored arpeggio and pitch envelopes | `candC_p1` 1,204 cents out — an octave arpeggio |
| transition overrun | compared against the last **onset** | Period I's final note, which fills its bar |
| leap detection | measured across rests | Period II's phrase break as a 14-semitone leap |
| tempo tolerance | flat 1 BPM; the error scales with tempo | a candidate at 96 BPM realising 94.89 |
| unexpected silence | 3 × the **median** gap, which is 0 for legato | Period I's documented "the melody stops" |
| octave displacement | any single-position difference | figures voicing a fifth above the root |

Two more were gaps rather than false positives, found by the controls: the
declared bass was never examined (MA-06), and a seventh substitution read as an
exact progression match (MA-23).

**The pattern is consistent enough to state as a finding of its own: no check in
this project has been trustworthy until it was calibrated against known-good
music.** A new rule should be assumed wrong until the repertoire says otherwise.

### A correction to an earlier report

MA-23's fix reclassified MUS-001-01's Royal Road from **exact to variant**. An
earlier draft of the case study, and an earlier progress report, called it exact.
It is not: the counter-voice sustains a seventh over the subdominant the chart
names as a triad. The progression is present on exactly the declared degrees with
one of four chords extended, and the substitution count now travels with the
classification.

---

## 8. Retained limitations

Two of the limitations this document originally listed were **closed by
HMP-5.5-R1**: fragmented motif statements and ornamented statements are now
recognised, bounded and capped in confidence (§11). What remains:

1. **A relaxation not declared is not searched for**, and a statement outside
   its declared bound is not found. That is the bound doing its job;
   `MOTIF-ABSENT-001` names it as a reason a theme might not be reported.
2. **Inversion remains opt-in and contiguous only.**
3. **Chromatic statements are not claimed** — degrees cannot be read, and
   interval-only inference there is what §G.3 warns against.
4. **Thin textures do not spell chords** — 13–38% of harmonic units in the
   MUS-001-B arrangements. A progression can hide there.
5. **A missing third leaves the quality undetermined.**
6. **Isolated channel energy is not prominence in the mix** — the NES mixer is
   non-linear and masking cannot be read from separate channels.
7. **HMP-AUDIO-002 remains open** — see `MAINTENANCE_DEFECTS.md`. Audio-derived
   figures for an affected composition carry a qualification warning.
8. **Prose is never interpreted**, so any intention stated only in a comment is
   unverified, and the report says so.
9. **No emotional or aesthetic conclusion is drawn** — §H.3.
10. **Calibrated against 26 compositions**, which is a small corpus.
11. **The MUS-001-B specifications are PROPOSED**, derived by engineering from
    the arrangements' headers, and await confirmation. Since HMP-5.5-R1 that
    is a `status` field the toolkit reads and every report states, rather than
    prose in a `notes` array.
12. **The Chrome browser crash of HMP55-008 was never reproduced here.** The
    mechanism behind it was reproduced, measured and corrected; the crash
    itself needs headed Chrome, which this host cannot run. Executive
    validation in Chrome is what closed it.
13. **Browser qualification needs a browser.** Without one the control run
    reports NOT AVAILABLE and claims nothing.

---

## 9. Final verification

At submission, `make qualify` from a clean tree: **exit 0**, 529 tests OK, zero
skips, 30 of 30 analysis controls discriminating, 26 of 26 compositions AUDIBLE
and musical activity VERIFIED, `bench6_stress` correctly REJECTED.

At closure, after two correction rounds:

| Measure | HMP-5.5 | HMP-5.5-R1 | HMP-5.5-R2 |
|---|--:|--:|--:|
| Regression tests | 529 | 584 | **615** |
| Skips | 0 | 0 | **0** |
| Analysis controls | 30 of 30 | 40 of 40 | **40 of 40** |
| Browser controls | — | 8, Firefox | **20 × 2 engines = 40** |
| Studio controls | 10 of 10 | 10 of 10 | **10 of 10** |
| Compositions analysed | 26 | 26 | **26** |
| WARNING / ADVISORY / INCONCLUSIVE | 26 / 101 / 3 | 26 / 101 / 3 | **26 / 101 / 3** |
| PASS | 134 | 135 | **135** |
| Warnings in the approved MUS-001-B arrangements | 0 | 0 | **0** |
| Analysis speed | 0.087 s slowest | 0.088 s | **0.088 s** |

Full step-by-step results, the artifact manifests and the engineering
recommendation are in the consolidated submission,
`docs/HMP5_5_SUBMISSION.md`. Gate log: `docs/evidence/hmp55/qualify_gate.log`.
Correction evidence: `docs/evidence/hmp55r2/`, indexed with SHA-256 in
`CLOSURE_PRESERVATION.json`.

---

## 10. What is not authorised and was not done

No automatic rewriting of compositions. No artistic approval. No replacement of
the music compiler. No change to the FamiStudio Sound Engine, production CPU
limits, the JRPG engine, or NES memory allocation. No new soundtrack assets. No
model training, dataset ingestion, external AI APIs, cloud hosting or paid
services. No remote publication.

---

## 11. Executive validation and the closure of HMP55-001 … HMP55-008

**Validation outcome: accepted.** The eight defects raised against HMP-5.5 are
closed. Two engineering correction rounds answered them, and each correction is
pinned by a control or a test that would fail if it regressed.

| Round | Defects answered | What was wrong | What closed it |
|---|---|---|---|
| **HMP-5.5-R1** `d8fe4b5` | the five engineering corrections of the R1 delegation | fragmentation and ornamentation declared but not implemented; `Inspect location` that only switched tabs; the §J.3 analysis comparison computed and never shown; specifications importable only by hand; verdicts without a denominator, a filter labelled "section" that filtered by category, and "PROPOSED" recorded only in prose | 10 analysis controls (MA-31…MA-40), 8 browser controls, 55 regression tests |
| **HMP-5.5-R2** `96d4c20` | the three application defects: region audition, playback cursor, and **HMP55-008**, the FamiStudio Text export crash | a seek inside a `canplay` handler, measured at 1,511 cycles in twelve seconds with `currentTime` pinned at 0.000 and `play` never firing; no cursor implementation at all; an export that let the browser decide what the click meant, swallowed HTTP errors and bounded nothing | 12 browser controls (BR-09…BR-20) run in **Chrome and Firefox**, 31 regression tests |

**On the identifiers.** Only **HMP55-008** was named to engineering in the
delegations, as the Chrome export crash. The defect register is Headquarters',
not this repository's, so no mapping of HMP55-001 to HMP55-007 onto individual
findings is asserted here. What engineering can state is what it corrected and
what proves each correction: the five findings of the R1 delegation and the
three application defects of the R2 delegation, itemised above and in
`docs/HMP5_5_R1_CORRECTION.md` and `docs/HMP5_5_R2_CORRECTION.md`. Headquarters
holds which number belongs to which.

**What the closure rests on.** Both engines, every control, read from the DOM
or the media element's own clock after a real input event:

```
Chrome    20 verified, 0 failed
Firefox   20 verified, 0 failed
```

**Preservation.** The three approved MUS-001-B sources remain byte-identical to
the delivered package; all 39 entries of `../_mus001b/SHA256SUMS` verify. No
`.nmt`, instrument library or reference render was modified in either
correction round. The four `.nmtanalysis.json` specifications gained a `status`
field, and MUS-001-03's gained the transformation and bound its own header
documents; those are analysis declarations, not music.
