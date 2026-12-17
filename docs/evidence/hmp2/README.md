# HMP-2 / HMP-2-R1 — preserved qualification evidence

Produced by one clean serial `make qualify` run and preserved here at
administrative closure.

**Artifact identities, not artifacts.** The ROMs, NSFs, WAVs and MP3s live
under `build/`, which is never committed (`docs/REPOSITORY_ARCHITECTURE.md`
§2.1). What is preserved is every file's SHA-256, so a regenerated artifact can
be checked against the one that was qualified. Everything is reproducible from
the recorded source revision with `make qualify`.

| File | What it records |
|---|---|
| `ARTIFACT_IDENTITIES.json` | SHA-256 of all 156 artifact and preview files, with each asset's CPU verdict |
| `accounting.json` | reported byte counts against assembled `MUSICDATA` sizes — the HMP-2-R1 §2 authority |
| `collection_boundary.json` | the 18-song ceiling qualification, all 18 indices |
| `capacity.json` | the corrected switchable-bank capacity model |
| `cpu_demos.json` | CPU qualification for all six demonstration assets |
| `sfx_qualification.json` | sound effect duration, replacement, concurrency, interruption, restoration, invalid index |
| `laboratory_verification.json` | the 28 audio laboratory ROM checks |
| `benchmarks.json` | playback-engine benchmark measurements |
| `REVIEW_PACKAGE_CHECKSUMS.md` | SHA-256 of every file in the Executive review package |

## Headline results

| | |
|---|---|
| Regression suite | **218 tests, OK, zero skips** |
| Negative controls | **18/18** discriminating and targeted |
| Laboratory ROM | **28/28** |
| Sound effects | 22 timed, 0 skipped |
| CPU, five arrangements | all **PERIODIC**, margins 57–417 cycles |
| Reported vs assembled sizes | **agree to the byte**, 9 songs + 2 collections |
| Collection ceiling | **18 songs, qualified** |
| Capacity | **10 tracks per bank**, bound by bank size |

## Constraints carried forward

- The **3,500-cycle** hard production profile.
- **`STABLE_MAXIMUM` is excluded** from unconditional production qualification
  (`cpu_budget.PRODUCTION_BOUNDS`).
- **Assembled segment sizes are the accounting authority**
  (`tools/verify_accounting.py`).
- The **corrected switchable-bank capacity model** — the runtime may not be
  assumed into a fixed bank.
- The **18-song collection ceiling**, specific to the qualified five-channel
  runtime configuration.
- **Audio is model-rendered**; authoritative rendering is HMP-5's.
- **Verification tools are verified standalone before the comprehensive gate.**
