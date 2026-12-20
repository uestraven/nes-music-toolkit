# Musical analysis rules, assumptions and limitations

Every rule the analyzer applies, what it assumes, and what it cannot see.

---

## 1. The severity vocabulary

| Severity | Meaning | Counts towards |
|---|---|---|
| **ERROR** | an objective structural inconsistency | actionable |
| **INTENT VIOLATION** | an explicit declared requirement contradicted | actionable |
| **WARNING** | a probable unintended musical inconsistency | actionable |
| **ADVISORY** | a potential refinement; informational | applicable totals |
| **INCONCLUSIVE** | evidence insufficient for judgement | applicable totals |
| **PASS** | an applicable requirement satisfied | applicable totals |
| **NOT APPLICABLE** | the requirement does not apply | **excluded** |

`nmt analyze` exits non-zero only on an ERROR or an INTENT VIOLATION. A WARNING
is a recommendation to review, and a musical opinion about voice leading should
not break a build.

**Musical-intent acceptance is separate from the production runtime verdict.** A
composition may be production-qualified and still need musical review, or need
none and not be qualified.

---

## 2. The rules

### Specification (`nmt/intent.py`)

| Finding | Severity | Fires when |
|---|---|---|
| `INTENT-IDENTITY-001` | ERROR | the specification and composition declare different asset ids |
| `INTENT-IDENTITY-002` | WARNING | the specification declares an asset id and the composition declares none |
| `INTENT-CONTRADICTION-001` | ERROR | declarations individually legal and jointly impossible |

### Harmony (`nmt/harmony.py`, `nmt/progressions.py`, chart comparison)

| Finding | Severity | Fires when |
|---|---|---|
| `HARMONY-CHART-001` | PASS / ADVISORY / INTENT VIOLATION / INCONCLUSIVE | the declared chord against the inferred one: identical, same root with a different extension, different root, or a texture too thin to spell |
| `HARMONY-CHART-BASS-001` | PASS / INTENT VIOLATION | a declared inversion against the lowest note sounding across every pitched voice |
| `HARMONY-CHART-SYNTAX-001` | ERROR | a chart entry that is not a readable chord symbol |

Non-chord tones are **classified, not reported**: root, third, fifth, seventh,
added tone, passing tone, neighbor tone, suspension, anticipation, appoggiatura,
pedal tone, or unexplained. Only an `UNEXPLAINED` tone reaches a composer's
attention through another rule.

**A B natural over F major in C major is a passing tone, not an error.** This is
the most ordinary event in tonal music and control MA-02 exists to keep it that
way.

### Voice leading (`nmt/voice_leading.py`)

| Finding | Severity | Fires when |
|---|---|---|
| `VOICE-LEADING-LEAP-001` | ADVISORY / WARNING | a leap over 12 semitones; WARNING only when neither prepared nor resolved by step |
| `VOICE-LEADING-COMPOUND-LEAP-001` | ADVISORY | two same-direction leaps spanning over 19 semitones |
| `VOICE-LEADING-PARALLEL-FIFTH` / `-OCTAVE` | INTENT VIOLATION | **only** when a specification forbids them |
| `VOICE-LEADING-CROSSING-001` | ADVISORY / WARNING | a bass-role voice rises above a melody-role one; ADVISORY when the triangle is involved |
| `VOICE-LEADING-SUSTAINED-DISSONANCE-001` | WARNING | a dissonant interval held over 2 beats with neither voice stepping out |
| `SUSPENSION-*` | PASS / ADVISORY / INTENT VIOLATION | the six declared-suspension checks |

**A leap is only measured between consecutive sounds.** Across a rest the ear
re-places the line and there is no leap to hear.

### Register (`nmt/register.py`)

| Finding | Severity | Fires when |
|---|---|---|
| `REGISTER-BOUND-001` | PASS / INTENT VIOLATION | a note outside a declared register span |
| `REGISTER-TESSITURA-001` | ADVISORY | a channel spanning more than 30 semitones |
| `REGISTER-ACCOMPANIMENT-001` | WARNING / ADVISORY | a related figure displacing a note by whole octaves; WARNING when one note moved, ADVISORY when only the tail differs |
| `REGISTER-UNPLAYABLE-001` | ERROR | a pitch the eleven-bit timer cannot hold |
| `REGISTER-QUANTISATION-001` | ADVISORY | a pitch the timer cannot place within 25 cents |
| `REGISTER-TRIANGLE-DEPTH-001` | ADVISORY | triangle notes below C2, where the fundamental is felt rather than heard |

### Transitions (`nmt/transitions.py`)

| Finding | Severity | Fires when |
|---|---|---|
| `TRANSITION-SILENCE-001` | WARNING at a loop seam, ADVISORY at a section boundary | a gap longer than twice the channel's own longer rests, and at least a bar |
| `TRANSITION-OVERLAP-001` | WARNING | a final note running past the final barline, so it still sounds when the loop restarts |
| `TRANSITION-PICKUP-MISSING-001` | ADVISORY | the introduction leads into the body and the loop does not |
| `TRANSITION-PICKUP-DUPLICATED-001` | ADVISORY | the final bar carries at least twice the introduction's lead-in |
| `TRANSITION-DENSITY-001` | ADVISORY | note count changes by more than half across a seam window |
| `TRANSITION-BASS-001` | WARNING | the bass jumps an octave or more across a seam |
| `TRANSITION-REPEATED-INTRO-001` | WARNING | introduction material also closes the loop |

### Timing and metadata (`nmt/timing.py`)

| Finding | Severity | Fires when |
|---|---|---|
| `TIMING-BAR-LENGTH-001` | PASS | records the bar length the meter gives |
| `TIMING-PHRASE-LENGTH-001` | ADVISORY | a pattern spanning a non-whole number of bars |
| `TIMING-CHANNEL-LENGTH-001` | PASS / ADVISORY | channels covering different numbers of bars |
| `TIMING-LOOP-MARKER-001` | PASS / ADVISORY / ERROR | loop markers absent, inherited, or **conflicting** |
| `TIMING-CHANNEL-UNUSED-001` | NOT APPLICABLE / INTENT VIOLATION | an unused channel; a violation only if a role was declared for it |
| `METADATA-TEMPO-001` | PASS / WARNING | the realised tempo against the declared one |
| `METADATA-ASSET-001`, `-METER-001`, `-TEMPO-002`, `-KEY-001` | PASS / ERROR / INTENT VIOLATION | specification against the composition's directives |
| `METADATA-FORM-001`, `-002`, `METADATA-SECTION-001` | PASS / INTENT VIOLATION | declared introduction, loop length and section bounds against the music |

### Motifs and progressions

| Finding | Severity | Fires when |
|---|---|---|
| `MOTIF-MATCH-001` | PASS | a **contiguous** statement is identified, with its transformation |
| `MOTIF-MATCH-002` | PASS | a **relaxed** statement is identified — fragmented, ornamented, or interrupted by silence. Capped below high confidence and labelled as a candidate for confirmation |
| `MOTIF-ABSENT-001` | INCONCLUSIVE | a declared motif was not identified |
| `PROGRESSION-OCCURRENCE-001` | PASS / INCONCLUSIVE | an occurrence; INCONCLUSIVE when interrupted by an unreadable bar |
| `PROGRESSION-ABSENT-001` | INCONCLUSIVE | a declared progression was not identified |

### Arrangement

| Finding | Severity | Fires when |
|---|---|---|
| `ARRANGEMENT-COINCIDENT-001` | ADVISORY | three or more channels attacking together |
| `ARRANGEMENT-REGISTER-OVERLAP-001` | ADVISORY | a melody spending over 60% of its notes inside an accompaniment's range |

---

## 3. Thresholds, and where they come from

**No threshold here was chosen to make the submitted arrangements pass.** §K.2
forbids that. Each is either a hardware fact, derived from the mechanism, or
derived from the music's own behaviour.

| Threshold | Value | Where it comes from |
|---|---|---|
| timer width | 11 bits | the APU |
| quantisation tolerance | 25 cents | a quarter of a semitone, audible as mistuning against another voice |
| tempo tolerance | per composition | **derived**: half a frame per beat at the declared tempo — 0.44 BPM at 56, 1.41 at 100 |
| large leap | 12 semitones | an octave is a gesture, not a defect, so the threshold sits above it |
| sustained dissonance | 2 beats | measured in the music's own beats and stated in the finding |
| unexpected silence | 2 × the channel's own p90 non-zero gap, minimum one bar | **derived from the channel**, not absolute |
| density change | 50% | a reported observation, never actionable |
| minimum motif | 4 notes | three notes give two intervals, which coincide by accident |
| modal tolerance (interval fallback) | 1 interval | one is a mode change; several is a coincidence |
| coincident attacks | 3 channels | where the engine's per-frame cost peaks |

### Thresholds that changed because they fired on healthy music

| What | Was | Why it changed |
|---|---|---|
| tempo tolerance | flat 1 BPM | a candidate at 96 BPM realises 94.89; frame error scales with tempo |
| unexpected silence | 3 × the **median** gap | the median is 0 for a legato part, so every rest over a beat fired — it accused Period I's documented "the melody stops" |
| octave displacement | any single-position difference | reported figures voicing a fifth above the root instead of below — ordinary arranging |
| attack counting | trigger-register writes | the engine writes `$4003` once in 400 frames; removed entirely, see HMP-5-R2.1 |

---

## 4. Assumptions

1. **The parser is correct.** Everything rests on it; there is no second reader
   to cross-check against, by design.
2. **A motif is one continuous gesture.** Windows do not cross rests.
3. **A chord must explain every held pitch class.** A candidate leaving a
   sustained pitch unexplained is rejected rather than offered.
4. **The noise channel carries no pitch.** Its note is a period index; treating
   it as a pitch would put percussion into a chord analysis.
5. **Scale degrees identify a theme** where a key is known; intervals are the
   fallback.
6. **Authored ticks are exact.** Frames are not, and are never reversed into
   ticks. A bar is converted *forward* to a frame, through the parser's own
   clock, so that a finding can be played back; a tempo change makes any linear
   guess wrong, which is why nothing here estimates the mapping.
7. **A relaxation is off until it is declared.** Fragmentation, ornamentation
   and statements interrupted by rests are each recognised only when a motif
   names the transformation, only inside the numeric bound it declares, and
   never at high confidence. A relaxation nobody asked for is a false positive
   waiting to happen.
8. **Coverage is a count over a named total.** Never a proportion presented as
   a judgement, never a score, and never reported without its denominator.

---

## 5. Limitations

1. **A relaxed statement outside its declared bound is not found.** Since
   HMP-5.5-R1 the matcher recognises fragmentation, ornamentation and
   statements interrupted by rests — but only when the motif declares the
   transformation, and only within `max_rest_beats`, `max_span_ratio`,
   `max_inserted_per_gap`, `ornament_max_step` and `min_fragment_notes`. A
   statement outside those bounds is still not found, and `MOTIF-ABSENT-001`
   names the bounds as a reason it might not be. MUS-001-03's bars 13–14 are
   found because its specification declares a four-beat rest bound.
2. **Chromatically altered statements are not claimed.** Where a candidate
   contains a note outside the key its degrees cannot be read, and the analyzer
   declines rather than guessing from intervals.
3. **Thin textures do not spell chords.** 13–38% of harmonic units in the
   MUS-001-B arrangements produced no reading. A progression can hide there,
   which is why an interrupted statement is reported rather than an absence.
4. **A missing third leaves the quality undetermined.** Major and minor are both
   available readings and neither is asserted.
5. **Isolated channel energy is not prominence in the mix.** The NES mixer is
   non-linear, so isolated renders do not sum to the mix, and masking cannot be
   read from channels measured separately.
6. **HMP-AUDIO-002 remains open.** A composition whose noise channel rests on
   its first row renders silent through the audition backend. Audio-derived
   figures for an affected composition carry a qualification warning rather than
   a measurement.
7. **Prose is not interpreted.** Any intention stated only in a comment is
   unverified, and the report says so.
8. **No emotional or aesthetic conclusion is drawn.** §H.3, and §2.8 reserves
   artistic authority to the Executive.
9. **No hardware verification.** Everything is score-level, register-level or
   emulator-rendered.
10. **The analyzer has been calibrated against 26 compositions.** That is a small
    corpus. Seven thresholds have already been corrected after firing on healthy
    music, and the honest expectation is that more will need correcting as the
    repertoire grows.
