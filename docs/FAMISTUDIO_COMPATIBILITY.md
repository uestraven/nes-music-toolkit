# FamiStudio interchange compatibility matrix — v1

Implementation: `nmt/emit_fstext.py` (export), `nmt/import_fstext.py` (import),
`nmt/compare.py` (equivalence). Evidence: `docs/evidence/hmp4/`.

## Read this first

| Category | Meaning |
|---|---|
| **FORMAT-VERIFIED** | Checked against FamiStudio's own documented reader, `FamistudioTextFile.cs` at `5695ff65d22acbc40f862c5142a643e5ccb8c9bc`, line by line, and exercised by the toolkit's own tests and negative controls. |
| **APPLICATION-VERIFIED** | The actual FamiStudio application performed the operation. **§4b carries this status for both demonstration compositions; no row in §1 does.** |
| **UNSUPPORTED** | Refused with a diagnostic, or classified as unavailable. |
| **BLOCKED** | Cannot be determined in the engineering environment. |

**The application has still never been run here.** Its Linux build requires
GLIBC 2.33 and 2.34 against a host at 2.26, the .NET 8 runtime is absent, and
installing one requires root — see `docs/evidence/hmp4/WP_A_BLOCKED.json`.

**It has, however, been run externally.** On 2026-12-18 an external
qualification run returned FamiStudio Text exports carrying
`Project Version="4.5.5"`, and §4b records what they establish. The
per-feature rows in §1 below remain **FORMAT-VERIFIED**, because one
composition's round trip does not qualify each feature individually, and a
format-level round trip is still not application-level qualification
(HMP-4 §22).

The sharpest illustration is in this repository's own history: until HMP-4 the
exporter emitted `Copyright=""`, which FamiStudio's reader cannot parse, so it
would have discarded the `Project` line and **not recognised the file as
FamiStudio Text at all**. Every file produced before that fix was not merely
unverified — it was unopenable. Reading the source found it; only running the
application could have found it sooner.

## 1. Musical features

| Feature | Toolkit authoring | Export | Import | Round trip | Runtime | Status |
|---|---|---|---|---|---|---|
| Notes, pulse 1 / 2 | yes | yes | yes | equivalent | yes | FORMAT-VERIFIED |
| Notes, triangle | yes | yes | yes | equivalent | yes | FORMAT-VERIFIED |
| Notes, noise (period index) | yes | yes | yes | equivalent | yes | FORMAT-VERIFIED |
| Note durations | yes | yes | yes | equivalent | yes | FORMAT-VERIFIED |
| Rests / stop notes | yes | yes | yes | equivalent | yes | FORMAT-VERIFIED |
| Note release | yes | yes | yes | equivalent | yes | FORMAT-VERIFIED |
| Instruments, multiple | yes | yes | yes | equivalent | yes | FORMAT-VERIFIED |
| Volume envelopes | yes | yes | yes | equivalent | yes | FORMAT-VERIFIED |
| Duty-cycle envelopes | yes | yes | yes | equivalent | pulse only | FORMAT-VERIFIED |
| Arpeggio envelopes | yes | yes | yes | equivalent | yes | FORMAT-VERIFIED |
| Pitch envelopes | yes | yes | yes | equivalent | not on noise | FORMAT-VERIFIED |
| Envelope loop points | yes | yes | yes | equivalent | yes | FORMAT-VERIFIED |
| Envelope release points | yes | yes | yes | equivalent | yes | FORMAT-VERIFIED |
| Channel volume track | yes | yes | yes | equivalent | yes | FORMAT-VERIFIED |
| Volume slides | yes | yes | yes | **target exact, duration lost** | yes | EXPLICITLY LOSSY — see §3.1 |
| Vibrato | yes | yes | yes | equivalent | yes | FORMAT-VERIFIED |
| Pitch slides | yes | yes | yes | equivalent | melodic only | FORMAT-VERIFIED |
| Loop point | yes | yes | yes | equivalent | yes | FORMAT-VERIFIED |
| Tempo (frame grid) | yes | **lossy** | yes | see §3 | yes | EXPLICITLY LOSSY |
| Pattern references | yes | **flattened** | one item per channel | see §3 | yes | EXPLICITLY LOSSY |
| Tuplets | yes | as frames | as frames | equivalent | yes | FORMAT-VERIFIED |
| Multiple songs | collections | one song per file | **refused** | — | 18-song ceiling | ONE-WAY |
| DPCM | no | no | **refused** | — | not authorised | UNSUPPORTED |
| Expansion audio | no | no | **refused** | — | not authorised | UNSUPPORTED |
| FamiTracker tempo | no | no | **refused** | — | not compiled | UNSUPPORTED |
| Per-pattern tempo settings | no | no | **refused** | — | — | UNSUPPORTED |
| Attackless notes | no | no | **refused** | — | available but unused | UNSUPPORTED |
| Fine pitch, note/cut delay, phase reset, delta counter, envelope period | no | no | **refused by name** | — | disabled or absent | UNSUPPORTED |

## 2. Instrument interchange (WP E)

The five runtime capability findings from HMP-2 all survive translation,
because the importer reconstructs an instrument's **wave from the channel that
plays it** — the format does not state it, and FamiStudio infers it the same
way. Getting this wrong made every imported instrument a pulse instrument,
which the canonical validator accepts and which changes what all of them sound
like.

| HMP-2 finding | How it translates | Status |
|---|---|---|
| Triangle volume is a **gate**, not amplitude | Exported as a volume envelope; FamiStudio shows it as a level. On reimport the instrument is a triangle instrument again and `nmt/instrument.py`'s gate rule applies when it is written back to the library | SUPPORTED UNDER CONDITIONS |
| Duty is **inert on triangle** | Not exported for triangle instruments; refused if imported onto one | FORMAT-VERIFIED |
| Noise duty is the **mode bit** | Exported as a duty envelope, which is where the runtime reads it; the `mode` spelling is a toolkit-side presentation | FORMAT-VERIFIED |
| Pitch envelopes are **inert on noise** | Refused on import for a noise instrument | FORMAT-VERIFIED |
| Noise arpeggio **sign is inverted** | Carried as the raw envelope the runtime consumes, so the inversion is preserved rather than re-derived | FORMAT-VERIFIED |

**An approved instrument must not silently change sound** (§9). The semantic
comparison treats any envelope value, loop point or release point difference as
**material**, and a renamed instrument with identical envelopes as cosmetic —
so a round trip that altered an envelope would be reported, and one that merely
renamed it would not be confused for an alteration.

## 3. Timing and tempo (WP F)

| Model | Toolkit | FamiStudio | Reconciliation |
|---|---|---|---|
| Resolution | exact NTSC frame | row grid of `NoteLength` frames plus a `Groove` | export writes `NoteLength="1"`, so a row **is** a frame |
| Tempo | BPM, optionally realised on a whole-frame grid | `NoteLength` + `Groove` + `BeatLength` | **lossy in one direction**: what is heard is preserved exactly; the editor's displayed BPM and note length are not |
| Uneven timing | `#FRAME_GRID`, tuplets | `Groove` with padding | a **uniform** groove converts exactly; an uneven one is measured and bounded |
| Pattern length | items of any length | fixed rows per pattern | export pads to whole patterns; trailing silence is not a musical difference |

**The groove rule is enforced as the reader enforces it**: `min(Groove)` must
equal `NoteLength`, and a file violating it is refused with the same reasoning
the application would give.

**Quantization is measured, not waved through.** An uneven groove means a note's
internal index does not land on the frame an even grid would give it. The
importer computes that error per note, reports the maximum, and **refuses** a
conversion exceeding the policy, which defaults to **zero frames**.
`--max-timing-error` raises it deliberately and the figure is recorded.

### 3.1 Volume slides — what survives and what cannot

Bidirectional interchange was completed in HMP-5. Three defects were stacked
here, and the outermost hid the other two:

| | |
|---|---|
| `VolumeSlideTarget` was **never written** | it was missing from the exporter's output key list, so no exported file had ever contained one |
| start and target were **the same value** | both were written as the target. FamiStudio computes `volumeDelta = Volume - VolumeSlideTarget`, so every slide had a delta of zero — a slide that did not slide |
| the start volume **reset at pattern boundaries** | the running channel volume was tracked per 256-frame pattern. `bench7_expression` sets volume 8 at frame 240 and slides at frame 288, in different patterns, so the slide exported from 15 instead of 8. The same mistake as defect 6, where rest gaps were measured within one pattern |

With those fixed, the **target survives exactly in both directions** — four
slides in `bench7_expression`, targets 4, 6, 15, 15, preserved through export
and reimport.

**The duration cannot survive, and this is inherent.** FamiStudio has no slide
duration: `Channel.GetVolumeSlideDuration` infers one from the distance to the
next note. The canonical representation states it explicitly. So a 12-frame
fade re-imports as a 49-frame one, and the comparison reports that as
**material** rather than tolerating it, because a 12-frame fade and a 49-frame
fade do not sound the same.

A related correction came out of this: `_last_sounding` counted a volume
slide's duration when deciding where the music ends, so an inflated slide
duration made the song look longer. **A channel control event makes no sound on
its own** — volume, volume slide, duty, vibrato — and now none of them extends
the end of the piece.

Two unit traps in this format, both of which would silently retime everything:

- `PatternLength` and `BeatLength` are written **divided by `NoteLength`** — in
  rows;
- `Note Time` is the raw internal index — in **frames**.

**The silent-channel loop-period correction from HMP-2 is preserved.** Nothing
in the interchange path reintroduces an independent silent-channel cycle; the
exporter flattens to one item per channel and the production compiler applies
the corrected silent stream as before.

## 4. Round-trip equivalence

| Composition | Events compared | Material differences | Equivalence |
|---|--:|--:|---|
| The Wayfarer's Road | 188 | **0** | SEMANTIC |
| Hearthlight | 120 | **0** | SEMANTIC |
| The Long Road | 194 | **0** | SEMANTIC |
| Clash of Banners | 263 | **0** | SEMANTIC |
| What the River Took | 103 | **0** | SEMANTIC |
| Beneath the Vaults | 75 | **0** | SEMANTIC |

Established event by event, **not** by note count — §8 forbids inferring
equivalence from counts, and doing so here concealed six real defects.

Four differences are classified as inaudible, each argued from the engine:

1. an instrument **selection** before any note sounds, wherever it sits;
2. **re-selecting** an instrument already in force — the engine keeps it in RAM;
3. an instrument **no note selects** — it makes no sound;
4. a **trailing rest** — silence to the end, however long the format says.

`PLAYBACK` equivalence requires comparing register traffic from two built ROMs
and is **never** claimed from the canonical representation alone.

## 4b. Authoring direction

The matrix above is about **features**. Authoring **direction** is a separate
claim.

| Direction | Status | Evidence |
|---|---|---|
| NMT-MML authored → FamiStudio Text → back | **APPLICATION-VERIFIED**, 2 of 2 | opened in FamiStudio 4.5.5 and re-exported: SEMANTIC with 0 material differences on both, 120 and 263 events |
| FamiStudio **opened and re-exported unmodified** → NMT | **APPLICATION-VERIFIED**, 2 of 2 | `demo_village` **identical APU traffic**, 1,657 writes each, 0 differing; `demo_battle` 1,675 each differing only in 24 duty writes made while pulse 2 is silent |
| FamiStudio **edited** → NMT | **application step done**; strict import refuses | both edited files reuse one instrument across waves — see below |
| **FamiStudio-authored first** → NMT | **APPLICATION-VERIFIED, provisional** | a FamiStudio-authored piece imports **in strict mode** and builds: 600 frames, worst frame 3,331 / 3,500. Provisional only because our own periodicity detector classifies its bound as **SAMPLED** |

**These are the first APPLICATION-VERIFIED rows in the project**, and the first
time PLAYBACK equivalence has been claimed. For `demo_village` the claim is
exact: two built ROMs, 1,657 APU writes each, **not one of them different**.

**The condition on the edited row is one rule, and it has a precise limit.** A
FamiStudio instrument is not bound to a channel; an NMT instrument is
wave-typed. Every returned project played one instrument across waves —
`bass.short` on all four, `bass.walking` on pulse 1 and triangle, and the
authored piece's `Instrument 1` on all four.

Where that instrument **defines envelopes**, strict import refuses, naming the
instrument, the channels, the envelopes and the remedy. It refuses rather than
splitting because the same envelopes mean different things per wave — triangle
volume is a gate, noise duty is the mode bit, a pitch envelope is inert on
noise, the noise arpeggio sign is inverted — so splitting would manufacture
instruments that sound unlike each other from one the composer heard as one
sound.

Where it **defines none**, it is accepted and reported. A blank FamiStudio
project starts with exactly such an instrument, so refusing it would have made
the most ordinary FamiStudio-first workflow impossible for no benefit: with no
envelopes there is nothing whose meaning could differ between waves. One
envelope restores the refusal, and a test holds that boundary.

Full assessment, including the two defects this return exposed:
`docs/evidence/hmp4/RETURNED_ARTIFACTS.md`.

## 5. Source authority (WP J)

| Asset | Authoritative source | Reproducible output |
|---|---|---|
| Toolkit-authored composition | the `.nmt` NMT-MML source | IR, FamiStudio Text, assembly, ROM |
| FamiStudio-authored composition | the FamiStudio project or its exported interchange file | IR, assembly, ROM |
| Instrument | the `.nmtinst` definition | embedded instrument records |
| Sound effect | the `.nmtsfx` definition | effect streams |
| Canonical representation | **never** authoritative — it is the validated compilation representation | — |
| Generated assembly and binaries | **never** edited by hand | — |

**A material edit in FamiStudio transfers authority.** If a composition is
materially edited in the application, the exported interchange file becomes the
authoritative source and the `.nmt` is retired to history — it does not remain a
competing authority. The transition is deliberate: the toolkit will not silently
hold two authoritative versions of one asset. Provenance is recorded in the
imported score's `notes`, which name the importer and its classification.

## 6. Sound effects (WP I)

See `docs/FAMISTUDIO_SFX_INTEROP.md`. Summary: **UNSUPPORTED for bidirectional
interchange.** FamiStudio's text format has no sound-effect construct; effects
are exported from the application as engine-ready assembly or as NSF, neither of
which is an interchange format this toolkit can read back into NMT-SFX without
inventing one — which §13 forbids. The existing NMT-SFX workflow is retained.

## 7. What would change these rows

Running the application, which has now happened once. That single external run
promoted §4b, and it did so by exposing **two defects that self-round-tripping
could never have found**: the importer refused the empty `Channel Type="DPCM"`
line FamiStudio always writes, so it could not read any genuine export at all;
and one instrument played across channels of different wave types was silently
mis-typed. Both were invisible while the toolkit only ever read its own output.

To promote the per-feature rows in §1, each feature needs its own exercise in
the application rather than one composition's round trip. The remaining
authoring-direction rows need two small re-exports, named at the end of
`docs/evidence/hmp4/RETURNED_ARTIFACTS.md`.
