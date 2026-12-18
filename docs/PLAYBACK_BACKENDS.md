# Playback backends — compatibility, provenance and distribution

Implementation: `nmt/playback.py`. Decision and evidence:
`docs/HMP5_PLAYBACK_ARCHITECTURE.md`.

## 1. The backends

| | `apurender` | `game-music-emu` |
|---|---|---|
| Provenance | **MODEL-RENDERED** | **EMULATOR-RENDERED** |
| Input | APU register traffic captured from the real ROM | NSF containing the compiled engine and music |
| Who executes the 6502 | `tools/nesemu`, ours | Blargg's `Nes_Cpu`, upstream |
| Who synthesises audio | **ours** | Blargg's `Nes_Apu`, upstream |
| Sound effects | yes — the ROM carries them | **no** — an NSF carries music only |
| Channel isolation | by recompiling | **in the emulator**, `gme_mute_voices` |
| Seek | — | `gme_seek`, which replays from the start internally |
| Dependencies | none beyond Python | `libgme.so` / `libgme.dylib` |

Both execute the real compiled runtime. Neither re-interprets the score, and a
host-side sequencer reading NMT-MML would be weaker than either and is
forbidden by HMP-5 §3.1.

`nmt/playback.py` attaches a provenance to every `Render` where it is created.
Nothing in the module can raise a classification.

## 2. What NSF execution does and does not qualify

**This distinction is load-bearing and is easy to lose.**

An NSF is a music-only container. Game Music Emu loads it, calls its INIT
routine and then its PLAY routine once per frame, and synthesises what the APU
registers are set to. The 6502 code being executed is our compiled FamiStudio
Sound Engine and the data is our compiled music, so:

| Qualified by NSF execution | **Not** qualified by NSF execution |
|---|---|
| the music data is well-formed and plays | behaviour inside the NES JRPG Engine |
| the sound engine drives the APU as intended | the engine's own NMI and frame budget |
| pitches, envelopes, timing and loops, per channel | bank switching and the fixed-bank trampoline |
| what the music sounds like in isolation | interaction with scene, PPU and input code |
| — | sound effects mixed over music |
| — | CPU cost in the real frame |

**An NSF player calls PLAY on a clean frame with nothing else running.** The
game engine calls the same routine inside a frame already carrying rendering,
logic and input, through a bank trampoline, with effects mixed over the music.
Those costs are measured on the **ROM path** — `tools/cpu_budget.py`,
`tools/oracle.py`, `tools/sfx_oracle.py`, `tools/compare_playback.py` — and
nothing in the NSF path replaces them.

So: **NSF execution qualifies the music. It does not qualify integration.**
Engine integration remains unauthorised and unperformed, and no result obtained
through this backend may be presented as evidence about it.

The ROM path is retained for exactly this reason, and it is where the
3,000/3,500-cycle profile, the bound classification and the sound-effect
behaviour continue to be measured.

## 3. DMC stays inactive

HMP-5 requires DPCM to remain disabled. Verified two ways, not one:

**By audio.** Rendering each demonstration with every voice muted except DMC:

| Composition | DMC-only peak |
|---|--:|
| `demo_village`, `demo_overworld`, `demo_battle`, `demo_character`, `demo_dungeon`, `demo_wayfarer` | **0** |

**By register traffic**, which is the stronger check — audio silence could hide
a channel that is enabled but has no sample programmed. Over 3,333 APU writes
from a built ROM:

| | |
|---|---|
| Writes to `$4010`–`$4013` | **1**, and it is `$4010 = 0` — the engine's init clearing the DMC rate and IRQ flag |
| Writes to `$4012` / `$4013` | **none**, so no sample address or length is ever programmed |
| `$4015` values written | only `0` and `15` |
| `$4015` writes with bit 4 set | **none** — DMC is never enabled |

`15` is `0b01111`: pulse 1, pulse 2, triangle and noise enabled, DMC bit clear.

Game Music Emu still reports a fifth voice, `DMC`, because the hardware has
one. It is listed by `nmt/playback.py` for that reason and is expected to stay
silent.

## 4. Distribution requirements

| Requirement | Why |
|---|---|
| Ship `third_party/gme/license.txt` beside the library | LGPL 2.1 notice obligation |
| Ship or offer the complete source in `third_party/gme` | LGPL 2.1 source obligation; the tree is unmodified and its hash is pinned by `tools/verify_vendored.py` |
| Load the library **dynamically** | LGPL 2.1 replaceability. `nmt/playback.py` uses `ctypes.CDLL`; a test asserts it and asserts the build passes `-DBUILD_SHARED_LIBS=ON` |
| **Never statically link it** | the one way to get this obligation wrong |
| Build with `-DENABLE_UBSAN=OFF` | the default build yields a library that cannot be loaded: `libubsan.so.0: cannot open shared object file` |
| Build with `-DCMAKE_POLICY_VERSION_MINIMUM=3.5` | 0.6.3 declares `cmake_minimum_required(VERSION 2.8)`, which current CMake refuses |
| State the version and hashes | release tarball SHA-256 `4c5a7614acaea44e5cb1423817d2889deb82674ddbc4e3e1291614304b86fca0`; upstream tree hash `76dd2acec35ecc0858f0680d39a05aeb3c064786d48700ce763c538f3c786762` |

The non-NES emulators the library also contains are built but never loaded.
They carry the same licence.

Full register in `docs/LICENSES.md`; provenance in
`third_party/gme/VENDORED.md`.

## 5. Degradation when the backend is absent

`nmt/playback.available_backends()` reports which backend can run and why one
cannot. With no library built, the emulator backend is unavailable and the
error names the remedy (`make gme`) and the consequence: only MODEL-RENDERED
playback, which by AC-05 cannot establish audio fidelity. It does not silently
fall back and call the result the same thing.
