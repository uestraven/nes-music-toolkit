# Instrument catalogue

23 instruments, NMT-INST format v1.

> Every asset listed here is an ARTISTIC CANDIDATE pending Executive approval. Technical acceptance of HMP-2 is not artistic approval of its instruments, sound effects or demonstration compositions (HMP-2 section 20).

Approve, reject or request refinement by the **identifier** in the first column.

## Pulse channel (11)

| Identifier | Name | Role | Range | Articulation |
|---|---|---|---|---|
| `arp.mystery` | Mystery Arpeggio | unsettled shimmering voice for dungeons and mysteries | C3-C6 | sustained |
| `bell.chime` | Bell Chime | bell-like accent for discoveries, chimes and magical events | C4-C7 | plucked |
| `brass.fanfare` | Brass Fanfare | brass-like voice for fanfares, victories and royal scenes | C3-C6 | sustained |
| `harmony.warm` | Warm Harmony | inner-voice harmony that sits below a lead without competing | C3-C6 | sustained |
| `lead.clear` | Clear Lead | primary melodic lead; the default voice for a main theme | C3-C7 | sustained |
| `lead.dramatic` | Dramatic Lead | loud declamatory lead for battle and confrontation themes | C3-C6 | sustained |
| `lead.flute` | Wooden Flute | airy melodic lead for village, pastoral and interior scenes | C4-C7 | swelled |
| `lead.soft` | Soft Lead | secondary melodic lead; a quieter counter-melody voice | C3-C7 | sustained |
| `pad.strings` | String Pad | sustained string-like bed under a melody | C3-C6 | swelled |
| `pluck.harpsichord` | Harpsichord | bright struck-string voice for courtly and formal scenes | C3-C7 | plucked |
| `pluck.string` | Plucked String | plucked-string imitation for arpeggios and light accompaniment | C3-C7 | plucked |

## Triangle channel (5)

The triangle has no volume control: the runtime writes the volume envelope into `$4008`, the linear counter load register, with the halt bit set, so a nonzero value sounds at full amplitude and only zero is silence. These instruments differ in DURATION and ARTICULATION, not in loudness.

| Identifier | Name | Role | Range | Articulation |
|---|---|---|---|---|
| `bass.melodic` | Low Melody | low melodic accompaniment; a counter-line rather than a root | C2-C5 | sustained |
| `bass.percussive` | Percussive Bass | accented bass articulation; doubles as a low drum | C1-C3 | percussive |
| `bass.short` | Short Bass | staccato bass for march-like and driving passages | C1-C4 | gated |
| `bass.sustained` | Sustained Bass | held bass line; the default low voice under sustained harmony | C1-C4 | sustained |
| `bass.walking` | Walking Bass | moving bass line for travel, overworld and tavern scenes | C1-C4 | gated |

## Noise channel (7)

A noise instrument's range is in APU PERIOD INDICES 0-15, not pitches: 0 is the shortest period and the hissiest, 15 the longest and lowest. `mode 1` selects the 93-step sequence, which is short enough to be heard as a pitch.

| Identifier | Name | Role | Range | Articulation |
|---|---|---|---|---|
| `perc.cymbal` | Cymbal | structural accent marking a phrase or section boundary | 0-2 | percussive |
| `perc.hat_closed` | Closed Hat | subdivision timekeeping; the fastest repeating percussion | 0-3 | percussive |
| `perc.hat_open` | Open Hat | off-beat accent; the open answer to the closed hat | 0-3 | percussive |
| `perc.kick` | Kick | low percussive downbeat; the foundation of a drum pattern | 10-15 | percussive |
| `perc.snare` | Snare | backbeat accent; the answering stroke to the kick | 2-8 | percussive |
| `perc.tick` | Tick | soft ornamental percussion; ghost notes and light texture | 0-2 | percussive |
| `perc.tom` | Tom | melodic percussion for fills and transitions | 6-12 | percussive |

## Definitions

### `arp.mystery` -- Mystery Arpeggio

A looping diminished-seventh arpeggio -- root, minor third, tritone, major sixth -- cycled one frame at a time. The diminished shape has no tonal centre, which is what makes it read as unresolved rather than as a chord.

| Field | Value |
|---|---|
| Role | unsettled shimmering voice for dungeons and mysteries |
| Channels | pulse1, pulse2 |
| Articulation | sustained |
| Tags | arpeggio, dungeon, mysterious |
| arpeggio envelope | `0 3 6 9 | loop 0` |
| duty envelope | `1` |
| volume envelope | `10 11 11 10 10 8 6 4 2 0 | loop 3 | release 5` |

### `bass.melodic` -- Low Melody

Sustains until released and then stops at once. Sits an octave above the bass instruments so it can carry a tune in the low register without colliding with the root.

| Field | Value |
|---|---|
| Role | low melodic accompaniment; a counter-line rather than a root |
| Channels | triangle |
| Articulation | sustained |
| Tags | bass, melody, counter-line |
| volume envelope | `15 15 0 | loop 1 | release 2` |

### `bass.percussive` -- Percussive Bass

A five-frame gate under a pitch envelope that starts well above the written note and falls onto it over four frames. The offset is NEGATIVE because it is a period offset and a shorter period is a higher pitch. The result is the thump a struck low string makes, and on a short note it reads as a drum rather than as a pitch.

| Field | Value |
|---|---|
| Role | accented bass articulation; doubles as a low drum |
| Channels | triangle |
| Articulation | percussive |
| Tags | bass, accent, percussive |
| pitch envelope | `-24 -12 -5 -2 0 | loop 4` |
| volume envelope | `15 15 15 15 15 0 | loop 5` |

### `bass.short` -- Short Bass

Eight frames of sound and then silence, whatever the written note length. That fixed gate is what makes repeated eighths articulate as separate notes instead of merging.

| Field | Value |
|---|---|
| Role | staccato bass for march-like and driving passages |
| Channels | triangle |
| Articulation | gated |
| Tags | bass, staccato, driving |
| volume envelope | `15 15 15 15 15 15 15 15 0 | loop 8` |

### `bass.sustained` -- Sustained Bass

The gate opens and stays open, so the note lasts exactly as long as the composition says. Use where the bass should feel continuous and where successive notes change pitch -- a repeated pitch will not re-articulate, because an unchanging gate and an unchanging period write no register at all.

| Field | Value |
|---|---|
| Role | held bass line; the default low voice under sustained harmony |
| Channels | triangle |
| Articulation | sustained |
| Tags | bass, sustained, foundation |
| volume envelope | `15 | loop 0` |

### `bass.walking` -- Walking Bass

Twelve frames of sound, then a gap. Longer than Short Bass, so a quarter-note walk sounds connected, but still gated, so the next step is heard as a new note.

| Field | Value |
|---|---|
| Role | moving bass line for travel, overworld and tavern scenes |
| Channels | triangle |
| Articulation | gated |
| Tags | bass, walking, overworld |
| volume envelope | `15 15 15 15 15 15 15 15 15 15 15 15 0 | loop 12` |

### `bell.chime` -- Bell Chime

A long ringing decay under a three-frame arpeggio transient that strikes an octave above, then a fifth above, before settling on the note. That transient is what a struck bell's inharmonic partials sound like on two square waves.

| Field | Value |
|---|---|
| Role | bell-like accent for discoveries, chimes and magical events |
| Channels | pulse1, pulse2 |
| Articulation | plucked |
| Tags | bell, accent, magical |
| arpeggio envelope | `12 7 0 | loop 2` |
| duty envelope | `0` |
| volume envelope | `15 12 10 9 8 7 7 6 6 5 5 4 4 3 3 3 2 2 2 1 1 1 0` |

### `brass.fanfare` -- Brass Fanfare

Opens one step below full, peaks on the second frame and settles -- that two-frame overshoot is the brass bite. The duty opens at 25% and widens to 50%, which brightens the attack without a separate effect.

| Field | Value |
|---|---|
| Role | brass-like voice for fanfares, victories and royal scenes |
| Channels | pulse1, pulse2 |
| Articulation | sustained |
| Tags | brass, fanfare, victory |
| duty envelope | `1 2 2 | loop 2` |
| volume envelope | `13 15 15 14 13 13 11 8 4 0 | loop 4 | release 6` |

### `harmony.warm` -- Warm Harmony

Deliberately capped at volume 9 so it cannot mask a lead at 15. 25% duty, moderate attack, short release.

| Field | Value |
|---|---|
| Role | inner-voice harmony that sits below a lead without competing |
| Channels | pulse1, pulse2 |
| Articulation | sustained |
| Tags | harmony, accompaniment, warm |
| duty envelope | `1` |
| volume envelope | `7 9 9 8 8 6 4 2 0 | loop 3 | release 5` |

### `lead.clear` -- Clear Lead

Immediate attack, a short settle onto a strong sustain, and a clean fall when released. 50% duty keeps it full enough to carry over a busy accompaniment.

| Field | Value |
|---|---|
| Role | primary melodic lead; the default voice for a main theme |
| Channels | pulse1, pulse2 |
| Articulation | sustained |
| Tags | lead, melody, bright |
| duty envelope | `2` |
| volume envelope | `15 15 14 13 12 12 10 7 4 1 0 | loop 4 | release 6` |

### `lead.dramatic` -- Dramatic Lead

Full volume throughout with a wide, fast vibrato after a four-frame delay. 75% duty is the phase inverse of 25% and sounds the same alone; it is used here so that this voice and Soft Lead can be stacked in unison without their waveforms simply summing.

| Field | Value |
|---|---|
| Role | loud declamatory lead for battle and confrontation themes |
| Channels | pulse1, pulse2 |
| Articulation | sustained |
| Tags | lead, battle, intense |
| duty envelope | `3` |
| pitch envelope | `0 0 0 0 2 3 3 2 0 -2 -3 -3 -2 0 | loop 4` |
| volume envelope | `15 15 15 14 14 12 9 6 3 0 | loop 3 | release 5` |

### `lead.flute` -- Wooden Flute

A breathy swell into the note, then a slow vibrato that only begins once the note has settled -- the delay is what makes it read as a wind instrument rather than as an effect.

| Field | Value |
|---|---|
| Role | airy melodic lead for village, pastoral and interior scenes |
| Channels | pulse1, pulse2 |
| Articulation | swelled |
| Tags | lead, wind, pastoral |
| duty envelope | `2` |
| pitch envelope | `0 0 0 0 0 0 1 2 2 1 0 -1 -2 -2 -1 0 | loop 6` |
| volume envelope | `4 7 9 11 12 12 9 6 3 0 | loop 4 | release 6` |

### `lead.soft` -- Soft Lead

Slower attack and a lower sustain than Clear Lead, at 25% duty, so the two can play together without the second one masking the first.

| Field | Value |
|---|---|
| Role | secondary melodic lead; a quieter counter-melody voice |
| Channels | pulse1, pulse2 |
| Articulation | sustained |
| Tags | lead, counter-melody, warm |
| duty envelope | `1` |
| volume envelope | `8 10 11 11 10 10 8 5 2 0 | loop 4 | release 6` |

### `pad.strings` -- String Pad

A seven-frame swell to a steady sustain and a six-frame fall. Written to be held for whole bars; the slow envelope is what keeps a repeated chord from sounding re-struck.

| Field | Value |
|---|---|
| Role | sustained string-like bed under a melody |
| Channels | pulse1, pulse2 |
| Articulation | swelled |
| Tags | pad, sustained, accompaniment |
| duty envelope | `2` |
| volume envelope | `2 4 6 8 9 10 11 11 11 9 7 5 3 1 0 | loop 7 | release 9` |

### `perc.cymbal` -- Cymbal

The longest decay in the library -- twenty-four frames, about two fifths of a second -- at the highest period range, so it washes rather than strikes. Use sparingly; it occupies the noise channel for most of a bar.

| Field | Value |
|---|---|
| Role | structural accent marking a phrase or section boundary |
| Channels | noise |
| Articulation | percussive |
| Tags | percussion, cymbal, accent |
| mode envelope | `0` |
| volume envelope | `13 12 11 11 10 10 9 9 8 8 7 7 6 6 5 5 4 4 3 3 2 2 1 1 0 | loop 24` |

### `perc.hat_closed` -- Closed Hat

Three frames and gone, and deliberately quiet at volume 9 so that a stream of sixteenths does not dominate the mix. Short enough that consecutive hits never overlap.

| Field | Value |
|---|---|
| Role | subdivision timekeeping; the fastest repeating percussion |
| Channels | noise |
| Articulation | percussive |
| Tags | percussion, hat, timekeeping |
| mode envelope | `0` |
| volume envelope | `9 5 2 0 | loop 3` |

### `perc.hat_open` -- Open Hat

The same hiss as Closed Hat held for sixteen frames with a long even decay, so an off-beat ring carries into the next down-beat.

| Field | Value |
|---|---|
| Role | off-beat accent; the open answer to the closed hat |
| Channels | noise |
| Articulation | percussive |
| Tags | percussion, hat, offbeat |
| mode envelope | `0` |
| volume envelope | `9 8 7 7 6 6 5 5 4 4 3 3 2 2 1 1 0 | loop 16` |

### `perc.kick` -- Kick

Periodic mode at a high period index, which gives a short buzzy tone rather than a hiss, under a five-frame decay. The tone is what makes it read as a drum with a body instead of as a click.

| Field | Value |
|---|---|
| Role | low percussive downbeat; the foundation of a drum pattern |
| Channels | noise |
| Articulation | percussive |
| Tags | percussion, kick, downbeat |
| mode envelope | `1` |
| volume envelope | `15 13 9 5 2 0 | loop 5` |

### `perc.snare` -- Snare

Broadband hiss with a sharp attack and an eight-frame decay. The mid period range is what separates it from the hats above and the kick below.

| Field | Value |
|---|---|
| Role | backbeat accent; the answering stroke to the kick |
| Channels | noise |
| Articulation | percussive |
| Tags | percussion, snare, backbeat |
| mode envelope | `0` |
| volume envelope | `15 14 11 8 6 4 2 1 0 | loop 8` |

### `perc.tick` -- Tick

Two audible frames at volume 4. Quiet enough to fill the gaps in a pattern without being heard as a beat of its own, which is the whole purpose of a ghost note.

| Field | Value |
|---|---|
| Role | soft ornamental percussion; ghost notes and light texture |
| Channels | noise |
| Articulation | percussive |
| Tags | percussion, ghost, texture |
| mode envelope | `0` |
| volume envelope | `4 2 0 | loop 2` |

### `perc.tom` -- Tom

Periodic mode, so it is pitched, under an arpeggio that falls three period steps across the note. The arpeggio values are negative because a negative arpeggio RAISES the period index and therefore lowers the sound, which is the inversion this channel imposes.

| Field | Value |
|---|---|
| Role | melodic percussion for fills and transitions |
| Channels | noise |
| Articulation | percussive |
| Tags | percussion, tom, fill |
| arpeggio envelope | `0 -1 -2 -3 | loop 3` |
| mode envelope | `1` |
| volume envelope | `14 12 10 8 6 4 2 0 | loop 7` |

### `pluck.harpsichord` -- Harpsichord

A brighter, longer-ringing relative of Plucked String: the decay holds its upper range far longer, and the duty stays thin, which is what gives it the characteristic metallic edge.

| Field | Value |
|---|---|
| Role | bright struck-string voice for courtly and formal scenes |
| Channels | pulse1, pulse2 |
| Articulation | plucked |
| Tags | pluck, formal, bright |
| duty envelope | `0` |
| volume envelope | `15 15 12 11 10 9 9 8 8 7 7 6 6 5 5 4 4 3 2 1 0` |

### `pluck.string` -- Plucked String

Sharp attack and a steady decay to silence with no sustain loop, so a long note dies away on its own exactly as a plucked string does. The duty thins for the first two frames, which supplies the pick transient.

| Field | Value |
|---|---|
| Role | plucked-string imitation for arpeggios and light accompaniment |
| Channels | pulse1, pulse2 |
| Articulation | plucked |
| Tags | pluck, arpeggio, accompaniment |
| duty envelope | `0 0 1 | loop 2` |
| volume envelope | `15 14 12 10 8 6 5 4 3 2 2 1 1 0` |

