# Returned external qualification artifacts — assessment

Two returns arrived. The second superseded the first.

| Return | Contents | Status |
|---|---|---|
| audio, 2026-12-17 | five WAV renders | superseded; assessed in §6 |
| **text, 2026-12-18** | **five FamiStudio Text exports** | **the authoritative return** |

| File | Bytes | Format | SHA-256 (first 16) |
|---|--:|---|---|
| `demo_battle_unmodified.txt` | 15,769 | FamiStudio Text 4.5.5 | `868b18dff6fbdedf` |
| `demo_battle_edited.txt` | 16,784 | FamiStudio Text 4.5.5 | `16524a94f9c9875d` |
| `demo_village_edited.txt` | 10,496 | FamiStudio Text 4.5.5 | `1147d9cfbc4dd04b` |
| `demo_original_song.txt` | 4,529 | FamiStudio Text 4.5.5 | `e52ec62dcf8e104b` |
| `demo_village_unmodified.txt` | 10,126 | FamiStudio Text 4.5.5 | `13e68111eef760a9` |

The village baseline arrived first as a **FamiTracker text export 0.4.2**
(158,633 bytes, `f8da47c42c7fc460`) — the wrong menu item — and was re-exported
correctly on request. Both states are recorded; only the FamiStudio Text one
is qualified below.

**These are self-identifying.** All five now carry `Project Version="4.5.5"`,
FamiStudio's own attribute ordering and its `Color=` attributes, which this
toolkit's exporter does not write. That is what audio could not provide and is
why these, unlike the WAVs, can qualify the application boundary.

---

## 1. The headline: both unmodified round trips are qualified

Both compositions, opened in FamiStudio 4.5.5 and re-exported untouched, are
equivalent to their sources — and the register traffic says so:

| Composition | Events | Material differences | APU writes each | Differing | Equivalence |
|---|--:|--:|--:|--:|---|
| `demo_village` | 120 | **0** | **10,768** | **0** | **PLAYBACK-IDENTICAL** |
| `demo_battle` | 263 | **0** | **6,579** | 24 | **PLAYBACK-EQUIVALENT** |

Measured by `tools/compare_playback.py` over a full loop plus the seam
(`make playback`). The tool is exercised against a negative control — two
unrelated compositions — which it reports PLAYBACK-DIVERGENT with exit status 1.

**`demo_village` is identical at the register level.** Not equivalent within a
tolerance, not equivalent modulo a rule — over a full loop and its seam the two
ROMs write the same **10,768** values to the same registers, in the same order. `demo_battle` differs only in 24 duty-bit
writes made while pulse 2's volume is zero.

These are the first APPLICATION-VERIFIED results in this project, and the first
time PLAYBACK-level equivalence has been claimed at all.

Getting there required fixing two defects that no amount of self-round-tripping
would ever have exposed, because both are invisible unless the real application
writes the file.

---

## 2. Defect 8 — the importer could not read ANY genuine FamiStudio export

Every one of the four files was refused on arrival:

```
REFUSED: channel 'DPCM' -- DPCM and expansion audio are not authorised
```

**FamiStudio writes every channel of the project's configuration, empty or
not.** `FamistudioTextFile.cs` does `foreach (var channel in song.Channels)`
with no emptiness test, so a plain 2A03 project always ends with a bare
`Channel Type="DPCM"` line. In all four returned files that line is the **last
line**, carries nothing, and no file contains a single `DPCMSample` or
`DPCMMapping`.

Our importer refused it on sight. Our exporter writes four channels and omits
DPCM, so every fixture the importer had ever been tested against lacked the
line. **The importer was unable to read any real FamiStudio export and nothing
had noticed.**

This is the exact mirror of defect 1 — the exporter's `Copyright=""`, which made
every file it produced unopenable — and it has the same cause: **both sides were
only ever tested against each other.** A format round trip between two of our
own components cannot find a disagreement with the application; only the
application can.

**Fixed** by deferring the decision from the channel's *existence* to its
*content*: an expansion channel carrying notes or pattern instances is refused
and names the count; an empty one is recorded as a diagnostic and ignored.

## 3. Defect 9 — a silent instrument mis-typing

With defect 8 fixed, `demo_battle_edited.txt` imported — and the comparison
reported `instrument.wave: 'triangle' vs 'pulse'`.

**A FamiStudio instrument is not bound to a channel; an NMT instrument is
wave-typed.** In the edited project, `bass.short` is played on **all four
channels**. Our wave inference took whichever channel it met first and
**silently gave the instrument one wave, mis-typing it everywhere else** —
precisely the silent loss §7 forbids.

It is not a corner case. `demo_village_edited.txt` does it too
(`bass.walking` on pulse 1 and triangle), and so does the FamiStudio-authored
piece, where the default `Instrument 1` plays on all four channels. **That is
the most natural thing a FamiStudio author can do.**

**Fixed by refusing, not by splitting**, and the reason matters: HMP-2
established that the same envelopes mean different things on different waves —
triangle volume is a gate rather than an amplitude, duty is inert on triangle,
noise duty is the mode bit, pitch envelopes are inert on noise, and the noise
arpeggio sign is inverted. Splitting one instrument into several would
manufacture instruments that sound unlike each other from one sound the
composer heard as one. The diagnostic names the instrument, the channels, the
waves they need, and the fix (duplicate the instrument per wave in the
application). `--allow-lossy` records it and continues.

## 4. The qualified round trips, measured

**Cycle timestamps are ignored on purpose.** Two ROMs built from different data
have different code layout, so their writes land a few CPU cycles apart even
when the music is identical — the first run of this comparison called 184 of
195 writes "differing" when every value was the same. What matters is which
register receives which value in which order, and the engine does all its
writes inside one frame's update.


`demo_battle_unmodified.txt` against `music/demo_battle.nmt`:

| | |
|---|---|
| Equivalence | **SEMANTIC** |
| Events compared | 263 |
| **Material differences** | **0** |
| Tolerated | 3 |
| Cosmetic | 2 (asset id, key — metadata the format does not carry) |

Then both were built and traced under the verification emulator:

| | ours | returned |
|---|--:|--:|
| APU writes | **6,579** | **6,579** |
| Differing writes | — | **24** |
| Registers involved | — | **`$4004` only** |
| Value pairs | — | **(112, 48) only** |
| Volume on both sides | — | **0** |

All 24 differences are duty bits on **pulse 2 while its volume is zero**, before
its first note — the channel is silent at every one of them. This is the
already-established inaudibility rule about instrument selection before
anything sounds, now confirmed at the register level rather than argued.

### The duty envelopes FamiStudio dropped

The application omitted the duty envelopes of `perc.hat_closed` and
`perc.snare`, both `[0]`, while keeping `perc.kick`'s `[1]`. It omits an
envelope whose values are all the default.

Because **noise duty is the mode bit**, a carry-over from `perc.kick` would have
made the hat and snare play periodic noise — audible, and exactly the class of
cross-instrument state bug HMP-2 found once already. So it was measured rather
than reasoned about: the `$400E` value sequences are **identical**, histogram
`{140: 51, 1: 96, 4: 48}` on both sides. The mode bit stays clear; nothing
carries over.

`nmt/compare.py` now treats an all-default envelope and an absent one as the
same sound, citing that measurement. **Only all-default qualifies** — a missing
non-default envelope is still material, and a missing *volume* envelope is
never equivalent, because absent volume means full volume while an all-zero
volume envelope means silence.

### 4.1 `demo_village`, the exact case

| | |
|---|---|
| Equivalence | **SEMANTIC**, 0 material over 120 events |
| APU writes | **10,768 each** |
| **Differing writes** | **0** |

Here too the application dropped one all-default duty envelope — `perc.tick`'s
`[0]`, on the noise channel, where duty is the mode bit — and here the register
trace is **completely unchanged**. That is a second, independent confirmation
of the all-default rule, on a different composition and a different instrument,
and this time with no other difference anywhere in the trace to reason around.

## 5. What each requested step returned

| Step | Asked for | Got | Outcome |
|---|---|---|---|
| 4 | `demo_village` unmodified Text export | FamiTracker 0.4.2 at first, then corrected | **APPLICATION-VERIFIED** — identical register traffic, §4.1 |
| 4 | `demo_battle` unmodified Text export | correct | **APPLICATION-VERIFIED**, §4 |
| 5 | edited Text exports | correct, both | import after the defect-9 fix; both refuse strictly, by design |
| 7 | FamiStudio-authored composition | correct | **imports strictly** and builds — see §5.1 |

The edits themselves were substantial rather than the two small changes the
checklist suggested: `demo_village_edited` differs from its source in 33
material respects and `demo_battle_edited` in 96, with notes reassigned to
different instruments and re-pitched across both. That is useful — a light edit
would have exercised less.

### 5.1 The authored piece, and a refusal that was too strict

`demo_original_song.txt` is a genuine FamiStudio-first composition: `Name="Untitled"`,
`Author="Unknown"`, one song, the default `Instrument 1`, 37 notes across all
four channels (10 / 9 / 8 / 10).

It was refused by defect 9's new rule — one instrument spanning waves — and
**that refusal was wrong for this file.** The rule's justification is that the
same envelopes mean different things on different waves. `Instrument 1`
**defines no envelopes at all**: the file contains zero `Envelope` lines. With
no envelopes there is nothing whose meaning could differ, so a per-wave copy
would be identical and no sound can change.

This is not an edge case. **A blank FamiStudio project starts with exactly such
an instrument**, and a composer sketching on four channels will use it on all
four. Refusing that would make the most ordinary FamiStudio-first workflow
impossible for no benefit.

The rule is now conditioned on the instrument actually defining envelopes. An
envelope-free instrument spanning waves is accepted, typed by the wave carrying
most of its notes, and **reported as a diagnostic** rather than passed over in
silence — the engine takes envelope values from the instrument and interprets
them per channel, so a bare instrument behaves the same on all four. Give it one
envelope and it becomes a refusal again, and a test holds that boundary.

The piece then **imports in strict mode — no `--allow-lossy`** — and builds:

| | |
|---|---|
| Length | 600 frames |
| Worst frame | **3,331 of 3,500** |
| Verdict | ACCEPTED_OVER_PREFERRED |
| Bound class | **SAMPLED** → **PROVISIONAL** |

**The remaining caveat is ours, not the author's.** The SAMPLED classification
comes from our own periodicity test, which compares consecutive loop passes:
passes 2 and 3 differ at 483 of 600 frames, so the bound is recorded as a
sample. The per-pass maxima are 2,848 / 2,916 / 2,848 — passes 1 and 3 agree —
which hints the cost series may repeat every *two* passes rather than every
one, in which case the playback is periodic and the detector simply does not
look that far. That is unverified: equal maxima do not prove identical series,
and establishing it needs pass 1 compared against pass 3 frame by frame.
Nothing about the returned file would change either way.

## 6. The earlier audio return, and why the two do not agree

The WAV return is superseded but one finding from it stands: both unmodified
renders were **one loop period at 60.0988 Hz to within one sample** (939,253
against 939,253.4; 563,551 against 563,552.0), which is a precise corroboration
of the tempo model.

**The two returns are not consistent with each other.** The audio showed
`demo_battle` diverging from frame 288 onward, while the Text export puts the
edits at frames 72–216. They therefore come from different states of the
project, and the **Text exports are treated as authoritative** — they are
self-identifying and were supplied as the corrected files. No conclusion here
rests on the WAVs.

Three audio measurement methods were implemented and rejected, each against our
*own* render of the same score, which is how the method rather than the audio
was shown to be at fault: per-note dominance (43%), same-pitch-across-time
(54%), and loudness-contour correlation (**r = −0.513** between two renders of
the same score, against r = 1.000 against itself and r = 0.056 for deliberately
wrong music). A loudness contour sounds as though it should be
timbre-independent; it is not, because per-frame RMS follows whichever voice a
renderer emphasises.

## 7. Position after this return

| Direction | Before | After |
|---|---|---|
| NMT → FamiStudio Text → NMT | FORMAT-VERIFIED | **APPLICATION-VERIFIED** for both compositions, with playback equivalence measured |
| FamiStudio opened, re-exported unmodified | BLOCKED | **APPLICATION-VERIFIED**, 2 of 2, one of them with an identical register trace |
| FamiStudio edited | BLOCKED | **the application step is done**; strict import refuses on defect 9's rule until instruments are duplicated per wave |
| FamiStudio-authored first | UNQUALIFIED | **imports in strict mode and builds** — 600 frames, 3,331 / 3,500; PROVISIONAL only because of our own SAMPLED bound |

**Nothing further is needed from the external run.** Every requested artifact
has been returned and assessed. The one remaining qualification limit —
`demo_original_song`'s SAMPLED bound — is a property of our own periodicity
detector, and closing it means comparing loop pass 1 against pass 3 here, not
re-exporting anything there.
