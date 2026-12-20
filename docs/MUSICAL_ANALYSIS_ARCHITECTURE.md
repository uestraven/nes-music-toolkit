# Musical analysis architecture

HMP-5.5. How the analyzer is built, why it is built that way, and where it
deliberately stops.

---

## 1. The shape of it

```
                      NMT-MML source
                            |
                   nmt/mml.py  (the ONE parser)
                       /          \
      canonical representation   analysis representation
        (NMT-IR v2, frames)      (authored ticks, bars, source lines)
              |                            |
   nmt/emit_famistudio.py          nmt/analysis.py
              |                     /   |   |   |   \
      native music data        harmony voice register ...
              |                        \   |   /
      runtime qualification          analysis findings
              |                            |
              +------------ NMT Studio ----+
                            |
                     Executive review
```

**There is one parser.** §3 forbids a second, and the reason is not tidiness: a
second MML reader would eventually disagree with the compiler about what a file
says, and then a finding would describe music that never existed.

**The analysis representation is not the canonical one.** `nmt/analysis_model.py`
is built alongside the IR, from the same parse, and exists because NMT-IR v2 is
entirely frame-based. `Event.frame`, `Item.length_frames` and `Score.loop_frame`
are NTSC frames, which is exactly right for a compiler whose output is a frame
stream and wrong as an input for musical analysis, because three things are
already gone by then:

| Lost in the IR | Why analysis needs it |
|---|---|
| the authored **tick** | a frame is the tick rounded; §F.1 forbids recovering ticks by reversing rounded frames when the authored timing is available, and it is |
| the **source location** | a finding that cannot name the line the author typed is one they cannot act on |
| the **phrase ancestry** | a pattern is written once and heard many times; a finding must name the one place to EDIT, not the four places it is HEARD |

**Nothing from the analysis layer reaches the NES.** §6 authorises zero PRG, CHR,
RAM, zero page, mapper resources and zero runtime cycles. Control MA-30 asserts
it by compiling all 26 compositions with and without analysis enabled and
comparing the emitted bytes.

---

## 2. How the parser is instrumented

`Parser.analysis` is an optional collector. When it is `None` — which it is for
every production parse — the cost is one branch per emitted event and nothing is
recorded.

```python
score, model = mml.parse_file_with_analysis(path)   # one parse, both views
score        = mml.parse_file(path)                 # the compiler's path
```

At the point an event is emitted the parser holds everything the analyzer needs:
the absolute tick (`state.tick`), the durations in ticks, the cursor's line and
column, the authored bar length, and the stack of pattern invocations containing
it. The collector transcribes those and interprets nothing.

**Bar and beat are computed once, in `Collector.build`, from the score's own
meter** — not in the collector from `bar_ticks` alone, which would be right for
4/4 and wrong for 6/8, because ticks to the beat depend on the numerator.

### The tick convention, confirmed rather than assumed

`#TICKS_PER_BEAT` means **ticks per quarter note**, however its name reads.
`nmt/mml.py` computes a bar as `beats_per_bar * (4 * ticks_per_beat) //
beat_unit`. At 48 ticks:

| Meter | Ticks per bar |
|---|--:|
| 4/4 | 192 |
| 3/4 | 144 |
| 6/8 | 144 |
| 2/4 | 96 |

§F.1 asks for the convention to be confirmed before implementation. The suite
pins the analyzer's arithmetic to the parser's own line so the two cannot drift
apart silently.

### `end_tick` is not where the music stops

The parser records an event's **onset**, so a final note that fills its bar ends
after the last onset. `AnalysisScore` therefore carries three distinct ideas:

| Property | Meaning |
|---|---|
| `end_tick` | the last event's onset |
| `musical_end_tick` | where sound actually stops |
| `loop_boundary_tick` | the barline the loop returns from, bar-aligned |

This exists because comparing a note's end against `end_tick` reported
MUS-001-01's final note as overrunning the composition. Its last onset is 6120
and the music ends at 6144, which is exactly 32 bars; the note fills its bar.

---

## 3. The analyzers

| Module | Work package | What it decides |
|---|---|---|
| `nmt/harmony.py` | B | chord symbols, degrees, what a sounding note is doing against a chord |
| `nmt/voice_leading.py` | C | leaps, motion between voices, suspensions, cadences |
| `nmt/register.py` | D | tessitura, accompaniment consistency, what the NES timer can place |
| `nmt/transitions.py` | E | loop and section seams |
| `nmt/timing.py` | F | meter, channel alignment, metadata against the music |
| `nmt/motifs.py` | G | thematic identity and transformation |
| `nmt/progressions.py` | H | inferred harmony, progression occurrences |
| `nmt/arrangement.py` | I | channel balance, audio-derived energy, CPU correlation |
| `nmt/intent.py` | A | the specification, its partiality and its refusals |
| `nmt/findings.py` | §4 | the finding structure, severities, exceptions, comparison |
| `nmt/analysis.py` | J | the orchestrator every front end calls |

Each analyzer is a pure function of the analysis representation plus an optional
specification. None of them reads a file, builds a ROM or renders audio — except
`arrangement.audio_metrics`, which reuses the qualified HMP-5 rendering path and
is called separately because §6 allows audio-assisted analysis to run apart from
immediate score inspection.

---

## 4. Algorithms worth describing

### Chord inference (`progressions.read_chord`)

For each harmonic unit, pitch classes are weighted by how long they sound.
A candidate chord must explain **every** held pitch class; among those that do,
the score rewards the third (which makes the quality legible), the root, and
root position in the bass. The reading carries its rivals.

The bass weighting is load-bearing: `C-E-G-A` spells both `C6` and `Am7`
identically, and only the lowest sounding voice separates them. Without sixth
chords among the candidates, MUS-001-01's opening bar — whose header calls
degree 6 "a gentle added sixth" over the tonic — read as `Am7`.

### Non-chord-tone classification (`harmony.classify`)

A note outside the chord is classified from the evidence that distinguishes the
kinds: how it was approached, how it was left, how long it lasts, where it sits
in the bar, and what the neighbouring harmony is. When the evidence supports
several readings, **all** are returned with the evidence for each. `UNEXPLAINED`
is reserved for what no pattern fits.

### Motif identity (`motifs.find`)

Identity is read in **scale degrees** where a key is known, not in intervals.
The Watermill theme is "degrees 3, 2, 1, 6": Periods I and II state it as
E5 D5 C5 A4 and Period III as D♯5 D5 C5 G♯4, whose intervals are (−2,−2,−3) and
(−1,−2,−4). The intervals do not survive the journey; the degrees do. See
`MOTIF_ANALYSIS.md`.

### Accompaniment consistency (`register.accompaniment_findings`)

Figures are grouped by their step shape **modulo an octave**, so a transposed
repetition groups with its original and an octave-slipped one stays in the group
it was meant to match. A slip is distinguished from a re-voicing by **how many
notes moved**: a note displaced mid-figure changes the step into it and the step
out of it by equal and opposite octaves, and nothing else produces that
signature.

### The NES timer (`register.timer_for`)

No universal pitch limit. Each note's realised pitch is computed from the NTSC
formula and compared with its intended pitch; a note is reported only when the
eleven-bit timer cannot place it within a stated number of cents. The computed
timer matches the production compiler's `_famistudio_period` for every pulse
pitch in the note table.

---

## 5. Caching

`analysis.cache_key` covers the composition, every instrument library it imports
— **including a `#IMPORT` of a directory**, whose every file can change what the
music means — the intent specification, and the analyzer modules themselves.

Editing a **rule** must invalidate cached analysis. That is the dependency
everyone forgets, and controls MA-26 and MA-27 assert source and instrument
invalidation respectively.

---

## 6. Where this stops

- It does not modify musical content. §2.3, and §J.4 authorises no correction
  button.
- It does not compute a production CPU verdict from musical complexity. §I.3.
  It associates measured peaks with musical locations and nothing more.
- It does not conclude that music is nostalgic, tragic, heroic or successful.
  §H.3.
- It does not approve anything. §2.10: the absence of detected problems is not
  artistic approval, and §2.8 leaves final artistic authority with the
  Executive.
- It is independent of runtime qualification. §2.1. A composition may be
  production-qualified and still need musical review, or need none and not be
  qualified.
