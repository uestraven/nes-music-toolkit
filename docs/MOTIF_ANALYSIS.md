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
| **fragmentation** | a contiguous part of the motif's degrees — a declared partial quotation (§3.1) |
| **ornamentation** | the degrees in order, with bounded stepwise insertions (§3.1) |
| **statement interrupted by rests** | all the degrees in order, with declared silence inside (§3.1) |
| **inversion** | intervals negated — **only when the motif permits it explicitly** |

Inversion is off by default because an inverted contour is a different melody to
most ears, and matching it by default would manufacture relationships. The three
relaxed forms are off by default for the same reason, and are described next.

### 3.1 The relaxed forms (HMP-5.5-R1 WP A)

Fragmentation, ornamentation and rest-interruption all ask the matcher to find
the theme in a passage that is *not* a contiguous window of its own length.
Each is a real musical device, and each widens the matcher in exactly the
direction §G.3 warns against. Three rules hold them in place.

**Off unless declared.** None of the three is in `PERMITTED_BY_DEFAULT`. A motif
gets relaxed matching only by naming the transformation, and a name the
vocabulary does not know is *refused with a diagnostic* rather than silently
ignored — control MA-39.

**Bounded by a constraint the composer sets.** Every relaxation is governed by a
named numeric bound, declared beside the transformation and shown in the
finding's evidence:

| Constraint | Default | What it bounds |
|---|---|---|
| `max_rest_beats` | 1.0 | the largest silence allowed *inside* a statement |
| `max_span_ratio` | 2.5 | how far a candidate may sprawl, against the motif's own written span |
| `max_inserted_per_gap` | 1 | notes inserted between two consecutive motif notes |
| `ornament_max_step` | 2 | semitones an inserted note may move from its neighbour — what makes it *passing* rather than a different melody |
| `min_fragment_notes` | 3 | the shortest quotation that may be offered at all |

**Capped in confidence.** A relaxed match is never **high**. An interrupted or
ornamented statement is **medium**; a partial quotation is **low**, whatever
else agrees; an ornamented statement with more than one insertion drops to
**low**. The cap is applied at each matcher and again in `find_relaxed`, so a
future form cannot reach high confidence by forgetting to cap itself. Relaxed
matches are reported under their own finding code, `MOTIF-MATCH-002`, carrying
an explicit statement that they are candidates for the composer to confirm
rather than settled facts about the music.

Relaxed matching also requires a **key**. All three read scale degrees, and
relaxing the window while matching intervals with no key to anchor them is
precisely the inference §G.3 forbids — so a composition with no declared key
gets no relaxed matches rather than weak ones.

A passage already explained as a contiguous statement is not *also* reported as
a fragment of itself: `find_all` suppresses relaxed candidates that fall inside
a statement's region (control MA-38).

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

Controls MA-17 to MA-21 cover these in the protected suite, and MA-31 to MA-40
cover the relaxed forms — each positive paired with the same relaxation
withheld or bounded tighter:

| Control | What it proves |
|---|---|
| MA-31 | a declared statement interrupted by a bar of silence is found, at medium |
| MA-32 | the same passage, with the transformation **not** declared → nothing |
| MA-33 | the same passage, with `max_rest_beats` at its default 1.0 → nothing |
| MA-34 | a declared ornamented statement, one stepwise insertion → medium |
| MA-35 | the same shape with a *leaping* insertion → nothing |
| MA-36 | a declared partial quotation of three of four degrees → low |
| MA-37 | an unrelated descending figure, with **every** relaxation declared and a four-beat rest bound → nothing |
| MA-38 | a plain statement is not multiplied into fragments of itself |
| MA-39 | a misspelled transformation or an unknown constraint is refused by name |
| MA-40 | a relaxed match is reported as `MOTIF-MATCH-002`, never at high confidence |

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
| Period III | augmentation at bars 1–4; the motif at its own rhythm from bar 5; "FRAGMENTATION ACROSS SILENCE … bars 13–14" | bar 1 augmented and bar 5 modal, both high; **bar 13 interrupted by rests, medium** |

Period II is the sharpest result: the analyzer independently reproduced the
composer's own distinction between a *statement* and a *contour return*, which
is precisely what §G.3 asks for.

---

## 7. Limitations

1. **A relaxation not declared is not searched for.** This is a deliberate
   limitation, not an omission: a motif that does not name fragmentation,
   ornamentation or rest-interruption gets exactly the contiguous search, and
   the analyzer will not find a broken statement in it. MUS-001-03's
   specification now declares the transformation its header documents, which is
   how bars 13–14 are found.
2. **Relaxed matches are bounded, so a statement outside its bounds is missed.**
   A silence wider than `max_rest_beats`, a candidate sprawling beyond
   `max_span_ratio`, two notes inserted where one is permitted, or an insertion
   that leaps rather than steps — each is refused. That is the bound doing its
   job, and `MOTIF-ABSENT-001` names it as a reason a theme might not be found.
3. **A chromatically altered statement is still no claim.** All relaxed matching
   reads degrees, so a candidate containing a note outside the key yields no
   claim at all rather than a weak one.
4. **Absence is not proof of absence.** `MOTIF-ABSENT-001` is INCONCLUSIVE, never
   a denial.
5. **A motif shorter than four notes is refused** rather than matched badly, and
   a motif of exactly four cannot be *quoted in part* by four notes.
6. **Only pitched channels are searched.** The noise channel's note is a period
   index, not a pitch.
