# Game Music Emu — vendored

| | |
|---|---|
| Upstream | https://github.com/libgme/game-music-emu |
| Version | **0.6.3** |
| Release tarball SHA-256 | `4c5a7614acaea44e5cb1423817d2889deb82674ddbc4e3e1291614304b86fca0` |
| Vendored tree hash | `76dd2acec35ecc0858f0680d39a05aeb3c064786d48700ce763c538f3c786762` (upstream files only) |
| Files | 135 upstream files |
| Licence | **LGPL 2.1 or later** (`license.txt`; `license.gpl2.txt` is the GPL 2 text it refers to) |
| Retrieved | 2026-12-18 |

The vendored tree hash is over every file's path and content, so it can be
recomputed; see `tools/verify_vendored.py`.

## Why this library

HMP-5 WP A asks for established, appropriately licensed emulator technology
**rather than a new NES emulator or APU implementation**. This is that library.
It carries Blargg's `Nes_Cpu` and `Nes_Apu`, which are the reference-quality
6502 and 2A03 implementations most other NES music players descend from, and
`Nsf_Emu` drives them from an NSF's own init and play routines.

**That last point is the whole reason it qualifies.** The NSFs this toolkit
produces contain the real compiled FamiStudio Sound Engine and the real
compiled music data. Game Music Emu executes that 6502 code — it does not
re-interpret a score — so the PCM it returns is **EMULATOR-RENDERED** under
HMP-5 WP C's ladder rather than MODEL-RENDERED.

## What is used

Only the NSF path and the C API in `src/gme.h`:

- `gme_open_file`, `gme_start_track`, `gme_play`, `gme_delete`
- `gme_voice_count`, `gme_voice_name`, `gme_mute_voice`, `gme_mute_voices`
- `gme_seek`, `gme_tell`, `gme_set_fade`, `gme_enable_accuracy`

For an NSF it reports five voices — Square 1, Square 2, Triangle, Noise, DMC —
which is exactly the channel model this project uses, with DMC disabled.

Nothing in this tree is modified: the upstream layout is kept intact so the upstream `CMakeLists.txt` builds it unchanged. The SNES, Genesis, Game Boy and other
emulators it ships with are built but unused.

## Building

`tools/build_gme.py`, or `make gme`. Two flags are needed and both are
non-obvious:

- `-DCMAKE_POLICY_VERSION_MINIMUM=3.5` — 0.6.3 declares
  `cmake_minimum_required(VERSION 2.8)` and current CMake refuses it outright.
- `-DENABLE_UBSAN=OFF` — the build enables UndefinedBehaviorSanitizer by
  default, which produced a `libgme.so` that could not be loaded at all on this
  host (`libubsan.so.0: cannot open shared object file`).

The build output goes to `build/gme/`, never into this directory, and is not
committed.

## Licence obligations

LGPL 2.1 permits use by a differently licensed application provided the library
remains replaceable and its source is available. Both hold here: it is loaded as
a **shared library** through `ctypes` at runtime, never statically linked, and
the complete unmodified source is in this directory. Any distribution package
must keep `license.txt` alongside the binary and must not statically link it.
See `docs/LICENSES.md`.
