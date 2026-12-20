# MUS-001-B — musical analysis of The Watermill Village

**Work package:** HMP-5.5 WP L
**Subject:** the three temporal arrangements of *The Watermill Village — The Wide
Years*, plus the separate MUS-001-01 introduction restoration candidate
**Status of this document:** engineering findings for Executive and Music
Composition Agent review. **It approves nothing.** §2.8 reserves final artistic
authority to the Executive, and §2.10 is explicit that the absence of detected
problems is not artistic approval.

---

## 1. What was analysed, and what was not touched

| | |
|---|---|
| Sources | `music/mus001_01_periodI.nmt`, `mus001_02_periodII.nmt`, `mus001_03_periodIII.nmt` |
| Also analysed | `music/mus001_01_periodI_intro_candidate.nmt`, the restoration candidate |
| Specifications | one `.nmtanalysis.json` per arrangement, authored for this work package |
| Sources modified | **none** — all three remain byte-identical to the delivered package |
| Instrument libraries modified | **none** |
| Reference renders modified | **none** |
| Alternative arrangements composed | **none** |
| Revisions promoted to acceptance | **none** |

**The specifications are PROPOSED, not approved.** Each was derived by the
engineering agent from the arrangement's own header comments and says so in its
`notes` — and, since HMP-5.5-R1, in a `status` field the toolkit reads. A
declaration the composer has not confirmed must not be presented as the
composer's intention, and prose in a `notes` array is something no interface
can act on: every analysis of these three arrangements now states "PROPOSED,
awaiting confirmation" beside its verdict, and the analyzer distinguishes
proposed intentions from approved ones and from a specification that says
neither. §A.2 forbids silently converting prose into mandatory rules, so every
declared field restates something a header states explicitly; anything the
headers express only in prose was left undeclared rather than guessed at. In
particular the bar-by-bar chord charts the headers contain were **not**
transcribed into `chord_chart`, because the analyzer would then be checking a
transcription made by engineering rather than a chart written by the composer.

---

## 2. Verdicts

| Arrangement | Verdict | Errors | Intent violations | Warnings |
|---|---|--:|--:|--:|
| `mus-001-01` Period I | NO PROBLEMS DETECTED, REFINEMENTS NOTED | 0 | 0 | 0 |
| `mus-001-02` Period II | NO PROBLEMS DETECTED, REFINEMENTS NOTED | 0 | 0 | 0 |
| `mus-001-03` Period III | NO PROBLEMS DETECTED, REFINEMENTS NOTED | 0 | 0 | 0 |
| `mus-001-01-intro` candidate | NO PROBLEMS DETECTED, REFINEMENTS NOTED | 0 | 0 | 0 |

**This is not praise.** It means the analyzer found nothing it can state as an
objective inconsistency or a contradiction of the declared intent. Whether the
music achieves what the Executive wants is a different question, and not one
this tool is competent to answer.

---

## 3. Structure and timing

| | Period I | Period II | Period III |
|---|--:|--:|--:|
| Bars | 32 | 28 | 16 |
| Declared key | C major | C major | C minor |
| Declared tempo | 100 | 82 | 56 |
| Realised tempo | 100.16 | 81.95 | 56.34 |
| Loop point | bar 1 | bar 1 | bar 1 |
| Channels used | 4 | 4 | **3** |

Every figure agrees with the assignment's own §L.1 table. The realised tempos
differ from the declared ones by less than the frame grid alone can account for
at each tempo — 1.41 BPM at 100, 0.94 at 82, 0.44 at 56 — so the difference is
quantisation working as designed and not drift.

Channel alignment: each arrangement declares its loop point **once** and the
other channels inherit it, which is what the canonical semantics already share.
Period I's noise covers 28 of 32 bars, which its header documents as deliberate
— it rests through the four transition bars. Period III declares no noise
channel, and because the specification declares it `unused`, its silence is
recorded as NOT APPLICABLE rather than left as an open question.

---

## 4. The motif across the three periods

The theme's identity is its **scale degrees 3-2-1-6**, not its interval
sequence. That distinction is the whole finding of this section: Periods I and
II state it as E5 D5 C5 A4, intervals (−2, −2, −3); Period III states it as
D♯5 D5 C5 G♯4, intervals (−1, −2, −4). The intervals do not survive the journey
and the degrees do.

| Arrangement | Statements | Where | Transformation |
|---|--:|---|---|
| Period I | 6 | bars 1, 5, 9, 13, 23, 25 | exact repetition, all high confidence |
| Period II | 4 | bars 1, 5, 9, 25 | exact repetition, all high confidence |
| Period III | 3 | bars 1, 5, 13 | **rhythmic augmentation**, **modal alteration**, then a **statement interrupted by rests** |

**Each of these agrees with the arrangement's own documentation.** Period I's
header states the motif is "stated at bars 1, 5, 9, 13, 23 and 25". Period II's
states bars 1, 5, 9, 25 "and its CONTOUR returns at 7 and 23" — and the
analyzer reports exactly those four and declines bars 7 and 23, independently
reproducing the composer's distinction between a statement and a contour return.
Period III's documents augmentation at bars 1–4 and the motif at its own rhythm
from bar 5, which is what the two transformations say.

**Bars 13–14, found at medium confidence (HMP-5.5-R1).** Period III's header
documents a fragmentation of the motif across silence: "Bars 13-14 split the
four-note motif in half and put a bar of nothing inside it: Eb5 D5, silence,
then C5 Ab4." The original analyzer treated a motif as one continuous gesture
and declined it, which this document recorded as a limitation. It is now found,
under a bound the specification declares: `max_rest_beats: 4.0` — one bar in
4/4, which is exactly the hole the header describes and no larger. Every one of
the motif's four degrees is present in order; only the silence between them is
new. It is reported at **medium** confidence and under its own finding code,
`MOTIF-MATCH-002`, because a statement with a bar of silence inside it is a
weaker claim than a contiguous one and must not be shown as the same thing.

**The bound is what makes that honest.** With the default one-beat bound the
same passage yields nothing (control MA-33); without the declaration it yields
nothing at any bound (MA-32); and with every relaxation declared and a four-beat
bound, the unrelated descending figure of control MA-21 still yields nothing
(MA-37). Periods I and II declare no relaxation and their results are unchanged:
six statements and four, exactly as before.

---

## 5. Harmony and the Royal Road

| Arrangement | Occurrence | Bars | Classification |
|---|---|--:|---|
| Period I | Royal Road | 17–20 | **variant**, 1 of 4 chords extended |
| Period II | Royal Road retrograde | 17–20 | **interrupted** |
| Period III | Royal Road | 5–8 | **variant** |
| Candidate | Royal Road | 21–24 | variant, 1 of 4 chords extended |

Period I's header records "17 F 18 G 19 Em 20 Am ← ROYAL ROAD IV-V-iii-vi" and
the analyzer finds the progression there, on exactly those degrees. It is
classified a **variant** rather than an exact statement because the music spells
`Fmaj7` at bar 17 where the chart names `F` — the counter-voice sustains the
seventh — and §H.1 requires an exact match and a variant be distinguishable. The
count travels with the classification: **one of four** chords carries a quality
its degree does not name, where control MA-23 injects four of four. A variant
with one extended chord and a variant with every chord substituted are not the
same observation, and the figure is what separates them.

An earlier draft of this document called it exact. That was wrong: the analyzer
had no quality comparison at the time, so a seventh over the correct triad read
as a plain triad. Control MA-23 found the gap.

Period III states the same degrees in C minor as Fm7, G, E♭maj7 (spelled D♯maj7), A♭ (spelled G♯) — the same
functional progression with minor-mode qualities — and that is reported as a
**variant** rather than folded in with the exact statements, because §H.1
requires the two be distinguished.

Period II's header puts the **retrograde** (vi-iii-IV-V) at bars 17–20. Bars 18,
19 and 20 read as iii, IV and V exactly; **bar 17 cannot be spelled from the
sounding pitches**. It is therefore reported as an *interrupted* statement at low
confidence with bar 17 named, rather than as an occurrence or as an absence. The
progression is very probably there in full and the analyzer cannot confirm it.

The candidate's Royal Road sits at bars 21–24 rather than 17–20, which is the
four-bar introduction displacing everything after it. That the shift is exactly
four bars is a useful consistency check on the whole chain.

**Chord readings are inferences, and the denominator is now on every report.**
28 of Period I's 32 harmonic units, 18 of Period II's 28, and 10 of Period
III's 16 produced a chord reading — 87.5%, 64.3% and 62.5% — and the rest are
textures too thin to spell, reported as such rather than guessed. Since
HMP-5.5-R1 those figures appear on the analysis itself, in the interface, in
the `.txt` report and under `nmt analyze`, with the unclassified count beside
them: a verdict of "no problems detected" over 62.5% of the harmony is a much
weaker statement than the same words over all of it, and a reader could not
previously tell the two apart. One correction worth
recording: Period I's opening bar initially read as `Am7`, and C-E-G-A spells
both `C6` and `Am7` identically. The arrangement's header calls degree 6 there
"a gentle added sixth" over the tonic and the triangle plays C, so it is `C6`.
The reader now offers sixth chords and lets the bass decide.

---

## 6. Register, voices and arrangement

| | Period I | Period II | Period III |
|---|---|---|---|
| Melody range | G4–A5 (14 st) | G4–A5 (14 st) | G4–G5 (12 st) |
| Counter-voice | D4–C5 (10 st) | C4–E5 (16 st) | B3–G♯4 (9 st) |
| Bass | E2–E3 (12 st) | D2–E3 (14 st) | D♯2–C3 (9 st) |
| Notes per bar, melody | 3.38 | 3.71 | 2.00 |
| Notes per bar, bass | 3.69 | 2.04 | 0.88 |
| Noise rest fraction | 0.78 | 0.82 | — |
| Coincident attacks | 22 | 19 | **0** |

No voice-leading, register, accompaniment-consistency or hardware finding was
raised against any of the three. Every pitch sits where the NES timer can place
it within a quarter of a semitone, and no accompaniment figure diverges from the
behaviour its relatives establish.

The measurements separate the three arrangements clearly: the bass moves 3.69
times a bar in Period I and 0.88 times in Period III, whose triangle's median
note is a whole bar. Period III has no coincident attacks at all.

**No emotional conclusion is drawn from any of this.** §H.3 forbids it. The
figures are consistent with the declared narrative directions — establishment,
prosperity, ruin — and consistency is not realisation. Whether Period III is
mournful is for the Executive to say.

---

## 7. The introduction restoration candidate

Analysed as a separate asset, `mus-001-01-intro`, alongside the approved
arrangement rather than in place of it.

| | Approved | Candidate |
|---|--:|--:|
| Loop point | bar 1 | **bar 5** |
| Transitions into the body | 1 | **2** |
| Royal Road | bars 17–20 | bars 21–24 |
| Motif statements | 6 | 6 |
| Verdict | no problems detected | no problems detected |

The candidate is the only composition in the repertoire with a non-zero loop
point, which makes it the only one with **two** transitions into its body: bar 4
to bar 5 once on the way in, and bar 32 to bar 5 on every pass thereafter. Both
are analysed independently and neither raises a finding.

Engineering offers no view on which arrangement is better. The approved
arrangement's own header argues that the material "reads better" at the end
because it prepares the opening statement instead of delaying it, and that
judgement is the composer's.

---

## 8. What this analysis could not do

1. **A relaxation not declared is not searched for.** Fragmentation,
   ornamentation and statements interrupted by rests are recognised since
   HMP-5.5-R1, but only when a motif names the transformation and only inside
   the numeric bound it declares. Period III's bars 13–14 are now found because
   its specification declares them; a statement whose silence, insertions or
   extent fall outside a declared bound is still not found, and the
   `MOTIF-ABSENT-001` finding names that as a reason.
2. **Thin textures do not spell chords.** Between 13% and 38% of the harmonic
   units in these arrangements produced no chord reading, which every report
   now states with its denominator. A progression can hide
   in those gaps, which is why Period II's retrograde is reported as interrupted
   rather than absent.
3. **Chromatic statements of the theme are not claimed.** Where a candidate
   contains a note outside the key its degrees cannot be read, and the analyzer
   declines rather than guessing from intervals alone.
4. **No chord chart was checked**, because none was declared; the headers'
   prose charts were deliberately not transcribed.
5. **Audio-derived balance figures were not taken for this document.** They are
   available from `nmt.arrangement.audio_metrics` and carry the HMP-AUDIO-002
   qualification warning where a channel renders silent.
6. **Nothing here is a judgement of quality.** The analyzer measures conformance
   to declared intention. It has no opinion about music.

---

## 9. Reproducing this

```
nmt analyze music/mus001_01_periodI.nmt
nmt analyze-series music/mus001_01_periodI.nmt \
                   music/mus001_02_periodII.nmt \
                   music/mus001_03_periodIII.nmt \
                   music/mus001_01_periodI_intro_candidate.nmt \
                   --json-out build/analysis/mus001b_series.json
make analyze-repertoire
```

Machine-readable reports: `build/analysis/`. Each composition gets a `.json` and
a `.txt`; the series comparison is in `mus001b_series.json`.
