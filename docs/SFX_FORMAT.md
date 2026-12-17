# NMT-SFX v1 — the sound effect authoring language

Implementation: `nmt/sfx.py`. Library: `sfx/`.
Catalogue: `docs/SFX_CATALOG.md` (generated).
Qualification: `tools/sfx_oracle.py` against `bench/src/sfxtest.s`.

HMP-2 §8: the Music Director must not be required to hand-author hexadecimal
effect data.

## File shape

```
#SFX_FORMAT 1
#LIBRARY "nmt.core.interface"

@effect ui.confirm
  name         = "Confirm"
  category     = interface
  role         = "accepts a menu selection"
  description  = "A rising perfect fifth, A4 to E5, four frames each."
  loudness     = medium
  stream_class = normal
  tags         = menu accept
  pulse2 note=a4 volume=11 duty=2
  wait 4
  pulse2 note=e5
  wait 4
  off pulse2
end
```

A line whose first token is a metadata key is metadata; anything else is a
step. Prose values may span lines inside one pair of quotes, and comment
stripping is quote-aware (see `docs/INSTRUMENT_FORMAT.md` for why).

### Metadata

| Field | Meaning |
|---|---|
| `name` | display name |
| `category` | `interface`, `exploration`, `battle`, `system` |
| `role` | what the effect is for; **required** |
| `description` | prose |
| `loudness` | `soft` (7), `medium` (11), `loud` (15) — the band it was authored at |
| `stream_class` | `ambient`, `normal`, `urgent` — advice to the game |
| `tags` | free-form |

`loudness` and `stream_class` are **documentation, not mechanism**. The runtime
arbitrates by volume nibble and stream order and the toolkit adds nothing to
that (HMP-2 §8 forbids introducing a new priority system). The bands exist so
that the relative loudness of the whole set is a reviewable property rather than
twenty independent decisions.

### Steps

| Step | Meaning |
|---|---|
| `pulse1`/`pulse2` `note=` `volume=` `duty=` | set pulse channel state |
| `triangle` `note=` `gate=` | set triangle state (gate, not level) |
| `noise` `period=` `volume=` `mode=` | set noise state |
| `wait N` | hold the state established so far for N frames |
| `glide <ch> to=<note\|period> frames=N` | sweep the pitch over N frames |
| `ramp <ch> to=<volume> frames=N` | sweep the volume over N frames |
| `off <ch>` | release the channel back to the music |

An effect that never waits is refused: every write would land on one frame and
the effect would end before anything was heard.

## The target format, derived from the runtime that consumes it

Read out of `famistudio_sfx_init`, `famistudio_sfx_play` and
`famistudio_sfx_update`:

- the data begins with **one word** pointing at the effect pointer table (a PAL
  build would carry a second, which is why the indirection exists);
- `sfx_play` takes an effect number in `A`, doubles it, and reads a word;
- a stream is then: `$80+n, v` writes `v` into output-buffer **slot** `n`;
  `1..127` holds; `$00` ends the effect;
- the slots are the engine's own output buffer:

| Slot | Register |
|--:|---|
| 0, 1, 2 | pulse 1 volume, period low, period high |
| 3, 4, 5 | pulse 2 volume, period low, period high |
| 6, 7, 8 | triangle linear counter, period low, period high |
| 9, 10 | noise volume, noise period |

### How long a hold byte holds — traced, not assumed

This is the exact class of off-by-one that cost HMP-1 a defect in the *music*
stream, so it was traced rather than inferred by analogy.

`@store_repeat` writes the byte into `famistudio_sfx_repeat` and then mixes. On
each later frame `sfx_update` does `lda repeat / beq @no_repeat / dec repeat /
bne @update_buf`. So with a hold byte of N:

```
frame F            the writes before it are applied, and mixed
frames F+1..F+N-1  paused, state still mixed      (N-1 frames)
frame F+N          the NEXT bytes are read
```

The state stands for **exactly N frames**. Unlike the music stream's empty-row
byte there is no `+1`, because the hold byte does not itself consume a row — the
writes on frame F do. A test asserts the frame count a compiled effect occupies.

## What the format cannot do, and therefore does not offer

- **No hardware pitch sweep.** The output buffer has no slot for `$4001` or
  `$4005`, so an effect stream cannot reach the APU's sweep units at all. A
  `glide` expands into **per-frame period writes** and is named `glide` rather
  than `sweep` so the distinction stays visible in the source. (The runtime does
  drive the sweep unit for smooth vibrato, which this project keeps disabled.)
- **No `$400F`.** Slot 10 is `$400E` only, so an effect cannot reload the noise
  length counter. Every noise effect therefore sets the halt bit in its volume
  byte, which the compiler does unconditionally.
- **No DPCM.** Not authorised, and the buffer has no slot for it.
- **No triangle volume.** Slot 6 is the linear counter load register; the effect
  wins the triangle whenever that slot is nonzero. A `volume=` on a triangle
  step is refused and directs the author to `gate=`.

### Glide semantics

Interpolation is **inclusive and linear in period space**: the first of the N
frames carries the start value and the last carries the target. Period space
rather than semitone space because a linear period sweep is what the hardware
does when driven a frame at a time, and is what a listener hears as a smooth
slide.

Two defects were found here by measurement and are regression-tested:

1. the glide re-read its start value on every iteration, compounding into an
   ease-out that arrived a frame early — a linear 2→9 over six frames produced
   `2, 3, 5, 7, 9, 9` instead of `2, 3, 5, 6, 8, 9`;
2. a `set` immediately followed by a `glide` emitted two writes to one slot on
   one frame, of which only the second could ever be heard.

The pulse period's **high byte is written only when it changes**
(`cmp famistudio_pulse1_prev / beq`), so a pulse glide inside one 256-period
page never resets the phase; a page crossing writes it and is verified.

## Arbitration is the runtime's, unchanged

Read off `@update_buf`:

- on **pulse 1, pulse 2 and noise** the effect's volume nibble is compared with
  the music's and the effect wins when it is **greater than or equal** — `bcc`
  branches away only when the effect is strictly quieter, so **ties go to the
  effect**;
- on the **triangle** there is no comparison at all: the effect wins whenever
  its triangle slot is nonzero, because the triangle has no volume to compare;
- streams are mixed in ascending order CH0, CH1, … each against the **running**
  output buffer, so a **higher-numbered stream beats a lower-numbered one on a
  tie**. Effective priority on pulse and noise is therefore
  `(volume, stream index)`, lexicographically;
- **restoration is automatic and needs no mechanism**: the music rewrites the
  whole output buffer every frame before any effect is mixed into it, so an
  effect that ends simply stops winning.

### Stream assignment vs. game priority vs. runtime arbitration

HMP-2 §8 asks for these three to be distinguished:

| Layer | Who owns it | What it does |
|---|---|---|
| **Stream assignment** | the game, at the call site | which of the two hardware streams an effect plays on. Two effects on one stream replace each other; on different streams they coexist. |
| **Game-level priority** | the game | whether to fire an effect at all, and which to drop when several want the same moment. Nothing in the runtime or this toolkit implements this. |
| **Runtime arbitration** | the runtime | per channel, per frame, by volume nibble then stream order, as above. Not configurable and not modified. |

`stream_class` in this format is advice to the first layer. It is not the third.

## Qualification

`tools/sfx_oracle.py` drives `bench/src/sfxtest.s`, which takes its orders from
a RAM mailbox so the host controls exactly when an effect starts. Checked:

- **duration** — each effect sounds for about as long as its compiled stream
  says, with the music stopped;
- **termination** — the channel is silent afterwards;
- **replacement** — a second effect on the same stream leaves the registers
  matching that effect played alone, and differing from the first played alone;
- **concurrency** — two effects on two streams, on different channels, are both
  sounding;
- **music interruption and restoration** — the registers differ from a
  music-only run while the effect plays and agree again afterwards;
- **invalid identifier** — an out-of-range index is reported, not assumed.

Three of those are **differential**: two machines run from reset through
byte-identical input except the one trigger, compared register for register. A
count-based check cannot work, because the runtime writes every APU register
every frame whether or not an effect is mixed — the count is identical either
way, so a write-count check would pass on empty effect data.

### Declared blind spots

- the loudness of a **triangle** effect, since the triangle slot is a gate and
  its arbitration has no comparison;
- **analogue output** — the emulator models registers and timing, not the APU's
  mixer. Nothing here is evidence about how an effect sounds; that gap is
  HMP-5's;
- **arbitration at equal volume** is verified by reading the runtime, not by
  listening.

## Limits

| Limit | Value | Source |
|---|--:|---|
| effects per bank | 128 | `sfx_play` takes 0–127 |
| hold byte | 1–127 | 0 is end-of-effect |
| streams | 2 | this project's configuration |
| current library | 22 effects, 750 B + 46 B table | measured |
