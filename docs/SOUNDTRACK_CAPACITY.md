# Soundtrack storage capacity — measured

Model: `tools/capacity.py`. Data: `build/gen/capacity.json` (regenerate with
`make capacity`).

HMP-2 §11 asks for a realistic storage model for a 15–25 hour NES JRPG, and
says two things that shape this document:

> Do not assume that short diagnostic compositions accurately represent
> full-length RPG music.

> Use actual compiled artifacts rather than theoretical compression estimates.

So every figure below is produced by **compiling**, and the diagnostic
benchmarks are reported separately and are never used in a projection.

## The three hard limits, each derived

| Limit | Value | Where it comes from |
|---|--:|---|
| PRG bank | 8,192 B | MMC3 switches 8 KiB windows |
| Songs per collection | **18** | `famistudio_music_play` computes the song record offset as `14 × index + 5` and, in a five-channel build, leaves it in the **Y register alone**. Index 17 lands at Y = 243; index 18 needs 257 and wraps into the instrument pointer. The runtime's own comment says "17 songs or less". |
| Runtime | 2,757 B | measured; lives in a **fixed** bank, so it is paid once, not per bank |

An out-of-range song index **plays nothing and reports nothing** — the runtime
does `cmp (song_list),y / bcc / rts`. That is why `nmt/collection.py` publishes
its index map and the laboratory ROM is driven through every index.

## Measured per-track size

| Set | Min | Median | Mean | Max |
|---|--:|--:|--:|--:|
| Five arrangements, standalone | 311 | 401 | 381.7 | 465 |
| The same five as one collection | — | — | **379.6** | — |
| Diagnostics (**not** projected) | 139 | 325 | — | 638 |

The diagnostics are listed for completeness only. Each was written to stress one
language feature and `bench6_stress` is deliberately over-budget, so they are
not representative of production music — which is exactly the assumption §11
forbids.

### Measured sharing, over the five arrangements

| | Bytes |
|---|--:|
| Built separately | 2,083 |
| As one collection | **1,898** |
| Saved | 185 (8.9%) |
| …of which envelope sharing | 121 |
| Instrument records deduplicated | 4 |

Sharing is worth roughly 9% on five tracks that already draw from one library.
It would be worth more on a larger set, because the instrument and envelope
tables are paid once however many songs reference them — but that is an
extrapolation and is not claimed as a measurement.

### What the loop-seam fix cost

The emitter inlines the first repetition of a phrase at the loop point, to move
the peak CPU frame off the loop seam (see `docs/CPU_BUDGET.md`). It costs data:
the five-song collection grew from 1,538 B to 1,898 B, about **+23%**.

That cost is **free in practice**: capacity per bank is limited by the 18-song
index ceiling, not by size, at every track size measured here. Peak CPU is the
binding constraint for production qualification and data size is not, so the
trade is taken.

## Sound effects

22 effects: 750 B of stream data plus a 46-byte pointer table = **796 B**. One
effect bank holds up to 128 effects.

## Single 8 KiB bank

| | |
|---|--:|
| Bank | 8,192 B |
| Sound effects | 796 B |
| Available for music | 7,396 B |
| Tracks by size (at 379.6 B) | 19 |
| Tracks by index ceiling | **18** |
| **Capacity** | **18 tracks**, limited by the index ceiling |

The size limit and the index limit land within one track of each other at this
per-track size, which is a coincidence and should not be relied on: a soundtrack
of longer cues becomes size-limited well before it becomes index-limited.

### If the runtime were duplicated per bank

Not the measured configuration, modelled so the saving is visible: the runtime
in each data bank would cost 2,757 B of every 8,192, leaving 4,639 B for music —
**12 tracks per bank** instead of 18. The measured alternative keeps it in a
fixed bank and reaches it through a 41-byte far-call trampoline costing 123
cycles per frame.

## Planning scenarios

**These are planning scenarios, not approved soundtrack counts**, and no mapper
change, bank reservation or engine allocation is proposed by any of them
(HMP-2 §§11, 22).

| Tracks | Music KiB | Collections | Banks | Approx. minutes | Binding limit |
|--:|--:|--:|--:|--:|---|
| 30 | 11.1 | 2 | 2 | 9.4 | total data size |
| 50 | 18.5 | 3 | 3 | 15.7 | total data size |
| 75 | 27.8 | 5 | 5 | 23.5 | **the 18-song index ceiling** |
| 100 | 37.1 | 6 | 6 | 31.4 | **the 18-song index ceiling** |

Track-to-bank mapping follows from the collection boundary: a collection is one
blob with one song table, so **a collection should not straddle a bank**. At 18
songs and ~380 B each a collection is ~6.8 KiB, which fits one bank with room
for the effect table; that alignment is what makes "one collection per bank" the
natural mapping rather than an imposed one.

## The length caveat, stated as a judgement

The five arrangements average **19 seconds**. Full-length RPG cues commonly run
two to four times that.

A track's compiled size grows with its **distinct material**, not with its
duration: a longer cue built from the same bars costs almost nothing more, while
one that develops costs proportionally. A planning multiplier of **2× to 3×** on
the per-track figure is prudent for cues intended to run two minutes or more.

That multiplier is a **judgement, not a measurement**. Nothing in this
repository has compiled a four-minute composition, and the honest statement of
the model's limit is that its per-track figure is measured on 19-second cues and
everything said about longer ones is inference.

Applying 2.5× to the 100-track scenario gives roughly 93 KiB of music, or 12
banks — still well inside a 512 KiB cartridge, and still bounded by the index
ceiling at 6 collections rather than by space.

## What is not modelled

- **Engine integration.** No reservation is drawn and none is authorised. The
  runtime, RAM and cycle figures here are the toolkit's standalone measurements
  (HMP-2 §4).
- **DPCM.** Not authorised. A DPCM sample must live in a fixed bank addressable
  at `$C000–$FFC0`, which is the scarcest space in the cartridge, and HMP-0
  recorded bank 62 as having one free run of about 1,351 bytes.
- **CHR**, save data, and everything that is not audio.
