# The musical intent specification — `.nmtanalysis.json`

Schema version **1**. How a composer states what a composition is *meant* to do,
in a form the analyzer can check it against.

---

## 1. What it is for, and what it is not

The composition is **authoritative for what is performed**. This file states
what was **intended**. When they disagree the analyzer reports the discrepancy
and changes neither (§A.3).

A delivery looks like this:

```
music/MUS-001-01.nmt                   the composition  — authoritative
music/MUS-001-01.nmtanalysis.json      the intent       — what it should do
instruments/watermill.nmtinst          the voices
```

The companion file is found automatically: a composition at `music/x.nmt` picks
up `music/x.nmtanalysis.json` with no flag. `--intent` overrides it.

**Everything is optional.** A file declaring only a key enables only the checks a
key supports, and every check that needed a declaration it did not get is
reported NOT APPLICABLE **by name**. A specification that must be complete to be
useful is one composers route around.

---

## 2. A worked example

```json
{
  "schema_version": 1,
  "asset_id": "MUS-001-01",
  "title": "The Watermill Village — Period I",
  "key":   { "tonic": "C", "mode": "major" },
  "meter": { "numerator": 4, "denominator": 4 },
  "tempo": 100,

  "form": {
    "intro_bars": 0,
    "loop_bars": 32,
    "total_bars": 32,
    "sections": [
      { "name": "A",  "from_bar": 1,  "to_bar": 8 },
      { "name": "B",  "from_bar": 17, "to_bar": 24 }
    ]
  },

  "channels": {
    "pulse1": "melody", "pulse2": "countermelody",
    "triangle": "bass", "noise": "percussion"
  },

  "harmony": {
    "triadic_style": true,
    "allow_seventh_chords": false,
    "allow_secondary_dominants": false,
    "allow_borrowed_chords": false,
    "allow_passing_tones": true
  },

  "progressions": [
    { "name": "Royal Road", "degrees": ["IV", "V", "iii", "vi"] }
  ],

  "motifs": [
    { "id": "WATERMILL_MAIN",
      "degrees": [3, 2, 1, 6],
      "intervals": [-2, -2, -3],
      "rhythm": [72, 24, 48, 48],
      "contour": "descending",
      "notes": 4,
      "reference_composition": "mus-001-01",
      "transformations": ["exact repetition", "transposition",
                          "modal alteration", "rhythmic augmentation"] }
  ],

  "chord_chart": [
    { "bar": 17, "chord": "F" },
    { "bar": 18, "chord": "G" },
    { "bar": 21, "beat": 3, "chord": "F/C" }
  ],

  "suspensions": [
    { "bar": 11, "channel": "pulse2", "suspended": "C5",
      "resolves_to": "B4", "resolution_bar": 12, "resolution_beat": 1 }
  ],

  "registers": {
    "triangle": { "low": "C2", "high": "C4" }
  },

  "exceptions": [
    { "rule": "VOICE-LEADING-SUSTAINED-DISSONANCE-001",
      "scope": { "channel": "pulse1+pulse2", "from_bar": 17, "to_bar": 20 },
      "reason": "The tritone here is the subject of the passage." }
  ],

  "notes": ["Free prose. Never interpreted as a rule."]
}
```

---

## 3. Field reference

### Identity

| Field | Meaning |
|---|---|
| `schema_version` | **required**, integer, currently `1` |
| `asset_id` | compared with the composition's `#ASSET_ID`; a mismatch is an ERROR, because a specification applied to the wrong composition reports every bar as wrong |
| `status` | `proposed` or `approved`. Omit it and the analysis says the intentions are *declared, but not stated to be approved* — never that they are the composer's |
| `title`, `revision` | recorded, not checked |

**`status` exists because prose cannot be read by a tool.** Three of the four
specifications in this repository were derived by the engineering agent from a
composition's own header comments, and each said "PROPOSED, NOT APPROVED" in its
`notes` — where no interface could act on it. A declaration the composer has not
confirmed must not be presented as the composer's intention, so the distinction
is a field. Every report and the Analysis tab state which of the three it is.

### Key, meter, tempo

| Field | Values |
|---|---|
| `key.tonic` | `C`, `C#`, `Db` … `B`. **Spelling is kept** — F♯ and G♭ are the same key and different things in a key |
| `key.mode` | `major`, `minor`, `dorian`, `phrygian`, `lydian`, `mixolydian`, `aeolian`, `locrian`, `harmonic_minor`, `melodic_minor` |
| `meter.numerator` / `.denominator` | positive integers; denominator a note value (1, 2, 4, 8, 16, 32) |
| `tempo` | beats per minute, 1–1000. Compared with the **declared** `#TEMPO`, not the realised one |

A mode without a tonic is a contradiction: no degree can be named, so no
progression or chord-chart check can run.

### Form

`intro_bars`, `loop_bars`, `total_bars` are whole bars. If all three are
declared and `intro + loop ≠ total`, that is reported as a contradiction.

`sections` is a list of `{name, from_bar, to_bar}`, one-based and inclusive. A
section ending past `total_bars` is a contradiction. Sections become the
boundaries §E.1 analyses as transitions.

### Channels

`pulse1`, `pulse2`, `triangle`, `noise` — DPCM is not analysed. Roles:
`melody`, `countermelody`, `harmony`, `bass`, `percussion`, `pad`, `arpeggio`,
`effect`, `unused`.

Two channels declared `melody` is a contradiction: melody and accompaniment
separation cannot be measured. **Declaring a channel `unused` is how its silence
becomes an intentional property** rather than an unanswered question.

### Harmony flags

`triadic_style`, `allow_seventh_chords`, `allow_secondary_dominants`,
`allow_borrowed_chords`, `allow_passing_tones`, `allow_suspensions`,
`allow_parallel_fifths`, `allow_parallel_octaves` — all booleans, plus
`allowed_exceptions`, a list.

`triadic_style: true` together with `allow_seventh_chords: true` is a
contradiction.

**Parallel fifths and octaves are not checked unless you forbid them.** They are
a standard thickening device in NES arrangements, and a default that reported
them would be reporting the idiom as an error. Set
`allow_parallel_fifths: false` to have them checked.

### Progressions

`{name, degrees}` where degrees are roman numerals: `I`, `ii`, `III`, `iv`, `V`,
`vi`, `vii`, with optional accidentals (`bVII`) and qualities (`viio7`). Case
carries meaning — `IV` is major, `iii` is minor. At least two chords.

An occurrence is classified **exact** when every degree and quality matches, and
**variant** when the degrees match and a quality does not. The variant carries a
count: one chord extended reads differently from every chord substituted.

### Motifs

| Field | Meaning |
|---|---|
| `id` | unique within the file |
| `degrees` | **preferred**. Scale degrees, which is what survives transposition and a change of mode |
| `intervals` | directed semitones between consecutive notes |
| `notes_midi` | alternative to the above; degrees and intervals are derived from it |
| `rhythm` | durations in ticks, compared as **proportions** so augmentation is invariant |
| `contour` | `ascending`, `descending`, `arch`, `inverted_arch`, `static`, `mixed`. **Context only, never grounds for identity** |
| `transformations` | which are permitted. `inversion` and the three relaxed forms must be named explicitly |
| `constraints` | numeric bounds for the relaxed forms (below). Any name the matcher does not implement is refused |

A motif must have at least **four notes**. Three notes give two intervals, and
two intervals coincide by accident constantly.

#### The relaxed forms, and their bounds

Three transformations ask the matcher to find the theme in a passage that is
**not** a contiguous window of its own length. Each is a real musical device and
each widens the matcher, which is what §G.3 of the analysis rules forbids unless
it is bounded. So each is **off until named**, **bounded by a number you set**
and **capped in confidence**.

| Transformation | What it finds | Confidence ceiling |
|---|---|---|
| `statement interrupted by rests` | all of the motif's degrees, in order, with silence inside the statement | medium |
| `ornamentation` | the degrees in order with bounded stepwise insertions between them | medium, or low above one insertion |
| `fragmentation` | a declared partial quotation: a contiguous part of the motif, not the whole | low, always |

| Constraint | Default | What it bounds |
|---|--:|---|
| `max_rest_beats` | `1.0` | the largest silence allowed inside a statement, in beats |
| `max_span_ratio` | `2.5` | how far a candidate may sprawl, against the motif's own written span |
| `max_inserted_per_gap` | `1` | notes inserted between two consecutive motif notes |
| `ornament_max_step` | `2` | semitones an inserted note may move from its neighbour — what makes it *passing* rather than a melody of its own |
| `min_fragment_notes` | `3` | the shortest quotation that may be offered at all |

MUS-001-03 is the worked case. Its header documents "FRAGMENTATION ACROSS
SILENCE. Bars 13-14 split the four-note motif in half and put a bar of nothing
inside it", so its specification declares:

```json
"transformations": ["exact repetition", "modal alteration",
                    "rhythmic augmentation", "octave displacement",
                    "transposition", "rhythmic diminution",
                    "statement interrupted by rests"],
"constraints": {"max_rest_beats": 4.0}
```

Four beats is one bar in 4/4 — exactly the hole the header describes, and no
larger. With the default bound the same passage yields nothing.

Relaxed matching reads **scale degrees** and therefore needs a key. A
composition with no declared key gets no relaxed matches rather than weak ones,
because a tolerance applied to a passage whose relationship to the key is
unknown is the inference §G.3 exists to prevent. Relaxed matches are reported
under their own finding code, `MOTIF-MATCH-002`, and say in their evidence that
they are candidates for the composer to confirm.

### Chord chart

`{bar, beat?, chord}`. `chord` is a symbol: `C`, `Am`, `Bdim`, `Caug`, `Csus2`,
`Csus4`, `G7`, `Cmaj7`, `Am7`, `Bm7b5`, `Bdim7`, `C6`, `Cadd9`, and slash forms
such as `F/C`.

**A declared inversion is checked against the lowest sounding note across every
pitched voice**, which the pitch classes alone cannot reveal: `F/C` and `F`
spell identically.

A chart entry matching the inferred root with a different extension is an
ADVISORY, not a violation — a chart states **function** and the music spells a
**sonority**, and an added sixth or seventh over the declared root is usually
the arrangement.

### Suspensions

`{bar, channel?, suspended, resolves_to, resolution_bar?, resolution_beat?}`
with pitches as note names with octaves (`C5`, `Bb3`). Checked in six separate
steps — presence, preparation, duration, premature resolution, the resolving
pitch appearing in another voice, and the actual resolution — because "the
suspension is wrong" does not say which part is wrong.

### Registers

`{channel: {low, high}}` as note names. A note outside the declared span is an
INTENT VIOLATION naming the furthest offender.

### Exceptions

```json
{ "rule": "FINDING-ID",
  "scope": { "channel": "pulse2", "from_bar": 17, "to_bar": 20 },
  "reason": "why this is intended" }
```

- `rule` is **required**. A wildcard `"*"` with no scope is **refused at load
  time** — §4.2 forbids blanket suppression.
- `reason` is **required**. An unexplained exception is indistinguishable from
  an oversight.
- `scope.channel` may name one channel or a pair joined with `+`, because a
  finding about two voices carries the pair. A scope naming one voice covers a
  pair that voice belongs to.
- An excepted finding is **not deleted**. Its severity becomes NOT APPLICABLE,
  it keeps its evidence, and it carries the exception that covered it.

Exceptions cannot waive compiler safety, CPU limits or runtime audibility
requirements. Those are not musical questions.

### Prose

`notes` and the composition's `#NOTE` comments are context for human review.
They are **never** parsed into requirements. §A.2 forbids silently converting
ambiguous prose into mandatory rules, and the analysis report states explicitly
that any intention expressed only in prose is unverified.

---

## 4. Authoring guidance for Music Composition Agents

1. **Start with what you can state exactly.** Key, meter, tempo and channel
   roles cost four lines and enable a surprising number of checks.
2. **Declare degrees for motifs, not intervals**, if the theme is meant to
   survive a change of mode. Degrees are what Period III preserves and intervals
   are what it changes.
3. **Declare a channel `unused`** rather than omitting it. Omission leaves a
   question; a declaration answers it.
4. **Write a chord chart only if you want the sonority checked against it.**
   The analyzer infers harmony either way; a chart turns inference into
   comparison, which is a stronger claim and a stricter test.
5. **Use an exception, not a deleted rule.** If a dissonance is the point of the
   passage, say so in an exception. It stays visible in the report and tells the
   next reader that it was a decision.
6. **Do not declare what you do not mean.** An earlier draft of
   `demo_dungeon.nmtanalysis.json` declared C minor; the composition declares
   `#KEY "none (octatonic)"`. The analyzer reported the contradiction and the
   specification was corrected, which is §A.3 working as designed.

---

## 5. Diagnostics

A malformed specification **raises** rather than reporting, because there is
nothing to analyse against it. Every diagnostic names the file, the field and
what would be valid:

```
music/x.nmtanalysis.json: key.tonic: 'H' is not one of the permitted values.
Use a note name such as C, F# or Bb. Spelling is kept: F# and Gb are not
interchanged, because the spelling carries functional meaning.
```

A **contradiction** — declarations individually legal and jointly impossible —
is reported as an ERROR finding in the analysis beside the findings about the
music, not raised.

**A misspelled transformation or constraint is refused by name.** A motif
declaring `"fragmentation across silence"` — the phrase a header uses in prose —
would otherwise get no relaxed matching at all and no explanation of why:

```
music/x.nmtanalysis.json: motifs[0].transformations: unknown transformation(s):
fragmentation across silence. Known transformations are: exact repetition,
transposition, octave displacement, rhythmic augmentation, rhythmic diminution,
modal alteration, fragmentation, ornamentation, inversion, statement
interrupted by rests.
```

A specification imported through NMT Studio is validated **before it is
written**, so a malformed one never lands beside a composition and makes that
composition unanalysable.
