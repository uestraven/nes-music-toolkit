# Soundtrack storage capacity — measured

Model: `tools/capacity.py`. Data: `build/gen/capacity.json` (`make capacity`).
Accounting authority: `tools/verify_accounting.py` (`make accounting`).

> **Corrected at HMP-2-R1.** The previous version assumed the playback runtime
> could occupy a fixed bank, and understated every byte count. Both are
> corrected below, and the corrections roughly halve the capacity figures.

## What was wrong, and by how much

### The runtime cannot be assumed into a fixed bank

HMP-0 ratified bank 63 at zero remaining authorised capacity and found bank
62's largest free run to be about **1,351 bytes**, against a **2,757-byte**
runtime. A fixed-bank placement is not available. `docs/BANK_ARCHITECTURE.md`
already said so; this model contradicted a document in the same repository.

### Three byte-accounting errors

| Error | Effect |
|---|---|
| An instrument record counted as 4 bytes | it is `.word v, a, d, p` — four **16-bit** pointers, so **8 bytes**. Every instrument-table and deduplication figure was halved |
| `total_data_bytes` omitted the header, song record, instrument table, sample stub and tempo envelope | 26 + 8×instruments per song — 58 bytes, or 14 per cent, on a four-instrument song |
| `savings()` added that overhead on top of a total that already included it | double-counted every standalone build and **overstated what sharing appeared to save** |

Every figure below is the full `MUSICDATA` segment size, checked against ld65.
Nine songs and two collections agree **to the byte**.

## Four placements, kept apart

| # | Placement | Status |
|---|---|---|
| 1 | Measured standalone | what this repository builds and measures |
| 2 | **Switchable bank, runtime duplicated per audio bank** | **the planning baseline** — `bench/cfg/banked.cfg`, what every CPU measurement was taken against |
| 3 | Hypothetical fixed-bank | **not available**; reported for comparison, and what the pre-R1 model assumed |
| 4 | Runtime in window A, data in window B | technically available, architecturally expensive, **requires a Headquarters decision on window B ownership**. Not a baseline, not authorised |

## Measured per-track size

| Set | Min | Median | Mean | Max |
|---|--:|--:|--:|--:|
| Six arrangements standalone | 369 | 491 | 480.0 | 665 |
| Diagnostics (**not** projected) | 181 | 367 | — | 696 |

**Marginal cost of one more track in a collection: 515/560/357/337 bytes, mean
442.2, max 560.** Projections use the
marginal figure rather than an average, because the header, instrument table,
sample stub and tempo envelope are paid once however many songs reference them,
so dividing a collection total by its song count understates every track after
the first.

### Measured sharing, five arrangements

| | Bytes |
|---|--:|
| Built separately | 2389 |
| As one collection | 2188 |
| Saved | 201 (8.4 per cent) |
| Instrument table, separate | 176 |
| Instrument table, shared | 144 |

These figures are for the **five-arrangement** collection, which is what
`tools/verify_accounting.py` checks against `ld65` (reported 2188, assembled
2188). `make collection` builds a different one — the **six**-demonstration
soundtrack, 2651 bytes, saving 229 of 2880 (8.0 per cent). The two are not in
conflict and neither supersedes the other. The percentage falls slightly
because the sixth arrangement benefits less from sharing than the first five
do: built alone it is 491 bytes, and joining the collection adds 463 of them,
so it saves 28 where the first five average 40 each.

## The planning baseline

The runtime and its music data share one **switchable** bank, entered once per
frame through a 41-byte fixed-bank trampoline at a measured 123 cycles. The
runtime is **duplicated into every audio bank**.

| | Bytes |
|---|--:|
| Bank | 8192 |
| Less the runtime | −2757 |
| Less the sound effects | −796 |
| **Available for music** | **4639** |

**10 tracks per bank**, limited by **the 8 KiB bank size**
(by size 10, by the 18-song index ceiling
18).

A hypothetical fixed-bank placement would allow 16 tracks
per bank — it overstates the baseline by
2757 bytes of bank space, which is the error
the pre-R1 model made.

## Planning scenarios

**Planning scenarios, not approved soundtrack counts.** No engine architecture
change or resource allocation is proposed or authorised (HMP-2-R1 §1).

| Tracks | Music KiB | Collections | Banks | Runtime KiB | Approx. min | Binding limit |
|--:|--:|--:|--:|--:|--:|---|
| 30 | 13.0 | 2 | 3 | 8.1 | 9.4 | the 8 KiB bank size |
| 50 | 21.6 | 3 | 5 | 13.5 | 15.7 | the 8 KiB bank size |
| 75 | 32.4 | 5 | 8 | 21.5 | 23.5 | the 8 KiB bank size |
| 100 | 43.2 | 6 | 10 | 26.9 | 31.4 | the 8 KiB bank size |

The runtime column is the cost of duplication: a 100-track soundtrack carries
**26.9 KiB of runtime copies** across
10 banks, which is 34 per cent of the PRG
those banks occupy.

Track-to-bank mapping follows the collection boundary: a collection is one blob
with one song table, so a collection should not straddle a bank. At
10 tracks per bank against an 18-song ceiling, **the bank
fills before the song table does**, so the natural unit is one collection per
bank sized by bytes rather than by song count.

## The collection boundary is qualified, not merely derived

`make boundary` demonstrates it under the verification emulator: all 18 indices
play their own song, index 17 sits at offset 243 and plays correctly, an
out-of-range index neither plays nor disturbs a playing song, the compiler
refuses a nineteenth, and nothing forbidden is touched.

## The length caveat, stated as a judgement

The arrangements average 19 seconds. Full-length RPG cues commonly run two to
four times that, and a track's compiled size grows with its **distinct
material** rather than with its duration.

A planning multiplier of **2× to 3×** is prudent for cues of two minutes or
more. That multiplier is a **judgement, not a measurement**: nothing in this
repository has compiled a cue longer than 26 seconds. Applying 2.5× to the
100-track scenario gives roughly 108 KiB of
music and about 25 banks.

## What is not modelled

- **Engine integration.** No reservation is drawn and none is authorised.
- **DPCM.** Not authorised; a sample must live in a fixed bank addressable at
  `$C000–$FFC0`, the scarcest space in the cartridge.
- **CHR**, save data, and everything that is not audio.
