# Production CPU budget — method, accounting and results

**Work Package D deliverable.** `tools/cpu_budget.py` is the implementation.

---

## 1. The profile

Headquarters' provisional toolkit profile, from HMP-1 §7:

| | cycles per frame |
|---|--:|
| Preferred target | **3,000** |
| **Hard limit** | **3,500** |
| Reported engine reservation ceiling | 3,750 |

**The compiler rejects production material that exceeds the hard limit.** A
diagnostic profile may compile over-budget music; its artifacts are marked
NON-PRODUCTION and cannot pass production validation.

**No actual engine CPU reservation draw is made or implied.** The 3,750 figure
is quoted as reported, not claimed.

---

## 2. The accounting, and the reconciliation HMP-1 asked for

HMP-1 §7 requires the six-cycle discrepancy between HMP-0's headline results
and its detailed benchmark methodology to be reconciled, with nothing silently
excluded and nothing counted twice. Here it is.

### 2.1 What HMP-0 did

HMP-0 measured a window that began at the audio routine's first instruction and
closed when the stack pointer returned. That window **includes** the routine's
`rts` and **excludes** the caller's `jsr` — 6 cycles. Its integration
arithmetic (report §7.2) then added the host engine's documented 149-cycle far
call on top.

**That addition counted one `jsr` twice and omitted another.** The engine's 149
is `143 cycles of trampoline + the caller's 6-cycle jsr`; adding it to a window
that already ended at a stack-pointer restore produced a figure measured
against two different boundaries at once.

### 2.2 What HMP-1 does

One measurement, of the whole thing:

```
audio service cost = 6                       the main loop's jsr
                   + measured window of bench_audio_update
```

The window runs from the service entry point's first instruction to the stack
pointer returning, and therefore contains, with nothing left out:

* the fixed-bank service wrapper;
* the far-call trampoline's prologue;
* **both MMC3 bank maps** — four mapper writes;
* the switchable-bank entry;
* the playback runtime's whole update;
* any active sound-effect streams;
* the trampoline's epilogue;
* every return.

The 6 is added explicitly, once, in one constant (`CALLER_JSR_CYCLES`) that
both `tools/cpu_budget.py` and `tools/run_benchmarks.py` read, and a test
asserts they agree — because two figures in one report meaning different things
is how the discrepancy arose in the first place.

### 2.3 The decomposition, measured

Benchmark 1, banked placement, median frame:

| | cycles |
|---|--:|
| Main loop's `jsr bench_audio_update` | 6 |
| Service wrapper + trampoline + both bank maps + returns | ~123 |
| The runtime's own update (`banked_audio_update` window) | 1,299 |
| **Total audio service** | **1,428** |

Against the flat placement's 1,305, the banking costs **123 cycles**, close to
but not equal to the host engine's documented 143-cycle trampoline — this
trampoline is a model of the engine's, not a copy, and the figure is measured
here rather than inherited.

---

## 3. Coverage, and the class of the bound

HMP-1 §7: a fixed 600-frame sample is insufficient for production
qualification. The tool plays **the whole song and then two further passes
through its loop**, and reports which class of bound it obtained.

| Class | Meaning |
|---|---|
| **PERIODIC** | the per-frame cost series of loop pass 2 is identical to pass 3. Playback is then periodic over the loop, so every frame of the looping section has been measured and the maximum over one pass is the maximum over all time for that section |
| **COMPLETE_SINGLE_PASS** | the score does not loop; the whole song was measured once. Complete for the song, and silent about repeated playback |
| **SAMPLED** | the two passes differed, so something is not periodic and the figure is a sample |

**PERIODIC is a measured periodicity, not a proof about the engine's internal
state space**, and the tool labels it as one. Three passes are needed rather
than two: pass 1 may legitimately differ because the envelopes were still
settling, so the comparison is pass 2 against pass 3.

A verdict resting on a SAMPLED bound is marked **PROVISIONAL** and the
limitation is retained as a production qualification gate.

### 3.0.1 The silent-channel gate

Since HMP-5-R2, `production_qualified` is **not** a statement about cycles
alone. A composition is withheld from production acceptance when a channel the
score says should be heard produced no sound, however comfortable its budget.

The reading taken here is the **runtime APU register traffic**: over the whole
measured run — the song plus several further loop passes — was each channel
ever enabled in `$4015` at a non-zero level? That reading is free at this point,
because the profiling run already played the real data through the real engine,
and it needs no audio backend, which is why it lives in a tool that must not
depend on one.

It is deliberately **not the whole gate**. A channel can be driven and still be
inaudible, so the isolated *rendered* reading — each channel rendered alone
through the emulator — is the separate step `tools/verify_audibility.py`, run by
`make audibility` and by `make qualify`. Both must pass. Neither substitutes for
the other, and the report says which reading it took.

There is no attack-count check, and `tools/../nmt/audibility.py` records why:
measured against MUS-001-01 the engine wrote the pulse length-counter register
**once** in 400 frames while the score attacks the melody dozens of times,
because rewriting the high period byte resets the sequencer and the engine
avoids it. A check built on trigger counts reported every healthy composition in
the repertoire.

### 3.1 Sound-effect interaction

Re-run with effects triggered every 17, 23 and 31 frames — periods chosen to be
coprime with common bar lengths, so an effect lands at a different phase of the
music in each pass. The maximum across all passes is what the verdict uses.

### 3.2 Initialisation

The first `audio_update` establishes every envelope and is dearer than a
typical frame. It is **reported separately and not judged against the per-frame
limit**, under the initialisation scheduling contract: the integration makes
that call inside a scene load, in forced blank, where there is no frame
deadline. `docs/INTEGRATION_CONTRACT.md` §5.3.

---

## 4. Results

Banked placement, sound effects included, full coverage.

| Composition | Verdict | Bound | Median | p99 | Worst | Worst + effects | Margin to 3,500 |
|---|---|---|--:|--:|--:|--:|--:|
| **`demo_wayfarer`** | **ACCEPTED** | PERIODIC | 1,548 | 2,390 | 2,582 | **2,861** | **639** |
| `bench1_quartet` | ACCEPTED_OVER_PREFERRED | PERIODIC | 1,428 | 2,855 | 3,162 | 3,403 | 97 |
| `bench7_expression` | ACCEPTED_OVER_PREFERRED | **SAMPLED** | 1,502 | 2,557 | 2,905 | 3,161 | 339 |
| `bench8_relative` | ACCEPTED_OVER_PREFERRED | PERIODIC | 1,272 | 2,306 | 3,176 | 3,444 | 56 |
| **`bench6_stress`** | **REJECTED** | PERIODIC | — | — | — | **4,336** | **−836** |

`bench6_stress` is a deliberate worst case and its rejection is the
over-budget negative control HMP-1 §13 requires. The production profile exits
non-zero on it; the diagnostic profile compiles it and marks the artifacts
NON-PRODUCTION.

`bench7_expression`'s SAMPLED bound is reported rather than smoothed over: its
loop passes 2 and 3 differ, so its figure is a sample and its verdict is
provisional.

---

## 4a. HMP-2: the two structural findings

Both were found by measurement, both are about the COMPILER rather than about
any composition, and both change what a composer may write.

### Finding 1 — a silent channel's loop must be commensurate with the song's

**Resolved HMP-2 §13.** The stream emitted for an unused channel used to be one
maximal 64-frame empty run looping on itself, whatever the song. An unused
channel therefore read bytes on a 64-frame cycle **of its own**, unrelated to
the song's loop.

When the song's loop length is not a multiple of 64 the two are
incommensurate: the silent channel's phase shifts every pass and the per-frame
cost series only repeats after `lcm(loop, 64)` frames.

Measured on `bench7_expression` — a 433-frame loop with noise and DPCM idle.
`433 mod 64 = 49`, so **21 of 433 frames differed between every pair of
consecutive loop passes, for ever**: the true period is
`lcm(433, 64) = 27,712` frames, about 7.7 minutes. The qualifier correctly
reported SAMPLED, and the composition could never have been qualified PERIODIC
whatever was written in it.

That it was not the music was established by ablation: removing the volume
slides, the tempo change and the note releases each changed the result **not at
all** — same 21 frames, same 346-cycle maximum delta.

The silent stream now occupies exactly the song's loop period before looping.
Cost: one byte per 64 frames of loop instead of one byte total. Effect: **all
six demonstration compositions now measure PERIODIC**, where before only the
HMP-1 demonstration did.

A residual non-periodicity remains in `bench7` — 12 to 16 frames of 433, maximum
delta 201 cycles, not caused by its slides, tempo change or releases — with a
maximum identical across **nine** independent passes. That is what the
`STABLE_MAXIMUM` class exists to describe, and it is deliberately excluded from
`PRODUCTION_BOUNDS`.

### Finding 2 — pattern reuse moves cost onto the loop seam

The loop seam is the dearest frame in a looping song: every channel takes its
jump and reads its first row in the same update. When the loop target is a
phrase **reference**, the channel does three opcode dispatches there — the loop
jump, then `set_reference`, then the phrase's first row — because
`@opcode_set_reference` falls through to `@read_byte` rather than ending the
row.

The five HMP-2 arrangements were written to reach **100% phrase reuse on all
four channels**, which was presented as a virtue. For data size it is. For peak
CPU it is the opposite, and nothing in HMP-1 surfaced it because HMP-1 had one
looping demonstration and its loop point happened to land on inline events.

Measured, music only, before the fix:

| Track | Peak | Peak frame |
|---|--:|---|
| village | 3,436 | the loop seam |
| overworld | 3,532 | the loop seam |
| battle | 3,833 | the loop seam |
| character | 3,438 | the loop seam |
| dungeon | 3,116 | the loop seam |
| wayfarer (HMP-1, inline at the seam) | 2,582 | mid-song |

…against medians near 1,650. Four of the five exceeded the 3,500-cycle hard
limit once sound effects were mixed in.

The emitter now **inlines the first repetition at the loop point**, so the jump
lands on note data. The phrase is still shared by every other call site, and a
phrase left with no references at all is dropped entirely. On `battle` this
moved the peak off the seam and from 3,833 to 3,533 music-only.

It cost data: the five-song collection grew from 1,538 B to 1,898 B, about
+23%. That is free in practice — bank capacity is limited by the 18-song index
ceiling rather than by size at every track length measured — and peak CPU is
the binding constraint for production qualification while data size is not.

### What remains, stated plainly

Inlining at the seam was **not sufficient**. `battle` without any drum channel
at all still peaks at 3,137 music-only, from three simultaneous note attacks at
a phrase boundary. So the binding constraint is **coincident note attacks
across channels**, and it is a constraint on ARRANGEMENT rather than on the
compiler:

> A frame on which three or four channels each attack a note, and one of them
> also changes instrument, costs roughly twice the median frame and approaches
> the hard limit on its own.

That is a budget a Music Director has to compose against, and it is the most
useful single thing HMP-2 measured.

---

## 5. Two findings worth carrying forward

### 5.1 The loop seam is normally the dearest frame in a looping song

Every channel takes its loop jump **and then reads its first row in the same
update**, so a song whose channels all attack on the downbeat concentrates four
jumps and four attacks into one frame. Benchmark 1's seam measured **4,005
cycles** — over the hard limit on its own — before two changes brought it down.

The failure report names the seam explicitly. An earlier version reported "no
event within 1 frame" for it, which is the least useful thing a report could
say about the frame that caused the failure.

### 5.2 Two mitigations, one compiler-side and one composition-side

**Compiler-side, and it is automatic.** When a channel selects ONE instrument
and never changes it, the selection is emitted *before* the loop label: the
engine keeps the instrument in RAM, so looping back does not need to re-select
it. That takes four instrument changes off the seam frame of a four-channel
song. Only safe for a single-instrument channel — a channel that switches would
loop back holding the last instrument, not the first — and the emitter checks.

**Composition-side, and it is the larger effect.** Stagger the channels so they
do not attack together. `demo_wayfarer` enters the bass on the downbeat, the
melody an eighth later, the harmony a quarter later and the percussion on the
off-beats; no frame carries more than two attacks, and its worst frame is not
the seam at all.

Together these took the demonstration composition from a projected rejection to
**ACCEPTED inside the preferred target**: 2,861 cycles including sound
effects, against a 3,000 preferred target and a 3,500 hard limit.

---

## 6. The report a rejection produces

```
dia-006-stress -- REJECTED
  the worst measured audio-service frame costs 4336 cycles and the hard limit
  is 3500, over by 836. The worst frame is 385, where the music does: THE LOOP
  SEAM: every channel takes its loop jump and then reads its first row in the
  same update...; noise @0: instrument Rattle; noise @0: note 6; pulse1 @0:
  instrument Sharp; pulse1 @0: volume 15; pulse1 @0: duty 2; pulse1 @0:
  vibrato; pulse1 @0: note 60; ...
  bound class       PERIODIC
  coverage          1155 frames (song 385, loop 385)
  service cycles    min ..., median ..., p90 ..., p99 ..., max ...
  margin            ... to the preferred 3000, ... to the hard limit 3500
  initialisation    ... cycles, in boot under the initialisation scheduling
                    contract
```

Every item HMP-1 §7 asks a report to contain is there: the maximum observed
audio-service cost, the median and percentiles, the offending frame and the
musical events on it, the configuration, the measurement coverage, the budget
margin, and the failure reason.

---

## 7. What this does not establish

* **It is not a hardware measurement.** Everything is measured under the
  verification emulator, which does not model APU analogue behaviour.
* **It is not an engine reservation.** The profile is the toolkit's; no draw on
  the host engine's reservation is made or authorised.
* **PERIODIC is not exhaustive over the engine's state space.** It is a
  measured periodicity of the per-frame cost over the loop, which is a strong
  bound for the looping section and is labelled as what it is.
* **It does not cover a concurrent host workload.** The figure is the audio
  service alone. Composing it with the host engine's own frame budget is
  arithmetic done in `docs/INTEGRATION_CONTRACT.md` §5.2, and that arithmetic
  is an estimate.
