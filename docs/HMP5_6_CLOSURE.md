# HMP-5.6 — consolidated engineering results

Revision comparison: holding several candidate arrangements of one composition,
aligning them musically, localizing what differs, auditioning it in context, and
sending the whole thing to the Executive as one file.

**Baseline** `5d621aa`, tag `hmp5.5-complete`. **Branch**
`hmp5.6-revision-comparison`.

---

## 1. The measurement this milestone exists for

The approved Period I arrangement and its restoration candidate differ by a
four-bar introduction and nothing else of consequence. Compared frame by frame,
which is what HMP-4's equivalence work does and does correctly:

```
DIVERGENT — 338 material, 0 tolerated, 2 cosmetic difference(s)
            over 573 compared event(s)
```

Aligned by musical position:

```
musical position +4 bar(s), high confidence
28 of 28 paired bars identical; 4 only in A, 4 only in B
10 musical differences, 9 of them structural
```

Both reports are true. The Compare tab shows both, because they answer
different questions: the first is what proves a FamiStudio round trip preserved
the music, and the second is what an Executive uses to choose between
arrangements.

---

## 2. What was built

| Work package | Delivered |
|---|---|
| **A** multiple revisions | `nmt/revisions.py` — `Revision`, `RevisionGroup`, three separate identities per candidate, positional labels |
| **B** synchronized A/B playback | one `AudioContext`, two decoded buffers, two gains; switching measured at **0.0–0.1 ms** |
| **C** musical alignment | five modes, claim thresholds, evidence, refusal |
| **D** harmonic bar grid | one cell per bar with the chord's **authority** |
| **E** difference detection | bar, beat, channel, note names, and the **source edit** behind each |
| **F** focused audition | nine ranges including the real **loop seam**; channel isolation applied to both |
| **G** revision metadata | `.nmtreview.json`, freshness, three-bucket reconciliation, the Executive review record |
| **H** blind listening | neutral labels assigned at random, nothing identifying rendered |
| **I** portable packages | one self-contained HTML file, three profiles, verified from `file://` |

Plus `nmt compare-revisions` and `nmt review` on the command line, and
`make review-package`, `make review-controls`, `make qualify-review`.

---

## 3. Measured against the §B.4 targets

Chrome 151 and Firefox 153 ESR, headless, isolated profiles.

| Operation | Target | Measured |
|---|---|---|
| Switching between prepared revisions | < 50 ms | **0.0–0.1 ms** |
| Starting a prepared comparison | < 250 ms | **0 ms** |
| Timeline position accuracy | within one NES frame | **0.000 frames** against the audio clock; 0.57 against wall time |
| Switch at the next beat | on the boundary | **0.00000 s off** |
| Switch at the next measure | on the boundary | **0.00000 s off** |
| Continuous comparison playback | 30 minutes without drift or leakage | **31 minutes, 310 switches** |

Preparing a pair costs **2.6–3.9 s** for two 153-second renders: the one-time
decode, reported in the interface rather than hidden.

**On the endurance run, precisely.** Over 31 minutes the audio clock and the
system clock separated by 0.158 s — **85 parts per million of audio device
skew**, which every media application on the machine shares. It is not drift
between the revisions: A and B start on the same context clock, and the direct
measurement of that is 0.000000 s. The JS heap *shrank* by 38 kB; resident
memory rose 33 MB with a 40 MB spread over a 1.3 GB process, reported as
measured with no claim of zero growth.

---

## 4. Qualification

| Measure | HMP-5.5 | HMP-5.6 |
|---|--:|--:|
| Regression tests | 615 | **667** |
| Skips | 0 | **0** |
| Musical analysis controls | 40 of 40 | **40 of 40** |
| Comparison controls (host) | — | **25 of 25** |
| Browser controls | 20 × 2 engines | **40 × 2 engines** |
| Studio controls | 10 of 10 | **10 of 10** |
| Clean serial gate | exit 0 | **QUALIFICATION COMPLETE** |

The twenty HMP-5.5 browser controls stay first and intact; the twenty added
here are BR-21 to BR-40. Every mandatory comparison control RC-01 … RC-30
either runs in `tools/verify_revisions.py` or is named there against the
browser control that establishes it — a test in the protected suite checks that
none has been quietly dropped.

### The controls that keep the rest honest

| | |
|---|---|
| **RC-07** | a renamed pattern, rewritten comments and a phrase written out instead of called → **0 audible differences** |
| **RC-11** | unrelated compositions → alignment **refused** at 0% agreement, with a manual anchor still offered |
| **RC-22** | a described change that is **not in the music** is reported as undetected, not accepted |
| **RC-25** | each candidate's embedded audio is **byte-identical to a fresh render of its own source** |
| **RC-27** | hostile metadata: every `</` escaped, `innerHTML` assigned **zero** times |
| **BR-38** | a note containing `</script><img onerror=…>` renders as **text**: 0 images, 0 svgs, 0 handlers |

---

## 5. Resource consumption

| NES resource | Added |
|---|--:|
| PRG ROM | **0 bytes** |
| CHR ROM | **0 bytes** |
| Internal RAM | **0 bytes** |
| Zero page | **0 bytes** |
| Runtime CPU | **0 cycles** |
| Mapper resources | **none** |

RC-29 establishes it the only way that means anything: both candidates emit
**byte-identical compiled data** after a full comparison.

Host side, a comparison of two 32-bar arrangements takes about 1.5 s including
two analyses; a portable package of three candidates takes 8 s and is 8.66 MB.

---

## 6. The Watermill case study

`docs/MUS001_REVISION_COMPARISON.md`. Three candidates; **Consolidated C has
not been delivered** and is named as missing rather than composed.

Scenario 2 found every location §4.2 named — bars 3, 8, 16, 23 and 32 — from
the sources, with no location hardcoded, plus four findings that were not on
the list. Checked note by note against the Executive's recorded direction,
**seven of its eight elements are realised in Restoration B**; the exception is
bars 8 and 16, where Restoration **A** plays the selected `C5 → B4 → A4` and
Restoration B plays `C5 → G4 → A4`. Both bars come from one edit, so it is one
decision, and which note is wanted is the Executive's call.

---

## 7. Retained limitations

1. **Alignment searches ±8 bars.** A larger displacement needs a manual anchor.
2. **One shift for the whole piece.** Two passages displaced by different
   amounts cannot both be aligned automatically.
3. **A bar matches exactly or not at all** for the purpose of choosing a
   shift, which makes the choice conservative.
4. **Section-relative alignment needs a declared form on both sides.**
5. **A note cannot prove an implementation.** The reconciliation says where
   the composer's explanation and the music agree and where they do not; which
   one is wrong is a person's call.
6. **Reconciliation matches by bar and channel**, so a described change whose
   bar is a bar out reads as undetected.
7. **Isolated channel renders do not sum to the mix** — the NES mixer is
   non-linear. The full mixes are the reference playback.
8. **A package is a snapshot.** Its audio was rendered when it was built and
   cannot be refreshed from inside it.
9. **MP3 is lossy.** `standard` and `detailed` trade 12:1 of size for it;
   `archival` is the lossless option, and without ffmpeg the package is built
   with WAV and says so.
10. **Blind mode is not adversarial secrecy** (§H.3): the payload is in the
    page, and the point is that the interface does not tell you.
11. **The reference interaction design was never supplied.**
    `watermill_village_period_1_ab_player.html` is not on this machine; the
    eight characteristics §1 lists were implemented from that list.
12. **HMP-AUDIO-002 remains open** and is disclosed inside every package.
13. **Consolidated C is absent**, so Scenario 3 could not be performed.

---

## 8. What was not done, and is not authorised

No automatic consolidation of candidates. No automatic artistic acceptance. No
modification of any approved soundtrack asset. No change to the compiler, the
runtime, the engine, the instrument semantics or the production CPU limits. No
browser synthesizer. No cloud deployment, accounts, online storage, paid
dependencies or remote publication. No new musical composition — and
Consolidated C was not written to fill its own absence.

**Preservation.** No `.nmt` source, instrument library or reference render was
modified. Restoration B remains byte-identical to the file the Music
Composition Agent delivered (`2e51329ac1f3ceef…`), **untracked and
unpromoted**, and is used read-only as a comparison fixture.
