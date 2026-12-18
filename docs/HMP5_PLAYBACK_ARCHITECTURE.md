# HMP-5 WP A — playback backend evaluation and decision

**Decision: Candidate D, a hybrid of an established NSF emulator for
authoritative audio and the existing register-trace renderer as an independent
second path.** Implemented in `nmt/playback.py`. The emulator is
**Game Music Emu 0.6.3**, vendored under `third_party/gme`.

The evidence below was obtained by building each candidate and running it, not
by reading about it.

---

## 1. What was already here

| Component | What it does | Audio? |
|---|---|---|
| `tools/nesemu` | cycle-exact 6502, MMC3, PPU registers, NTSC frame timing; **captures APU register writes** | **no** — it models no APU analogue behaviour at all |
| `tools/apurender.py` | synthesises WAV from a captured register stream | yes, **MODEL-RENDERED** |
| `tools/make_nsf.py` | packages compiled music as an NSF | — |
| `tools/compare_playback.py` | diffs APU register traffic between two ROMs | — |

The important and easily missed fact: **nothing in the toolkit could produce
audio from an emulator.** `nesemu` has no APU synthesis, and `apurender`'s
waveform generation is ours. HMP-5 AC-05 says a model-only player cannot
establish fidelity, and that was precisely the position at the start of this
milestone.

## 2. The candidates, as measured

| | A — model renderer | B — NSF via emulator library | C — ROM execution with audio capture | D — hybrid |
|---|---|---|---|---|
| Audio provenance | MODEL-RENDERED | **EMULATOR-RENDERED** | EMULATOR-RENDERED | **EMULATOR-RENDERED + CROSS-VERIFIED** |
| Executes our compiled runtime | yes (ROM traced) | **yes** (NSF's own init/play on Blargg's 6502) | yes | yes |
| FamiStudio runtime compatibility | proven since HMP-1 | **proven** — our own NSFs load and play | would need new APU code | proven |
| NTSC timing | exact | exact (NSF NTSC rate) | exact | exact |
| Instrument envelopes | reproduced from registers | reproduced by execution | — | both |
| Loop behaviour | as captured | as executed, indefinitely | — | both |
| Sound effects | as captured | NSF carries music only | ROM carries both | ROM path retained |
| Startup latency | ROM build + trace, seconds | **NSF load, milliseconds** | seconds | fast path + slow path |
| macOS | pure Python, yes | **builds with cmake, yes** | yes | yes |
| Headless Linux | yes | **yes — verified here** | yes | yes |
| CPU / memory | heavy Python tracing | **light, native** | heavy | both |
| Licensing | ours | **LGPL 2.1**, dynamically loaded | ours | LGPL 2.1 + ours |
| Packaging | none | one shared library | none | one shared library |
| Maintainability | ours to keep correct | upstream maintains the hard part | **we would own a new APU** | shared |

**Candidate C was rejected on WP A's own instruction** — "prefer established,
appropriately licensed emulator technology rather than writing a new NES
emulator or APU implementation". Adding APU synthesis to `tools/nesemu` would
have made the audio evidence our own work checked by nothing, which is the
weakness the milestone exists to remove.

**Candidate A is retained, not discarded.** It is the second path that makes
CROSS-VERIFIED reachable: two independent implementations of the same hardware
driven from the same compiled bytes.

## 3. Why Game Music Emu

| | |
|---|---|
| Version | 0.6.3, tarball SHA-256 `4c5a7614acaea44e…` |
| Licence | LGPL 2.1 or later |
| Contents | Blargg's `Nes_Cpu` and `Nes_Apu`, driven by `Nsf_Emu` |
| Integration | `ctypes` against `libgme.so` / `libgme.dylib` — no build step on the Python side, library stays replaceable, which is what the LGPL asks |

**It executes the NSF's own init and play routines.** The 6502 code it runs is
our compiled FamiStudio Sound Engine and the data is our compiled music, so
the PCM is EMULATOR-RENDERED rather than a re-interpretation of the score. A
host-side sequencer reading NMT-MML would be weaker than even Candidate A and
is forbidden by §3.1.

Its API supplies, without further work, nearly everything the later work
packages need:

| HMP-5 need | API |
|---|---|
| WP F channel isolation | `gme_mute_voice`, `gme_mute_voices` |
| WP D.2 seeking with correct state | `gme_seek` — it replays from the start internally, so envelope and instrument state at the destination are what playing there actually produces |
| WP I optional listening fade | `gme_set_fade` |
| Accuracy | `gme_enable_accuracy` |

For an NSF it reports exactly our channel model: **Square 1, Square 2,
Triangle, Noise, DMC**.

### Two build flags that are not guessable

Both cost a build each to find, so they are recorded in `tools/build_gme.py`
rather than in anyone's memory:

- **`-DCMAKE_POLICY_VERSION_MINIMUM=3.5`** — 0.6.3 declares
  `cmake_minimum_required(VERSION 2.8)` and current CMake refuses outright.
- **`-DENABLE_UBSAN=OFF`** — the upstream build enables
  UndefinedBehaviorSanitizer by default. The first build succeeded and produced
  a `libgme.so` that **could not be loaded at all**: `libubsan.so.0: cannot
  open shared object file`. A library that builds cleanly and cannot be opened
  is worth a flag in a script.

## 4. Verification performed

Every row here was run, on this host, against artifacts this toolkit produced.

| Check | Result |
|---|---|
| Our own NSF loads | **yes** — `demo_village.nsf`, reported as "Nintendo NES", 1 track |
| Audio is produced | **yes** — 3.0 s, peak amplitude 14,280 |
| Voices enumerate | **5** — Square 1, Square 2, Triangle, Noise, DMC |
| Channel isolation | each channel renders alone with a distinct peak |
| **Isolation negative control** | **all five muted → peak exactly 0** |
| Per-channel pitch, `demo_village` | **74 of 74 notes confirmed** across pulse 1, pulse 2 and triangle |

**The pitch result is the one that matters**, and it is only obtainable this
way. HMP-4 tried to verify pitch from a mono mixdown and failed three times:
the bass outweighs the melody, and melody fundamentals sit exactly where bass
harmonics live. Rendering **one channel at a time** makes each render
effectively monophonic, and the measurement becomes unambiguous — energy at the
expected fundamental exceeds both neighbouring semitones by orders of
magnitude.

### One note that did not confirm, and why that was the method

A single `demo_village` note — frame 880, midi 77 — failed at first. It is
played by `lead.flute`, whose **pitch envelope is
`[0,0,0,0,0,0,1,2,2,1,0,-1,-2,-2,-1,0]`**, a vibrato shape. The probe sampled a
quarter of a *frame* into the note, inside the attack, where the envelope has
the pitch still arriving and the previous note's tail is still audible.

Sampled a quarter of the *note* in, midi 77 wins by three orders of magnitude
(6.8 × 10⁶ against 6.9 × 10³), and at 40%, 50% and 60% as well. The rule —
**sample inside the note, not at its edge, and account for pitch-modulated
instruments** — is now part of the fidelity tool, which is where HMP-1's
`oracle._pitch_is_modulated` already pointed.

Reporting that note as a fidelity failure would have been a false negative of
exactly the kind HMP-2-R1 nearly produced when a defective probe generator
looked like a boundary finding.

## 5. Provenance ladder, and where this project now stands

| Classification | Status |
|---|---|
| MODEL-RENDERED | available, `apurender` |
| RUNTIME-TRACE | available, `compare_playback` / `oracle` |
| **EMULATOR-RENDERED** | **available** — Game Music Emu over our NSFs |
| CROSS-VERIFIED | reachable: the two paths are independent |
| HARDWARE-VERIFIED | **out of scope for HMP-5** |

`nmt/playback.py` attaches a provenance to every `Render` at the point of
creation, and nothing in the module can raise a classification.

## 6. What this decision does not settle

- **Audible playback on this host.** There is no audio device and no
  `sounddevice`/`pyaudio`; rendering to a file is verifiable here, playing to
  speakers is not. That is a macOS-package question, not a backend question.
- **Sound effects.** NSF carries music only. Effect interaction stays on the
  ROM path, which already has `tools/make_sfxtest.py` and `sfx_oracle.py`.
- **Cross-verification figures.** The two paths exist; comparing them
  rigorously, including filtering, sample-rate and mixing differences, is WP C.
