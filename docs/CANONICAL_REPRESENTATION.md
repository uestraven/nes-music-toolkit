# NMT-IR v2 — the canonical music representation

**Status: implemented and in use.** `nmt/ir.py` is the implementation; every
emitter, the APU renderer, the CPU budget gate and the playback oracles are
written against it and know nothing about the composition language.

---

## 1. What v2 changed, and why

v1 was a flat per-channel event list in absolute frames. It worked, and it
discarded the one thing both target playback engines can exploit: **pattern
structure**. The measured consequence at HMP-0 was that benchmark 3 — built
from three reusable phrases and a repeat block — compiled to the *largest*
music data of any non-stress scenario, because neither emitter could reach the
engines' pattern-reference opcodes.

v2 keeps the structure. A channel is a **timeline of items**; an item is either
a run of inline events or a **call** to a named phrase with a repeat count.

| | v1 | v2 |
|---|---|---|
| Channel | `[Event]` in absolute frames | `[Item]`, a timeline |
| Pattern structure | discarded at parse time | **preserved to the emitter** |
| Phrase ownership | — | each phrase belongs to exactly one channel |
| Loop | an absolute frame | an absolute frame, **validated to fall on an item boundary** |
| Release | — | `Event.release_at`, frames into a note |
| Volume slides | — | a `volume_slide` event |
| Event kinds | open | **closed**, with a per-channel support table |
| Version handling | refuse anything else | refuse, **except v1, which migrates** |

A consumer that does not want the structure calls `flatten()` and gets exactly
what v1 gave it. That is the one implementation of the derivation; nothing else
re-does the arithmetic.

---

## 2. The model

```
Score
├── metadata: title, author, asset_id, source_revision, time_signature, key,
│             ticks_per_beat, tempo_bpm, length_frames, loop_frame, notes
├── instruments: [Instrument]              referenced BY NAME
├── phrases:     {"name@channel": Phrase}  each owned by one channel
└── channels:    {channel: [Item]}         a timeline per channel

Instrument  name, wave, volume/duty/arpeggio/pitch Envelopes, pitch_relative
Envelope    values, loop, release
Phrase      name, channel, length_frames, events (LOCAL frames)
Item        kind="events": length_frames, events (LOCAL frames)
            kind="call":   length_frames, phrase, repeat
Event       frame, kind, note, duration, instrument, value, depth, speed,
            offsets, release_at
```

### 2.1 Event kinds, and which channels accept them

The set is **closed**, so a typo is an error rather than a silently ignored
event, and each kind declares the channels on which it is meaningful. A
`volume` event on the triangle is refused, because the triangle has no volume
control; a `slide` on the noise channel is refused, because the noise channel
has no pitch table and a period slide there is a different hardware operation.

| Kind | Channels | Carries |
|---|---|---|
| `note` | all | `note` (MIDI, or a 0–15 period index on noise), `duration`, optional `release_at` |
| `rest` | all | `duration` |
| `release` | all | — |
| `instrument` | all | `instrument` |
| `volume` | pulse 1/2, noise | `value` 0–15 |
| `volume_slide` | pulse 1/2, noise | `value` target, `duration` |
| `duty` | pulse 1/2 | `value` 0–3 |
| `vibrato` | pulse 1/2, triangle | `depth`, `speed` |
| `slide` | pulse 1/2, triangle | `note` target, `duration` |
| `arpeggio` | pulse 1/2, triangle, noise | `offsets` |
| `tempo` | all | `value` in BPM |

**An emitter must refuse a kind it does not implement, by name.** HMP-1 §4
requires an unsupported effect to produce an explicit error rather than
silently disappearing, and `emit_nmtc.py` is the worked example: it refuses
vibrato, slides, the volume track, duty effects, release and channel arpeggio,
which is how `docs/BENCHMARKS.md` can state exactly which benchmarks are
comparable between the two engines.

---

## 3. The rules, and what each one is for

### 3.1 Structure is stored; absolute time is derived

`flatten()` walks the timeline, expanding calls, and returns absolute-frame
events. Consumers that do not care about structure use it and see the v1 view.
`flat_score()` returns a Score whose channels are single inline items, for
consumers that want a Score but not the structure — the FamiStudio text
exporter is one, because its own format has no equivalent of a call.

### 3.2 Frames are integers and the rounding happens once

Musical time is authored in ticks; the mapping onto the 60.0988 Hz NTSC frame
clock is done once, by `FrameClock`, with a rational accumulator over the
ABSOLUTE tick position. Converting each duration independently and rounding
each one drifts; converting the absolute position does not. A test asserts the
error never exceeds half a frame over 64 beats.

### 3.3 Pitch is a MIDI note number

A period is a channel-specific encoding of a pitch and belongs in the emitter,
where the note table lives. The one exception is the noise channel, whose
"note" is the APU period register value 0–15 — because there is no pitch there
to encode, only a register.

### 3.4 A phrase is owned by exactly one channel

HMP-1 §5 requires explicit channel ownership, and it is not bureaucracy: a
noise "pitch" is a period-register index and a pulse pitch is a MIDI note, so
the same phrase placed on both channels means two different things. The key is
`name@channel` and a call that names a phrase not defined for its channel is
refused with the list of what is defined.

### 3.5 The loop point must fall on an item boundary

Both engines implement a loop as a jump to an address in the channel stream.
Jumping into the middle of a phrase reference would resume **without the
reference's own row counter being set**, so the stream would run past the end
of the phrase into whatever follows. The validator refuses it and names the
boundaries that are available.

The front end makes this true by construction: `$` is refused inside a pattern
or a repeat block, and an inline run containing the loop tick is split there.

### 3.6 Phrases are de-duplicated by CONTENT

Two invocations of the same pattern from different octaves, or with different
inherited instruments, produce different events — so they become two
specialised phrases. Content-keying makes that correct with no reasoning about
inherited state at all, and the alternative (name-keying plus a state analysis)
is where a subtle wrong answer would live.

**Inherited state is the engine's, not the IR's.** A phrase that does not
select an instrument inherits whichever one the channel last selected, and that
is correct at every call site because the engine keeps it in RAM. The emitter's
one obligation is not to elide a redundant byte ACROSS an item boundary, which
would be right at the call site it was compiled against and wrong at the
others.

### 3.7 A call's length is stored, not recomputed

`Item.length_frames` for a call must equal `phrase.length_frames * repeat`, and
the validator checks it. Storing it means a malformed IR is caught rather than
silently retiming the score.

---

## 4. Serialisation and versioning

`to_json()` writes `nmt_ir_version: 2` and sorts every key, so the output is
deterministic. `from_json()` refuses any other version **except v1**, which it
migrates.

### 4.1 The v1 migration, and the honest statement of its limit

`migrate_v1` turns each v1 channel into one inline events item and, if the
score looped, splits that item at the loop point so the loop still lands on a
boundary. It **does not recover pattern structure**, because the structure was
discarded when the v1 file was written and cannot be invented back. The
migrated score carries a note saying so.

> **A v1 file recompiled from its own COMPOSITION SOURCE regains its pattern
> structure. A v1 JSON file migrated in place does not.** Recompiling is the
> recommended migration and takes one command; migration exists for archived IR
> whose source is gone.

### 4.2 Breaking changes from v1

| Change | Effect on a v1 consumer |
|---|---|
| `channels` holds items, not events | **breaking.** Use `flatten()` for the old view |
| `phrases` added | additive |
| `Event.release_at` added | additive |
| `volume_slide` event kind added | additive |
| Event kinds are now a closed set with per-channel support | **breaking** for an IR that used an undeclared kind; none did |
| Envelope `release` now requires a `loop` before it | **breaking** for an envelope that had one without the other; the engine could not play those anyway |

Nothing in the composition language broke: every HMP-0 score compiles and
benchmark 1 compiles to the same frames, durations and pitches it did at
HMP-0, which a test pins.

---

## 5. What is deliberately NOT in the IR

* **No engine-specific anything.** No opcode, no period, no bank, no register.
* **No derived values.** The APU period for a note is computed by the emitter
  from the note table; caching it here would be a second place for the mapping
  to be wrong.
* **No nested phrases.** Both target engines keep a single return pointer per
  channel, so a phrase may not contain a call. The IR's phrases hold events
  only, which makes that structural rather than a rule anyone has to remember.
* **No per-channel tempo.** Tempo is a property of the score; two channels
  disagreeing is refused by the front end.
* **No sound effects.** They are a separate data stream in both engines and a
  front end for them is HMP-2.
