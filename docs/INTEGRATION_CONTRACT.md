# Proposed engine integration contract

**Work Package I. DESIGNED, NOT IMPLEMENTED.** HMP-0 §19 does not authorise
production engine integration, and nothing in the NES JRPG Engine has been
modified. This document specifies the interface so that the authorisations it
needs can be requested as a set rather than discovered one at a time.

Every constraint cited here was read out of the engine's own sources and
architecture documents; the citations are given so a reviewer can check them
rather than trust them.

---

## 1. The interface

Eight entry points. The engine's own illustrative names are kept where they
fit, because a name the architect already wrote is one fewer thing to argue
about.

```asm
; ---- lifecycle -------------------------------------------------------
audio_init      ; once, from reset, after apu_init
audio_update    ; once per frame, from the main loop

; ---- music -----------------------------------------------------------
music_play      ; A = track id
music_stop
music_pause     ; A = 0 resume, non-zero pause
music_fade      ; A = target level 0..15, X = frames per step

; ---- sound effects ---------------------------------------------------
sfx_play        ; A = effect id, X = stream (0 or 1)
sfx_stop_all
```

`music_resume` from the mandate's sketch is folded into `music_pause` because
two entry points that differ only in a flag are two places for the flag to be
wrong. `music_fade` is specified but **not available from the recommended
runtime** — see §8.

---

## 2. Calling convention

The engine's far-call convention decides most of this, and it is already
documented in `docs/architecture/BANKED_EXECUTION.md`.

| Property | Contract |
|---|---|
| **Where callable from** | the **main thread only**. Never the NMI; never from inside the streamer |
| **Arguments** | in **A and X**. `far_call` runs `mmc3_set_prg_a` before the callee, which clobbers both, so a banked callee must read its arguments from RAM — the two bytes `audio_arg0` and `audio_arg1`, written by the fixed-bank trampoline before `jsr far_call` |
| **Y** | survives `far_call`. A banked service selector may therefore be passed in Y at **zero fixed-bank cost**, which is how M2-F.2's dispatch came in at +15 bytes against a +20 estimate |
| **Returns** | nothing. An error is counted, not returned — see §7 |
| **Clobbers** | A, X, Y and the flags. The caller preserves nothing |
| **Reentrancy** | **none, and none is needed.** Every entry point is called from one place in the main loop |
| **Nesting** | **none.** Production code must not nest a far call until nesting is qualified; the audio call is at the scene/frame level and nests nothing |
| **Stack** | 5 bytes per far-call level plus 10 once for an NMI, and the playback engine's own 2 bytes. **Measured total 6 bytes** in every benchmark |

### 2.1 Register preservation, stated the way the hazard is

The host codebase has a standing rule that a loop counter must not be kept in X
or Y across a `jsr`, and a defect from ignoring it. The audio interface
inherits the rule: **`audio_update` clobbers X and Y, and `main_loop` must not
be holding anything in either across the call.**

The scratch discipline is the engine's own: `audio_update` runs on the main
thread and may use `tmp0`–`tmp7`, `ptr`, `cnt0` and `cnt1` **only if its header
says so and the caller agrees**. The recommended runtime uses none of them — it
has its own 8 zero-page bytes — so the contract is simply that **the audio
module touches no host scratch byte**, which is checkable and is worth a test.

---

## 3. Memory ownership

| Region | Owner | Size | Authorisation |
|---|---|--:|---|
| `AUDIOZP` | the playback engine | **8 bytes** | **needed.** Zero page has 90 free and is the scarce kind |
| `AUDIORAM` | the playback engine | **193 bytes** | **needed.** A reservation draw: the surplus above the 512-byte reservation is 13 bytes and must not be touched |
| `audio_arg0`, `audio_arg1` | the trampoline | 2 bytes | **needed** |
| stack | shared | 6 bytes observed | none; inside the existing budget |
| PRG-NVRAM | — | **0** | none. No audio state is persistent |
| CHR | — | **0** | none |

**All of it is declared in `src/world/ram_world.s` and nowhere else**, per the
engine's invariant 1, and documented in `PRODUCTION_MEMORY_MAP.md`.

**No scene-specific RAM overlay is reused.** The M2-E overlay at
`$04A2`–`$05C1` is tempting and is refused: audio state must survive a battle,
and the overlay is reclaimed at `load_scene`. Establishing a valid lifetime for
audio state inside a region whose whole purpose is that exploration state is
meaningless during a battle would mean proving the opposite of what the overlay
is for.

---

## 4. Bank ownership

**The audio runtime and its music data live together in one switchable bank**,
entered once per frame through `far_call`.

Why not the fixed banks: the runtime is 2,743 bytes, bank 62's single free run
is about 1,351, and bank 63 is ratified at zero remaining authorised capacity.
Even the minimal configuration (1,500) does not fit.

| Rule | Consequence |
|---|---|
| Code in a switchable bank executes only while that bank is in window A | the audio bank is linked at `$8000`, like every switchable bank |
| Window A holds the scene's tileset | `far_call` maps the audio bank and **the trampoline restores window A from `mmc3_banks + 6`** on return |
| A far call is not safe from inside the streamer | `audio_update` is called from `main_loop`, never from `stream_*`, `column_metatile`, `row_metatile`, `world_palette_at` or `player_terrain_at` |
| The NMI must not read through a PRG window | it does not, and the audio module adds nothing to the NMI |
| No switchable-bank code may be called from the NMI | the audio module is never called from the NMI |
| 4 MMC3 writes per far call | from the main thread only, so invariant 3 is untouched |

**The music data is in the same bank as the runtime**, which is what makes
`audio_update` a single call: the engine reads its sequence data through
window A while it is itself executing from window A. One 8 KiB bank carries the
2,743-byte runtime and roughly seven tracks at the benchmark material's density
(345–746 bytes each). A larger library needs either a second audio bank with a
track-to-bank map, or a bank switch inside `music_play` — the latter is
cheaper and is an HMP-7 decision.

---

## 5. Timing

### 5.1 Where in the frame

```
main_loop:
    jsr wait_frame          ; returns inside vblank
    jsr water_tick          ; MUST remain immediately here: 109 cycles of
                            ; vblank margin, and one line earlier is a whole
                            ; frame earlier
    jsr audio_update        ; <-- HERE
    ...
```

**`audio_update` goes immediately after `water_tick` and never before it.**
`water_tick`'s MMC3 R0 write must land inside vertical blank with a measured
margin of 109 cycles, and anything placed ahead of it eats that margin
directly. Placed after it, `audio_update` runs in the visible frame, where it
competes for main-thread time and not for vblank — which is the right trade,
because the APU has no vblank requirement at all.

### 5.2 The budget

| | cycles |
|---|--:|
| Measured idle on the worst production frame | 4,644 |
| Future-system reservation inside it | 4,500 |
| Unreserved margin | **144** |
| Already allocated to collision (M1-D.3) | 750 |
| **Available to audio** | **3,750** |

| Workload | update | + far call | of 3,750 |
|---|--:|--:|--:|
| typical (benchmark 1 median) | 1,244 | 1,399 | 37% |
| busy (benchmark 1 p99) | 2,457 | 2,612 | 70% |
| **stress worst case** | **3,817** | **3,972** | **106% — over** |

**A per-track CPU budget must be a compiler-enforced property**, and the
toolkit can already measure what it compiles. Without it, "production music
will be gentler than the stress benchmark" is an assumption.

### 5.3 Initialisation

`audio_init` and the first `audio_update` are the expensive ones — 4,033 cycles
on the stress material, because the first update establishes every envelope.
**Make the first call inside a scene load, in forced blank**, where there is no
frame deadline. `load_scene` already spends 825,256 cycles there.

---

## 6. Scene transitions and music continuity

The recommended placement makes continuity the default rather than something
arranged:

* the audio bank is **not** the resource bank a scene load maps into window A,
  so `world_configure_banks` does not disturb audio state;
* the engine's RAM for audio is permanent, not overlaid, so nothing is
  reclaimed at `load_scene`;
* a walked transition fades the picture out and in; the music continues across
  it unless a `music_play` says otherwise.

**A battle theme is a scene property.** `battle_enter` issues `music_play` for
the battle track and `battle_restore` issues one for the exploration track. The
engine's own feasibility assessment already identified this as a clean boundary
with its own mode plumbing.

**Known consequence, to be accepted rather than fixed:** the returning
`load_scene` reloads the map and re-instantiates every NPC, and the exploration
track restarts from its beginning rather than resuming where it was. Resuming
would mean persisting the sequencer's per-channel cursors across a battle —
seventeen bytes of RAM on the recommended runtime — and the engine's own
precedent (NPC positions are not preserved across a battle, and that is
documented as the arrival path working) says not to.

---

## 7. Sound-effect arbitration and error handling

**Arbitration is by volume, per channel, per frame.** The runtime compares an
effect's volume nibble against the music's on the same channel and the louder
wins. Music channel interruption and restoration are both consequences: the
music's own output buffer is never overwritten at source, so restoration is
automatic when the effect ends.

Two streams are configured. A third effect while two are sounding replaces the
one in the stream the caller names; **the caller chooses the stream, so
priority is the caller's policy and not the audio module's.** That is
deliberate: a priority scheme inside the audio module would be a second place
where the game's idea of importance is encoded.

**Error handling: count, do not return.** The engine's own convention, and the
reason is that `src/runtime/text.s` discards a carry and silently drops text
while `wtext.s` returns the refusal and counts it. Three counters:

| Counter | Meaning |
|---|---|
| `audio_bad_track` | `music_play` with an out-of-range track id |
| `audio_bad_sfx` | `sfx_play` with an out-of-range effect id or stream |
| `audio_late` | `audio_update` was not called for a frame |

All three are caller bugs. Each is a byte, each saturates rather than wraps,
and each is readable by a Mesen harness — which means each needs to be in the
Lua symbol profile, because a script raises on a symbol the profile lacks.

**A track or effect id is validated before it is used as an index.** The host
project has the `ent_def` hazard on record: an id that reaches a table
dereference without a bounds check is uncontrolled execution, not a wrong
answer.

---

## 8. Music fading

**The recommended runtime has no fade.** HMP-0 §11 asks for one. Three options,
in increasing cost:

1. **A volume-track ramp in the data.** Zero runtime cost, zero RAM, and it
   fades only where the composer put it.
2. **Host-side attenuation of the runtime's output buffer** before it reaches
   the APU. Needs `FAMISTUDIO_CFG_THREAD`, which is otherwise unnecessary, and
   depends on the vendored file's internal data layout.
3. **A scene-level fade matching the approved twelve-frame palette fade**, so
   audio and picture fade together.

**Option 3 is recommended, deferred to HMP-7.** The transition presentation is
owner-approved and locked; an audio fade that disagreed with the picture would
be a presentation change, not an audio feature. `music_fade` is specified above
so the interface does not have to change when it arrives.

---

## 9. Reset behaviour

| Requirement | How |
|---|---|
| Reset must never write `$6000`–`$7FFF` | audio keeps no persistent state, so nothing to do |
| Boot leaves PRG-NVRAM write-protected | unchanged; audio never lifts it |
| The APU is silent and defined after reset | `apu_init` already does this and is kept. `audio_init` runs **after** it and must not undo `$4017 = $40` or `$4010 = 0` |
| No interrupt source other than the PPU NMI | unchanged. **But see §10** |

---

## 10. Integration dependencies and authorisation requirements

| # | Needed | Why |
|--:|---|---|
| 1 | A **switchable bank** for the audio runtime and data | 2,743 bytes against ≈1,351 free in bank 62 and 0 in bank 63 |
| 2 | **One far call per frame from the main loop** | the convention is documented as scene-level and has never run per-frame; 6,374 recorded calls are all at depth 1 and none per-frame |
| 3 | A **CPU reservation draw**: 1,399 cycles typical, bound to be set | 3,750 remain after collision's 750 |
| 4 | **8 zero-page bytes and 193 general-RAM bytes**, permanent | zero page is scarce; general RAM's 13-byte surplus must not be touched |
| 5 | A **compiler-enforced per-track CPU budget** | otherwise the stress case is unbounded |
| 6 | A decision on **DPCM** | recommended against; see the feasibility report §7.5 |
| 7 | A decision on **music fading** | option 3 touches locked presentation |
| 8 | Acknowledgement that **the runtime writes `$4017`** during playback with smooth vibrato enabled | invariant 7 holds (bit 6 set), but `apu_init` writes it once and the contract does not anticipate more |

### 10.1 Requalification this triggers

From `M1E_QUALIFICATION.md` §10, unchanged: NMI execution duration, audio
processing, VRAM queue processing, mapper ownership, CHR bank allocation,
background tileset layout, frame-counter semantics. In practice:

* **`tools/measure_water_vblank.py` must be re-run** and must report zero
  rendering-enabled writes outside vblank. `audio_update` sits after
  `water_tick` and should not move the margin at all; that is a prediction and
  it must be measured, because the margin has already moved 112 → 109 across
  one milestone from code merely *relocating*.
* **`tools/break_water_timing.py` must keep failing.**
* **`tools/frame_budget.py` complete-frame accounting** is the authority for the
  CPU claim. The spare-loop counter is advisory and has produced three false
  reservation violations.
* **The rendered-tearing exception travels with the feature.** Rendered-frame
  tearing verification has never passed and is replaced by instruction-level
  mapper timing qualification under an explicit architectural exception; audio
  work that changes NMI timing inherits that gap.

---

## 11. What this contract deliberately does not do

* **It does not touch the NMI.** 109 cycles of margin and the smallest measured
  sequencer at 651 cycles.
* **It does not enable an interrupt source.**
* **It does not read `$2007`,** so the DMC collision hazard cannot arise from
  audio.
* **It does not write a mapper register from the NMI.**
* **It does not reuse scene overlay RAM.**
* **It does not relocate `water_tick`.** The engine's §9 forbids it and the
  ordering in §5.1 makes it unnecessary.
* **It does not modify the vendored playback engine.** Configuration comes from
  outside; a test asserts the file's hash.
