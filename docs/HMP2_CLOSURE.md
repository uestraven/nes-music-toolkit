# HMP-2 closure report — Instrument and Sound Design System

**Issuing authority:** Music Project Headquarters
**Engineering agent:** Claude Code
**Baseline:** HMP-1 accepted at `fd32d5d`, tagged `hmp1-complete`
**Branch:** `hmp2-instrument-and-sound-design`

> **Superseded in part by HMP-2-R1** (`docs/HMP2_R1_CORRECTION.md`). The
> resource-accounting figures and the soundtrack capacity projections in §4.2
> of this report were wrong and are corrected there: an instrument record is
> eight bytes rather than four, song totals omitted 26 + 8×instruments of
> overhead, and the capacity model assumed a fixed-bank runtime placement that
> HMP-0 had ruled out. The corrected capacity is **10 tracks per bank**, not 18.
> Everything else in this report stands.

> Technical acceptance of HMP-2 is **not** artistic approval of its
> instruments, sound effects or demonstration compositions (HMP-2 §20). Every
> asset in this milestone is a candidate pending Executive approval.

---

## 1. Recommendation

**PROCEED.** Every acceptance criterion in §20 is met, with two limitations
that are retained explicitly rather than resolved, and one deliverable
delivered as measurement rather than as the clean result that was hoped for.

The limitations are stated in §7 of this report. Neither blocks HMP-4.

---

## 2. What was delivered

| WP | Deliverable | Where |
|---|---|---|
| A | NMT-INST v1 instrument definition standard | `nmt/instrument.py`, `docs/INSTRUMENT_FORMAT.md` |
| B | 23 original candidate instruments | `instruments/`, `docs/INSTRUMENT_CATALOG.md` |
| C | Audition pipeline and the laboratory ROM | `tools/audition.py`, `tools/make_lab.py`, `bench/src/lab.s` |
| D | NMT-SFX v1 language and compiler | `nmt/sfx.py`, `docs/SFX_FORMAT.md` |
| E | 22 original candidate sound effects | `sfx/`, `docs/SFX_CATALOG.md` |
| F | Multi-song collection compiler | `nmt/collection.py` |
| G | Measured capacity model | `tools/capacity.py`, `docs/SOUNDTRACK_CAPACITY.md` |
| H | Extended instrument and effect qualification | `tools/oracle.py`, `tools/sfx_oracle.py`, `bench/src/sfxtest.s` |

| I | CPU qualification refinement | `docs/CPU_BUDGET.md` §4a |
| J | NMT-MML v3 | `nmt/mml.py`, `docs/MUSIC_LANGUAGE.md` |
| K | Unified build workflow | `Makefile`, `tools/with_lock.py` |
| §16 | Five original demonstration arrangements | `music/demo_*.nmt` |
| §17 | Executive review package | `tools/make_review.py`, `build/review/` |

---

## 3. The findings that changed the system

These are the substance of the milestone. Each was found by measurement, each
contradicted an assumption, and each is now enforced or documented.

### 3.1 The instrument format refuses what the runtime cannot do

Five restrictions, each read out of the vendored runtime rather than taken from
documentation about the APU:

- **The triangle has no volume control.** The runtime writes the volume
  envelope into `$4008`, the linear counter *load* register, with the halt bit
  set — so a nonzero value sounds at full amplitude and only zero is silence. A
  triangle volume envelope must be written as a **gate**, and anything else is
  refused with the register named.
- **Duty is inert on the triangle** (the macro ORs the duty lookup for channel
  indices 0, 1 and 3 only). Refused.
- **On noise, "duty" is the mode bit.** The lookup's four values collapse onto
  mode 0, 1, 0, 1, so only the low bit ever mattered. Exposed as `mode`.
- **Pitch envelopes are inert on noise** — the `idx = 3` branch never calls
  `famistudio_get_note_pitch`. Refused.
- **Arpeggio works on noise with an inverted sign**, because of the `eor #$0f`.

Before HMP-2 a composer could write any of the first four and get silence or an
unheard envelope. They are now compile errors.

### 3.2 The runtime holds at most 18 songs per collection

`famistudio_music_play` computes the song record offset as `14 × index + 5` and,
in a five-channel build, leaves it **in the Y register alone**. Index 17 lands
at Y = 243; index 18 needs 257 and wraps into the instrument pointer. The
runtime's own comment says "17 songs or less".

An out-of-range index **plays nothing and reports nothing**. The collection
compiler enforces the ceiling and publishes its index map; the laboratory ROM is
driven through every index to prove map and table agree.

### 3.3 A silent channel's loop must be commensurate with the song's

**This resolved the HMP-1 `bench7_expression` SAMPLED finding, and the cause was
in the compiler.**

The stream emitted for an unused channel self-looped every 64 frames whatever
the song. On a 433-frame loop with noise and DPCM idle, `433 mod 64 = 49`, so the
phase shifted every pass and the true period was `lcm(433, 64) = 27,712` frames —
about 7.7 minutes. 21 of 433 frames differed between every pair of consecutive
passes, for ever.

**No song whose loop length was not a multiple of 64 could ever have been
qualified PERIODIC, whatever was written in it.**

That it was not the music was established by ablation: removing the volume
slides, the tempo change and the note releases each changed the result *not at
all*. The silent stream now occupies exactly the song's loop period, and **all
six demonstration compositions now measure PERIODIC** where before only the
HMP-1 one did.

### 3.4 Pattern reuse moves cost onto the loop seam, and phrase starts dominate

All five new arrangements were written for 100% phrase reuse on every channel,
and that was presented as a virtue. For data size it is. For peak CPU it is the
opposite: when the loop target is a phrase *reference* the channel does three
opcode dispatches at the seam, because `@opcode_set_reference` falls through to
`@read_byte`.

All five peaked at the loop seam, 3,116–3,833 cycles against medians near 1,650,
and four exceeded the 3,500 hard limit once effects were mixed in.

The emitter now inlines the first repetition at the loop point and drops any
phrase left unreferenced. It costs bytes — enough that for two scores the
structured data exceeds the same score flattened — and on that evidence it was
switched off again, until measuring both ways showed it to be load-bearing:
with it off, `demo_battle` returns to 3,671 cycles and `demo_village` to 3,542,
both failing, with the peak back at the seam. It is on by default and both
halves of the trade are asserted by test.

Inlining alone was **not sufficient**, and the full investigation produced the
most useful single result of the milestone — the ordering of what actually
costs cycles:

1. **Phrase-reference starts at section boundaries** — the largest term, and
   the one not suspected at the outset.
2. **Coincident note attacks across channels.**
3. **Instrument changes and drum-kit composition — measurably near zero.** Three
   ablations of `demo_battle` (one kit instrument; half the instrument changes;
   harmony tied across bar lines) each moved the peak by **at most 7 cycles out
   of 3,897**, because none changed how many channels acted on the same frame.

That ordering is a budget a Music Director composes against, and it is recorded
in `docs/CPU_BUDGET.md`.

### 3.4a What Work Package H's new checks actually add

Four oracle checks were added (`envelope_loop`, `retrigger`, `pitch_envelope`,
`duty_transitions`) and the negative control set went from 14 to 18, all 18
discriminating and targeted. But the four are **not four independent gains**,
and counting them as such would overstate the milestone:

- `retrigger` and `pitch_envelope` catch defects nothing else sees.
- `envelope_loop` and `duty_transitions` are, **on the present material**,
  redundant against `volume_envelope` and `duty_envelope`. The reason is the
  material and not the checks: no volume envelope in the repository exceeds
  about twelve frames and no duty envelope exceeds four, so a moved loop point
  or a pinned duty shows up inside the window the older checks already compare.
  A longer envelope — one whose loop sits past frame twelve — would be visible
  only to the new checks, and no current composition has one.

Both of those controls declare the overlap in their `must_fail` lists and say
why, rather than claiming an independence they do not have.

Two of the four were also initially pointed at scores where the check they
target returned zero: `envelope_loop` excluded every envelope with a release
point, which is most expressive instruments, and `duty_transitions` was aimed at
a composition with no multi-value duty envelope at all. Neither was a control
until that was fixed — found by the gate, not by the unit tests.

### 3.5 Sound effect arbitration, stated exactly

Unchanged from the runtime; no priority system was added (§8). Ties go to the
**effect** on pulse and noise; the triangle has **no comparison at all**; a
higher-numbered stream beats a lower one on a tie because each is mixed against
the running buffer; restoration needs no mechanism because the music rewrites
the whole output buffer every frame before any effect is mixed in.

---

## 4. Measured results

### 4.1 The five demonstration arrangements

All **PERIODIC**. All pass. Measured on the banked qualification ROM, with the
caller's `jsr` included and nothing excluded.

| Track | Identifier | Music only | With SFX stress | Margin to 3,500 | Data |
|---|---|--:|--:|--:|--:|
| Hearthlight | `demo-002-village` | 3,016 | 3,380 | 120 | 361 B |
| The Long Road | `demo-003-overworld` | 3,110 | 3,324 | 176 | 481 B |
| Clash of Banners | `demo-004-battle` | 3,086 | 3,443 | **57** | 591 B |
| What the River Took | `demo-005-character` | 2,782 | 3,173 | 327 | 339 B |
| Beneath the Vaults | `demo-006-dungeon` | 2,821 | 3,083 | 417 | 311 B |
| The Wayfarer's Road (HMP-1) | `demo-001-wayfarer` | 2,582 | 2,861 | 639 | 425 B |

**`demo-004-battle` is the tightest at 57 cycles and is reported as such.** Its
noise channel strikes on every eighth, so any harmony placement coincides with
something. The margin is real but thin.

The "SFX stress" column is the qualifier's deliberate worst case: an effect
started every 17, 23 and 31 frames, for ever, on two alternating streams —
roughly 3.5 effects per second sustained, far beyond a realistic game load. Both
figures are reported so the stress case cannot silently decide a verdict.

The revision history is deliberate evidence: all five were **REJECTED** at
3,542–4,022 before the arrangements were thinned. `demo-002-village` initially
landed on exactly 3,500 against a 3,500 limit — a pass by the letter of the
comparison — and was tightened further rather than reported as qualified with
zero margin.

### 4.2 Storage

| | |
|---|--:|
| Per track, measured mean (in a collection) | 379.6 B |
| Five arrangements separately | 2,083 B |
| …as one collection | 1,898 B (8.9% saved) |
| Sound effects, 22 | 796 B |
| **Single 8 KiB bank capacity** | **18 tracks**, bound by the index ceiling |
| 100-track planning scenario | 37 KiB, 6 collections |

### 4.3 Qualification evidence

| | |
|---|--:|
| Instruments defined and validated | 23 |
| Sound effects defined and compiled | 22 |
| Laboratory ROM checks | 28, all passing |
| Auditionable items in the ROM | 50 across 5 banks |
| Compositions measured PERIODIC | 6 of 6 |

### 4.4 The qualification gate

`make qualify` — clean tree, serial, every step holding an exclusive lock on
`build/.lock`.

| Step | Result |
|---|---|
| Environment and vendored-runtime hash | verified |
| Host compile: 13 compositions, 23 instruments, 22 effects, collection, capacity | pass |
| Benchmarks and playback oracles | pass |
| Negative controls | **18 of 18** discriminating and targeted |
| Laboratory ROM | **28 of 28** checks; 50 auditionable items in 5 banks |
| Sound effect qualification | 22 effects timed, **0 skipped**; replacement, concurrency, interruption, restoration and the invalid-identifier bound all checked |
| CPU budget, five arrangements | all **PERIODIC**, all pass |
| Artifact sets | 9 artifacts each, 6 assets |
| Audio previews | 50 previews, 100 files |
| Executive review package | 145 files, 31 MB |
| Regression suite | **201 tests, OK, zero skips** |

The run initially reported two skips — the HMP-1 `HostArtifactsV2` tests, which
check `demo_wayfarer`'s artifact manifest, an asset the gate's five-arrangement
set did not build. §15 does not allow a qualification run to accept a skip
silently, so the gate's asset set now includes the HMP-1 demonstration (which
the review package should carry in any case, being the baseline the five are
compared against) and both tests pass.

### 4.5 What the gate found that nothing faster did

Five attempts were needed, and every failure was in verification code added
during this milestone — never in the compiler, the data or the ROMs:

1. a pre-loaded instrument library colliding with a composition's own
   `#IMPORT`, which broke the collection step outright;
2. four negative controls that changed no output byte, or whose target check
   returned zero on the chosen score;
3. `check_envelope_loop` excluding every envelope with a release point, which
   made it vacuous on the exact score its control targeted;
4. the same check ignoring the channel volume track, which scales every
   envelope value — it called a correct engine broken on `bench7_expression`;
5. a control whose patch was a no-op because the library's sustain loops are
   deliberately constant, so moving a loop point inside one changes nothing
   observable.

None was reachable by the host-only check, which runs 166 tests in under a
second and builds nothing. The lesson recorded for HMP-4: **verify verification
code standalone before running the gate.** The control set costs eight minutes
to check and the gate costs sixty-five, and three of the five attempts would
have been avoided by paying the eight.

---

## 5. Regression protection

The 103 accepted HMP-1 tests are **preserved unchanged**. No assertion was
weakened.

Single-song emitter output is byte-identical to its pre-refactor baseline for
all eight HMP-1 compositions, verified against recorded hashes — so gaining
multi-song support changed no already-qualified artifact.

`bench6_stress` continues to **fail** production qualification, and a test
asserts the production profile exits non-zero while the diagnostic profile
marks its artifacts NON-PRODUCTION.

---

## 6. Defects found and fixed during HMP-2

Each was found by measurement, not by inspection.

1. **The SFX glide compounded.** It re-read its start value every iteration,
   producing an ease-out that arrived a frame early — `2, 3, 5, 7, 9, 9` for a
   linear 2→9 over six frames.
2. **A set followed by a glide wrote one slot twice on one frame**, of which
   only the second could be heard.
3. **The prose-continuation rule was unsound** — a description containing "the
   triangle has no volume control" parsed as a channel instruction.
4. **Comment stripping cut into quoted values**, so a description containing a
   semicolon lost its closing quote.
5. **Every song in a collection named its own tempo-envelope label** while only
   one was defined, so no multi-song blob would assemble.
6. **A long branch** in the laboratory's input handler.
7. **The silent-channel loop period** (§3.3).
8. **The loop seam cost** (§3.4).

Two of my own new verification tools were wrong and were corrected rather than
shipped:

- The laboratory's "effects over music" check counted APU writes. That cannot
  discriminate: the runtime writes every register every frame whether or not an
  effect is mixed, so it would pass on empty effect data. It is now a
  **differential** — two runs from reset with byte-identical input except the
  one trigger, compared register for register.
- The sound effect **replacement** check compared raw registers and failed on a
  stale pulse period belonging to a *silent* channel. It now compares audible
  state, which is what the claim is about.
- A cycle-**predicting** version of `tools/density.py` was **deleted** rather
  than shipped: it called `demo_wayfarer` over the hard limit when that
  composition measures 2,861 and passes. A three-point fit from one composition
  is not a model, and a tool emitting authoritative-looking numbers it cannot
  support is worse than one that ranks and says so.

---

## 7. Limitations retained

Both are stated rather than resolved, as §13 permits.

### 7.1 `bench7_expression` is STABLE_MAXIMUM, not PERIODIC

After the silent-stream fix its residual non-periodicity is 12–16 frames of 433
with a maximum delta of 201 cycles. It is **not** caused by its volume slides,
its tempo change or its note releases — each ablated in turn with no effect. Its
maximum is identical across **nine** independent passes.

A third and strictly weaker bound class, `STABLE_MAXIMUM`, now describes this
honestly, and `PRODUCTION_BOUNDS` is a named constant excluding it, with a test
on the constant. The acceptance criteria were **not** relaxed to make an
existing benchmark pass.

### 7.2 Audio rendering remains model-rendered

Every WAV and MP3 is rendered by the host APU model from the register traffic a
real ROM produced. The register stream is authoritative; the waveform synthesis
is a model. **These are not independently emulator-rendered production audio**,
and that gap remains assigned to HMP-5.

---

## 8. Authorization compliance

| Constraint | Status |
|---|---|
| NES JRPG Engine unmodified | Clean, `739d4720`, verified |
| No production engine integration | None |
| No engine resource reservation drawn | None |
| No fixed-bank growth in the engine | None |
| Vendored runtime unmodified | SHA-256 verified by test |
| No DPCM, no expansion audio | Neither compiled |
| Smooth vibrato disabled | Disabled in every configuration |
| No new interrupt sources | None; mapper IRQ asserted off |
| No music processing in the NMI | One update per frame from the main loop |
| Remote publication | **None.** No `push`, `publish` or `deploy` target exists, and a test asserts it |
| Financial expenditure | None |
| Original material only | Asserted in every source and checked by test |

---

## 9. Recommended HMP-4 scope

HMP-4 is FamiStudio application interoperability and round-trip qualification.
From what HMP-2 measured, the following belong in it:

1. **Round-trip the text export through the application.** The toolkit emits
   FamiStudio Text and **no file it has produced has ever been opened by
   FamiStudio**. That is the single largest unverified claim in the repository.
2. **Round-trip instrument definitions.** NMT-INST enforces five hardware
   truths the application may model differently — particularly the triangle
   gate. A round trip would establish whether an instrument approved here
   survives a visit to the application.
3. **Import direction.** Whether a composition authored in FamiStudio can be
   brought in as NMT-IR, and what is lost. This is what would let a Music
   Director work in a tracker and still use this qualification pipeline.
4. **Reconcile the tempo model.** The toolkit emits a minimal NTSC tempo
   envelope on the grounds that its content cannot affect NTSC playback; the
   application's groove machinery is deliberately not reimplemented. A round
   trip would test that reading.
5. **Carry the CPU findings into the interop layer.** A composition imported
   from the application will not have been written against the phrase-start and
   coincident-attack budget in §3.4, so the density report and the CPU gate
   should run on anything imported, before it is accepted.

Deferred beyond HMP-4 and **not** proposed here: HMP-5 authoritative emulator
rendering, HMP-6 native playback qualification, HMP-7 production engine
integration, HMP-8 toolkit release, DPCM, expansion audio, production resource
allocation, final soundtrack canon, hardware cartridge qualification.
