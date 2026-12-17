# HMP-2-R1 — Correction report

**Issuing authority:** Music Project Headquarters
**Engineering agent:** Claude Code
**Baseline:** HMP-2 `8cb5ff5`
**Corrected revision:** see §6

All three corrections are confirmed, and **each was larger than reported**.

---

## 1. Corrected resource accounting (§2)

Headquarters reported one error. There were three, and they compounded.

| # | Error | Effect |
|---|---|---|
| 1 | An instrument record counted as **4 bytes** | It is `.word v, a, d, p` — four **16-bit** envelope pointers, so **8 bytes**. Every instrument-table and deduplication figure was halved. |
| 2 | `total_data_bytes` counted only phrases, channels and envelopes | It omitted the header, song record, instrument table, sample stub and tempo envelope — **26 + 8 × instruments** per song, which is 58 bytes or **14 %** on a four-instrument song. |
| 3 | `savings()` added that overhead *on top of* a total that already contained it | **Double-counted** every standalone build and **overstated what sharing appeared to save**. |

Errors 2 and 3 were found while fixing error 1, and neither was detectable from
the compiler's own numbers — the compiler was the thing that was wrong.

### Assembled sizes are now the authority

`tools/verify_accounting.py` (`make accounting`) compiles, links, reads the
ld65 map and compares. A disagreement is a failure, not a warning.

| Check | Result |
|---|---|
| Nine songs, reported vs assembled `MUSICDATA` | **agree to the byte** |
| Two collections (5-song, 2-song) | **agree to the byte** |
| Instrument record size, proved by differencing two otherwise identical songs | **8 bytes** (+1 for the extra instrument-select byte = delta 9) |
| **Negative control**: over-budget collection | **refused** at a 2,152-byte budget; true size **2,188**; the pre-R1 arithmetic reported **2,116** and it would have passed |

The constants are defined once in `nmt/emit_famistudio.py` and imported by
`nmt/collection.py`, so the two cannot diverge again.

### Corrected figures

| | Pre-R1 | Corrected |
|---|--:|--:|
| `demo_village`, single song | 361 | **419** |
| Five-song collection | 2,116 | **2,188** |
| Instrument table, 18 shared instruments | 72 | **144** |
| Sharing saved, five arrangements | 185 (8.9 %) | **201 (8.4 %)** |

---

## 2. Corrected soundtrack capacity projections (§1)

The model assumed the 2,757-byte runtime could occupy a fixed bank. HMP-0 had
already ruled that out — bank 63 at zero remaining authorised capacity, bank
62's largest free run about **1,351 bytes** — and `docs/BANK_ARCHITECTURE.md`
said so. **The capacity model contradicted a document in the same repository.**

The baseline is now the demonstrated switchable-bank arrangement: runtime and
music data share one switchable bank, entered once per frame through a 41-byte
fixed-bank trampoline at a measured 123 cycles, with the runtime **duplicated
into every audio bank**.

### Four placements, kept apart

| # | Placement | Status |
|---|---|---|
| 1 | Measured standalone | what this repository builds and measures |
| 2 | **Switchable bank, runtime duplicated** | **planning baseline** |
| 3 | Hypothetical fixed-bank | **NOT AVAILABLE**; comparison only |
| 4 | Runtime window A / data window B | **NOT RECOMMENDED**; needs a Headquarters decision on window B ownership |

### Per bank

| | Bytes |
|---|--:|
| Bank | 8,192 |
| Less the runtime | −2,757 |
| Less the sound effects | −796 |
| **Available for music** | **4,639** |

**10 tracks per bank**, bound by **the 8 KiB bank size** — not, as previously
reported, 18 tracks bound by the song-index ceiling.

### Recalculated scenarios

Projections use the measured **marginal** cost of one more track inside a
collection — 442 bytes, from differencing real collections — rather than an
average, because the fixed overhead is paid once.

| Tracks | Music KiB | Collections | Banks | Runtime KiB | Binding limit |
|--:|--:|--:|--:|--:|---|
| 30 | 13.0 | 2 | **3** | 8.1 | bank size |
| 50 | 21.6 | 3 | **5** | 13.5 | bank size |
| 75 | 32.4 | 5 | **8** | 21.5 | bank size |
| 100 | 43.2 | 6 | **10** | 26.9 | bank size |

Previously: 2 / 3 / 5 / 6 banks. **A 100-track soundtrack carries 26.9 KiB of
duplicated runtime — 33 % of the PRG those banks occupy.**

No engine architecture change or resource allocation is proposed or authorised.

---

## 3. Collection boundary evidence (§3)

The 18-song ceiling was previously **derived** from the runtime's offset
arithmetic. It is now **qualified** by `tools/verify_collection_boundary.py`
(`make boundary`), which drives `bench/src/songtest.s` through a RAM mailbox so
the host selects each index and reads back which song actually started. Each
probe song is one sustained note at a pitch unique to its index, so a
misresolved pointer cannot be mistaken for a neighbour.

| Check | Result |
|---|---|
| An 18-song collection compiles | pass — 793 bytes |
| The last song record is addressable in Y | pass — index 17 at offset **243** |
| All 18 indices play their own song | pass — periods matched within one |
| **Index 17 plays correctly** | pass — expected period 119, observed **119** |
| An out-of-range index leaves a playing song alone | pass — period 604 before and after |
| An out-of-range index from silence plays nothing | pass — pulse 1 volume 0 |
| No forbidden accesses | pass |
| No mapper IRQ enabled | pass |
| The compiler refuses a nineteenth song | pass — message names the Y-register wrap |

**The 18-song ceiling is qualified.** The conservative 17-song fallback is
*not* required.

One caution for the record: that tool's **first** run reported
`index 3 maps to an accidental`, which was a defect in the probe generator —
it emitted natural note letters only — and **not** evidence about the boundary.
Reporting it as a boundary failure would have triggered an unnecessary fallback
to the 17-song ceiling and understated the capacity model further.

---

## 4. Regression results (§4)

Targeted checks were run and passed **before** the comprehensive gate, as §4
directs. Compiler behaviour changed (`total_data_bytes` semantics), so one
clean comprehensive qualification followed.

| | Result |
|---|---|
| Host-only checks, pre-gate | 175 tests, OK |
| Resource accounting, pre-gate | byte-exact |
| Collection boundary, pre-gate | 9/9 |
| **`make qualify`, clean tree, serial** | **218 tests, OK, ZERO SKIPS** |
| Negative controls | **18/18** discriminating and targeted |
| Laboratory ROM | **28/28** |
| Sound effects | 22 timed, 0 skipped |
| CPU, five arrangements | all **PERIODIC**, all pass |
| Audio previews | 51 previews, 102 files |
| Executive review package | 151 files, 33.1 MB |

All 201 accepted HMP-2 tests are preserved; the suite grew to 218 by addition
only. No assertion was weakened.

The over-budget stress composition continues to fail production qualification.

---

## 5. Confirmation of boundaries

| Constraint | Status |
|---|---|
| **NES JRPG Engine unchanged** | **Confirmed** — clean at `739d4720`, read-only |
| Production engine integration | none |
| Engine resource reservation drawn | none |
| Engine architecture change | none proposed or made |
| Fixed-bank growth in the engine | none |
| Vendored runtime | unmodified, SHA-256 verified by test |
| DPCM / expansion audio | neither compiled |
| Remote publication | **none**; no `push`, `publish` or `deploy` target exists, asserted by test |
| Financial expenditure | none |

---

## 6. Revision identity

| | |
|---|---|
| Branch | `hmp2-instrument-and-sound-design` |
| HMP-2 baseline | `8cb5ff5` |
| **HMP-2-R1 corrected revision** | **`10d1b0a`** |
| Working tree | clean |
| Pushed | **no** |

---

## 7. Recommendation

**HMP-2-R1 is complete and HMP-2 is submitted for final administrative
closure.**

The two HMP-2 limitations are unchanged and remain retained rather than
resolved: `bench7_expression` is `STABLE_MAXIMUM` rather than `PERIODIC`, and
audio remains model-rendered pending HMP-5.

One correction carries forward into HMP-4 planning: the capacity figures have
roughly halved, so **a soundtrack of any size needs about twice the banks
previously projected**, and the runtime duplication is a material fraction of
that cost. If window B ownership were ever granted, placement 4 would remove
the duplication entirely — that is a Headquarters decision, not an engineering
one, and it is not requested here.
