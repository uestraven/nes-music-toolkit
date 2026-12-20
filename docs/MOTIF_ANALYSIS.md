# Motif recognition and transformation

HMP-5.5 WP G. How the analyzer decides that a passage is a statement of a named
theme, and what it refuses to decide.

---

## 1. The requirement that shaped this

> A four-note descending contour alone is insufficient to establish thematic
> identity. — §G.3

That is a specification, not a caution. Tonal melodies descend constantly; a
matcher built on contour would find the Watermill theme in everything ever
written, and a soundtrack's thematic structure would become undiscussable.

**The first implementation failed this test, and the measurement said so.**
Matching directed intervals with a two-semitone tolerance reported 21 statements
in Period I — 15 of them "modal alteration" — and matched a plain descending
scale and two unrelated figures.

---

## 2. Identity is read in scale degrees

Looking at what the real transformation does showed why intervals cannot carry
identity:

| Arrangement | Pitches | Intervals | **Degrees** |
|---|---|---|---|
| Period I | E5 D5 C5 A4 | (−2, −2, −3) | **3, 2, 1, 6** |
| Period II | E5 D5 C5 A4 | (−2, −2, −3) | **3, 2, 1, 6** |
| Period III | D♯5 D5 C5 G♯4 | (−1, −2, −4) | **3, 2, 1, 6** |

The interval sequence is not what survives the journey across the soundtrack.
The scale degrees are. So a motif declares `degrees`, and where the composition
or the specification names a key, identity is read there.

**Intervals remain the fallback** for a motif declared without degrees or a
composition with no declared key, with a strict one-interval modal tolerance and
a note in the evidence saying the reading is the weaker kind.

### What a chromatic candidate gets

**No claim.** If a candidate contains a note outside the key its degrees cannot
be read, and falling through to interval matching there would reproduce exactly
the inference §G.3 warns against: a one-semitone tolerance over three intervals,
asserted about a passage whose relationship to the key is unknown. A
chromatically altered statement of a theme is a real thing and this analyzer
does not claim to find it.

---

## 3. Transformations

| Transformation | Recognised by |
|---|---|
| **exact repetition** | degrees and intervals both identical |
| **transposition** | the same degrees in another key |
| **octave displacement** | degrees match; intervals agree modulo an octave |
| **rhythmic augmentation** | duration proportions preserved, scaled up |
| **rhythmic diminution** | proportions preserved, scaled down |
| **modal alteration** | degrees match; the mode differs |
| **fragmentation** | *declared but not implemented* — see §6 |
| **ornamentation** | *declared but not implemented* — see §6 |
| **inversion** | intervals negated — **only when the motif permits it explicitly** |

Inversion is off by default because an inverted contour is a different melody to
most ears, and matching it by default would manufacture relationships.

**Rhythm is evidence, not a gate.** Durations are compared as *proportions* —
ratios between successive values — which are invariant under augmentation. A
theme played at half speed is the same theme.

### Confidence

Three values with reasons attached. A degree-confirmed modal alteration is
**high** confidence, not low: every scale degree is the motif's own and only the
mode differs, which is a reinterpretation of the theme rather than a resemblance
to it. An interval-only modal reading is medium or low and says why.

---

## 4. What the numbers are not

§G.3 forbids presenting heuristic similarity as statistically validated
probability, and nothing here does.

`interval_similarity` is **the proportion of interval positions that agree
exactly** — a count, defined in one line, reproducible by hand. Every match
carries a `measurement_note` stating it is not a probability. There is no model,
no training, and no score to tune.

---

## 5. The discriminating controls

§G.3 requires controls demonstrating that unrelated descending melodies are not
identified as the same motif. Each of these has the **same descending contour
and the same note count** as the Watermill theme:

| Melody | Degrees | Result |
|---|---|---|
| E5 D5 C5 A4 — the theme | 3, 2, 1, 6 | **exact repetition**, high |
| D♯5 D5 C5 G♯4 in C minor | 3, 2, 1, 6 | **modal alteration**, high |
| E5 D5 C5 A4 at double length | 3, 2, 1, 6 | **rhythmic augmentation**, high |
| B4 A4 G4 E4 in G major | 3, 2, 1, 6 | **exact**, high — a transposition |
| G5 F5 E5 D5 — descending scale | 5, 4, 3, 2 | **no match** |
| A5 F5 D5 B4 — descending thirds | 6, 4, 2, 7 | **no match** |
| C5 B4 A4 F4 | 1, 7, 6, 4 | **no match** |
| A5 G5 F5 D5 — sequence within the key | 6, 5, 4, 2 | **no match** |
| E5 D5 C5 B♭4 — chromatic | 3, 2, 1, — | **no claim** |

Controls MA-17 to MA-21 cover these in the protected suite.

**A transposition within the same key is correctly not the theme.** Moving the
figure to degrees 6, 5, 4, 2 changes its degrees, and the ear hears a sequence
rather than a restatement. A transposition to another *key* preserves the
degrees and is recognised.

---

## 6. Validated against the composers' documentation

Not against fixtures — against what the arrangements say about themselves:

| Arrangement | Its header says | The analyzer finds |
|---|---|---|
| Period I | "stated at bars 1, 5, 9, 13, 23 and 25" | exactly those six, all exact, all high |
| Period II | "bars 1, 5, 9, 25 … its CONTOUR returns at 7 and 23" | exactly 1, 5, 9, 25 — **and declines 7 and 23** |
| Period III | augmentation at bars 1–4; the motif at its own rhythm from bar 5 | bar 1 augmented, bar 5 modal, both high |

Period II is the sharpest result: the analyzer independently reproduced the
composer's own distinction between a *statement* and a *contour return*, which
is precisely what §G.3 asks for.

---

## 7. Limitations

1. **Fragmentation is not implemented.** A motif is treated as one continuous
   gesture and windows do not cross rests. MUS-001-03 documents a fragmentation
   across silence at bars 13–14, and the analyzer does not find it and does not
   claim to. The `MOTIF-ABSENT-001` finding says this explicitly.
2. **Ornamentation is not implemented.** A statement with notes inserted between
   its own will not match, because allowing insertions would re-open the
   false-positive problem that degrees were adopted to close.
3. **Absence is not proof of absence.** `MOTIF-ABSENT-001` is INCONCLUSIVE, never
   a denial.
4. **A motif shorter than four notes is refused** rather than matched badly.
5. **Only pitched channels are searched.** The noise channel's note is a period
   index, not a pitch.
