# Resource and bank architecture — findings

**Work Package F.** Investigated with **standalone qualification ROMs only**.
The NES JRPG Engine and its mapper contract are untouched; nothing here is
integrated and no engine resource is drawn.

---

## 1. The approved direction, and what was built to test it

HMP-1 §9 fixes the direction: a main-thread audio service, no music runtime in
the NMI, no audio operation before the host engine's timing-critical water
update, no new interrupt sources, no unauthorised fixed-bank growth, no
scene-overlay audio state, no DPCM, no expansion audio.

Three new pieces exercise it:

| Piece | What it is |
|---|---|
| `bench/cfg/banked.cfg` | a linker configuration placing the runtime, its tables and its music data together in one switchable bank, with the trampoline in a fixed bank |
| `bench/src/farcall.s` | a far-call trampoline **modelled on** the engine's `src/world/farcall.s`, not copied from it |
| `bench/src/shim_banked.s` | the fixed-bank service the main loop calls once per frame |

The harness deliberately keeps a **different** bank in window A between calls —
bank 2, standing in for a resource bank — so a trampoline that "restored" the
bank it had just mapped would fail rather than pass. Two emulated tests check
it: window A holds the resource bank at every frame boundary, and the audio
bank is mapped during the call and only then.

---

## 2. Measured cost of the banked placement

| | flat (fixed bank) | banked (switchable) | difference |
|---|--:|--:|--:|
| Runtime, PRG | 2,757 | 2,757 | 0 |
| **Trampoline, fixed bank** | — | **41** | **+41** |
| Service wrapper + harness, fixed bank | 141 | 198 | +57 |
| Zero page | 8 | 8 + 3 | +3 |
| General RAM | 201 | 201 + 8 | +8 |
| Stack | 6 | **11** | **+5** |
| Audio service, median | 1,305 | **1,428** | **+123** |
| Audio service, p99 | 2,731 | 2,855 | +124 |
| Audio service, worst | 3,038 | 3,162 | +124 |

The +5 stack bytes match the engine's documented 5 bytes per far-call nesting
level. The +123 cycles is close to, and deliberately not assumed equal to, the
engine's documented 143-cycle trampoline: this trampoline is a model and its
cost is measured here.

**What moves into a fixed bank is 41 + 3 + 8 bytes** — the trampoline, its two
pointer bytes and bank number in zero page, and the eight-byte MMC3 shadow.
That is the entire fixed-bank footprint of the audio service, against 2,757 if
the runtime itself had to live there.

The banked ROM touches no forbidden register, enables no mapper IRQ, writes no
PRG-RAM and reads no `$2007` with the DMC enabled.

---

## 3. Capacity — how much soundtrack fits in one bank

Measured, at the density of this repository's own compositions:

| | bytes |
|---|--:|
| One switchable bank | 8,192 |
| Less the runtime | −2,757 |
| Less the sound-effect data | −37 |
| **Available for music data** | **5,398** |

Two figures are easy to confuse and are kept apart here. **Compiled data** is
phrases plus channel streams plus envelopes, which is what the emitter reports.
The linker's `MUSICDATA` segment is larger by a fixed ~66 bytes: the song
header, the instrument table, the sample-list stub the engine reads
unconditionally, and the tempo envelope. The capacity arithmetic below uses the
SEGMENT size, because that is what occupies the bank.

| Composition | Compiled data | of which phrases | channels | envelopes |
|---|--:|--:|--:|--:|
| `bench8_relative` | 102 | 24 | 52 | 26 |
| `bench7_expression` | 164 | 0 | 111 | 53 |
| `bench1_quartet` | 284 | 0 | 244 | 40 |
| `bench4_vibrato` | 289 | 0 | 182 | 107 |
| `bench2_envelopes` | 336 | 0 | 250 | 86 |
| `bench3_patterns` | 367 | 224 | 108 | 35 |
| **`demo_wayfarer`** | **394** | 56 | 269 | 69 |
| `bench6_stress` | 620 | 32 | 424 | 164 |
| **all eight together** | **2,556** | | | |

> **One 8 KiB bank holds about eleven tracks of the demonstration
> composition's density** -- 5,398 bytes against its 460-byte segment -- **and
> all eight of this repository's compositions, with room to spare.** A 30–60 minute demonstration game needs perhaps ten to twenty
> tracks. Single-bank is adequate for the project's actual target, and a
> multi-bank soundtrack is a future concern rather than a near one.

Those figures are for separate blobs. A real multi-song blob would share
envelopes between tracks — the engine's header carries a song count and a
per-song channel-pointer table precisely for that — so the total would be
**smaller** than the sum. Multi-song emission is HMP-2 scope and is not
implemented.

---

## 4. The options for a soundtrack larger than one bank

HMP-1 §9 asks these be considered and asks the compiler not to be locked into
a single-bank architecture prematurely. None of the three is implemented; the
IR and the emitter carry no bank concept at all, so none is foreclosed.

### Option A — co-location, one bank (what is built and measured)

The runtime and every track in one bank. One far call per frame, no bank
switching inside `music_play`, no pointer-validity question, no runtime
duplication.

* **Cost:** nothing beyond §2.
* **Ceiling:** ~5,398 bytes of music data, about thirteen tracks.
* **Recommended until the soundtrack approaches the ceiling.**

### Option B — runtime duplicated into each audio bank

Each audio bank carries its own copy of the runtime and its own tracks.
`music_play` selects the bank; the per-frame far call targets whichever bank is
current.

* **Cost: 2,757 bytes of PRG per extra bank**, measured. Per-frame cost
  unchanged — the trampoline maps one bank either way.
* **Pointer validity:** every pointer a track uses is to its own bank, so
  nothing crosses a boundary. This is the property that makes the option safe.
* **Sound effects:** must be duplicated too, or placed in a fixed bank. At 37
  bytes of data the duplication is negligible; the SFX *code* is already part
  of the runtime.
* **Bank ownership:** one bank at a time in window A, selected at
  `music_play`, which is a scene-level event. No per-frame switching beyond
  the one the trampoline already does.
* **Verdict:** the straightforward answer, and 2,757 bytes per bank buys about
  13 more tracks of 394 bytes each — a poor ratio if that were the only
  reason to add a bank, but irrelevant if the bank was going to exist anyway.

### Option C — runtime in window A, music data in window B

The runtime executes from `$8000` and dereferences its sequence pointers into
`$A000`–`$BFFF`, so the data can live in a second switchable bank with no
runtime duplication at all.

* **Not built, and the reason is a conflict rather than a cost.** Window B is
  the host engine's **second resource window**: `world_configure_banks` maps
  the map-data bank there for the whole of a scene, and `column_metatile`,
  `row_metatile`, `world_palette_at` and `player_terrain_at` all read through
  it. Audio data in window B would mean the trampoline saving and restoring
  window B as well as window A — feasible, and it would put an audio bank
  switch inside a window the streamer reads from. The engine's own rule that a
  far call is not safe from inside the streamer exists for exactly this.
* **Cost if pursued:** roughly +30 cycles per frame for the second
  save/restore pair, and a mapper-contract question that is not ours to
  answer.
* **Verdict:** technically available, architecturally expensive. **Not
  recommended** without a Headquarters decision on window B ownership.

### Option D — a track-to-bank map with a switch inside `music_play`

Orthogonal to B and C rather than an alternative: a byte per track saying which
bank holds it, consulted once when a track starts. Costs one byte per track and
nothing per frame. **Recommended as part of whichever of B or C is chosen**,
because it keeps the bank assignment in data rather than in code.

---

## 5. Repeated per-frame switching

Measured: **four MMC3 writes per frame** — bank-select and bank-data, twice,
once to map the audio bank and once to put the resource bank back. That is the
irreducible cost of the placement and it is already inside the 123-cycle
overhead in §2.

Three properties of the host engine make it safe, and all three are preserved:

* the NMI writes no mapper register, so an NMI arriving between the `$8000`
  and `$8001` writes is harmless;
* the NMI reads nothing through a PRG window, so it does not care which bank
  is mapped;
* the trampoline saves the outgoing bank **on the stack**, not in a variable —
  a variable would be overwritten by a nested call and the outer call would
  restore the wrong bank, which is the obvious implementation and is wrong.
  This ROM never nests, and it reproduces the safe shape so that the measured
  cost is the cost of the safe shape.

---

## 6. What the compiler is NOT locked into

* The IR has **no bank concept**. A phrase, an item and an event know nothing
  about where they will live.
* The emitter produces one data blob with labels; which bank it lands in is a
  linker-configuration decision, and `bench.cfg` and `banked.cfg` differ in
  exactly those lines.
* Multi-song blobs, bank maps and runtime duplication are all additive from
  here. None of them needs the language, the IR or the emitter to change.

---

## 7. What this does not establish

* **Nothing is integrated.** The trampoline is a model of the engine's, built
  for measurement. HMP-1 §16 does not authorise integration and none was
  performed.
* **The engine's mapper contract is untouched.** No MMC3 mode bit, no window
  reassignment, no fixed-bank growth.
* **The concurrency question is open.** Every figure here is the audio service
  running alone. What the host engine's worst row-streaming frame costs *with*
  the audio service in it has not been measured by anyone, and composing the
  two arithmetically is an estimate — `docs/INTEGRATION_CONTRACT.md` §5.2.
