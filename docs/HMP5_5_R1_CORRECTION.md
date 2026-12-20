# HMP-5.5-R1 — Engineering Correction Report

**Consolidated correction report for the HMP-5.5-R1 delegation.** Six work
packages, each closing a gap between what the toolkit *stated* and what it
*did*. Every gap was documented at HMP-5.5 submission — none was hidden — but a
documented limitation is still a limitation, and a declared capability that a
reader cannot reach is not a capability.

Nothing in this revision changes a note of music. No `.nmt` source, no
instrument library, no NES resource allocation and no production CPU limit was
touched.

---

## 1. What each correction was

| WP | The gap | What it is now |
|---|---|---|
| **A** | Fragmentation and ornamentation were declared in the transformation vocabulary and **not implemented**. MUS-001-03's header documents a statement split across a bar of silence that the analyzer explicitly disclaimed | Three relaxed forms recognised — fragmented, ornamented, and interrupted by rests — each **off until declared**, **bounded by a number the composer sets**, and **capped below high confidence**. Twenty controls, half of them negative |
| **B** | `Inspect location` switched to the Arrangement tab and did nothing else: no navigation, no highlight, no bar and beat, no way to hear the passage | A finding navigates to its position, draws a marker and region, outlines the channel it names, highlights the individual events, states bar, beat, channel and frame, and plays the surrounding region with correct runtime state |
| **C** | `/api/compare` had carried the §J.3 analysis delta since HMP-5.5. **Nothing read it** | The Compare tab shows resolved, introduced and unchanged findings, plus structural, harmonic and thematic differences, with every finding navigable to the composition it belongs to |
| **D** | A `.nmtanalysis.json` could only arrive by copying a file into `music/` by hand | Graphical import accepts specifications by file selection and drag-and-drop, in one delivery with a composition and its instruments, validated **before** writing, with asset-identity checking and duplicate protection |
| **E** | A verdict was reported without a denominator; the filter labelled "section" filtered by category; three of the four specifications were marked "PROPOSED, NOT APPROVED" **in prose a tool cannot read** | Harmonic coverage with its denominator and unclassified count, per-category and per-section tables, unavailable checks named, section filtering that filters by section, and a `status` field distinguishing proposed intentions from approved ones |
| **F** | Nothing proved the interface *worked* — only that it was served | Eight controls drive the real page in headless Firefox and read the DOM after a real click |

---

## 2. WP A — the relaxed motif forms

### What makes it safe

§G.3 of the mission is explicit: *"A four-note descending contour alone is
insufficient to establish thematic identity."* Every relaxation here widens the
matcher, which is the direction that specification forbids. Three rules hold it
in place:

1. **Off unless declared.** None of the three is in `PERMITTED_BY_DEFAULT`. A
   transformation name the vocabulary does not know is **refused with a
   diagnostic** rather than silently ignored.
2. **Bounded by a number the composer sets.** `max_rest_beats`,
   `max_span_ratio`, `max_inserted_per_gap`, `ornament_max_step`,
   `min_fragment_notes` — each shown in the finding's own evidence.
3. **Capped in confidence.** Interrupted and ornamented statements reach
   **medium**; a partial quotation is **low**, always; an ornamented statement
   with more than one insertion drops to low. The cap is applied at each matcher
   *and again* in `find_relaxed`, so a future form cannot reach high confidence
   by forgetting to cap itself.

Relaxed matching reads **scale degrees** and therefore requires a key: a
composition with no declared key gets no relaxed matches rather than weak ones.
Relaxed matches are reported under their own finding code, `MOTIF-MATCH-002`,
and state in their evidence that they are candidates for the composer to
confirm.

### The result on the repertoire

MUS-001-03's specification now declares `statement interrupted by rests` with
`max_rest_beats: 4.0` — one bar in 4/4, exactly the hole its header describes:

> "FRAGMENTATION ACROSS SILENCE. Bars 13-14 split the four-note motif in half
> and put a bar of nothing inside it: Eb5 D5, silence, then C5 Ab4."

| Arrangement | Before | After |
|---|---|---|
| Period I | 6 statements, bars 1, 5, 9, 13, 23, 25, all exact, all high | **unchanged** |
| Period II | 4 statements, bars 1, 5, 9, 25; bars 7 and 23 declined | **unchanged** |
| Period III | 2 statements, bars 1 and 5 | 2 statements **plus bar 13**, `MOTIF-MATCH-002`, medium confidence |

Across all 26 compositions the severity totals moved by exactly one PASS —
134 → 135 — and by nothing else. Periods I and II declare no relaxation and
cannot gain a statement.

### The negative controls

| Control | Configuration | Result |
|---|---|---|
| MA-32 | the same passage, transformation not declared | no match |
| MA-33 | the same passage, bound at the default 1.0 beats | no match |
| MA-35 | a *leaping* insertion instead of a stepwise one | no match |
| MA-37 | an unrelated descending figure, **every** relaxation declared, 4-beat bound | no match |
| MA-38 | a plain statement, every relaxation declared | **one** match, not four |

MA-37 is the one that matters. In the most permissive configuration the schema
allows, a descending four-note figure on other scale degrees still produces
nothing: identity is read in scale degrees, and widening the *window* does not
widen what counts as the theme.

---

## 3. WP B — navigation

A finding carries a bar and a beat because that is how a musician names a
place. Playing it back needs a **frame**, and only the parser's clock can
convert the two — a tempo change makes any linear guess wrong. The clock is now
handed to the analysis collector, `AnalysisScore` gained `tick_of`,
`frame_of` and `frame_of_bar`, and every finding with a bar leaves the analyzer
with a frame and a tick filled in. Verified: Period III bar 17 → tick 3072 →
frame 4096, at 56 BPM where one bar is 256 frames, with nothing in the
conversion assuming that.

**Auditioning a region does not invent a runtime state.** The audio is rendered
from frame zero — the whole composition, exactly as playback produces it — and
only the *listening* starts at the region, two seconds before it and stopping a
second after. Every envelope, instrument and held note is therefore in the state
real playback would put it in. Starting a render in the middle would require
inventing a state, and an invented state is not evidence about the music.

A finding with no channel highlights no lane rather than all of them: claiming
every voice is implicated would be a louder claim than the finding makes.

---

## 4. WP C — the comparison, exposed

| Section | Content |
|---|---|
| Findings | resolved in B, introduced in B, unchanged — matched by rule, bar and channel, **never counted** |
| Structural | bars, time signature, authored length, loop return, section transitions, section names |
| Harmonic | key and where it was read from, units and units classified, and a bar-by-bar table of changed chord readings |
| Thematic | per motif: statements kept, only in A, only in B |

Each finding's navigation button opens **the composition that finding belongs
to**: a resolved finding exists only in A, and B's bar 13 is not A's bar 13. The
three lists are kept as three keyed lists for exactly this reason — merging them
would send the second list's buttons to the first list's findings.

There is still no score, and a motif statement lost or gained is reported and
not judged: a statement removed on purpose is not a defect.

---

## 5. WP D — specification import

- **The two-part extension is matched literally.** A bare `.json` remains as
  unimportable as it was; nothing guesses from content.
- **Validated before it is written** — the opposite of the rule for every other
  file here, and deliberately so. A malformed specification beside a composition
  makes that composition *unanalysable*, so writing one would break a working
  score and then report the breakage. Four malformed shapes are refused with the
  field named, and the music directory is byte-for-byte unchanged afterwards.
- **Write order is libraries, then compositions, then specifications**, because
  a specification's asset identity is checked against a composition that may be
  arriving in the same drop.
- **Asset identity is checked and reported.** A specification naming another
  work is accepted and *reported as wrong*; one whose composition is not present
  says so and is read by nothing until it is.
- **Every existing safeguard still applies**: path components, character set,
  symlink refusal, the resolved-destination check, the size cap, the
  loopback-and-origin provenance check, and the confirm-before-overwrite
  question.
- The Analysis tab opens and re-runs after a specification arrives, because the
  analysis is the only thing a specification changes.

---

## 6. WP E — coverage, filtering, and proposed versus confirmed

**Why a denominator.** "No problems detected" over a harmony the analyzer could
read in 10 places out of 16 is a much weaker statement than the same words over
all 16, and a reader could not previously tell them apart. Coverage is now
reported in the interface, in the exported text report, in the `.txt` repertoire
reports and under `nmt analyze`:

```
COVERAGE
  harmony classified      10 of 16 unit(s)  (62.5%)
  unclassified units      6
  bars examined           16
  pitched voices          pulse1, pulse2, triangle
  checks unavailable      5
  declared intentions     PROPOSED, awaiting confirmation
    A              bars 1-4       4 finding(s), 0 actionable
    A'             bars 5-8       4 finding(s), 0 actionable
```

Every figure is a count over a named total. None is a score.

**A section is one thing or it is useless as a filter.** The dropdown labelled
"any section" filtered by *category*, so a reader asking what was wrong in the B
section saw findings grouped by rule family. Section and category are separate
filters now, and a finding's section is the declared section its bar falls in
rather than a seam label.

**Proposed is not confirmed.** Three of the four specifications in this
repository were derived by the engineering agent from a composition's own header
comments and said "PROPOSED, NOT APPROVED" in a `notes` array no interface could
act on. A `status` field now carries it — `proposed`, `approved`, or absent and
reported as *declared but not stated to be approved* — and every analysis states
which of the three it is beside its verdict.

---

## 7. WP F — qualification

### Regression suite

| Measure | Before | After |
|---|--:|--:|
| Tests | 529 | **584**, OK |
| Skips | 0 | **0** |
| New file | — | `tests/test_hmp55r1.py`, 55 tests |

The thirty mandatory analysis controls are asserted as a **prefix** of the
control list rather than as the whole of it, so a correction may add controls
but cannot quietly drop one of the thirty.

### Controls

| Set | Result |
|---|---|
| Analysis controls `MA-01`–`MA-30` | **30 of 30 discriminating**, unchanged |
| Analysis controls `MA-31`–`MA-40` (new) | **10 of 10 discriminating** |
| Browser controls `BR-01`–`BR-08` (new) | **8 of 8 verified in headless Firefox** |

### Repertoire

| Measure | HMP-5.5 | HMP-5.5-R1 |
|---|---|---|
| Compositions analysed | 26 | 26 |
| WARNING / ADVISORY / INCONCLUSIVE | 26 / 101 / 3 | **26 / 101 / 3** |
| PASS | 134 | **135** (the one new relaxed statement) |
| NOT APPLICABLE | 12 | 12 |
| Compositions with actionable findings | 11 of 26 | 11 of 26 |
| Warnings in the three MUS-001-B arrangements | 0 | **0** |
| Host performance | slowest 0.087 s, median 0.013 s | slowest 0.088 s, median 0.012 s |

No canonical musical source was modified: `git status` reports no change to any
`.nmt` or `.nmtinst`. The four `.nmtanalysis.json` specifications changed — a
`status` field in each, and the declared transformation and bound in
MUS-001-03 — and those are analysis declarations, not music.

---

## 8. What is still not done

1. **A relaxation not declared is not searched for**, and a statement outside a
   declared bound is not found. That is the bound doing its job;
   `MOTIF-ABSENT-001` names it as a reason a theme might not be reported.
2. **Chromatically altered statements are still not claimed.** All relaxed
   matching reads degrees, so a candidate containing a note outside the key
   yields no claim rather than a weak one.
3. **Inversion remains opt-in and is still only matched contiguously.**
4. **The browser controls need a browser.** Without one the run reports NOT
   AVAILABLE and claims nothing. An environment with no browser is an unverified
   interface, not a passing one.
5. **HMP-AUDIO-002 remains open** and unaffected by this work.
6. **No artistic judgement is drawn anywhere.** The analyzer measures
   conformance to declared intention and has no opinion about music; §2.8
   reserves artistic authority to the Executive.

---

## 9. Reproducing it

```
make analyze-controls            # MA-01 .. MA-40
make browser-controls            # BR-01 .. BR-08, needs Firefox
make analyze-repertoire          # 26 compositions, reports to build/analysis/
python3 tests/run_tests.py       # the whole suite
nmt analyze music/mus001_03_periodIII.nmt
```


---

## 10. Commit

`d8fe4b5` — *HMP-5.5-R1: the six engineering corrections*, on
`hmp5-r2-instrument-initialization`. **`main` is not advanced, no tag is
created and nothing is published**, as the delegation directs.
