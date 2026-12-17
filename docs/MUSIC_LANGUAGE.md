# NMT-MML v3 — the composition language

## What v3 added (HMP-2)

Every v1 and v2 construct still parses and means the same thing; `#FORMAT 1`,
`2` and `3` are all accepted and record what the author wrote against.

- **Shared instrument libraries.** `#IMPORT instruments` makes an NMT-INST
  library available and `@lead.clear` references an instrument by its stable
  id. Only instruments a composition actually plays are embedded in its
  compiled data, so importing a twenty-three instrument library costs nothing
  for the twenty it does not use. See `docs/INSTRUMENT_FORMAT.md`.
- **Tuplets.** `{c d e}4` plays three notes in the time of one quarter note.
- **Declared instrument ranges are enforced.** A note outside the range its
  instrument declares is an error naming both.
- **Channel compatibility is enforced.** A library instrument may only be
  selected on a channel it declares.

### Imports

```
#IMPORT instruments                     ; a directory of .nmtinst files
#IMPORT instruments/pulse.nmtinst       ; or one file
```

Resolved against the composition's own directory first, then its parent, then
the working directory. A failure names every path tried, because "file not
found" without them is the least useful diagnostic a build can emit.

An instrument declared in the composition with `@instrument` still wins over an
imported one of the same name, so a composition can override a library voice
locally without editing the library.

### Tuplets

```
{c d e}4            three notes in the time of a quarter
{c8 d16 d16}4       mixed written lengths, still totalling a quarter
{c {d e}8 f}4       nested
```

The group is parsed at its **natural** lengths and the result is then scaled
onto the requested total by

```
m(offset) = (offset * total + natural // 2) // natural
```

which is monotone, fixes 0, and satisfies `m(natural) == total` exactly. Each
event's duration is `m(end) - m(start)` rather than a scaled duration, which is
what makes consecutive notes **tile**: the end of one is the start of the next
by construction, so rounding can introduce neither a gap nor an overlap. The
group therefore occupies precisely the time it was asked for, and ordering
cannot change.

Doing it by scaling, rather than by dividing the total by a note count, is what
lets a group mix lengths, contain rests and commands, and nest — all of those
fall out without a special case.

**Quantization is reported.** When a group's members do not land on whole
ticks, the compiler warns, says how many events were quantized, and computes
the exact `#TICKS_PER_BEAT` factor that would remove it. The total duration is
still exact; what quantization costs is *pattern reuse*, because a figure
appearing at two different offsets then compiles to two different tick
patterns. A test follows the computed advice and asserts the warning goes away —
an advisory that does not work is worse than none.

A group too tight for the tick grid — one whose notes would come out shorter
than a single tick — is an error naming `#TICKS_PER_BEAT`, not a silent
collapse.

---

## What v2 added (HMP-1)

**Status: versioned specification, implemented and exercised.** Every construct
below is implemented in `nmt/mml.py` and used by at least one score in
`music/`. Where the language deliberately does not do something, it says so.

| | |
|---|---|
| Language version | **2** (`#FORMAT 2`; `#FORMAT 1` sources still parse) |
| Canonical representation | NMT-IR v2, `docs/CANONICAL_REPRESENTATION.md` |
| Feature support per target | `docs/COMPATIBILITY_MATRIX.md` |


| Addition | Syntax | Why |
|---|---|---|
| Note release | `c2^8`, bare `^` | an expressive instrument's release tail was unreachable |
| Volume slides | `v4:8` | HMP-1 §4 |
| LilyPond-style relative octaves | `#OCTAVE_MODE relative`, `'` and `,` | accumulated `<`/`>` drift sent a HMP-0 benchmark to a pitch the triangle cannot play |
| A frame grid | `#FRAME_GRID on` | a tempo that is not a whole number of frames per beat makes every repetition of a phrase a different length, so none can share compiled data |
| Pattern structure survives | unchanged syntax | `@pattern` and `[…]*n` now become CALLS in the IR rather than being expanded |

**Every v1 construct still parses and means the same thing.** A test asserts
that benchmark 1 compiles to the same frames, durations and pitches it did at
HMP-0.

---

## 1. Why MML

HMP-0 §8 requires that Music Macro Language, symbolic event notation and
existing tracker text formats be considered before a new language is invented.
All three were, and the decision is to **extend MML**.

**For MML.** Its core vocabulary — `c d e f g a b`, `r` for rest, `o` for
octave, `l` for default length, `v` for volume, `<` and `>` for octave steps,
`[…]` for repeats — has been the text notation for chiptune authoring since the
PC-88 era and is in the training distribution of every general language model.
For a system whose composers include AI agents, that prior is the single
largest factor in first-attempt correctness. It is also line- and
token-oriented, so a parse error has a precise position and a revision diff is
readable.

**Against the alternatives.**

* **Pently's score language** (`pently/docs/pentlyas.md`) is the strongest
  existing option and was read in full. It is genuinely better than MML at
  relative octaves, named chords and multiple note-name conventions — and it
  is inseparable from Pently's own engine and tempo model, so adopting it means
  adopting Pently. §5 proposes importing one of its ideas.
* **FamiTracker text** and **FamiStudio text** are row-major machine formats:
  verbose, position-significant, and unreadable as a diff. They are the right
  *interchange* format and the wrong *source* format, which is exactly how this
  architecture uses them (`docs/FAMISTUDIO_INTEROP.md`).
* **A new symbolic event notation** would start with no prior at all, and
  nothing about NES music needs expressing that MML cannot express.

**What is deliberately not inherited from historical MML:** per-dialect
register pokes, hardware-specific `y` commands, and the convention that an
unrecognised character is ignored. Unrecognised input is an error here, with a
line and column.

---

## 2. File structure

```
#DIRECTIVE value          metadata, one per line
@instrument NAME ... end  a reusable instrument definition
@pattern NAME ... end     a reusable phrase
CHANNEL:                  a channel label; its music follows, indented
```

Declarations may appear in any order. A channel may reference an instrument or
pattern declared later in the file, because an author ordering a file musically
should not have to order it for the parser.

A comment runs from `;` to end of line.

### 2.1 Directives

| Directive | Meaning | Default |
|---|---|---|
| `#OCTAVE_MODE mml\|relative` | how a bare note letter picks its octave | `mml` |
| `#FRAME_GRID on\|off` | realise the tempo as a whole number of frames per beat | `off` |
| `#TITLE "…"` | display title | empty |
| `#AUTHOR "…"` | author | empty |
| `#ASSET_ID "…"` | the production asset identity required by mandate §15 | empty |
| `#FORMAT n` | language/IR format version; must match the toolkit's | — |
| `#TEMPO n` | beats per minute | 120 |
| `#TIME n/d` | time signature; used by the bar-line check | 4/4 |
| `#KEY name` | informational only; **the compiler does not transpose** | empty |
| `#TICKS_PER_BEAT n` | internal timing resolution | 48 |
| `#NOTE "…"` | a free-text note carried into the IR; repeatable | — |

`#KEY` is metadata and nothing computes from it. That is deliberate: a key
signature that silently altered written pitches would make a score mean
different things in different files.

### 2.2 Channels

`PULSE1`, `PULSE2`, `TRIANGLE`, `NOISE`, `DPCM`. `SQUARE1`, `SQUARE2`, `TRI`
and `DMC` are accepted as aliases. No expansion-audio channel exists, because
no expansion audio is authorised (mandate §11).

---

## 3. Notes and commands

| Token | Meaning |
|---|---|
| `c d e f g a b` | a note in the current octave |
| `+` `#` after a letter | sharp, repeatable |
| `-` after a letter | flat, repeatable |
| `r` or `p` | rest |
| `n<0-15>` | **noise channel only**: the APU noise period register value. 0 is the highest pitch |
| a number after a note | its length: `4` is a quarter note, `8` an eighth, and so on |
| `.` after a length | dotted; repeatable |
| `%<n>` as a length | an explicit tick count |
| `&` | tie to the next note of the **same** pitch |
| `o<0-8>` | set the octave. `o4 c` is middle C, MIDI 60 |
| `<` `>` | step the octave down / up |
| `l<n>` | set the default note length |
| `v<0-15>` | channel volume track |
| `v<0-15>:<len>` | slide the channel volume to that level over that length |
| `^` | release the sounding note at this point |
| `<note><len>^<len>` | release that far into the note, e.g. `c2^8` |
| `'` `,` | in `relative` mode only: raise or lower by an octave |
| `w<0-3>` | duty-cycle override |
| `t<n>` | tempo change, in BPM |
| `~<depth>,<speed>` | vibrato, each 0–15. `~0,0` turns it off |
| `/<note>` | slide from the sounding note to this one over its length |
| `*<n>[,<n>…]` | channel arpeggio override, in semitones. `*0` clears it |
| `@<NAME>` | select an instrument |
| `NAME` | play a declared pattern |
| `[ … ]*<n>` | repeat a block |
| `$` | the loop point |
| `|` | a bar line, **checked** against `#TIME` |

### 3.1 Two deliberate strictnesses

**A digit after a note letter is its LENGTH.** `c5` is a 1/5 note, not "C in
octave 5". This is the most likely mistake for a human and for an agent, so the
compiler detects it specifically: a length denominator that is not a power of
two is refused with a message that names the octave reading.

```
music/x.nmt:12:4: 5 is not a valid note length: lengths are 1, 2, 4, 8, 16, 32
or 64, optionally dotted, or %N for an explicit tick count. A digit after a note
letter is its LENGTH -- if you meant octave 5, write o5 before the note, or use
< and > to step the octave down and up.
```

**A bar line is a check, not decoration.** `|` asserts that the music before it
fills a whole number of bars, and the error says how far off it is. Two of the
six benchmark scores were corrected by this during HMP-0.

### 3.2 Pattern names

A pattern reference is a bare identifier, so a name that could also be read as
music would be ambiguous. The parser resolves by **longest match against
declared pattern names** before the note letters are considered, and
`@pattern` **refuses** a name matching `^[a-g][+#-]*[0-9]*\.*$` or a command
letter. Without the longest-match rule, `bassline` parsed as B-natural followed
by an unknown command `ssline` — a diagnostic that names the symptom and hides
the cause.

### 3.2a Note release

Two forms, and they do different things.

* **`c2^8`** -- a half note released an eighth in. The note keeps its full
  duration; at the release point the instrument's volume envelope jumps to its
  release index and plays the tail. This is the expressive form and it is what
  `demo_wayfarer` uses.
* **`^`** -- release the sounding note at this point, as a standalone event.
  Useful after a tie.

A release point at or past the end of its own note is refused: the note would
end before it was released, which is not what anyone meant.

An instrument with no `release` index in its volume envelope is unaffected by
either form, and the FamiStudio back end refuses a release when the build has
`FAMISTUDIO_USE_RELEASE_NOTES` off.

### 3.2b Volume slides

`v4:8` slides the channel volume to 4 over an eighth note. The channel volume
is a 4.4 fixed-point value in the runtime, and the compiler computes the
per-frame step from the current volume, the target and the span; a slide too
fast to express in a signed byte is refused with "lengthen the slide".

The volume track is not available on the triangle, which has no volume control,
and the IR refuses a `volume` or `volume_slide` event there.

### 3.2c Octave modes

`#OCTAVE_MODE mml` (the default) is classic MML: the octave persists, `o` sets
it, `<` and `>` step it.

`#OCTAVE_MODE relative` is LilyPond's: each note takes the octave that puts it
within a fourth of the previous one, and `'` and `,` then move it by whole
octaves. The reference pitch at the start of a channel is F below middle C, or
whatever `o` last set.

**`relative` is recommended for generated music.** `music/bench8_relative.nmt`
is benchmark 1's melody written with no octave command at all, and it compiles
to the same MIDI notes -- 60, 64, 67, 72, 71, 67, 64, 62 -- repeating exactly,
so one phrase serves all four bars. In `mml` mode the same figure needs `>c<`
in the middle and any mistake there compounds across bars.

The trade-off is real and worth knowing: **in `relative` mode a phrase's
pitches depend on what preceded it**, so a pattern used after two different
contexts is specialised into two phrases. In `mml` mode a pattern that sets its
own octave is context-free.

### 3.2d The frame grid

The NES sequences in frames. 120 BPM is 30.0494 frames per beat, which no
engine can play; every real driver rounds it. `#FRAME_GRID on` rounds it ONCE,
reports the realised tempo, and makes every beat a whole number of frames --
which is what lets every repetition of a phrase compile to the same bytes.

```
  frame grid      ON: 112 BPM requested, 112.685 BPM realised (32 frames per beat)
```

It makes a BEAT whole, not an eighth. If the score's shortest unit does not
divide evenly, the compiler says so and names nearby tempos that do:

```
  WARNING  #FRAME_GRID is on and the realised tempo is 33 frames per beat, but
           the shortest unit this score uses is 6 tick(s) of 48 per beat, which
           is 4.125 frames -- not a whole number. Phrases will be specialised
           instead of shared. Tempos that divide cleanly nearby: 112.7 BPM (32
           frames/beat), 122.2 BPM (29.5...)
```

Measured on the demonstration composition: at 108 BPM (33 frames per beat) its
eight-bar percussion part produced five specialised phrases; at 112 BPM (32)
it produced two.

A mid-score `t` command is refused while the grid is on: the grid realises ONE
tempo and a second would need a second grid.

### 3.3 Octave shifts accumulate

`<` and `>` are relative and persist. A phrase that ends an octave below where
it started drags every later bar down with it, which is correct MML behaviour
and is how `music/bench6_stress.nmt` drifted to MIDI 19 on the triangle — a
pitch the channel cannot play, which the compiler refused.

**The idiom for generated music is to restate the octave per phrase**:

```
TRIANGLE:
  @Growl l8
  o2 c e g >c< b g e d | o2 c e g >c< d c b g |
```

---

### 3.4 Patterns become references, not copies

A `@pattern` reference or a `[…]*n` block becomes a **call** in the canonical
representation, so the playback engine's own pattern-reference opcodes can be
reached. Two consequences an author can see:

* `nmt-cli.py validate` reports which phrases were created and how often each
  is used, and how much of each channel comes from a phrase rather than from
  inline material;
* repetitions are shared only when they compile to the SAME bytes. Under a
  non-grid tempo the absolute-position rounding differs between repetitions and
  they are specialised; `#FRAME_GRID on` is what makes them identical.

A pattern may not contain the loop marker `$`, because the loop point must be
an item boundary, and a repeated pattern may not change tempo, because its
repetitions would be different lengths. Both are refused with that reason.

## 4. Instruments

```
@instrument SoftLead
  wave       = pulse            ; pulse | triangle | noise | dpcm
  duty       = 2 2 1 1 | loop 3 ; 0..3
  volume     = 15 13 11 9 8 | loop 4 | release 6   ; 0..15
  arpeggio   = 0 4 7 | loop 0                      ; -63..63 semitones
  pitch      = 0 1 2 1 0 -1 | loop 0               ; -63..63
  pitch_mode = relative         ; absolute | relative
end
```

An envelope is **one value per frame** from note attack onwards. That is what an
NES envelope is — a table read once per frame — and modelling it as an ADSR
would be lossy against every target.

* `loop n` — playback returns to index `n` at the end. Without it the last
  value is held.
* `release n` — the index playback jumps to when the note is released.
  **`loop` must come before `release`**: the model is
  `[attack][sustain loop][release tail]`, the loop point opens the sustain and
  the release point closes it. A release without a preceding loop is refused
  with that explanation.

### 4.1 Hardware ranges are enforced

| Envelope | Range | Enforced where |
|---|---|---|
| volume | 0–15 | the APU's 4-bit volume field |
| duty | 0–3 | the pulse duty select; ignored on triangle and noise |
| arpeggio | −63…63 | the engine's signed envelope value |
| pitch | −63…63 | the same |
| noise pitch | 0–15 | the noise period register's four bits |
| any pitch | period ≤ 2047 | **the APU timer is eleven bits** |

The last one matters more than it looks. The FamiStudio engine's shipped note
table contains periods for notes below the hardware's floor — index 1 is 3419
against a maximum of 2047 — and the engine writes them without checking, so the
low byte lands and the high bits are dropped: the note plays, about two octaves
wrong. The compiler refuses it instead:

```
note MIDI 31 on pulse2 needs an APU period of 2282 and the timer is eleven bits
(maximum 2047). The engine would write the low byte only and play the wrong
pitch. Lowest playable: MIDI 33 on a pulse channel, MIDI 21 on the triangle.
```

### 4.2 Written pitch is sounding pitch on every channel

The triangle's period divisor is 32 rather than 16, so one note table serves
both channel kinds at a one-octave offset and a triangle fed a pulse's index
sounds an octave below. **NMT-MML's written pitch is the pitch that sounds**,
on every channel, because a composer and an agent both assume that; the
emitters apply the twelve-semitone shift. `EmulatedPlaybackPitch` compares the
period each ROM actually programs against the frequency the score asked for,
because an octave error sounds entirely plausible.

---

## 5. Evaluation against §8's criteria

| Criterion | Assessment |
|---|---|
| **Readability** | Good for melodic lines and rhythm; weakest for dense sixteenth-note material, where `music/bench6_stress.nmt` is genuinely hard to read. That is inherent to MML's density |
| **Ease of AI generation** | The reason for the choice. The vocabulary is already known; the two failure modes (`c5` and accumulated octaves) are both detected and explained |
| **Ease of editing** | Line-oriented, diffable. `@pattern` keeps repeated material in one place |
| **Validation and error reporting** | Every diagnostic carries file, line and column. Errors name the valid alternatives — declared instruments, declared patterns, the playable range |
| **Parser complexity** | ~700 lines of stdlib Python, one pass, no dependencies |
| **Timing precision** | Exact. Musical time is converted to integer NTSC frames once, in the IR, with a rational accumulator; a test asserts the error stays below half a frame over 64 beats |
| **Conversion to production data** | Demonstrated against two independent back ends |
| **Compatibility with established tools** | Via the FamiStudio text format (`docs/FAMISTUDIO_INTEROP.md`), not natively |
| **Versioning and extensibility** | `#FORMAT` in the source, `nmt_ir_version` in the IR; a foreign version is refused rather than guessed at |

### 5.1 Known gaps

1. **No triplets or arbitrary tuplets.** `%<ticks>` covers them arithmetically
   and is ugly. A `{…}` tuplet form is a candidate for HMP-1.
2. **No transposition.** `#KEY` is metadata.
3. **No per-channel tempo**, by design — tempo is a property of the score and
   two channels disagreeing is refused.
4. **No sound-effect authoring.** Effects are hand-written in the engine's
   format (`bench/src/sfx_famistudio.s`); a front end is HMP-2.
5. **No DPCM authoring.** DPCM is recommended against.
6. **Relative-octave mode.** Pently offers a LilyPond-style `relative` mode
   that guesses the octave by moving no more than three note names, which is
   the thing that would have prevented benchmark 6's drift. **Recommended for
   HMP-1** as an opt-in alternative; it is a front-end change with no effect on
   the IR.

---

## 6. Worked example

```
#TITLE "Diagnostic 1: Quartet"
#ASSET_ID "dia-001-quartet"
#FORMAT 1
#TEMPO 120
#TIME 4/4
#TICKS_PER_BEAT 48

@instrument Lead
  wave   = pulse
  duty   = 2
  volume = 12
end

@instrument Bass
  wave   = triangle
  volume = 15
end

PULSE1:
  @Lead o4 l8
  $
  c e g >c< b g e d | c e g >c< d c b g |

TRIANGLE:
  @Bass o2 l4
  c c g g | c c g g |

NOISE:
  l8
  n6 r n10 r n6 r n10 r | n6 r n10 r n6 n6 n10 r |
```

```
$ python3 -I nmt-cli.py validate music/bench1_quartet.nmt
OK: music/bench1_quartet.nmt parses and validates
  title           Diagnostic 1: Quartet
  tempo           120 BPM, 4/4, 48 ticks/beat
  length          481 frames (8.00 s at 60.0988 Hz)
  loop            frame 0
  instruments     4
  pulse1       33 events  instrument=1 note=32
  ...
```
