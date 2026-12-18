# Music commissioning workflow — Music Agent to Executive

How a composition travels from the Music Composition Agent to an Executive
decision, and what each party has to supply.

## 1. The path

| Step | Who | What |
|---|---|---|
| 1 | Music Agent | writes the composition in NMT-MML and delivers `.nmt` plus any new `.nmtinst` definitions |
| 2 | Engineering | drops the files into `music/` and `instruments/` |
| 3 | **Executive** | `make studio`, open it, press Play |
| 4 | Executive | inspects the arrangement, isolates channels, inspects instruments |
| 5 | Engineering | `make cpu` measures it against the production profile |
| 6 | Executive | reads the Qualification tab: measured figures and a verdict, or **NOT MEASURED** |
| 7 | Executive | compares revisions in the Compare tab and selects one |
| 8 | Engineering | `make export` produces every artifact for the selected revision |

Nothing in steps 3, 4, 6 or 7 requires reading source, assembly or
hexadecimal, and nothing requires an engineer to be present.

## 2. What a delivery must contain

| | |
|---|---|
| **Required** | the `.nmt` source |
| **Required if it uses new instruments** | each `.nmtinst` definition |
| Recommended | the composition id, title, author and revision in the source header, so the studio can display them |
| Not wanted | FamiStudio project files, audio renders, MIDI, or any derived artifact — the `.nmt` is the source of record |

A delivery that omits an instrument its source imports will be reported
precisely: the importer names the library it looked for and every path it
tried.

## 3. MUS-001 — The Watermill Village

**Status: AWAITING SOURCE DELIVERY. Not a software defect.**

HMP-5 WP L asks for MUS-001 to be the first real production demonstration
*provided the approved canonical source and its instrument definitions are
available*. They have not been delivered. `music/` contains the six original
demonstration compositions and seven benchmarks, and no MUS-001 source exists
in this repository in any form.

**No substitute has been made and none will be.** WP L forbids composing a
replacement arrangement, adding percussion, introducing a contrasting section,
or altering melody, tempo, harmony or instrumentation — and it also forbids
treating an experimental version as the approved one. Since the approved source
is absent, the correct action is to ask for it rather than to produce something
that would have to be withdrawn.

### Exactly what is required from the Music Composition Agent

| File | Notes |
|---|---|
| `MUS-001.nmt` (any filename) | **the Executive's selected original pre-experiment melancholy arrangement**, not the experimental one |
| any `*.nmtinst` it imports | only those not already in `instruments/` |
| the experimental arrangement, separately | **optional**, and only if revision comparison is to be demonstrated. It must be clearly distinguishable from the approved version by filename and by the `asset_id` in its header |

Please also state, in the source header or alongside it:

- the **composition id** and **revision**, so the two arrangements cannot be
  confused;
- which file is the **approved** one, in words.

### What will happen when it arrives

Everything in WP L is already built and exercised against the existing
compositions, so the demonstration is a matter of running it:

| WP L requirement | Mechanism, already working |
|---|---|
| import or open the approved source | `nmt inspect`, the studio's file list |
| validate its identity | the Qualification tab reports id, revision and source validation |
| render the exact approved arrangement | `nmt render` — EMULATOR-RENDERED, no edit of any kind |
| continuous playback | the studio's loop control, and loop-seam verification |
| channel isolation | the four channel buttons; isolated renders marked as auditions |
| inspect the instrumentation | the Instruments tab, with per-instrument auditions |
| production qualification report | `make cpu`, surfaced in the studio and as JSON |
| lossless and convenient artifacts | `make export` — WAV, MP3, NSF, ROM, FamiStudio Text, IR, assembly |
| revision comparison | the Compare tab, with A/B and A-then-B playback |

The only thing missing is the music.
