# HMP-4-R1 closure report

**Status: APPLICATION QUALIFICATION ESTABLISHED — BOTH ROUND TRIPS VERIFIED,
REVERSE DIRECTION BUILDS.**

*Updated 2026-12-18.* An external qualification run returned FamiStudio Text
exports from FamiStudio 4.5.5. Both demonstration compositions are now
**APPLICATION-VERIFIED** with playback equivalence measured — `demo_village`
with an **identical** register trace — and the run exposed **two further
defects**
— numbers 8 and 9 — that no amount of self-round-tripping could have found.
Full assessment: `docs/evidence/hmp4/RETURNED_ARTIFACTS.md`. The sections below
describe the implementation as submitted; §10 records what the return changed.

That is the submission boundary HMP-4-R1 §8 authorised, and it is the honest
description of this package: everything implementable without executing
FamiStudio has been implemented and verified; the central interoperability
acceptance criterion remains BLOCKED. No work has advanced into HMP-5.

---

## 1. The finding Headquarters should read first

**Before this milestone, every FamiStudio Text file this toolkit had ever
produced was unopenable by FamiStudio.**

The exporter emitted `Copyright=""`. FamiStudio's reader matches attributes
with

```
([^"=\s]+)\s*=\s*"((?:""|[^"])+)"
```

which requires **at least one** character between the quotes. Against `""` the
alternation consumes the pair as a single escaped quote, the match fails,
`SplitLine` returns null, and the whole `Project` line is discarded. The
application's `LooksLikeFamiStudioText` then tests `SplitLine(lines[0]) ==
"Project"` — which cannot be true if the line was discarded. The file would
not have been recognised as FamiStudio Text **at all**: not partially
imported, not imported with warnings, not opened.

Upstream guards against exactly this with a `GenerateAttributeIfNonEmpty`
helper. The toolkit now has `_attr_if`, and four tests hold the line:
no exported line fails the reader's grammar, the `Project` line is
recognisable, no exported attribute has an empty value, and — the one that
matters in a year — a deliberately reintroduced empty attribute is still
caught.

Two things follow, and they point in opposite directions.

**In favour of source reading:** a format-level review found a total failure
that no amount of note-count checking would ever have found.

**Against relying on it:** this defect had been present and undetected since
HMP-2, through a qualification gate that passed. Reading the reader found it
only because HMP-4 required reading the reader line by line. **This is the
argument for application qualification, not a substitute for it.**

---

## 2. What is qualified, and in which category

HMP-4-R1 §4's categories are carried in the code (`nmt/import_fstext.py`
exports all four as constants), in every report a tool emits, and in
`docs/FAMISTUDIO_COMPATIBILITY.md`.

| | |
|---|---|
| **FORMAT-VERIFIED** | the round trip, the importer, the exporter, the feature matrix, the negative controls, imported-music production qualification |
| **APPLICATION-VERIFIED** | **nothing** |
| **UNSUPPORTED** | DPCM, expansion audio, FamiTracker tempo, per-pattern tempo, attackless notes, six note effects, multi-song projects, sound effect interchange |
| **BLOCKED** | WP A, and with it the central acceptance criterion |

A test asserts that no module in `nmt/` or `tools/` claims
APPLICATION-VERIFIED while WP A is blocked, and another asserts the matrix
still says nothing carries that status. **The six successful round trips are
not promoted.** They establish that the toolkit can read back what it writes
and that nothing musical is lost in between. They establish nothing about
FamiStudio.

---

## 3. Work packages

| WP | Subject | Outcome |
|---|---|---|
| A | application qualification environment | **BLOCKED**, evidenced in `docs/evidence/hmp4/WP_A_BLOCKED.json` |
| B | FamiStudio Text export qualification | FORMAT-VERIFIED; two export defects found and fixed |
| C | import pipeline | implemented, `nmt/import_fstext.py`; five import defects found and fixed |
| D | bidirectional round-trip semantics | implemented, `nmt/compare.py`; six compositions, zero material differences |
| E | instrument interchange | reconciled; all five HMP-2 runtime findings survive translation |
| F | timing and tempo | specified; quantization error measured and bounded, default zero frames |
| G | musical editing workflow | specified; editing in the application is BLOCKED |
| H | imported music production qualification | implemented; both outcomes demonstrated |
| I | sound effect interoperability | **UNSUPPORTED**, bounded assessment in `docs/FAMISTUDIO_SFX_INTEROP.md` |
| J | compatibility matrix and source ownership | `docs/FAMISTUDIO_COMPATIBILITY.md` |
| K | conversion tools | `import-fstext` and `compare` subcommands; five Makefile targets, wired into the gate |
| L | independent verification and negative controls | 13 interchange controls, all discriminating; 33 new tests |

---

## 4. The seven defects, and why note counts missed all of them

Six of the seven were found by a comparison that looks at **what each event
is**. A note-count check was written first and reported all six compositions
clean while every one of these was live:

| # | Defect | Musical consequence |
|---|---|---|
| 1 | exporter wrote `Copyright=""` | **the file would not open at all** |
| 2 | exporter never wrote `Release` | every note release silently lost |
| 3 | importer gave every instrument `wave="pulse"` | triangle bass and noise drums became pulse instruments |
| 4 | noise pitch used `midi % 16` instead of the exporter's `midi - 24` | every drum played the wrong period |
| 5 | a stop note got `duration=1` | every rest lasted one frame |
| 6 | rest gaps measured within one pattern | a rest crossing a boundary was clamped; trailing rests ran one frame |
| 7 | valueless `SlideTarget` lines dropped | pitch slides lost |

Defects 3–7 all preserve the note count exactly. That is the whole lesson:
**counting events cannot detect events that are wrong**, and HMP-4 §8 is right
to forbid inferring equivalence from counts.

Every one has permanent regression coverage, named in `tests/test_hmp4.py`,
and every one also has a negative control in `tools/interop_controls.py` that
reintroduces it in a generated file and confirms a named detector still
catches it. The controls record **which layer** detects each defect — the
reader's grammar, the importer, the canonical validator, or the comparison —
because a control caught by the wrong layer is evidence of a different bug.

---

## 5. Independent semantic comparison

`nmt/compare.py` compares event by event on material fields, and these checks
are kept independent of the importer rather than folded into it:

- **instrument waveform**, so a triangle does not return as a pulse;
- **noise pitch**, as the period index the runtime consumes;
- **stop duration**, so a rest's length is compared and not assumed;
- **rest gaps**, including across pattern boundaries and at the end;
- **pitch slides**, including the valueless target form.

Four differences are classified inaudible, each argued from the engine rather
than asserted: an instrument selection before anything sounds; re-selecting an
instrument already in force; an instrument no note selects; and a trailing
rest. Anything else is material. `PLAYBACK` equivalence — register traffic
from two built ROMs — is never claimed from the canonical representation.

---

## 6. Imported music is production music

**HMP-4 §12: the importer must not become a path around the production gate.**
Imported material is production material, so it faces the same density report,
the same compiler and the same measured CPU qualifier as anything authored in
NMT-MML. `tools/qualify_imported.py` runs them, and `make qualify-imported`
is wired into the gate.

§12 also requires **both** outcomes, because a gate that has only ever passed
things is not known to reject anything:

| Imported composition | Verdict | Bound class | Worst frame | Expected |
|---|---|---|--:|---|
| `demo_character` | **ACCEPTED** | PERIODIC | 2,948 / 3,500 | ACCEPTED |
| `bench6_stress` | **REJECTED** | PERIODIC | 4,216 / 3,500 | REJECTED |

Both as expected; zero unexpected outcomes. The rejection is the more
important row: an over-budget composition does not become acceptable by being
routed through FamiStudio Text, and the figure that rejects it is measured on
the emulator, not estimated.

### 6.1 A real cost the round trip does impose

Storage grows, and this is the one place where a round trip is **not** free:

| Composition | Authored | Imported | Growth |
|---|--:|--:|--:|
| `demo_character` | 389 B | 411 B | **+22 B (5.7%)** |
| `bench6_stress` | 696 B | 735 B | **+39 B (5.6%)** |

The cause is structural, not a defect. The exporter flattens each channel to
one item so that FamiStudio sees a plain timeline; the importer therefore
receives one inline item per channel and has nothing to share. Phrase reuse —
which is what makes the authored form compact — is gone, and the compiler
cannot reconstruct it, because reconstructing it would mean guessing which
repeated spans the composer intended as the same phrase.

So: **a round-tripped composition is musically identical and materially
larger.** On the corrected switchable-bank capacity model this matters — at
roughly 442 bytes per track marginal, a 5–6% growth across a soundtrack is
real. The recommendation is the source-authority rule in
`docs/FAMISTUDIO_COMPATIBILITY.md` §5: round-trip for editing, and when the
edit is material, accept the imported form as the new authoritative source
**and its storage cost with it** — rather than round-tripping repeatedly and
paying the flattening penalty again each time. The penalty does not compound: measured over three
successive round trips, `demo_character` goes 389 → 411 → 411 → 411 bytes and
`bench6_stress` 696 → 735 → 735 → 735, so flattening is idempotent and the
cost is paid exactly once. It is not recovered, either. A test holds this.

No other gate behaviour differed between authored and imported material: the
same channel restrictions, the same instrument validation, the same bound
classification, the same assembled-size accounting.

---

## 6.2 The comprehensive gate

`make qualify` from a clean tree, serially, 2026-12-17, **exit 0**:

| Check | Result |
|---|---|
| Regression suite | **252 tests, OK, zero skips** (218 from HMP-2 untouched) |
| Oracle negative controls | 18, **0 not discriminating** |
| Interchange negative controls | 13, **0 not discriminating** |
| Laboratory ROM verification | **28 checks, all passed** |
| Sound effect qualification | 22 effects timed, **0 skipped with a reason** |
| Resource accounting vs `ld65` | 9 songs + 2 collections **agree to the byte** |
| Collection boundary | **18-song ceiling qualified**, 9/9 checks, nineteenth refused |
| CPU, six arrangements | all **PERIODIC**; overall worst **3,443** with sound effects (`demo-004-battle`), 57 cycles inside the 3,500 hard limit — identical to HMP-2 |
| Round trip | 6 compositions, **0 material differences**, all SEMANTIC |
| Imported music | ACCEPTED and REJECTED **both as expected** |
| Audio previews | 51 previews, 102 files |
| Review package | **183 files**, 33.3 MB, nothing missing |

Evidence with SHA-256 identities: `docs/evidence/hmp4/`.

### 6.3 CPU reconciliation against HMP-2

Headquarters asked that the 2,861-cycle figure be reconciled before any rerun.
It was reconciled from the existing artifact, `build/gen/cpu_demos.json`, with
no measurement repeated.

**2,861 is not an overall maximum. It is the lowest of the six**, and quoting
it as the fleet worst case was a reporting error in the submission summary,
not a change in any measurement.

| Track | Identifier | Music only | With SFX stress | HMP-2 accepted |
|---|---|--:|--:|---|
| Hearthlight | `demo-002-village` | 3,016 | 3,380 | matches |
| The Long Road | `demo-003-overworld` | 3,110 | 3,324 | matches |
| **Clash of Banners** | `demo-004-battle` | 3,086 | **3,443** | matches |
| What the River Took | `demo-005-character` | 2,782 | 3,173 | matches |
| Beneath the Vaults | `demo-006-dungeon` | 2,821 | 3,083 | matches |
| The Wayfarer's Road | `demo-001-wayfarer` | 2,582 | 2,861 | matches |

All twelve figures agree with `docs/HMP2_CLOSURE.md` exactly. The overall
maximum is **3,443 cycles**, `demo-004-battle` under sound-effect stress, **57
cycles inside the 3,500 hard limit** — still the tightest margin in the set and
still reported as such. The HMP-4 interchange work changed no production
output byte and no measured figure, which is the expected result: the
interchange path is not the production path.

`demo_wayfarer` is the only track inside the 3,000 preferred target; the other
five are ACCEPTED_OVER_PREFERRED, unchanged from HMP-2.

One figure worth disambiguating, because two correct numbers look like a
contradiction: the capacity document reports the **five**-arrangement
collection saving 201 bytes (8.4%), while `make collection` reports the
**six**-demonstration soundtrack saving 229 (8.0%). Both are measured, neither
supersedes the other, and `docs/SOUNDTRACK_CAPACITY.md` now says so.

---

## 7. What Headquarters is being asked to do

`build/external_qualification/` is the package that closes the blocked gate. It
is a twenty-minute checklist, and it requires **no source reading and no
hexadecimal comparison**:

1. install FamiStudio 4.5.5 — macOS is the lowest-effort route, since the
   Linux build is what is blocked here and Windows needs a machine;
2. open `interchange/demo_village.txt`;
3. answer the one question that matters: **did it open?**
4. play it, look at the instruments, make one small edit, export it back;
5. put the exported files in `return/` and send the folder back.

`tools/verify_returned.sh` then compares what comes back automatically.
`MANIFEST.json` and `CHECKSUMS.md` carry SHA-256 for every file so the return
can be matched to what was sent. The README states explicitly that a newer
FamiStudio is **not** assumed compatible — the format has changed before, and
the toolkit's claims are pinned to revision
`5695ff65d22acbc40f862c5142a643e5ccb8c9bc`.

If the application opens these files and a round trip survives one real edit,
most of §2's FORMAT-VERIFIED rows become APPLICATION-VERIFIED in one pass. If
it refuses them, that is the more valuable result, and the file that refused
will say why.

---

## 7.1 Handoff, as directed

| | |
|---|---|
| Archive | `handoff/HMP4-External-Qualification.zip` |
| SHA-256 | `c8cebf18becdc812047fd7c8011b68f57bcafe5925e6ead9819f196e73544703` |
| Size | 30,740 bytes, 18 files |
| Build | `make handoff` |

Contents: `MANIFEST.json`, `CHECKSUMS.md`, six representative interchange
files, the six original `.nmt` sources plus the three instrument definitions,
`tools/verify_returned.sh`, the Executive `README.md`, and an empty `return/`.

`CHECKSUMS.md` now covers **`README.md` and `MANIFEST.json` as well** — a
package whose instructions are not hashed is not self-verifying. All 18
entries were verified **from an extraction of the archive**, not from the
directory it was built in. The container itself is **not byte-reproducible**,
because a zip records modification times; verify members, not the container.

Two steps were added to the checklist at Headquarters' direction:

**Step 4 — export unmodified, before any editing.** Open the file and export
it untouched. This is the application-generated round-trip baseline, and it has
to come first: without it an edited export cannot be attributed, because a
difference could come from the edit or from the application and there would be
no way to tell which. The README says so in those terms, and a test asserts the
unmodified step still precedes the edit step.

**Step 7 — a short FamiStudio-authored composition, now required.** Every file
in `interchange/` was written by this toolkit, so round-tripping one proves
only that the toolkit can read its own output back. Nothing available here can
qualify the reverse authoring direction.

**That direction is therefore recorded as UNQUALIFIED**, in
`docs/FAMISTUDIO_COMPATIBILITY.md` §4b, rather than assumed to work — no
FamiStudio-authored composition exists to test with, and the importer's ability
to handle one is a prediction, not a result. NMT-MML remains the only qualified
authoring path. The manifest states the consequence of the step not being
completed, so an honest "not done" is a usable answer.

`verify_returned.sh` takes one argument as well as two: with one it imports and
validates only, which is what a FamiStudio-authored file needs, since it has no
toolkit original to compare against. Both modes were exercised.

---

## 8. Recommended HMP-5 scope

In priority order:

1. **Close WP A.** Everything else in this milestone is conditional on it. The
   cheapest path is the external package above; the durable path is an
   environment where the application can be executed under review.
2. **Playback equivalence.** Compare register traffic between a ROM built from
   a `.nmt` and one built from the same music round-tripped through
   FamiStudio. This is the only equivalence claim that speaks to what the
   hardware does, and it needs no application to be meaningful — only two
   ROMs.
3. **Audio rendering fidelity.** HMP-2 recorded that model-rendered previews
   are not evidence of how the hardware sounds. That limitation is still open
   and still gates artistic approval.
4. **Volume slides, both directions.** The one feature in the matrix that is
   one-way today.
5. **Instrument library interchange.** Importing an instrument *into* the
   `.nmtinst` library, rather than only alongside a composition.

---

## 9. Constraints observed

No engine modification, no resource reservation draw, no fixed-bank growth, no
DPCM, no expansion audio, no new interrupt source, no music processing in the
NMI, no scene-overlay audio state, smooth vibrato still disabled, no change to
the vendored sound engine, no commercial music used as qualification material,
no financial expenditure, no remote publication, nothing pushed.

**No execution-environment security control was bypassed.** The one remaining
avenue for running the application — a user-local .NET 8 runtime — was denied,
and HMP-4-R1 §1 forbade further attempts. None were made. No screenshot,
application output or editing evidence has been fabricated, and nothing in
this package claims that a generated file has been opened, interpreted or
edited by FamiStudio, because none has.


---

## 10. What the external return changed

An external run of FamiStudio 4.5.5 returned five Text exports on 2026-12-18.
Four are genuine FamiStudio Text, self-identified by `Project Version="4.5.5"`
and by `Color=` attributes this toolkit's exporter does not write. One,
`demo_village_unmodified.txt`, is a **FamiTracker 0.4.2** export — the wrong
menu item — and cannot be read by a FamiStudio Text importer.

### 10.1 Two more defects, both invisible until now

**Defect 8 — the importer could not read ANY genuine FamiStudio export.**
FamiStudio writes every channel of the project configuration whether or not it
holds anything, so a 2A03 project always ends with a bare `Channel
Type="DPCM"`. The importer refused it on sight. Our exporter omits DPCM
entirely, so no fixture had ever contained the line.

**This is the exact mirror of defect 1**, where the exporter's `Copyright=""`
made every file it produced unopenable. Same cause: **each side was only ever
tested against the other**, and a round trip between two of our own components
cannot find a disagreement with the application. One side could not write a
file the application would open; the other could not read a file the
application had written. Both passed every gate.

**Defect 9 — a silent instrument mis-typing.** A FamiStudio instrument is not
bound to a channel; an NMT instrument is wave-typed. Every returned project
plays one instrument across channels of different wave types, including the
authored piece's default `Instrument 1` on all four — the most natural thing a
FamiStudio author can do. The importer took whichever channel it met first and
silently mis-typed the instrument everywhere else, which §7 forbids. It now
refuses, naming the instrument, the channels, the waves and the remedy. It
refuses rather than splitting because the same envelopes mean different things
per wave, so splitting would manufacture several instruments that sound unlike
each other from one the composer heard as one sound.

### 10.2 The qualified round trip

Both compositions, opened in FamiStudio 4.5.5 and re-exported unmodified:

| Composition | Events | Material | APU writes each | Differing | Equivalence |
|---|--:|--:|--:|--:|---|
| `demo_village` | 120 | **0** | **10,768** | **0** | **PLAYBACK-IDENTICAL** |
| `demo_battle` | 263 | **0** | **6,579** | 24 | **PLAYBACK-EQUIVALENT** |

**`demo_village` is identical at the register level** — over a full loop and
its seam the two ROMs write the same 10,768 values to the same registers, in
the same order, with nothing to reason around.
`demo_battle`'s 24 differences are all `$4004`, all the value pair (112, 48),
all with volume 0 on both sides: duty bits on a silenced pulse 2 before its
first note.

These are the first **APPLICATION-VERIFIED** rows in the project and the first
**PLAYBACK**-level equivalence claims — §4 of the matrix had reserved that
wording for exactly this evidence.

The comparison is now a tool rather than a one-off: `tools/compare_playback.py`
and `make playback`. It was written to substantiate this HMP-4 claim rather
than to open HMP-5's playback scope, and it is exercised against a negative
control — two unrelated compositions, reported PLAYBACK-DIVERGENT with exit
status 1. It ignores cycle timestamps deliberately: two ROMs built from
different data have different code layout, so writes land a few cycles apart
even when the music is identical, and the first run of this comparison called
184 of 195 writes "differing" when every value was the same.

FamiStudio also dropped three all-default duty envelopes across the two files
— `perc.hat_closed`, `perc.snare` and `perc.tick`, all `[0]` — while keeping
`perc.kick`'s `[1]`. Because noise duty is the mode bit, a carry-over would
have been audible, so it was measured: in `demo_battle` the `$400E` value
sequences are identical, `{140: 51, 1: 96, 4: 48}` on both sides, and in
`demo_village` the whole trace is unchanged. `nmt/compare.py` now treats an all-default envelope as
equivalent to an absent one, citing that measurement — and only all-default,
since a missing volume envelope means full volume rather than silence.

### 10.3 The reverse authoring direction, and a refusal that was too strict

`demo_original_song.txt` is a genuine FamiStudio-first composition — blank
project, `Author="Unknown"`, the default `Instrument 1`, 37 notes across all
four channels.

Defect 9's new rule refused it, and **that refusal was wrong for this file.**
The rule's justification is that the same envelopes mean different things on
different waves; `Instrument 1` **defines no envelopes at all**. With none
there is nothing whose meaning could differ, so a per-wave copy would be
identical and no sound can change. And a blank FamiStudio project starts with
exactly such an instrument, so refusing it would have made the most ordinary
FamiStudio-first workflow impossible for no benefit — a fix that broke the very
direction it was meant to protect.

The rule is now conditioned on the instrument defining envelopes. Envelope-free
and spanning waves is accepted, typed by the wave carrying most of its notes,
and reported as a diagnostic rather than passed over silently. One envelope
restores the refusal, and a test holds that boundary.

It then **imports in strict mode — no `--allow-lossy`** — and builds: 600
frames, worst frame **3,331 of 3,500**, ACCEPTED_OVER_PREFERRED.

**The remaining caveat is ours.** The bound class is **SAMPLED**, which under
the HMP-2 carry-forward makes the verdict **PROVISIONAL**. That comes from our
own periodicity detector, which compares consecutive loop passes: passes 2 and
3 differ at 483 of 600 frames. The per-pass maxima are 2,848 / 2,916 / 2,848 —
passes 1 and 3 agree — which hints the cost series may repeat every *two*
passes, in which case playback is periodic and the detector simply does not
look that far. Unverified: equal maxima do not prove identical series. Nothing
about the returned file would change either way.

### 10.4 What is still outstanding

**Nothing from the external run.** Every requested artifact has been returned
and assessed: both unmodified baselines (the village one re-exported after
arriving as FamiTracker text), both edited exports, and the authored piece.

One measurement remains, and it is ours to make: comparing loop pass 1 against
pass 3 frame by frame for `demo_original_song`, which would either establish a
two-pass period and lift the PROVISIONAL caveat or confirm the bound really is
a sample.

Tests are now **268 total, 225 host-only**, all passing, with seven new ones
covering defects 8 and 9, the provenance rule, and the measured
all-default-envelope equivalence.
