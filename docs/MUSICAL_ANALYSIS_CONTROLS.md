# Musical analysis controls — MA-01 to MA-30

HMP-5.5 WP K. The diagnostic fixtures, what each proves, and the gaps they
found.

```
make analyze-controls          # or: python3 -I tools/verify_analysis.py
python3 -I tools/verify_analysis.py --only MA-06
```

**Result: 30 of 30 discriminating** — 25 detection controls and 5 acceptance
controls. Record: `docs/evidence/hmp55/analysis_controls.json`.

---

## 1. Why each control names its finding

§K.1 requires every control to demonstrate detection or acceptance **for the
intended reason**. A control that passes because some other rule happened to fire
proves nothing, so each one is keyed to the specific finding it expects.

MA-06 is the clearest case. `F/C` and `F` spell **identical pitch classes**, so a
control that accepted any chart finding would pass without the bass ever being
examined. It is keyed on `HARMONY-CHART-BASS-001` specifically.

---

## 2. The controls

### Harmony

| ID | Injected condition | Expectation | Fixture |
|---|---|---|---|
| MA-01 | incorrect harmony declaration | detect `HARMONY-CHART-001` | `ma01_wrong_chord` + spec |
| MA-02 | a legitimate passing tone | **accept** | `ma02_passing_tone` |
| MA-03 | sustained unexplained dissonance | detect | `ma03_sustained_dissonance` |
| MA-06 | incorrect slash-chord bass | detect `HARMONY-CHART-BASS-001` | `ma06_wrong_slash_bass` + spec |
| MA-07 | ambiguous incomplete chord | report undetermined, do not guess | `ma07_ambiguous_chord` |

### Voice leading

| ID | Injected condition | Expectation | Fixture |
|---|---|---|---|
| MA-04 | premature suspension resolution | detect `SUSPENSION-PREMATURE-001` | `ma04_premature_resolution` |
| MA-05 | missing declared resolution | detect `SUSPENSION-RESOLUTION-001` | `ma05_missing_resolution` |

### Register and accompaniment

| ID | Injected condition | Expectation | Fixture |
|---|---|---|---|
| MA-08 | unintended octave displacement | detect | `ma09_inconsistent_walking_bass` |
| MA-09 | inconsistent walking-bass pattern | detect at bar 3 beat 3 | same |

### Loop and transitions

| ID | Injected condition | Expectation | Fixture |
|---|---|---|---|
| MA-10 | missing loop pickup | detect | `ma10_missing_pickup` |
| MA-11 | duplicated loop pickup | detect | `ma11_duplicated_pickup` |
| MA-12 | accidentally repeated introduction | detect | `ma12_repeated_introduction` |
| MA-29 | intentional unresolved loop cadence | **accept** | `ma29_unresolved_cadence` + spec |

### Timing and metadata

| ID | Injected condition | Expectation | Fixture |
|---|---|---|---|
| MA-13 | channel duration mismatch | detect | `ma13_channel_duration` |
| MA-14 | loop-position mismatch | **refused by the compiler** | `ma14_loop_mismatch` |
| MA-15 | incorrect measure tick count | **refused by the compiler** | `ma15_bad_bar` |
| MA-16 | incorrect structural metadata | detect `METADATA-FORM-001` | MUS-001-01 + a wrong form |
| MA-24 | intentional unused channel | **accept** as NOT APPLICABLE | MUS-001-03 + spec |
| MA-28 | mismatched analysis asset identity | detect `INTENT-IDENTITY-001` | `ma28_identity` spec |

### Motifs

| ID | Injected condition | Expectation | Fixture |
|---|---|---|---|
| MA-17 | exact motif repetition | detect as exact | `ma17_motif_exact` |
| MA-18 | transposed motif | detect | `ma18_motif_transposed` |
| MA-19 | rhythmically augmented motif | detect as augmentation | `ma19_motif_augmented` |
| MA-20 | modal transformation | detect as modal | `ma20_motif_modal` |
| MA-21 | unrelated melody, similar contour | **accept — no match** | `ma21_unrelated_contour` |

### Progressions and arrangement

| ID | Injected condition | Expectation | Fixture |
|---|---|---|---|
| MA-22 | exact Royal Road | detect as exact | `ma22_royal_road` |
| MA-23 | progression substitution | classify **variant**, never exact | `ma23_progression_substitution` |
| MA-25 | excessive coincident attacks | detect, disclaiming a CPU verdict | `ma25_coincident_attacks` |

### Caching and non-interference

| ID | Injected condition | Expectation | How |
|---|---|---|---|
| MA-26 | stale analysis after source modification | the cache key changes | property check, source restored |
| MA-27 | stale analysis after instrument modification | the cache key changes | property check, library restored |
| MA-30 | analysis modifying compiler output | **no byte changes** | all 26 compositions compiled both ways |

---

## 3. Two controls are satisfied by the compiler

MA-14 and MA-15 are **refused during parsing**, before any analysis runs:

```
two channels put the loop point at different positions (192 and 384 ticks);
a score has one loop point

bar line falls 144 ticks into a 192-tick bar; the music before it does not
add up to a whole number of 4/4 bars
```

That is a better outcome than detecting them late, and it is recorded as the
compiler's result rather than reclassified as the analyzer's. The analyzer
retains a `TIMING-LOOP-MARKER-001` ERROR branch for conflicting markers, which
is reachable only for an analysis model built without the parser.

---

## 4. The four gaps the controls found

Three were real gaps in the analyzer; one was a bad fixture. All four failed on
the first run of the set, which is the set doing its job.

### MA-06 — the declared bass was never examined

§B.4 requires an `F/C` declaration to look at every pitched voice and the actual
lowest sounding note. The chart comparison could not: `F/C` and `F` spell
identical pitch classes and differ only in which voice is underneath. The fixture
declares `F/C` over a bass sounding A and the analyzer reported nothing.

`HARMONY-CHART-BASS-001` now compares them.

### MA-23 — a seventh substitution read as an exact match

`Fmaj7` resolves to degree IV exactly as a plain `F` does, so a progression with
every chord substituted was classified exact, which §H.1 forbids. The chord's
quality is now compared against the quality its degree names, and the
**substitution count** travels with the classification.

**This reclassified MUS-001-01's Royal Road from exact to variant**, with one of
four chords extended — the counter-voice sustains a seventh over the subdominant
the chart names as a triad. `MUS001_MUSICAL_ANALYSIS.md` was corrected; an
earlier draft called it exact.

### MA-11 — a lead-in duplicated exactly was missed

Eight notes against four is the case the control writes, and a strictly-greater
test excluded it.

### MA-07 — the fixture was wrong, not the analyzer

It sounded C in two octaves rather than a bare fifth, so there was no ambiguity
to resolve. Corrected to C against G.

---

## 5. False positives on the existing repertoire

§K.2 requires this be **measured**, not assumed. It is the number that decides
whether the analyzer is usable: a tool that reports healthy approved music as
defective will be ignored, and then the defects it would have caught ship anyway.

```
make analyze-repertoire
```

| Measure | Result |
|---|---|
| Compositions analysed | 26 |
| WARNING | 26 |
| ADVISORY | 101 |
| INCONCLUSIVE | 3 |
| PASS | 134 |
| NOT APPLICABLE | 12 |
| With actionable findings | 11 of 26 |
| **In the three approved MUS-001-B arrangements** | **0** |
| **In five of the six demonstrations** | **0** |

The remaining warnings are in the `bench*` diagnostic compositions — deliberately
synthetic stress material — and the MUS-001-A candidate sketches.

**A WARNING here is not necessarily a defect.** §2.4 permits intentional
dissonance and stylistic deviation, and deciding which is which is a musical
judgement §2.8 reserves to the Executive. What the number is for is noticing when
the analyzer starts reporting healthy music.

### Thresholds corrected because they fired on healthy music

| What | Was | Corrected to | What it accused |
|---|---|---|---|
| tempo tolerance | flat 1 BPM | half a frame per beat, per tempo | a candidate at 96 BPM realising 94.89 |
| unexpected silence | 3 × the **median** gap | 2 × the p90 **non-zero** gap, minimum a bar | Period I's documented "the melody stops" |
| leap detection | any consecutive notes | consecutive **sounds** only | Period II's phrase break read as a 14-semitone leap |
| octave displacement | any single-position difference | an isolated displaced note | figures voicing a fifth above the root |
| chord candidates | no sixth chords | sixths offered, bass decides | Period I's opening `C6` read as `Am7` |

**None of this is tuning to make the Watermill arrangements pass**, which §K.2
forbids. Each change was prompted by the check reporting music that was not
wrong, and each is recorded in the module it affects together with the
measurement.

---

## 6. Positive fixtures

§K.1 requires positive musical fixtures alongside the fault injections. Beyond
the five acceptance controls, these exist to establish that valid artistic
treatments are not rejected:

| Fixture | What it establishes |
|---|---|
| `ma_positive_suspension` | a prepared suspension held across the bar line and resolved as declared — three PASSes, nothing actionable |
| `ma_positive_walking_bass` | three transpositions plus a **deliberate whole-figure inversion** — not an octave slip |
| `ma_positive_loop_seam` | a body deliberately ending on a contrasting texture — a legitimate contrasting transition |
| `ma02_passing_tone` | the B natural over F major |
| `ma21_unrelated_contour` | a descending four-note figure that is not the theme |
| `demo_dungeon.nmtanalysis.json` | a documented exception neutralising a real finding while leaving it visible |

---

## 7. The exception mechanism, demonstrated

`demo_dungeon` holds a tritone between its two pulse voices for the whole piece.
The analyzer detects it correctly — it *is* sustained and unresolved — and the
composition's header states the voices are held "tritone apart, so neither can be
heard as the root". The remedy is a documented exception, not a code change:

```json
{ "rule": "VOICE-LEADING-SUSTAINED-DISSONANCE-001",
  "scope": { "channel": "pulse1+pulse2" },
  "reason": "The sustained tritone is the subject of this arrangement…" }
```

Both findings become NOT APPLICABLE and **remain visible**, each carrying the
exception's reason.

The first draft of that specification declared C minor. The composition declares
`#KEY "none (octatonic)"`, the analyzer reported the contradiction, and the
specification was corrected rather than the music — which is §A.3 working as
designed.
