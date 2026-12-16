# Compatibility matrix — NMT-MML, NMT-IR and the runtime

**Work Package C deliverable.** What each layer supports, and what happens when
one of them does not. The rule throughout is HMP-1 §4's: an unsupported feature
produces an **explicit error**, never silence.

Legend:

| | |
|---|---|
| **yes** | implemented and exercised by at least one diagnostic composition |
| **refused** | detected and rejected with a message naming the feature |
| **n/a** | not meaningful on that channel or in that layer |
| — | not implemented in that layer |

---

## 1. Musical features

| Feature | NMT-MML | NMT-IR v2 | FamiStudio back end | NMT-C back end | Oracle |
|---|---|---|---|---|---|
| Notes | `c d e f g a b`, accidentals | `note` | yes | yes | `pitches`, `note_onsets` |
| Rests | `r`, `p` | `rest` | yes | yes | `rests` |
| Noise pitches | `n0`–`n15` | `note` on `noise` | yes | yes | `pitches` |
| Octaves, absolute | `o0`–`o8` | — (resolved to MIDI) | n/a | n/a | — |
| Octaves, relative | `<`, `>` | — | n/a | n/a | — |
| Octaves, LilyPond-style | `#OCTAVE_MODE relative`, `'` and `,` | — | n/a | n/a | — |
| Default note length | `l1`–`l64` | — | n/a | n/a | — |
| Explicit length | `4`, `8.`, `%N` | `duration` | yes | yes | `note_onsets` |
| Dotted notes | `.` | `duration` | yes | yes | `note_onsets` |
| Ties | `&` | `duration` | yes | yes | `note_onsets` |
| Instruments | `@Name` | `instrument` | yes | yes | `instrument_switching` |
| Volume envelope | `volume = …` | `Instrument.volume` | yes | yes | `volume_envelope` |
| Duty envelope | `duty = …` | `Instrument.duty` | yes | **refused** (one fixed duty) | `duty_envelope` |
| Arpeggio envelope | `arpeggio = …` | `Instrument.arpeggio` | yes | yes | `arpeggio` |
| Pitch envelope | `pitch = …`, `pitch_mode` | `Instrument.pitch` | yes | **refused** | — |
| Envelope loop point | `\| loop N` | `Envelope.loop` | yes | yes | `volume_envelope` |
| Envelope release point | `\| release N` | `Envelope.release` | yes | **refused** | `release` |
| Note release | `c2^8`, bare `^` | `release_at`, `release` | yes | **refused** | `release` |
| Channel volume track | `v0`–`v15` | `volume` | yes | **refused** | — |
| Volume slides | `v4:8` | `volume_slide` | yes | **refused** | — |
| Duty-cycle effect | `w0`–`w3` | `duty` | yes | **refused** | `duty_envelope` |
| Vibrato | `~depth,speed` | `vibrato` | yes | **refused** | `vibrato` |
| Pitch slides | `/note` | `slide` | yes | **refused** | `slides` |
| Channel arpeggio override | `*0,4,7` | `arpeggio` | yes | **refused** | `arpeggio` |
| Patterns | `@pattern … end` | `Phrase` + `call` | **yes, as references** | **yes, as calls** | `phrase_reuse` |
| Finite repetition | `[ … ]*n` | `Item.repeat` | yes | yes | `phrase_reuse` |
| Song looping | `$` | `loop_frame` | yes | yes | `loop` |
| Tempo | `#TEMPO`, `t` | `tempo`, durations | **yes, as durations** | yes, as durations | `tempo` |
| Frame grid | `#FRAME_GRID on` | realised tempo | n/a | n/a | — |
| Time signature | `#TIME` | `time_signature` | n/a | n/a | — |
| Bar check | `\|` | — | n/a | n/a | — |
| Metadata | `#TITLE`, `#AUTHOR`, `#ASSET_ID`, `#NOTE` | carried | comments | comments | — |
| DPCM | — | `dpcm` channel | **refused** | **refused** | — |
| Expansion audio | — | — | — | — | — |

---

## 2. Channel support

A feature that is not meaningful on a channel is refused by the IR validator,
not by the emitter, so every consumer agrees.

| | Pulse 1 | Pulse 2 | Triangle | Noise | DPCM |
|---|---|---|---|---|---|
| Notes, rests, instruments, release | yes | yes | yes | yes | refused |
| Volume track, volume slides | yes | yes | **n/a** — no volume control | yes | n/a |
| Duty | yes | yes | n/a | n/a | n/a |
| Vibrato, pitch slides | yes | yes | yes | **n/a** — no pitch table | n/a |
| Arpeggio | yes | yes | yes | yes | n/a |
| Written pitch is the sounding pitch | yes | yes | **yes** — the emitter shifts twelve semitones | n/a | n/a |

---

## 3. Resource limits, checked rather than assumed

| Limit | Value | Where it comes from | What happens |
|---|---|---|---|
| Instruments | 64 | the engine without `FAMISTUDIO_USE_INSTRUMENT_EXTENDED_RANGE` | refused, naming the flag that raises it |
| Rows per phrase reference | 255 | `famistudio_chn_ref_len` is one byte | refused, "split the phrase" |
| Empty rows per byte | 64 frames | `$80 \| (count << 1) \| 1`; count is six bits | chunked automatically |
| Pulse / triangle period | 11 bits, ≤ 2047 | the APU timer | refused, naming the lowest playable MIDI note per channel |
| Noise period | 4 bits, 0–15 | the APU noise register | refused by the front end |
| Envelope value | −64…63 | the engine's signed envelope byte | clamped by the encoder, range-checked by the IR |
| Volume | 0–15 | the APU volume field | refused by the IR |
| Slide step | signed byte | the engine's `slide_step` | refused, "lengthen the slide" |
| Volume-slide step | signed byte | the engine's `volume_slide_step` | refused, "lengthen the slide" |
| Music data budget | caller's choice | the bank it must fit | refused, with the byte breakdown |
| Per-frame audio service | **3,500 cycles** | HMP-1 §7 | **the track is rejected**, naming the frame and the event |

---

## 4. Pointer and index bounds

Every index that reaches a table dereference is checked before it is used. The
host project has the `ent_def` hazard on record: an id that reaches a table
without a bounds check is uncontrolled execution, not a wrong answer.

| Index | Bound | Checked in |
|---|---|---|
| Instrument index | < 64, and < the instrument count | `instrument_index` raises on an unknown name; the count is checked before emission |
| Note-table index | 1–96, and the period must fit 11 bits | `_note_byte`, both slide endpoints too |
| Noise period index | 0–15 | the front end and the IR validator |
| Envelope loop / release index | within the envelope | `Envelope.validate` |
| Phrase reference | the phrase must exist FOR THAT CHANNEL | `Score.validate` |
| Reference row count | ≤ 255 | the emitter, per phrase |
| Loop target | must be an item boundary | `Score.validate` |

---

## 5. What the runtime does that the toolkit deliberately does not use

| Runtime feature | Status | Why |
|---|---|---|
| `FAMISTUDIO_CFG_SMOOTH_VIBRATO` | **off** | it changes the pulse period through the sweep unit, so `$4003` is never written and both the oracle and the APU renderer read a stale period. Measured: a note read as 238 Hz against the 523 Hz the score asked for, and the note was correct — the observation was not. It also writes `$4017` during playback, which the host engine's contract does not anticipate. Priced at +98 bytes of PRG and +12 median cycles |
| `FAMISTUDIO_CFG_DPCM_SUPPORT` | **off** | a sample must live in a fixed bank and there is no room; priced at +105 bytes |
| `FAMISTUDIO_CFG_THREAD` | **off** | it exists for calling `sfx_play` from a different thread than the update; the integration calls both from the main thread |
| `FAMISTUDIO_CFG_PAL_SUPPORT` | **off** | the hardware contract is NTSC |
| `FAMISTUDIO_USE_FAMITRACKER_TEMPO` | **off** | FamiStudio tempo mode expresses tempo as note durations, which is what the frame clock already produces |
| Expansion audio | **off** | not authorised |
| `famistudio_music_pause` | available, unused | the integration contract specifies `music_pause`; nothing in the toolkit needs it yet |
| Tempo envelopes | emitted as a well-formed stub | on NTSC the engine stores a frame count of 1 on every path, so the envelope's content cannot affect playback. A PAL build would need FamiStudio's tempo-envelope optimiser, which this toolkit does not reimplement |

---

## 6. FamiStudio application compatibility

**Not claimed.** HMP-1 §6 is explicit that compatibility with the FamiStudio
graphical application must not be claimed until application-level verification
has been performed, and it has not: running the application was blocked in the
HMP-0 environment and was not attempted in HMP-1. The FamiStudio Text exporter
follows the format's own reader field for field, which is evidence about the
format and **not** evidence that the application accepts the file.

`docs/FAMISTUDIO_INTEROP.md` §3.2 states what remains unverified and §4.4
records the hazards an importer will meet.
