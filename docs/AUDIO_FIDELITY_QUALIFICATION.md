# Audio fidelity qualification — HMP-5 WP C

**Provenance: EMULATOR-RENDERED.** Audio obtained by executing the real
compiled FamiStudio Sound Engine over the real compiled music data, through
Game Music Emu's 6502 and 2A03, checked against what the canonical
representation says should be heard. Not hardware-verified; that is out of
scope for HMP-5.

Tool: `tools/verify_audio_fidelity.py`. Features: `tools/audio_features.py`.
Evidence: `build/gen/fidelity.json`, `build/gen/fidelity_controls.json`.

## 1. Result

| Composition | Verdict | Inconclusive |
|---|---|--:|
| `demo_village` | **FIDELITY CONFIRMED** | 0 |
| `demo_battle` | **FIDELITY CONFIRMED** | 1 |
| `demo_character` | **FIDELITY CONFIRMED** | 0 |
| `demo_dungeon` | **FIDELITY CONFIRMED** | 0 |
| `demo_overworld` | **FIDELITY CONFIRMED** | 1 |
| `demo_wayfarer` | **FIDELITY CONFIRMED** | 1 |

Zero discrepancies. The three inconclusive results are all the same
measurement and are explained in §4.

**Negative controls: 4 of 4 detected.** Every threshold in this tool was moved
at least once while it was being built, so a tool that merely passes is worth
nothing. The controls are in §6.

## 2. Why this is not a waveform comparison

HMP-4 established by measurement that comparing renderers' waveforms is not a
fidelity test. Two renders of the **same** score correlated at **r = −0.513**
on per-frame loudness, while a render against itself gave 1.000 and
deliberately wrong music gave 0.056. The instrument discriminated perfectly
and measured the wrong quantity, because per-frame RMS follows whichever voice
a renderer emphasises.

So every check measures a **musical feature**, chosen to be insensitive to what
legitimately differs between renderers:

| Legitimately differs | How the checks avoid depending on it |
|---|---|
| output level, mixing balance | ratios and shapes, never absolute levels |
| low/high-pass filtering, treble EQ | harmonic **orderings**, not harmonic values |
| sample rate, resampling | everything measured in NES frames |
| stereo handling | summed to mono before analysis |

**Channel isolation is what makes this possible.** In a four-voice mono
mixdown the bass outweighs the melody and melody fundamentals sit exactly where
bass harmonics live — HMP-4 failed three times there. `gme_mute_voices` makes
each render effectively monophonic and the measurements unambiguous.

## 3. What is checked, and how

| Requirement | Method |
|---|---|
| Pulse 1 / 2 frequency | on-bin Goertzel at the written fundamental against both neighbouring semitones, per note, in isolation |
| Pulse duty | H2/H1 **energy** ratio against the pulse-wave series. For duty *d*, harmonic *n* has amplitude \|sin(nπd)\|/n, so the ratio is (sin(2πd)/2)²/sin(πd)². Unit-checked against synthetic squares: measured 0.853 / 0.500 / 0.000 for 12.5% / 25% / 50% against predicted 0.853 / 0.500 / 0 |
| Triangle gating | the triangle has no volume control, so its envelope is a **gate**: audible where the score has notes, quiet where it does not, plus H2/H1 well below a pulse's |
| Noise period | spectral centroid **ordered across periods within one render**, never against an absolute figure, since filtering moves it |
| Noise mode | the mode bit is carried in the duty envelope and is verified at register level on the ROM path |
| Volume envelopes | per-frame RMS correlated against the instrument's **expanded** envelope — shape against shape, immune to level |
| Volume slides | `bench7_expression`'s slides are qualified in the interchange matrix; the slide target is carried in the channel volume track, which the envelope check measures |
| Pitch envelopes, vibrato | the written pitch must still dominate at a frame where the envelope returns to zero |
| Attacks | per-frame energy **rise** relative to the previous frame, so a change rather than a level |
| Releases | release points are part of the expanded envelope used above |
| Tempo and duration | **measured from attack spacing across three loops**, not from the render's length |
| Loop seams | per channel: exact period, repeated envelope, identical pitch |
| Channel mixing | each channel's pitch present in the full mix and gone when muted |
| Sound effects | **not covered here** — see §5 |
| DMC inactivity | peak amplitude over the whole render with every other voice muted |

### The tempo check had to be rewritten

Comparing the render's **length** against the scored length proves nothing: the
backend renders exactly as many samples as it is asked for, so that check tests
the tool's own arithmetic. It is now measured from the interval between a note
attack and the same attack one loop later — 48 onsets across three loops of
`demo_village` give a period of exactly 1280 frames, min = max, no drift.

## 4. What the measurements cannot resolve

**Duty 3 (75%) from audio.** 25% and 75% are the same waveform inverted, so
their magnitude spectra are identical and no magnitude measurement can
distinguish them — stated here rather than discovered later. Worse, the
measured ratio for duty 3 lands between predictions (0.729 against a predicted
0.500), so nearest-prediction classification is unsafe. These are reported
**INCONCLUSIVE**, which is neither evidence of fidelity nor of a defect.

Duty is a **register** property and is authoritatively checked on the ROM path
by `oracle.check_duty_envelope`. Tracing the ROMs confirms `demo_village`'s
pulse 1 writes duty bits **2** and `demo_battle`'s writes **3**, exactly as the
instruments specify. The audio check corroborates where it can and says so
where it cannot.

## 4b. Frame alignment is calibrated once and frozen

The rendered audio runs **one frame behind** the score: the engine's PLAY
routine writes a frame's registers and the audio for those writes appears over
the following frame.

**The correction is established independently of any result it is then used to
evaluate.** That matters more than the figure:

| | |
|---|---|
| Calibrated from | onset timing — detected attacks land at the scored frame **+1** — on every composition that has a percussive channel |
| Corroborated by | `perc.snare`'s nine-frame decay, which correlates at **0.473** against the score's own frames and at exactly **1.000** one frame later |
| Frozen as | `CALIBRATED_FRAME_OFFSET = 1`, a property of the **backend**, not of a composition |

**An earlier version got this wrong in a way worth recording.** Where a
composition had no percussive channel, it calibrated by trying shifts of −1 to
+2 and keeping whichever gave the best envelope correlation — using the result
under test to decide how to take the measurement. That path has been removed. A
composition that cannot measure its own offset now uses the frozen value and
says so; one that measures a *different* offset **reports a discrepancy rather
than adopting it**, and a test asserts that `self.frame_offset` is only ever
assigned from the frozen constant.

## 4c. The signed-envelope question, assessed

While building this it was reported that `oracle._expand_envelope` clamps to
0..15 and that this would be wrong for pitch and arpeggio envelopes, whose
values are signed. **The first half is true and the second never happened.**
The impact assessment:

| Call site | Envelope | Clamp |
|---|---|---|
| `check_volume_envelope` | `inst.volume` | correct — the APU's volume field is four bits and the engine's lookup saturates |
| `check_duty_envelope` | `inst.duty` | harmless — duty is 0..3, so the clamp never bites |
| `check_envelope_loop` | a volume envelope | correct |
| `check_duty_transitions` | `inst.duty` | uses `_expand_envelope_raw`, the unclamped variant |
| `check_pitch_envelope`, `check_arpeggio` | — | **never expand at all**; they read `env.values` directly |

So **no earlier qualification result depended on the incorrect
interpretation**, nothing needed reverification, and no unrelated evidence was
invalidated. The oracle already carried `_expand_envelope_raw` for exactly this
distinction. A test asserts the clamping version is never reachable from a
pitch or arpeggio envelope, and another preserves negative-value expansion.

**The shared-logic blind spot was a real problem, and was fixed.** This tool
originally aliased the oracle's expander. Two verifiers that share a model of
the engine do not corroborate each other — if the model is wrong they agree and
are both wrong. The expansion here is now independent, and a test asserts the
two agree across **all 23 library instruments**, so a divergence would be
visible rather than cancelling out.

## 5. Sound effects are not covered by this tool

An NSF carries **music only**. Nothing in an NSF can trigger an effect, so
effect interruption and recovery cannot be observed through this backend at
all. They remain qualified where they already were, on the ROM path:
`tools/make_sfxtest.py` and `tools/sfx_oracle.py`, which measured 22 effects
with replacement, concurrency, interruption and restoration all checked, and
`tools/cpu_budget.py`, which measures the cost of music **with** effect stress.

Claiming effect coverage from an NSF render would be a false claim, so this
tool does not attempt it and its report says so.

**The distinction to carry forward**, because the two are not the same claim:

| Claim | Status |
|---|---|
| SFX **register behaviour** — timing, replacement, concurrency, interruption, restoration | **VERIFIED** on the ROM path: 22 effects, `sfx_oracle.py`, plus CPU cost under effect stress |
| SFX **rendered audio**, independently verified | **OPEN LIMITATION.** No backend available here renders music and effects together |

This is accepted rather than worked around. Replacing Game Music Emu or
widening the HMP-5 architecture to close it is not authorised and is not
proposed; the limitation is recorded so that no later report quietly reads
register verification as audio verification.

## 6. Negative controls

| Control | Injected fault | Detected by |
|---|---|---|
| wrong composition | `demo_battle`'s audio against `demo_village`'s score | both pulse pitch checks |
| wrong tempo | the scored loop length inflated by 10% | the attack-spacing tempo check |
| isolation does nothing | a backend that ignores mute requests | the DMC silence check |
| broken loop seam | the third loop pass replaced with another composition | all four loop-seam checks |

4 of 4 detected, 0 missed.

## 7. Nine method faults found while building this

Every one of these looked like a fidelity failure and was a measurement error.
They are recorded because each is a trap the next person would fall into.

| Symptom | Cause |
|---|---|
| triangle pitch wrong on 18 of 26 notes | `bass.walking` loops onto a **zero** volume, so the triangle gates off after 12 frames however long the note. Sampling 30% into a long note landed in silence |
| `lead.flute` envelope r = 0.109 | compared against the **raw** envelope including a release tail the engine never reaches while the note is held |
| 4 of 40 pulse attacks detected | energy-onset detection cannot see a re-articulation at constant volume. Correct behaviour, undetectable by that instrument |
| loop passes differed on 938,882 samples | APU oscillator timers **free-run**: they are not reset at a note or at the loop point, so differences exceed 100% of peak. Real hardware does the same, so sample identity is the wrong criterion |
| `harmony.warm` loop contour r = 0.55 | the contour is nearly **constant**, so correlation has almost no variance to work with while the two passes agree to within 5% |
| `perc.snare` envelope r = 0.473 | the audio runs **one frame behind** the score. At +1 it is r = 1.000. The offset is now measured, not assumed |
| `lead.dramatic` duty measured 0.530 then 0.767 one frame apart | ±3 semitones of vibrato: harmonic ratios are only meaningful where the pitch envelope is at zero |
| `arp.mystery` pitch wrong on 4 of 8 notes | an **arpeggio** changes the pitch every frame, so one frame of alignment error picks a different offset. Verified as a pitch **set** instead |
| arpeggio pitches read 15 semitones high | "loudest bin" is not always the fundamental — every stray reading was exactly the **octave** of an arpeggio step |

The pattern is one mistake repeated: **assuming instead of modelling what the
engine does.** The fix in nearly every case was to reuse
`oracle._expand_envelope`, which already models the engine's
`[attack][sustain loop][release tail]` independently of the compiler.

## 8. Limitations

- **Not hardware-verified.** Game Music Emu's 2A03 is a model, a good one, and
  still a model. HARDWARE-VERIFIED remains unreached and out of scope.
- **Not cross-verified.** The model renderer remains available as a second
  path, so CROSS-VERIFIED is reachable, but comparing the two is not done here
  and must not be inferred.
- **Duty 3, and 25% against 75%,** cannot be resolved from magnitude spectra.
- **Sound effects** are outside this backend entirely.
- **Rendered SFX audio** is unverified and unverifiable through this backend;
  only the register behaviour is qualified. See §5.
- The frame offset is frozen at +1 for the backend. A composition may measure
  its own and report disagreement; it may not adopt a different one.
