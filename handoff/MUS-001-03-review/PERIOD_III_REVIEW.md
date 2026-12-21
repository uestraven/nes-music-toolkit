# MUS-001-03 — The Watermill Village, Period III

## Submitted for Executive artistic review

Nothing in this package is approved soundtrack canon. Period III is an
artistic candidate. No alternative arrangement has been composed, no approved
arrangement has been touched, and no approval metadata has been changed —
§D defers the metadata pass until all three arrangements have final artistic
decisions.

---

## 1. Identity of what is being reviewed

| Item | Value |
|---|---|
| Asset | `mus-001-03` |
| Title | `The Watermill Village -- Period III` |
| Source | `music/mus001_03_periodIII.nmt` |
| Source SHA-256 | `c6b1bc00d7e61c4df1576daeb49a384ee24aa484134f2674024b99e6c8ac6b50` |
| Compiled measurement key | `445d5167a4a35bff98ac8a944e388137d97481d76af313239271f52c3ab754af` |
| Toolchain | HEAD `89e1442`, verified a descendant of tag `hmp5-r2.1-complete` (§E) |

Every render and every measurement in this package was taken from that one
compiled artifact; the measurement key appears in each `render_*.json` and in
`cpu_qualification.json`, so they can be checked against each other.

## 2. The arrangement at a glance

- **16 bars**, 4/4, **C minor**, **56 BPM**, **68.1544 s** per pass.
- **Loops to bar 1.** There is no introduction: the loop is the whole piece.
- Three sounding channels: `pulse1` (lead), `pulse2` (pad / counter-melody),
  `triangle` (bass). **The noise channel is absent** — declared nowhere in the
  file. Against Period II's beat-three heartbeat, that silence is the
  arrangement's plainest statement.
- 606 bytes of music data.

## 3. Audition renders

| File | What it is | Duration |
|---|---|---|
| `mus001_03_periodIII_full_mix.wav` | full mix, lossless | 68.15 s |
| `mus001_03_periodIII_full_mix.mp3` | full mix | 68.15 s |
| `mus001_03_periodIII_two_pass_loop.mp3` | two passes, for the loop seam | 136.31 s |
| `mus001_03_periodIII_pulse1.mp3` | lead alone | 68.15 s |
| `mus001_03_periodIII_pulse2.mp3` | pad / counter-melody alone | 68.15 s |
| `mus001_03_periodIII_triangle.mp3` | bass alone | 68.15 s |

All six are `EMULATOR-RENDERED` from the NSF, provenance recorded in the
matching `render_*.json`. The isolated channels are produced by **muting the
other channels in the emulator, not by recompiling**, so what you hear in
isolation is the same data that plays in the mix. There is no isolated noise
render because there is no noise part; the loop seam to audition is at bar 16
into bar 1, which the two-pass file crosses at 68.15 s.

## 4. Musical structure

| Section | Bars | What happens |
|---|---|---|
| A | 1–4 | the motif and its answer **at double length**, one note per half-bar. Resolution denied at bar 4. |
| A' | 5–8 | the motif **at its own rhythm**. The answer breaks off in bar 6 where Period II climbed. |
| B | 9–12 | the lead thins to single held notes; the inner voice becomes the foreground — the only counter-melody in the piece. |
| A'' | 13–16 | the motif **fragmented across a bar of silence**, then a bar with no melody at all, the bare tonic, and a breath. |

Every channel rests through the last two beats of bar 16. That is a musical
breath before the loop, and it also means no envelope is mid-flight when
playback jumps back to bar 1.

**Inferred harmony** (from sounding pitches, weighted by duration — the
specification declares no machine-readable chord chart, so these are
inferences, not confirmations):

```
 1 (none)  2 Fm      3 (none)  4 (none)
 5 Fm7     6 G       7 D#maj7  8 G#
 9 (none) 10 (none) 11 Cmaj7  12 G7
13 Cm     14 G#     15 G      16 (none)
```

Bars 5–8 are read as **iv – V – III – VI in C minor, high confidence**: the
Royal Road's root motion F–G–E♭–C with every chord quality changed. The roots
still walk where the prosperous village's roots walked.

## 5. Motif analysis

The analyser finds the Watermill main motif three times in `pulse1`, each time
by scale degree, each time transformed:

| Bar | Transformation | Confidence | Evidence |
|---|---|---|---|
| 1 | **rhythmic augmentation** | high | degrees `[3,2,1,6]`, durations the motif's own **scaled by ×2**, so the proportions are preserved; runs bar 1 beat 1 → bar 2 beat 3 |
| 5 | **modal alteration** | high | degrees `[3,2,1,6]`, rhythm identity 1.0; "every scale degree is the motif's own and only the mode differs, which is a reinterpretation of the theme rather than a resemblance to it" |
| 13 | **statement interrupted by rests** | medium | all four degrees present in order, but broken by silence — largest gap 4 beats, the motif declares up to 4; a statement with silence inside it is a weaker claim and is **capped at medium** |

Interval similarity is 0.333 at all three sites. That number is low *because
the mode changed*: the analyser records that the intervals `[-1,-2,-4]` differ
from the motif's `[-2,-2,-3]`, "which is what changing mode does to the third,
sixth and seventh". Identity here rests on scale degree, not interval.

## 6. Relationship to Periods I and II

Verified note by note; the machine-checkable record is
`relationship_evidence.json`.

**The shared theme.** Period I bars 5–8 and Period II bars 1–4 are the
**same four bars of melody, literally identical** (check
`periodI-bars5-8-equal-periodII-bars1-4`: PASS). Period I states it after a
four-bar introduction; Period II opens on it.

**The approved parallel-minor transformation.** Period III bars 5–8 against
Period II bars 1–4, flattening only degrees 3 and 6 (E→E♭, A→A♭):

```
Period II   E5  D5  C5  A4      3   2   1   6     C major,  81.95 BPM
Period III  Eb5 D5  C5  Ab4     b3  2   1   b6    C minor,  56.34 BPM
```

Two notes move, each by one semitone; **the rhythm does not change**. Bars 5,
7 and 8 are the flattened Period II phrase *exactly* — same pitches, same
offsets, same durations. Bar 6 is the one deviation, and it is deliberate and
documented: Period II bar 2 climbs `B4 C5 D5 E5`, and Period III bar 6 plays
`B4 C5 D5` and stops. The answer breaks off where the prosperous village
climbed. See §8 for the wording issue this raises.

**The three tempos** descend with the narrative: 100.2 → 81.95 → 56.34 BPM.

**Why the revision-comparison tool reports INCONCLUSIVE.** Running
`nmt compare-revisions` across periods gives, as expected, no alignment:

- Period II → III: `inconclusive +0 bars, confidence none`, 0 of 28 bars match, 259 musical differences.
- Period I → III: `inconclusive +0 bars, confidence none`, 0 of 32 bars match, 334 of 335 differences audible.

That is the tool behaving correctly, not a defect. HMP-5.6 alignment asks
"is this the same bar of music, moved?" — and these are **three movements of
one piece, not three revisions of one arrangement**. A bar matches only when
every pitched voice carries the same notes at the same offsets for the same
durations, and the parallel-minor transformation changes two notes in every
statement of the theme. The relationship is motivic, and §5 and this section
are where it is demonstrated; the raw outputs are kept in
`relationship_II_III.json` and `relationship_I_III.json` for the record.

## 7. Current technical qualification

| Gate | Result | Detail |
|---|---|---|
| Musical analysis | **NO PROBLEMS DETECTED, REFINEMENTS NOTED** | advisory 11, pass 14, not-applicable 1. This is not artistic approval. |
| CPU budget | **ACCEPTED_OVER_PREFERRED**, `production_qualified: true` | worst frame **3194 cycles** with sound effects, inside the 3500 hard limit, above the 3000 preferred target; **306 cycles of margin**. Median 1537, p99 2025. |
| Playback coverage | periodic | pass 2 and pass 3 are cycle-identical over 4096 frames, so every frame of the looping section has been measured (16,387 calls). |
| Audibility (isolated render) | **AUDIBLE** | `tools/verify_audibility.py`, the reading that renders each channel on its own. |
| Audibility (register traffic) | **AUDIBLE**, no findings | pulse1 56/69 sounding blocks, pulse2 60/69, triangle 67/69; noise exempt — "the composition does not use this channel". |
| Musical activity | **VERIFIED** | whole of 4096 frames, 89 s traced; onsets PASS on pulse1 (31), pulse2 (22), triangle (13). |
| Initialisation | not judged against the per-frame limit | 2879 cycles, made inside boot in forced blank. |

All 11 advisories are the same check, `TRANSITION-DENSITY-001`, at bars 1, 5,
9 and 13 — the four section boundaries. The analyser's own words: "a texture
change is often the point of a section boundary, so this is reported for
inspection and not as a defect." In this arrangement the texture change *is*
the structure: the lead thins to one note a bar at section B and fragments at
A''. **Zero of the 16 findings are actionable.**

## 8. Known limitations and matters for your attention

**(a) The source header's "note-for-note" claim is imprecise.** The file says
"Bars 5-8 are the approved source note-for-note". Checked against the approved
candidate B (`mus001a_candB_p3.nmt`, sha `27eddc87…`): Period III bars 5, 7
and 8 are candidate B bars 1, 3 and 4 note for note; **bar 6 matches candidate
B's bar 6** — its own varied repeat, which also omits the beat-four climb —
rather than candidate B's bar 2. So every note in Period III bars 5–8 appears
in the approved source at the same position in one of its two statements of
the phrase, but the four bars are not a literal copy of bars 1–4. The music is
consistent with the header's prose two paragraphs later ("the answer breaks off
in bar 6 where Period II climbed"); it is the summary sentence that overstates.
**No musical change is proposed** — this is reported so the claim you are
reviewing is accurate.

**(b) The resolution at bar 8 reads as VI, not i.** The header's harmony table
says bar 8 is `Cm` and describes "iv-V-III-i granted" at bars 5–8. What sounds
at bar 8 is C3 in the bass, E♭4 in the pad and the melody's final A♭4 — an
A♭ major triad over a tonic bass. The analyser reads `G#` (VI), and reads the
span as iv–V–III–**VI**. The tonic bass is present; the fifth is absent and
the flat sixth — the motif's own last degree — is present instead. Musically
this may be exactly the intended half-light, but it is not the `i` the header
claims, and it is the artistic crux of the piece. **Worth your explicit
confirmation.**

**(c) Harmonic coverage is 62.5%.** 10 of 16 harmonic units got a chord
reading; 6 are unclassified (bars 1, 3, 4, 9, 10, 16), and bars 11, 13, 14 and
15 are low-or-medium confidence. This is a consequence of the arrangement, not
a fault in it: a texture of one held note per voice often does not state a
third, and a unit whose third is absent cannot have its quality determined
from the music. Coverage is a count over a named total, never a score.

**(d) Five checks did not run** and are named in `analysis.txt`: three
parallel-fifths/octaves checks (no specification forbids them), suspension
verification (none declared), and chord-chart comparison (no machine-readable
chart declared). A check that did not run is not a check that passed.

**(e) The declared intentions are PROPOSED, not approved.** Sections A, A', B
and A'' were offered for confirmation. A finding against one may mean the
music is wrong or that the proposal is; neither reading is assumed.

**(f) The three `#NOTE` comments are prose, not requirements.** They are
context for human review and are not interpreted as musical rules, so any
intention stated only in prose is unverified by this analysis.

**(g) CPU is above the preferred target.** 3194 of 3500 cycles in the worst
frame leaves 306 cycles of margin. It qualifies for production, but a future
arrangement layered on top of this one has less room than the 3000-cycle
target intends.

## 9. What has not been done

Per §C and §F: no alternative arrangement composed, no approved arrangement
replaced or modified, no engine modification, no production integration, no
approval-header change (§D, deferred), no duplicate compiler investigation
(§E — the silent-channel defect was closed under HMP-5-R2/R2.1 and this
toolchain is a verified descendant of that tag), and no work begun on MUS-002.

## 10. Files in this package

See `SHA256SUMS` for the manifest. `analysis.txt` and `analysis.json` are the
full musical analysis; `cpu_qualification.json`, `audibility.json` and
`activity.json` are the technical gates; `relationship_evidence.json`,
`relationship_II_III.json` and `relationship_I_III.json` are the relationship
record; `render_*.json` carry the audio provenance. `mus001_03_periodIII.nmt`
is the reviewed source itself, byte-identical to the copy in `music/`.

`relationship_evidence.json` is regenerated by
`PYTHONPATH=. python3 tools/mus001_relationship.py <out.json>`. Two of its five
checks report FINDING; both are the single bar-6 fact described in §6 and
§8(a), which is deliberate and documented, not an unexplained deviation.
