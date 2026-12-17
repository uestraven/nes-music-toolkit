# FamiStudio interoperability assessment

**Work Package D.** The recommended strategy is stated first; the evidence and
the limitations follow.

> **Superseded in part by HMP-4.** This document was written during HMP-2,
> when nothing could read FamiStudio Text back. The import direction now
> exists (`nmt/import_fstext.py`), the round trip is measured
> (`nmt/compare.py`), and the per-feature statuses have moved to
> **`docs/FAMISTUDIO_COMPATIBILITY.md`**, which is the authoritative matrix.
> Read that for current status; read this for the reasoning behind the policy,
> which has not changed. Statements below about the import direction not
> existing are **historical**, and §3.2's central warning stands: the
> application has still never been executed.

---

## 1. The policy

**NMT-MML is the authoritative source format. FamiStudio is a visual editing
and auditioning tool. The interchange is the FamiStudio Text format, and the
round trip is supported for what is heard, not for the editor's grid.**

HMP-0 §9 requires that a visually edited file must not silently lose
significant musical information, and that where lossless round-trip conversion
is impractical an explicit supported subset or an authoritative source-format
policy be proposed. This is both: an authoritative source-format policy **and**
a named supported subset.

### 1.1 What each direction is for

| Direction | Purpose | Status |
|---|---|---|
| NMT-IR → FamiStudio Text | open a composition in FamiStudio to edit it visually or audition it | **implemented**, `nmt/emit_fstext.py` |
| FamiStudio Text → NMT-IR | bring a visually edited revision back | **implemented in HMP-4**, `nmt/import_fstext.py` |
| NMT-IR → FamiStudio Sound Engine data | **the production path** | **implemented and measured**, `nmt/emit_famistudio.py` |
| FamiStudio binary `.fms` | — | **not implemented, not recommended** |
| FamiStudio CLI in the build | — | **not required** |

The production path does not pass through FamiStudio at all. That is the whole
point of the hybrid architecture: the toolkit emits the sound engine's data
format directly, so FamiStudio is a convenience for humans rather than a build
dependency.

---

## 2. Why the text format and not the project format

HMP-0 §9 forbids committing to maintain an undocumented proprietary file parser
without demonstrating necessity. Nothing demonstrates it.

| | FamiStudio Text (`.txt`) | FamiStudio project (`.fms`) |
|---|---|---|
| Specification | the reader and writer are both in the open-source tree (`FamiStudio/Source/IO/FamistudioTextFile.cs`) | binary, versioned, no specification |
| Stability | line-oriented and attribute-named, so an unknown attribute is ignorable | a field reorder is a silent misparse |
| Cost to maintain | moderate | high, and unbounded |
| Documented as interchange | yes | no |

The text format is also what FamiStudio's own import/export dialog and CLI
offer, so nothing unusual is being asked of the application.

---

## 3. Implementation status, honestly

### 3.1 What exists

`nmt/emit_fstext.py` writes `Project`, `Instrument`, `Envelope`, `Song`,
`Channel`, `Pattern`, `Note` and `PatternInstance` lines. Field semantics were
read from **both** the writer and the reader at FamiStudio revision
`5695ff65d22acbc40f862c5142a643e5ccb8c9bc` on 2026-12-16, with the **reader**
treated as authoritative for anything the writer leaves ambiguous — because the
reader is what will consume the output.

Four structural facts the reader settled:

* `Note Time` and `Note Duration` are in **frames** within a pattern, not rows.
  The `PatternLength` attribute is divided by `NoteLength` on the way out and
  multiplied again on the way in; the note times are not.
* `Envelope Type` takes the internal names `Volume`, `Arpeggio`, `Pitch`,
  `DutyCycle`, with `Loop`, `Release` and `Relative` as optional attributes and
  `Values` as a comma-separated list.
* `Channel Type` takes `Square1`, `Square2`, `Triangle`, `Noise`, `DPCM`.
* A pattern must be both **declared** (`Pattern Name=`) and **instanced**
  (`PatternInstance Time= Pattern=`); a declared-but-uninstanced pattern is
  silently absent from playback. A test asserts the two sets are equal.

### 3.2 What has not been verified, and it is the biggest gap in the package

**No file this exporter produced has ever been opened by FamiStudio.** The
sandbox refused to execute the downloaded release binary, so the application
could not be run at all.

What the tests assert is the **shape** of the output against the format's own
parsing rules. That is evidence about the format. It is **not** evidence that
FamiStudio accepts the file, and the two must not be conflated.

**HMP-4 cannot be considered started until a generated file has been opened in
FamiStudio and compared.** That needs authorisation to run a third-party
application in a controlled environment, which is authorisation requirement 5
in the feasibility report.

**HMP-4 update.** The application still cannot be executed — the blocker is
recorded with evidence in `docs/evidence/hmp4/WP_A_BLOCKED.json` and
HMP-4-R1 authorised continuing without it. Reading the reader line by line
then found a defect that proves this section's point exactly: the exporter
emitted `Copyright=""`, which FamiStudio's `AttributeRegex` cannot match, so
the application would have discarded the `Project` line and **not recognised
any file this exporter had ever produced as FamiStudio Text**. Shape-level
evidence found it; only the application could have found it sooner.

---

## 4. The supported subset, and what falls outside it

### 4.1 Preserved exactly

| | |
|---|---|
| Note pitch and timing | **frame-exact**. Every event exports on the frame it was authored on |
| Note duration | frame-exact |
| Instrument assignment | by name |
| Volume, duty, arpeggio and pitch envelopes | values, loop point, release point and the relative-pitch flag |
| Channel volume track | `Volume` attribute |
| Duty-cycle override | `DutyCycle` attribute |
| Vibrato | `VibratoDepth` and `VibratoSpeed` |
| Slide target | `SlideTarget` |
| Loop point | `LoopPoint`, at pattern granularity |
| Title, author | `Project` attributes |

### 4.2 Lossy, and it is a grid loss rather than a timing loss

**The editor's tempo grid is not reconstructed.** FamiStudio's grid is a
`NoteLength` in frames plus a `Groove`, and an arbitrary BPM does not divide
into a whole number of frames per row — 120 BPM gives 7.51 frames per
sixteenth. FamiStudio solves that with an uneven groove chosen by an iterative
optimiser (`TempoUtils.GetTempoEnvelope`, a hundred-iteration cost-minimising
search over which frames to skip or double). This exporter does not reproduce
that optimiser.

Instead it exports `NoteLength=1` and `Groove="1"`. The consequences:

* **every note sounds exactly as composed**, because every note time is
  frame-exact and a one-frame grid can express any frame;
* **FamiStudio's displayed BPM and note length read as a one-frame grid**, so
  the piano roll's gridlines will not line up with the beat;
* **a round trip preserves what is heard and discards the editor's grid.**

This is the named exclusion from the supported subset. Reproducing the groove
optimiser is possible and is HMP-4 scope if visual editing turns out to need
the grid; it is a host-side change with no effect on the production path.

### 4.3 Dropped rather than approximated

| Feature | Why |
|---|---|
| **Note release events** | the format carries `Release` as an offset *within* a note, not as a standalone event, and NMT-IR models it as an event. Mapping one onto the other needs the note's extent, which HMP-4 should do properly |
| **Channel arpeggio overrides** | the format expresses these as a named `Arpeggio` object referenced per note; NMT-IR carries an inline offset list. The mapping is mechanical and is HMP-4 scope |
| **Tempo changes** | song-level in the format, event-level in NMT-IR |
| **DPCM** | not used |

**Dropped, not approximated, is deliberate.** An approximated release point
would produce a file that opens, plays nearly right, and is wrong in a way
nobody notices until it has been edited and brought back.

### 4.4 The reverse direction's known hazards

For HMP-4, recorded now while the reader is fresh:

1. **A `Note` line with no `Value` is an effect-only event**, and the reader
   calls `GetOrCreateNoteAt` regardless. An importer that assumed every `Note`
   line carried a pitch would invent notes.
2. **`PatternCustomSettings` can change the length, groove and beat of an
   individual pattern.** An importer that read only the `Song` line's defaults
   would mistime everything after the first custom pattern.
3. **A pattern may be instanced at several times.** The importer must expand
   the instances, which is also the opportunity to recover the pattern
   structure NMT-IR v1 throws away.
4. **FamiStudio supports expansion audio and this project does not.** An
   imported project declaring `Expansions=` must be refused with the reason,
   not partially imported.

---

## 5. The direct data path — the part that matters most

`nmt/emit_famistudio.py` writes the sound engine's binary music data as ca65
source, with no FamiStudio involvement. This is what makes the hybrid
architecture real and it is fully exercised: nine of the eleven benchmark ROMs
run it.

The format is not published as a specification. Every field was derived from
two authoritative sources read together, with the **engine** winning any
disagreement because the engine is what runs:

* `SoundEngine/famistudio_ca65.s` — the consumer;
* `FamiStudio/Source/IO/FamitoneMusicFile.cs` — the producer, which fixes the
  conventions the engine leaves open.

### 5.1 What was derived, and the evidence for each

| Element | Derivation | Cross-check |
|---|---|---|
| Header: song count, instrument pointer, `samples-4`, five channel pointers, tempo-envelope pointer | `famistudio_init` reads offsets 1–4; `OutputHeader` writes them | the sample-list pointer is read **unconditionally**, so the label must exist even with DPCM off |
| Note byte = `note_index − 12` | `@common_note` adds 12 with carry set | `SingleByteNoteMin = 12` in the exporter |
| `note_index = MIDI − 23` | index 1 is period 3419 = 32.71 Hz = C1 = MIDI 24 | **all 96 entries** of the recomputed table match the shipped `.bin` byte for byte — `HostFamiStudioEmitter` asserts it |
| Triangle sounds an octave below | one table, divisor 32 instead of 16 | the emitted `$400A`/`$400B` period is compared against the intended frequency by `EmulatedPlaybackPitch` |
| Noise period = `(note_index & $0F) EOR $0F` | the `and #$0f / eor #$0f` pair in the channel update | — |
| Instrument record = four envelope words | `OutputInstruments` | — |
| Envelope encoding: value+192, RLE counts 1–127, `$00` + loop index | `ProcessEnvelope`; the engine's `@env_read_value` | `HostFamiStudioEmitter` pins the default envelopes byte for byte |
| Volume envelopes carry a leading release pointer; pitch envelopes a leading type byte; arpeggio and duty neither | the `allowReleases` / `newPitchEnvelope` arguments | the four hand-written default envelopes in the exporter confirm the shapes |
| Vibrato is a pitch-envelope override | `OpcodeOverridePitchEnv` + `CreateVibratoEnvelope` | both lookup tables reproduced; a test asserts length and amplitude |
| SFX stream: a word to the table, then `$80+slot, value` / wait / `$00` | `famistudio_sfx_init`, `_play`, `_update` | measured playing in benchmark 5 |

### 5.2 Two defects found by deriving rather than assuming

**`@opcode_end_song` sets the pause flag and falls through to `@read_byte`.**
It consumes one more byte in the same call, so a bare end-of-song terminator at
the end of a segment executes whatever the linker put next. Measured: the DPCM
build died on `undocumented opcode $FF at $6000`, which is PRG-RAM. The emitter
now parks a loop immediately after any terminator.

**The engine writes note-table periods without checking they fit the APU's
eleven-bit timer.** The shipped table's low entries exceed 2047; the low byte
lands and the high bits are dropped, and the note plays about two octaves
wrong. The emitter refuses such a note and names the playable range.

### 5.3 Bounds of the direct emitter

* **NTSC only.** In FamiStudio tempo mode the tempo envelope exists solely to
  skip or double a frame when a song plays on the other region's hardware; on
  NTSC `famistudio_tempo_frame_lookup[0]` is 1 and the engine stores a frame
  count of 1 on every path, so the envelope's **content** cannot affect NTSC
  playback — only its well-formedness can. A PAL or dual-region build would
  need the groove optimiser. HMP-0 §3 fixes the target as NTSC.
* **No DPCM, no expansion audio.**
* ~~Pattern references unused.~~ **Implemented in HMP-1.** NMT-IR v2 keeps the
  structure and the emitter emits `OpcodeSetReference` with the row count the
  engine's one-byte `chn_ref_len` requires. Measured saving in
  `docs/BENCHMARKS.md` §4.1a.
* ~~Tempo changes, volume slides and several effect opcodes unimplemented.~~
  **Implemented in HMP-1.** Tempo changes are realised as note durations, which
  is what FamiStudio tempo mode means by tempo; volume slides, note release and
  the remaining effect opcodes are emitted and verified by playback oracles.
  `docs/COMPATIBILITY_MATRIX.md` is the full table.
* **Smooth vibrato is deliberately off**, because it changes the pulse period
  through the sweep unit and leaves `$4003` stale, so no register-level oracle
  can observe the resulting pitch. `docs/COMPATIBILITY_MATRIX.md` §5.

---

## 6. Command-line processing

FamiStudio's CLI (`FamiStudio <input> <command> <output> [-options]`) supports
`wav-export`, `nsf-export`, `famitracker-txt-export`, `famitone2-export` and
the FamiStudio text formats, per `Docs/docs/cmdline.md`. It would be a
reasonable auditioning path.

**It is not in the recommended architecture.** It would make a 34 MB .NET
application a build dependency for a job the toolkit already does — and the
HMP-0 environment could not run it, which is itself a demonstration of the
fragility. If HMP-5 wants WAV or NSF from FamiStudio rather than from the real
ROM, that is a reviewing convenience and must not become a production step.

---

## 7. Summary against §9's questions

| Question | Answer |
|---|---|
| Native project import and export | **Not recommended.** Undocumented binary format; §9 of the mandate forbids committing to one without necessity |
| Documented text interchange formats | **Recommended and implemented one-way.** FamiStudio Text |
| Command-line processing | Available, assessed, **not adopted** |
| Music and sound effect export | Music **implemented**; sound effects hand-authored, front end is HMP-2 |
| Instrument interchange | **Implemented** — envelopes with loop, release and the relative flag |
| Pattern preservation | **Lost in NMT-IR v1.** Both engines support references; HMP-1 fixes the IR |
| Timing and tempo preservation | Timing **frame-exact**; the editor's tempo **grid** is not reconstructed |
| Effect preservation | Volume, duty, vibrato and slide preserved; release and channel arpeggio **dropped** |
| Bidirectional editing feasibility | **Feasible, not implemented, not verified.** §3.2 and §4.4 |
| Lossy conversions identified | §4.2 and §4.3 |
| Explicit supported subset where round-trip is impractical | §4, with the grid loss as the one named exclusion |
