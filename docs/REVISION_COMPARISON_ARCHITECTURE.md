# Revision comparison architecture

HMP-5.6. How two candidate arrangements of the same composition are held,
played against each other and compared, and why each piece is built the way it
is.

---

## 1. The measurement that shapes everything

The approved Period I arrangement and its restoration candidate differ by a
four-bar introduction and nothing else of consequence. Compared as the
canonical representations they are — frame by frame, which is what HMP-4's
equivalence work does, and does correctly:

```
DIVERGENT — 338 material, 0 tolerated, 2 cosmetic difference(s)
            over 573 compared event(s)
```

Three hundred and thirty-eight differences, because every note after bar 4 sits
576 frames later than its counterpart. No reader can act on that. The same pair
aligned by **musical position**:

```
musical position, shift +4 bars, 28 of 28 paired bars identical
10 musical differences, 9 of them structural
```

Both reports are true. They answer different questions, and the Compare tab
shows both: the frame-level view is what proves a round trip through FamiStudio
preserved the music, and the musical view is what an Executive uses to choose
between candidates.

---

## 2. What a revision is

`nmt/revisions.py`. A `Revision` wraps one `.nmt` source and carries, each
separately:

| | Why separately |
|---|---|
| asset id, revision id, display title | identity is not the filename |
| **source** SHA-256 | the authoritative musical source (§2.1) |
| **dependency** SHA-256s, one per instrument library | two candidates can share every instrument and differ in the music |
| **compiled** SHA-256 and byte count | …or share the music and differ only in an envelope |
| musical intent specification and its `status` | proposed intentions are not approved ones |
| technical qualification | reported from the existing qualification, never recomputed here |
| audio provenance | EMULATOR-RENDERED, from the qualified backend |
| composer revision notes | evidence of intention, not proof of implementation |

A single combined hash could not tell those cases apart, which is why there are
three.

A `RevisionGroup` holds any number of candidates with **nothing privileged**.
Labels are positional — *Candidate 1*, *Candidate 2* — because §A.3 forbids
reading `fixed`, `final` or `improved` out of a filename and concluding
anything from it. Original filenames and asset identities are kept internally
and shown; what is never done is to infer merit from them.

Nothing in the module writes, promotes, consolidates or judges (§A.4, §9).

---

## 3. Playback: two revisions, one clock

### Why not two `<audio>` elements

§B.1 lists seven failures to prevent, and the first — cumulative
synchronisation drift — rules out the obvious implementation. Two media
elements carry two independent clocks; two clocks that start together end
apart, and no amount of correction code makes that false.

### What is done instead

```
 Revision A                  Revision B
     │                           │
 NMT compiler                NMT compiler          (unchanged, qualified)
     │                           │
 Compiled NSF                Compiled NSF          (production data)
     │                           │
 GME render                  GME render            (qualified backend)
     │                           │
 WAV over /api/audio         WAV over /api/audio   (byte-range, cached)
     │                           │
 decodeAudioData             decodeAudioData       (once per pair)
     │                           │
 AudioBuffer A               AudioBuffer B
     └──────────┬────────────────┘
          one AudioContext
        one clock, two gains
                │
          NMT Studio transport
```

Both sources are started with **the same `when`, from the same offset, on the
same clock**. A and B cannot drift relative to each other because there is
nothing for them to drift against. Switching is a **gain change**, not a
transport change: the music never stops, and the position is identical across a
switch by construction rather than by estimate.

**No synthesis happens in the browser** (§2.5). Each buffer is a WAV rendered by
Game Music Emu from compiled production data. The browser decodes it; that is
all it does.

### How each prohibited failure is prevented

| §B.1 requirement | How |
|---|---|
| no cumulative drift | one clock drives both; measured at **0.000000 s** against the audio clock |
| no simultaneous unintended playback | both always play, exactly one is audible; gains always sum to 1 |
| no stale scheduled audio | `cancelScheduledValues` at every switch; sources stopped and disconnected on teardown |
| no repeated initialization | `cmpPrepare` decodes once per pair; `cmpReset` tears the context down |
| no unbounded memory | buffers released with the context; measured flat over 30 minutes |
| nothing alive after Stop | Stop stops and disconnects both sources — **zero live sources**, verified |
| no desync after seek or pause | a seek restarts both sources from the same offset; pause records one position for both |

### The crossover ramp

A 12 ms equal-power gain ramp prevents a click at the switch. It is stated in
the interface where it is heard, and it exists **only in this transport**:
exports are the server's own renders, untouched (§B.2).

---

## 4. Measured against the §B.4 targets

Chrome 151 and Firefox 153 ESR, headless, isolated profiles.

| Operation | Target | Measured |
|---|---|---|
| Switching between prepared revisions | < 50 ms | **0.0–0.1 ms** |
| Starting a prepared comparison | < 250 ms | **0 ms** |
| Timeline position accuracy | within one NES frame | **0.000 frames** against the audio clock; **0.57 frames** against wall time |
| Switch at the next beat | on the boundary | **0.000 frames off** |
| Switch at the next measure | on the boundary | **0.000 frames off** |
| Continuous playback | 30 minutes without drift or leakage | see `build/gen/comparison_endurance.json` |

Preparing a pair costs **2.8 s in Chrome, 4.1 s in Firefox** for two
153-second renders. That is the one-time decode. It is reported in the
interface rather than hidden, because §B.4 forbids concealing a cost behind a
UI-only estimate.

---

## 5. The harmonic grid

§D. One cell per bar, carrying the bar number, the chord label **and the
authority behind it**:

| Authority | Meaning |
|---|---|
| `declared` | the specification states this chord for this bar |
| `inferred` | the HMP-5.5 analyzer read it from the sounding pitches |
| `ambiguous` | a reading exists and another is equally available |
| `unavailable` | nothing sounding here spelled a chord |

§D.2 forbids inventing a label to complete the grid, so an empty cell is a real
answer and looks like one. Restoration B reads 11 inferred, 16 ambiguous and 5
unavailable across 32 bars, and the HMP-5.5 coverage figures travel beside the
grid so that a clean verdict over a two-thirds-empty grid cannot be mistaken for
one over a full grid.

Each cell also carries introduction-or-loop membership, its section name where
one is declared, the difference marks — **the same differences the table below
lists, at the same alignment** — and the playback position. Clicking a cell
switches to that side and auditions from that bar.

A and B are distinguished by a **letter and a border style** as well as by
colour (§6).

---

## 6. Where the pieces live

| File | Role |
|---|---|
| `nmt/revisions.py` | revisions, groups, identities, alignment, differences, grids |
| `nmt/studio.py` → `compare_revisions()` | assembles one comparison server-side so the grid and the table cannot disagree |
| `/api/compare-revisions` | the whole comparison in one reply |
| `/api/audio` | the qualified render, byte-range capable and cached |
| `nmt/studio.py` → the `cmp*` functions | the transport, the grid and the keyboard |
| `window.nmtCompare()` | a **read-only** snapshot for verification |

`window.nmtCompare()` exists because the page's state lives in `let` bindings a
Marionette sandbox cannot see. Without it a Firefox control could assert only
that a button exists — the kind of evidence HMP-5.5-R2 established is
worthless. Nothing can be started, stopped or switched through it.

---

## 7. Keyboard

`space` play or pause · `x` switch · `a` / `b` choose a side ·
`,` / `.` previous or next difference · `l` loop · `s` stop.

Ignored inside any input, select, textarea or contenteditable, and inert until
a comparison is prepared (§B.3).

---

## 8. What this architecture does not do

1. **It does not consolidate.** Selecting passages from two candidates and
   producing a third composition is forbidden (§G.2, §9) and is not
   implemented.
2. **It does not judge.** A difference count is not a verdict, and artistic
   selection belongs to the Executive (§2.8).
3. **It does not alter tempo or pitch.** Two candidates at different tempos are
   aligned by musical position and played as written (§C.4).
4. **It consumes no NES resources.** Everything here is host-side: 0 bytes of
   PRG, CHR, RAM or zero page, and 0 runtime cycles (§8).
