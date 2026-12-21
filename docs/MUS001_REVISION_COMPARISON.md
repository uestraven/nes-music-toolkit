# MUS-001-01 — The Watermill Village, Period I: revision comparison

HMP-5.6 §4. The first production revision comparison group, used to exercise
every part of the comparison system against real material rather than against
fixtures.

**Nothing here is an artistic judgement.** The analyzer reports what differs;
which candidate is better is the Executive's decision (§2.8), and no
consolidated arrangement was composed or assembled (§9).

---

## 1. The candidate registry

| Candidate | Source | Asset | Bars | Loop | Source SHA-256 |
|---|---|---|--:|--:|---|
| **Original** | `music/mus001_01_periodI.nmt` | `mus-001-01` | 32 | bar 1 | `029a87b9b78b56fe…` |
| **Restoration A** | `music/mus001_01_periodI_intro_candidate.nmt` | `mus-001-01-intro` | 32 | bar 5 | `44afbe7c28e8042c…` |
| **Restoration B** | `music/the_watermill_village_period_1_intro_fixed.nmt` | `mus-001-01-intro-fixed` | 32 | bar 5 | `2e51329ac1f3ceef…` |
| **Consolidated C** | **not delivered** | — | — | — | — |

Restoration B belongs to the Music Composition Agent and is used **read-only**:
it was not modified, committed or promoted (§3).

**Consolidated C has not been delivered.** §4.1 directs that the comparison
proceed with the candidates that exist and that the missing source be named,
and it is named here. No arrangement was composed to fill the gap.

All three candidates are 32 bars and 4,608 frames. All three compile, and all
three carry four instruments.

---

## 2. Why these comparisons needed a new kind of report

The toolkit already compares two canonical scores frame by frame, and does it
correctly. Here is what that says about this group:

| Pair | Frame-level verdict |
|---|---|
| Original → Restoration A | `DIVERGENT` — **338 material**, 0 tolerated, 2 cosmetic over 573 events |
| Original → Restoration B | `DIVERGENT` — **335 material**, 0 tolerated, 2 cosmetic over 575 events |
| Restoration A → Restoration B | `DIVERGENT` — **8 material**, 0 tolerated, 2 cosmetic over 640 events |

The third line is useful. The first two are true and useless: a four-bar
introduction moves every later note by 576 frames, and the report says so three
hundred and thirty-eight times.

---

## 3. Scenario 1 — structural restoration

**Original against Restoration A.**

```
ALIGNMENT  musical position +4 bar(s), confidence high
    - 28 of 32 bar(s) of A match exactly at a shift of +4
    - the next best shift is +0, explaining 6 bar(s)
    28 of 28 paired bar(s) identical; 4 only in A, 4 only in B
```

**338 frame-level differences become 9 musical ones**, every one of them
structural:

| Difference | A | B |
|---|---|---|
| changed loop position | returns to bar 1 | **returns to bar 5** |
| bars 1–4 | — | present only in B: the introduction, heard once |
| bars 29–32 | present only in A | — |

### What the scenario was asked to demonstrate

| §4.2 requirement | Result |
|---|---|
| Introduction relocation | the four bars are reported as **a passage present on one side**, not as four rewritten bars |
| Changed loop point | loop frame 0 → 576, reported as bar 1 → **bar 5** |
| Recognition of corresponding repeating sections | **28 of 28** paired bars identical at the chosen shift |
| Correct musical alignment | shift +4, high confidence, runner-up +0 at 6 bars — a 69-point margin |
| Actual loop-seam audition | frames **4248–4968** of a two-pass render: bars 31–32, the engine's own return to bar 5, then bars 5–6 — **crossing the pass boundary**, not stitched |

The bars that have no counterpart are reported with the reason: *"its notes are
not compared against anything, because there is nothing to compare them with —
that is a passage added or removed, not a passage rewritten."*

---

## 4. Scenario 2 — musical revisions

**Restoration A against Restoration B.** Structures match, so the alignment is
`musical position +0, high confidence, 27 of 32 bars identical`.

**Eleven audible differences, at every location §4.2 named — found from the
sources, with no location hardcoded anywhere:**

| Location | Channel | Restoration A | Restoration B | Category |
|---|---|---|---|---|
| bar 3 beat 3 | Triangle | A2 | **F2** | changed pitch · changed bass movement |
| bar 8 beat 2.5 | Pulse 1 | B4 | **G4** | changed pitch |
| bar 16 beat 2.5 | Pulse 1 | B4 | **G4** | changed pitch |
| bar 23 beat 3 | Triangle | E3 | **E2** | **octave change** · changed bass movement |
| bar 32 beat 3 | Pulse 1 | C5 for 2 quarters | **C5 for 1 quarter** | changed duration |
| bar 32 beat 4 | Pulse 1 | rest | **D5** | **added note** |
| bar 32 beat 3 | Triangle | C3 for 2 quarters | **C3 for 1 quarter** | changed duration |
| bar 32 | Triangle | *(rhythm)* | *(rhythm)* | changed rhythmic structure |
| bar 32 | — | reads `C` | **no reading** | altered harmony |

### The unexpected ones, as §4.2 requires

1. **Bars 8 and 16 are one edit, not two.** Both come from line 59 of pattern
   `mel_a1` in A and line 35 in B — the pattern is played twice, so a single
   source modification is heard in two bars. The report groups them under the
   one edit rather than listing two decisions.
2. **Bar 23 is an octave change, not a new note.** The pitch class is
   unchanged, so it is reported as a register decision — which is what the
   composer's own note describes.
3. **Bar 32's harmony stops reading.** Shortening the final notes and ending
   on a rest thins the texture below what spells a chord, so the inferred
   reading goes from `C` to *no reading*. That is a consequence of the change
   rather than a change to the harmony, and the finding says both readings are
   inferred.
4. **Bar 32 appears four times** across three categories — two durations, an
   added note and a rhythmic-structure finding. One musical gesture, described
   from four angles, which is why the report separates a count of differences
   from a count of decisions.

---

## 5. Scenario 3 — consolidated arrangement

**Not performed: Consolidated C has not been delivered.**

The Executive's intended direction is recorded in §4.3 of the delegation, and
the comparison system is ready to check it the moment the source arrives. What
it would report, against Restoration B, is predictable from scenarios 1 and 2:

| Musical element | Executive selection | What Restoration B actually contains |
|---|---|---|
| Four-bar introduction | retain | **present** — bars 1–4, loop target bar 5 |
| Bar 3 bass | C3 → F2 | **C3@1, F2@3** — as selected |
| Bar 8 melody | C5 → B4 → A4 | **C5@1, G4@2.5, A4@3** — the middle note is G4, **not** B4 |
| Bar 16 melody | C5 → B4 → A4 | **C5@1, G4@2.5, A4@3** — the same, from the same one edit |
| Bar 23 bass | E2 → B2 → E2 → B2 | **E2@1, B2@2, E2@3, B2@4** — as selected |
| Bar 32 melody | E5 → D5 → C5 → D5 | **E5@1, D5@2.5, C5@3, D5@4** — as selected |
| Bar 32 final bass beat | rest | **C3@3 shortened to a quarter, beat 4 silent** — as selected |
| Loop target | bar 5 | **bar 5** — as selected |

**Seven of the eight elements are realised in Restoration B.** The exception is
bars 8 and 16, and it is worth stating precisely, because the direction of the
discrepancy is the opposite of what a filename would suggest:

> Restoration **A** plays `C5 → B4 → A4` at bars 8 and 16, which **is** the
> Executive's selection. Restoration **B** plays `C5 → G4 → A4`, which is not.

Both bars come from the single edit in pattern `mel_a1` identified in scenario
2, so this is **one decision**, not two. Whether G4 or B4 is wanted is an
artistic question and belongs to the Executive; what engineering can say is
that the two candidates differ there and that A matches the recorded
selection.

This is a reading of what the sources contain. It is not a judgement of either
candidate, and realising a musical decision is the Music Composition Agent's
work (§4.3, §9).

---

## 6. The harmonic grid

Restoration B, 32 bars:

| Authority | Bars |
|---|--:|
| declared | 0 |
| inferred | 11 |
| ambiguous | 16 |
| unavailable | **5** |

27 of 32 harmonic units produced a reading. **No label was invented to fill
the grid** (§D.2): five cells are empty because nothing sounding there spelled
a chord, and sixteen are marked ambiguous because another reading is equally
available. None of the three candidates declares a chord chart, so no cell is
`declared`.

The introduction is bars 1–4 and the repeating body is bars 5–32, which the
grid groups and labels. Bars 3, 8, 16, 23 and 32 carry difference marks — the
same differences the table lists, at the same alignment.

---

## 7. What was produced

| | |
|---|---|
| Portable package | `handoff/MUS001-01_Watermill_Period_I_review.html`, **8.66 MB**, three candidates, standard profile, two passes |
| Comparison reports | `build/review-packages/scenario1.{txt,json}`, `scenario2.{txt,json}`, `scenario1b.{txt,json}` |
| Audio | every sound rendered by Game Music Emu from the NSF the production compiler built |

The package opens from a `file://` path with **zero external requests**, plays,
switches, auditions by bar and by difference, offers blind listening, and
exports the Executive's observations as JSON.

---

## 8. Reproducing it

```sh
nmt compare-revisions music/mus001_01_periodI.nmt \
                      music/mus001_01_periodI_intro_candidate.nmt --grid

nmt compare-revisions music/mus001_01_periodI_intro_candidate.nmt \
                      music/the_watermill_village_period_1_intro_fixed.nmt

make review-package      # the portable HTML package
make review-controls     # the twenty-five host-side comparison controls
make qualify-review      # those, the package, and the browser controls
```

---

## 9. Preservation

No `.nmt` source, instrument library or reference render was modified by any of
this work. Restoration B remains byte-identical to the file the Music
Composition Agent delivered (`2e51329ac1f3ceef…`), untracked and unpromoted,
and the comparison is read-only with respect to every candidate (§A.4).
