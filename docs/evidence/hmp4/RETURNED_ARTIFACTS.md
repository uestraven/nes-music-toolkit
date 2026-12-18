# Returned external qualification artifacts — assessment

Received in `handoff/return/`, five files, all 16-bit mono PCM at 44.1 kHz:

| File | Samples | Duration | SHA-256 (first 16) |
|---|--:|--:|---|
| `demo_village_unmodified.wav` | 939,253 | 21.298 s | `37136033557e29be` |
| `demo_village_edited.wav` | 939,253 | 21.298 s | `b517d3f9340b6025` |
| `demo_battle_unmodified.wav` | 563,551 | 12.779 s | `94e1cb321d74fcac` |
| `demo_battle_edited.wav` | 563,551 | 12.779 s | `d75d0682e0496095` |
| `customsong.wav` | 1,009,696 | 22.896 s | `98f66c9cc46f4d2d` |

Analysed by `tools/analyse_returned_audio.py`. Reports in
`build/gen/returned_*.json`.

## 1. The headline: these are not the requested artifacts

**The package asked for FamiStudio Text exports (`.txt`). What was returned is
rendered audio.** The central interoperability acceptance criterion
(HMP-4 §22) therefore **remains BLOCKED**, and none of the four
classification categories moves.

This is not a quibble about file extensions. Audio carries no instrument
definitions, no envelopes, no loop point, no release markers, no pattern
structure and no tempo metadata — so the questions the package was built to
answer cannot be answered from it:

| Requested | Returned | Qualified? |
|---|---|---|
| Step 4 — unmodified Text export, the round-trip baseline | audio | **No.** Nothing to compare at the data level |
| Step 5 — edited Text export | audio | **No.** We can hear that something changed, not what |
| Step 7 — FamiStudio-authored Text export | audio | **No.** A WAV cannot be imported |

**A Text export is self-identifying; audio is not.** A returned `.txt` would
carry `Version="…"`, FamiStudio's own attribute ordering and its own
formatting — proof of which application produced it. A WAV contains none of
that. Nothing in these five files identifies FamiStudio as their producer, so
even the question "did it open?" cannot be answered conclusively from them, only
supported. **Nothing is promoted to APPLICATION-VERIFIED.**

## 2. What the audio does establish

Two checks survived scrutiny, and both pass.

### Timing is exact

Both unmodified renders are **one loop period of the corresponding
composition, at the NTSC frame rate, to within one sample**:

| Composition | Loop | Expected samples | Returned | Delta |
|---|--:|--:|--:|--:|
| `demo_village` | 1,280 frames | 939,253.4 | 939,253 | **−0.4** |
| `demo_battle` | 768 frames | 563,552.0 | 563,551 | **−1.0** |

This is the most informative single figure in the return. HMP-4 documented two
unit traps in this format — `PatternLength` and `BeatLength` are written in
**rows** while `Note Time` is in **frames** — and either one misread would
produce a gross duration error, not a one-sample one. Whatever produced this
audio read the tempo correctly.

`customsong.wav` is 1,009,696 samples, which is **1,376 frames exactly** at the
same rate. An independently authored piece landing on a whole frame count is
consistent with the same timing model.

### Scored rests are silent

Every run of eight or more frames in which the score rests on all channels is
quiet in the render. No spurious sound appears where the music specifies none.

## 3. The edits, localised

Comparing each unmodified render against its edited counterpart, sample by
sample:

**`demo_village` — one surgical edit.** The two renders are **bit-identical for
1,184 of 1,280 frames**, differing only in frames **1184–1245**, a single
contiguous 62-frame run, at up to 57.4% of peak amplitude. Everything before
and after is identical to the sample.

That the untouched 19.7 seconds come back bit-identical across two separate
export operations is a real result: the renderer is deterministic, and the edit
disturbed nothing outside its own window.

**`demo_battle` — not localised.** Identical up to frame 288, then differing at
a steady ~48% of peak for **every frame from 288 to the end** (480 of 768).

Two explanations fit, and the audio cannot separate them:

1. the edit landed in a **pattern instanced repeatedly** through the rest of the
   song, so one visual edit changed every instance; or
2. the edit **desynchronised a channel** from that point on — a changed note
   length displacing everything after it.

The second would be a significant interchange finding and the first would be
ordinary tracker behaviour. **Only the Text export can tell them apart**, which
is precisely why it was the artifact requested.

## 4. Three rejected measurement methods

Recorded so they are not attempted again. Each was rejected on the strength of
our **own** render of the same score — the control that shows the method was at
fault and not the audio.

| Method | Result on a known-good render | Why it fails |
|---|---|---|
| Is a note's fundamental the loudest thing in its window? | 43% | the bass carries far more energy than the melody |
| Is a pitch louder when it sounds than when it does not? | 54% | melody fundamentals sit exactly where bass and harmony harmonics live, raising the silent baseline |
| Does the per-frame loudness contour match ours? | **r = −0.513** | per-frame RMS is dominated by whichever voice a renderer emphasises, and two synthesisers balance voices differently |

The third is the trap worth naming: a loudness contour **sounds** as though it
should be timbre-independent, and is not. The same check scored r = 1.000 on a
render against itself and r = 0.056 on deliberately wrong music, so the
instrument discriminated correctly — it simply measured the wrong thing.

Pitch content is now reported as **information only**: the ten loudest pitches
in `demo_village_unmodified.wav` are 8 of 10 within the score's pitch set, and
our own render scores 9 of 10. Suggestive, but it does not discriminate — two
of this project's compositions share most of their pitch set — so it carries no
pass or fail. `customsong.wav` scores 3 of 10 against `demo_village`, which is
what an unrelated composition should look like.

## 5. Position

The qualification gap is **unchanged**. What the return adds is good reason to
believe the tempo model is right and the renderer is deterministic, and one
unresolved question about `demo_battle` that only the missing artifact can
settle.

**What is still needed is small:** the same session, re-exporting via
**File → Export → FamiStudio Text** instead of rendering audio. The projects
were evidently open; the export is one menu item. Audio is welcome alongside it
— the `demo_battle` finding came from audio — but it cannot replace it.
