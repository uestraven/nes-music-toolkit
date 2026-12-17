# NMT-INST v1 — the instrument definition standard

Implementation: `nmt/instrument.py`. Library: `instruments/`.
Catalogue: `docs/INSTRUMENT_CATALOG.md` (generated).

## Why it is a separate format and a separate file

An `@instrument` block inside a composition is owned by that composition. A
soundtrack wants the opposite: one definition of "the clear lead" that twenty
tracks reference, so that approving, rejecting or refining it is one edit rather
than twenty. An instrument library is therefore its own artifact with its own
version directive, and a composition imports from it with `#IMPORT`.

The envelope syntax is identical to the composition language's, and the parser
for it lives in `nmt/instrument.py` and is called by `nmt/mml.py`, so the two
cannot drift apart. A test asserts that an envelope written in an `@instrument`
block and the same envelope written in a `.nmtinst` file produce the same
object.

## File shape

```
#INSTRUMENT_FORMAT 1
#LIBRARY "nmt.core.pulse"

@instrument lead.clear
  name         = "Clear Lead"
  role         = "primary melodic lead; the default voice for a main theme"
  description  = "Immediate attack, a short settle onto a strong sustain,
                  and a clean fall when released."
  channels     = pulse1 pulse2
  volume       = 15 15 14 13 12 12 10 7 4 1 0 | loop 4 | release 6
  duty         = 2
  range        = c3 c7
  articulation = sustained
  tags         = lead melody bright
end
```

### Identifiers

`namespace.name`, lowercase, at least one dot. The id is the **stable
identifier**: it is what a composition references, what the compiled data
records, what the catalogue lists and what the Executive quotes when approving
or rejecting an instrument. It is deliberately dotted so that a library reads as
a catalogue and so a whole family can be selected by prefix.

### Fields

| Field | Meaning |
|---|---|
| `name` | display name, shown in the catalogue and on the laboratory ROM |
| `role` | the musical job it exists to do; **required** |
| `description` | prose; may span lines inside one pair of quotes |
| `channels` | which channels it may be selected on; **required** |
| `volume` | volume envelope, 0–15 (a **gate** on the triangle — see below) |
| `duty` | pulse duty envelope, 0–3 |
| `mode` | noise mode envelope, 0–1 (compiles to the duty slot) |
| `arpeggio` | semitone offsets, −63…63 |
| `pitch` | period offsets, −63…63 |
| `pitch_mode` | `absolute` or `relative` |
| `range` | lowest and highest note, or two period indices on noise |
| `articulation` | `sustained`, `plucked`, `percussive`, `gated`, `swelled` |
| `tags` | free-form, for grouping in the catalogue |

### Envelopes

`values | loop N | release N`. The model is **[attack][sustain loop][release
tail]**: `loop` opens the sustain and `release` closes it, so a note held past
its attack repeats `values[loop:release]`, and a released note plays
`values[release:]`. Markers are named rather than positional because a bare
trailing number is exactly the kind of thing both a human and a generating agent
get wrong.

Validated: empty envelopes, out-of-range values, out-of-range markers, a release
without a loop, and a release at or before its loop.

### Multi-line prose

A value that opens with `"` and does not close on the same line continues until
a line ends with `"`. The rule is the quote, not the indentation, and not "a
line that does not look like a field" — that last rule was tried and is unsound:
a description containing the sentence *"the triangle has no volume control"*
begins with a channel name, and the sound effect parser read it as an
instruction. Comment stripping is quote-aware for the same reason, so a
semicolon inside a description is prose.

## What the format refuses, and why

This is the part that earns the format its keep. **A definition must not be able
to describe something the runtime cannot reproduce** (HMP-2 §5). Every rule
below was read out of `third_party/famistudio/famistudio_ca65.s`, from the
`famistudio_update_channel_sound` macro and the tables it indexes.

### The triangle has no volume control

For the triangle the macro writes `famistudio_volume_table[track | env] | $80`
into `$4008`, the linear counter **load** register, with the control/halt bit
set. A nonzero reload sounds at full amplitude; a zero reload is silence;
nothing in between is audible.

So a triangle volume envelope is a **gate**, and the format requires one to be
written as a gate — values 0 and 15 only:

```
volume = 15 15 15 15 15 15 15 15 0 | loop 8     ; eight frames, then silence
volume = 15 12 8 0                              ; REFUSED
```

The refusal names the register and the mechanism. What triangle instruments
vary is therefore **duration and articulation**, not loudness.

### Duty is inert on the triangle

The macro ORs `famistudio_duty_lookup` into the volume register for channel
indices 0, 1 and 3 only. A `duty` on a triangle instrument is refused rather
than silently ignored.

### On noise, "duty" is the mode bit

The noise branch computes `famistudio_duty_lookup[env] << 1 & $80` and ORs it
into `$400E` — bit 7, the mode bit. The lookup table is `$30, $70, $B0, $F0`,
so the four duty values collapse onto mode 0, 1, 0, 1 and **only the low bit
ever mattered**. The format exposes this as `mode` with values 0 and 1, and a
hand-written `duty` on a noise instrument is refused with a message naming
`mode`.

Mode 0 is the full 32,767-step sequence — broadband hiss. Mode 1 is the 93-step
sequence, short enough to be periodic and therefore **pitched**.

### Pitch envelopes are inert on noise

The `idx = 3` branch never calls `famistudio_get_note_pitch`, which is the only
consumer of the pitch envelope. Refused, with a pointer to `arpeggio` instead.

### Arpeggio works on noise, with an inverted sign

The note offset is added before the `and #$0f / eor #$0f`, so the complement
means a **negative** arpeggio value raises the period index and therefore
*lowers* the sound. Falling toms use negative values for that reason, and the
library says so at the point of use, because the sign is not guessable.

### Declared ranges are checked against the hardware floor

The APU timer is eleven bits. The runtime's shipped note table holds periods
below the hardware floor and writes them without checking, so a too-low note
plays about two octaves wrong. The lowest playable note is therefore **A1 (MIDI
33)** on a pulse channel and **A0 (MIDI 21)** on the triangle, and the table
reaches **B8** and **B7** respectively. Those bounds are derived from
`nmt/emit_famistudio.py`'s own constants rather than restated, so the two cannot
disagree.

A note outside its instrument's declared range is a **compile error** naming
both, not a note that plays at a pitch the instrument was never voiced for.

### One instrument targets one kind of channel

An instrument is defined by its envelopes, and a pulse envelope set means
something different on the noise channel. "Compatible with pulse1 and noise" is
not a thing the hardware offers, and is refused.

## Validation summary

| Refused | Message names |
|---|---|
| malformed or duplicate id | both definitions, with file and line |
| missing `name` or `role` | which is missing |
| invalid envelope value | the field, the value and the bound |
| invalid loop or release index | the valid index range |
| release at or before loop | the sustain model |
| triangle volume that is not a gate | `$4008` and the linear counter |
| duty on triangle | the channel indices the macro ORs duty into |
| pitch on noise | `famistudio_get_note_pitch` |
| duty on noise | `mode` |
| mode on a pulse channel | `duty` |
| mixed channel kinds | both channels |
| range below the hardware floor | the lowest playable note |
| range above the note table | the table's top note |
| inverted range | both ends |
| note outside an instrument's range | the note, the range and the instrument |

## Library resolution

`instruments/` is loaded as a whole, in sorted path order. A duplicate id across
two files is an error naming both files and both lines — the alternative, last
one wins, would silently change what every importing composition sounds like.

An unknown id suggests near misses by namespace prefix and then by edit
distance, because a typo in an id is the common error and "no such instrument"
on its own is not actionable.

Only instruments a composition actually references are embedded in its compiled
data, so importing a twenty-three instrument library costs nothing for the
twenty it does not play.

## What this format does not cover

- **DPCM and expansion audio.** Neither is authorised; `channels` admits only
  the four native channels.
- **How an instrument sounds.** Every definition is an artistic candidate
  pending Executive approval. Technical acceptance is not artistic approval.
- **Whether an instrument is a good idea.** The format checks that a definition
  is reproducible, not that it is musical.
