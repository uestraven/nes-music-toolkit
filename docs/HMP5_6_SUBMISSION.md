# HMP-5.6 — consolidated submission

The fifteen items §13 asks for. Baseline `5d621aa` / `hmp5.5-complete`; branch
`hmp5.6-revision-comparison`; **main not advanced, no tag, nothing published**.

---

## 1. Implementation and architecture summary

Nine work packages, three new modules, two new command-line entry points and
one new file format.

| | |
|---|---|
| `nmt/revisions.py` | revisions, groups, identities, five alignment modes, musical differences, harmonic grids, audition ranges |
| `nmt/review.py` | `.nmtreview.json` composer notes, freshness, reconciliation, the Executive review record |
| `nmt/package.py` | portable self-contained HTML review packages, three profiles |
| `nmt/studio.py` | the Compare tab: revision selection, one-clock A/B transport, grid, differences, audition, notes, blind mode, review record |
| `nmt/cli.py` | `nmt compare-revisions`, `nmt review` |
| `tools/verify_revisions.py` | twenty-five host-side comparison controls |
| `tools/browser_controls.py` | twenty new browser controls, BR-21 … BR-40 |

**The architecture in one line each.** Alignment chooses a bar shift by
matching bar content and claims it only above a stated threshold. Differences
are musical — bar, beat, channel, note names — and carry the source edit behind
them. Playback decodes both candidates once and plays them on **one clock** with
one muted, so switching is a gain change and drift is impossible by
construction. An audition is a **region of a render that began at frame zero**,
never a render started at the chosen bar. A package is that same data and audio
embedded in one HTML file with no external reference of any kind.

Full detail: `docs/REVISION_COMPARISON_ARCHITECTURE.md`,
`docs/MUSICAL_ALIGNMENT.md`, `docs/REVISION_METADATA.md`,
`docs/PORTABLE_REVIEW_PACKAGES.md`.

---

## 2. Accepted baseline and submitted revision identities

| | |
|---|---|
| Accepted baseline | `5d621aa`, tag `hmp5.5-complete`, verified as an ancestor |
| Branch | `hmp5.6-revision-comparison` |
| Commits | `8d2dd55` WP A/C/E · `3e480a7` WP B/D · `036256a` controls · `bb868d8` endurance evidence · `d2e1d50` WP F/G · `ee82115` WP H/I · `b8c90a2` CLI and case study · `59481fb` suite, guide, closure and submission · `b6770b9` the gate and its evidence |

### The comparison group

| Candidate | Source | Asset | Source SHA-256 |
|---|---|---|---|
| Original | `music/mus001_01_periodI.nmt` | `mus-001-01` | `029a87b9b78b56fe…` |
| Restoration A | `music/mus001_01_periodI_intro_candidate.nmt` | `mus-001-01-intro` | `44afbe7c28e8042c…` |
| Restoration B | `music/the_watermill_village_period_1_intro_fixed.nmt` | `mus-001-01-intro-fixed` | `2e51329ac1f3ceef…` |
| Consolidated C | **not delivered** | — | — |

Restoration B is the Music Composition Agent's, used **read-only**, and remains
untracked and unpromoted.

---

## 3. Updated NMT Studio distribution

Rebuilt for macOS, Linux and Windows; identities in
`docs/evidence/hmp56/distribution.json`.

---

## 4. Source and dependency preservation manifests

`docs/evidence/hmp56/CLOSURE_PRESERVATION.json` carries the SHA-256 of every
report, every evidence file, the three distribution manifests and the approved
sources.

**No `.nmt`, instrument library or reference render was modified by any part of
this milestone.** RC-30 establishes it by digest after a full comparison, and a
suite test asserts that `nmt/revisions.py` contains no write call at all.

---

## 5. Automated comparison results

| Pair | Frame-level | Musical |
|---|---|---|
| Original → Restoration A | `DIVERGENT`, **338 material** over 573 events | `+4 bars, high`, **28 of 28 paired bars identical, 9 audible** |
| Original → Restoration B | `DIVERGENT`, **335 material** over 575 events | `+4 bars, medium`, 24 of 28 identical, **18 audible** |
| Restoration A → Restoration B | `DIVERGENT`, **8 material** over 640 events | `+0 bars, high`, 27 of 32 identical, **11 audible** |

Reports: `docs/evidence/hmp56/scenario1.txt`, `scenario1b.txt`,
`scenario2.txt`, with their JSON.

---

## 6. Musical alignment evidence

```
28 of 32 bar(s) of A match exactly at a shift of +4
the next best shift is +0, explaining 6 bar(s)
a bar matches when every pitched voice carries the same notes at the same
  offsets within the bar for the same durations
a shift of +4 bar(s) is what an inserted or removed passage of that length
  looks like; the bars it leaves unpaired are listed rather than called
  rewritten
```

An 88% reading against a 19% runner-up — a 69-point margin, claimed at `high`.
Unrelated compositions are **refused**: 0% agreement, reported as
`inconclusive`, with a manual anchor still offered and the refusal stated in
terms (`THAT IS NOT ENOUGH…`).

---

## 7. Synchronization and switching measurements

| Operation | Target | Measured |
|---|---|---|
| Switching between prepared revisions | < 50 ms | **0.0–0.1 ms** |
| Starting a prepared comparison | < 250 ms | **0 ms** |
| Position accuracy | within one NES frame | **0.000 frames** vs the audio clock; 0.57 vs wall time |
| Switch at the next beat / measure | on the boundary | **0.00000 s off** |
| 30-minute continuous playback | no drift or leakage | **31 min, 310 switches**, never stopped, two live sources throughout |
| Preparing a pair | — | 2.6 s Chrome, 3.9 s Firefox, two 153-second renders |

The 0.158 s separation between the audio clock and the system clock over 31
minutes is **85 ppm of audio device skew**, not drift between the revisions:
they start on the same context clock, measured at 0.000000 s apart. The JS heap
shrank by 38 kB; resident memory rose 33 MB with a 40 MB spread over a 1.3 GB
process, reported as measured.

---

## 8. Browser qualification reports

**Forty controls, both engines.** Chrome 151 and Firefox 153 ESR, headless,
throwaway profiles, every verdict read from the DOM or the transport's own
state after a real input event.

| Set | Covers |
|---|---|
| BR-01 … BR-20 | HMP-5.5's interface, playback, cursor and export — **unchanged and intact** |
| BR-21 … BR-30 | the comparison: loading, advancing, switching, rapid switching, pause/resume, the cursor, bar audition, termination, beat and measure boundaries, repeated loads |
| BR-31 … BR-34 | focused audition A-then-B, the loop seam, channel selection applied to both, notes shown apart from findings |
| BR-35 … BR-36 | blind mode conceals everything rendered; a preference is recorded then revealed |
| BR-37 … BR-40 | the portable package offline from `file://`, hostile metadata as text, relocation, blind mode inside the package |

Logs: `docs/evidence/hmp56/browser_*.log`, with the full JSON in
`build/gen/browser_controls.json`.

---

## 9. Regression and negative-control results

**One clean serial qualification gate**, from an empty tree, every step under
the build lock: **QUALIFICATION COMPLETE**. Log:
`docs/evidence/hmp56/qualify_gate.log`.

| | |
|---|---|
| Regression suite | **667 tests, OK, zero skips** (615 before; `tests/test_hmp56.py` adds 52) |
| Musical analysis controls | **40 of 40 discriminating** |
| Comparison controls | **25 of 25 discriminating** (13 detection, 12 acceptance) |
| Browser controls | **40 of 40 verified in each of two engines** |
| Studio controls | **10 of 10 discriminating** |
| Interop controls | **13 of 13 discriminating** |
| Compositions | **26 of 26 AUDIBLE**, musical activity **VERIFIED** |
| CPU | six demonstrations **ACCEPTED** and PERIODIC; `bench6_stress` **REJECTED** at 4,216 against a 3,500 budget, as designed |

Every mandatory control RC-01 … RC-30 either runs host-side or is named in the
tool against the browser control that establishes it; a suite test checks that
none has gone missing.

### A path collision the gate found

`tools/make_review.py` has owned `build/review/` since HMP-2 and rebuilds it
from scratch, so the gate's own later step **deleted the portable package an
earlier step had just produced**. Packages now live in
`build/review-packages/`. Every targeted run of `make review-package` had
passed, because nothing else was running; only the full serial gate put the two
steps in one tree in the right order.

### Three regressions this work introduced, found by the suite and fixed

1. **A shadowed function.** The new musical comparison was named
   `compare_revisions`, the same as the HMP-4 canonical-representation
   comparison, silently replacing the older answer. Renamed to
   `revision_comparison`; a test now asserts both exist and return different
   shapes.
2. **An over-broad assertion.** HMP-5.5-R1 asserted that `data-bar=` was gone
   from the page; the harmonic grid uses it on its own cells. The assertion
   now names the dead handler it actually meant.
3. **A whole-list assertion.** HMP-5.5-R2 asserted the browser-control list
   ended at BR-20. It now asserts a prefix, as the analysis controls already
   did.

### Two defects in the package builder, found by its own controls

The package embedded the absolute path of the notes file (RC-26), and RC-27's
first form checked for the hostile text's *presence* — which is correct, it is
data — rather than whether it could become an element.

---

## 10. Memory and performance measurements

| | |
|---|---|
| Comparison of two 32-bar candidates | ~1.5 s, including two analyses |
| Portable package, three candidates, two passes | 8 s, **8.66 MB** |
| Audio: one 153-second mix | **27.05 MB WAV / 2.23 MB MP3** — about 12:1 |
| Browser, 31 minutes of comparison playback | heap −38 kB, resident +33 MB (40 MB spread) |
| Rendered-audio cache | bounded at 64 MB; a repeat range request fell from **0.504 s to 0.001 s** |

---

## 11. Portable HTML comparison packages

**`handoff/MUS001-01_Watermill_Period_I_review.html` — 8.66 MB, three
candidates, standard profile, two passes.** This is the file for Executive
use; `make review-package` rebuilds it into
`build/review-packages/watermill_period1_review.html`.

Verified from a `file://` path in both engines: **zero external requests**, 64
grid cells rendered, playback advances, switching flips the gains, a relocated
copy still plays, navigating away leaves nothing running, and a composer note
containing `</script><img onerror=…>` renders as text — 0 images, 0 svgs, 0
event handlers, no global set.

---

## 12. Watermill Village comparison report

`docs/MUS001_REVISION_COMPARISON.md`. Scenario 1 and Scenario 2 performed in
full; Scenario 3 not performed because Consolidated C has not been delivered,
and no arrangement was composed to fill the gap.

Scenario 2 found every location §4.2 named, from the sources, with no location
hardcoded — and four findings that were not on the list. Against the Executive's
recorded direction, **seven of eight elements are realised in Restoration B**;
the exception is bars 8 and 16, where Restoration **A** plays the selected
`C5 → B4 → A4` and Restoration B plays `C5 → G4 → A4`. One edit, one decision,
and the choice is the Executive's.

---

## 13. Human-readable application guide

`docs/NMT_STUDIO_USER_GUIDE.md`, extended with the whole comparison workflow:
revision selection, alignment modes, the transport and its keyboard, the
harmonic grid and its authorities, the difference table, focused audition
including the loop seam, channel comparison, composer notes, blind listening,
the review record, and portable packages.

---

## 14. Known limitations

Thirteen, listed in `docs/HMP5_6_CLOSURE.md` §7. The ones that bear on a
decision:

1. **Alignment searches ±8 bars** and applies **one shift to the whole piece**;
   anything else needs a manual anchor.
2. **A composer's note cannot prove an implementation** — the reconciliation
   reports agreement and disagreement and leaves the judgement to a person.
3. **Isolated channel renders do not sum to the mix.** The full mixes are the
   reference playback.
4. **A package is a snapshot** and cannot refresh its own audio.
5. **MP3 is lossy**; `archival` is the lossless profile.
6. **Blind mode is not adversarial secrecy** (§H.3).
7. **The reference interaction design was never supplied** —
   `watermill_village_period_1_ab_player.html` is not on this machine, and the
   eight characteristics §1 enumerates were implemented from that list.
8. **HMP-AUDIO-002 remains open** and is disclosed inside every package.
9. **Consolidated C is absent.**

---

## 15. Final engineering recommendation

**Accept the comparison system; decide the music separately.**

Four things belong on the record.

**The first is what the measurement actually changed.** Three hundred and
thirty-eight material differences became nine, and the nine are true in a way
the three hundred and thirty-eight were not: an introduction was added, the loop
target moved, and the body is the same music. That is the whole value of this
milestone, and it is why the frame-level comparison was kept rather than
replaced — it answers a different question correctly, and the Compare tab shows
both.

**The second is about this engineering's own reliability.** Three regressions
were introduced by this work and caught by the protected suite, and the worst
of them — a function silently shadowing an older one of the same name — would
have degraded the HMP-4 equivalence answer without any visible symptom. Two
further defects in the package builder were caught by its own controls. The
pattern across HMP-5.5, R1, R2 and now 5.6 is consistent: in this project, a
check written and then run against known-good material finds things that
reasoning about the code does not.

**The third is the one finding the Executive should act on.** Bars 8 and 16 of
Restoration B play `C5 → G4 → A4` where the recorded selection is
`C5 → B4 → A4`, and Restoration **A** already plays the selected shape. The
direction is the opposite of what the filenames suggest. It is one edit in one
pattern, heard in two bars. Engineering has no view on which note is better;
what it can say is that a consolidated arrangement built on Restoration B would
carry that departure unless it is addressed.

**The fourth is a request.** Consolidated C has not arrived, and the
comparison system was built to check exactly the eight-element direction §4.3
records. When it is delivered, `nmt compare-revisions` and `make
review-package` will report against both restorations in about ten seconds.

Nothing here is artistic approval. The analyzer reports what differs; the
music is the Executive's to choose.
