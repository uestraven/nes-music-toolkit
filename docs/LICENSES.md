# Third-party licences and redistribution obligations

Every third-party component touched during HMP-0, whether vendored or only
read. Licence texts were read in the component's own repository on
**2026-12-16**.

---

## 1. Vendored — ships with this repository

### FamiStudio Sound Engine

| | |
|---|---|
| Files | `third_party/famistudio/famistudio_ca65.s`, `third_party/famistudio/NoteTables/*.bin` |
| Upstream | https://github.com/BleuBleu/FamiStudio |
| Revision | `5695ff65d22acbc40f862c5142a643e5ccb8c9bc` (2026-12-12) |
| Licence | **MIT**, Copyright (c) 2019 BleuBleu |
| Modified | **No.** Byte-identical to upstream; a test asserts the SHA-256 |
| Notice | `third_party/famistudio/LICENSE`, beside the code |
| Provenance record | `third_party/famistudio/VENDORED.md` |

**Obligation.** MIT requires the copyright notice and the permission notice to
be included in all copies or substantial portions of the software. Satisfied by
`LICENSE` travelling with the source, by this page, and by a test that fails if
either the licence file or the provenance record goes missing.

**For a released ROM.** A ROM built from this engine is an object-form
distribution of MIT-licensed source. MIT imposes no condition on a binary
beyond the notice accompanying copies of the *software*; for a game that means
the notice belongs in the release package and, by convention, in the credits.
This is the only obligation a release carries and it is cheap.

**What was deliberately not vendored.** `SoundEngine/DemoSource/` upstream
contains demonstration songs transcribed from *Journey to Silius*,
*Shatterhand* and *Silver Surfer*. Those are commercial game soundtracks.
HMP-0 §12 forbids using copyrighted game soundtracks or extracted commercial
game assets, so none is vendored, referenced or used as benchmark material.
Two tests assert it: one that the demo directory was not vendored, one that no
file under `music/`, `bench/`, `nmt/`, `tools/` or `build/gen/` names any of
them.

### NES verification emulator

| | |
|---|---|
| Files | `tools/nesemu/*.py` |
| Upstream | the NES JRPG Engine, `tools/nesemu/`, at `739d4720…` |
| Licence | **the project owner's own code.** No third-party licence applies |
| Modified | **No** |

Copied rather than shared because the toolkit must not depend on the engine
repository (`docs/REPOSITORY_ARCHITECTURE.md` §6). HMP-8 should extract it into
a shared package so a fix in one place reaches both.

---

### Game Music Emu 0.6.3

| | |
|---|---|
| Files | `third_party/gme/**` (135 upstream files, layout kept intact) |
| Upstream | https://github.com/libgme/game-music-emu, tag `0.6.3` |
| Pin | release tarball SHA-256 `4c5a7614acaea44e5cb1423817d2889deb82674ddbc4e3e1291614304b86fca0` |
| Vendored tree hash | `76dd2acec35ecc0858f0680d39a05aeb3c064786d48700ce763c538f3c786762` (upstream files only) |
| Licence | **LGPL 2.1 or later**, Copyright (C) Shay Green and contributors |
| Modified | **No.** Unmodified upstream tree; `tools/verify_vendored.py` asserts the tree hash |
| Notice | `third_party/gme/license.txt` (and `license.gpl2.txt`, which it references) |
| Provenance record | `third_party/gme/VENDORED.md` |

**Why it is here.** HMP-5 WP C requires audio obtained by executing the
compiled runtime rather than synthesised from a model. This library carries
Blargg's `Nes_Cpu` and `Nes_Apu` and runs an NSF's own init and play routines,
so it executes our compiled FamiStudio Sound Engine over our compiled music
data. WP A directs us to prefer established, appropriately licensed emulator
technology over writing our own APU, and this is that technology.

**LGPL obligations, and how they are met.** The LGPL permits a differently
licensed application to use the library provided the library remains
replaceable and its source is available:

| Obligation | How it is satisfied |
|---|---|
| Source availability | the complete unmodified source is in `third_party/gme`, and its tree hash is recorded and tested |
| Replaceability | loaded as a **shared library** through `ctypes` at run time (`nmt/playback.py`). **Never statically linked** |
| Notice with binaries | `license.txt` must be shipped beside `libgme.so` / `libgme.dylib` in any distribution package |
| Modification marking | none to mark; the tree is unmodified. Build flags are passed on the command line by `tools/build_gme.py`, not patched in |

**A distribution package must not statically link it.** That is the one way to
get this wrong, and `nmt/playback.py` loads it dynamically precisely so the
question cannot arise.

The non-NES emulators the library also contains — SNES, Genesis, Game Boy and
others — are built but never loaded. They carry the same licence.

## 2. Build dependency — not vendored, pinned

### cc65 2.19

| | |
|---|---|
| Upstream | https://github.com/cc65/cc65, tag `V2.19` |
| Pin | source tarball SHA-256 `157b8051aed7f534e5093471e734e7a95e509c577324099c3c81324ed9d0de77` |
| Licence | **zlib** |
| Obligation | notice; origin not to be misrepresented; altered versions marked |
| Status | **unaltered**, built from the pinned tarball by the documented procedure |

Same pin as the host engine, deliberately: two different toolchain versions
producing two different ROMs would be a reproducibility problem, not a
convenience.

`ca65 --version` reports `V2.18` on a correct build because the release archive
carries no git metadata for the version string. **The authoritative identity is
the tarball hash.**

---

## 3. Evaluated and read — nothing vendored, no obligation incurred

| Component | Upstream | Licence | Why it was read |
|---|---|---|---|
| **GGSound** | `github.com/gradualgames/ggsound` | **Unlicense** (public domain) | Candidate B. Code size measured by assembling it; nothing retained |
| **Pently** | `github.com/pinobatch/pently` | **zlib**, © 2017 Damian Yerrick | Candidate B, and its score language informed `docs/MUSIC_LANGUAGE.md`. Code size measured; nothing retained |
| **NES-MDB** | `github.com/chrisdonahue/nesmdb` | **MIT**, © 2018 Christopher Donahue | Work Package J. Nothing retained; see below |
| **FamiStudio application** | `github.com/BleuBleu/FamiStudio` | MIT | the source is the authority for the data format and the text format. The 4.5.5 release binary was downloaded and **never executed** — the sandbox refused |

**Pently's acknowledgment clause.** zlib says an acknowledgment in product
documentation "would be appreciated but is not required". Pently's score
language materially informed the composition-language design even though no
Pently code is used, so the acknowledgment is made here and in
`docs/MUSIC_LANGUAGE.md` §1.

**If GGSound or Pently is ever adopted**, each becomes a §1 entry with its own
`third_party/` directory, `LICENSE` and `VENDORED.md`. Pently's zlib clause 2
would then apply: an altered version must be plainly marked as such.

---

## 4. The NES-MDB dataset — a rights question, not a licence question

The `nesmdb` **code** is MIT. The **dataset** is distributed separately through
Google Drive links in its README and is **not covered by that licence**.

It consists of 5,278 songs from the soundtracks of **397 commercial NES games**,
with 296 identified composers, aggregated from VGMRips. Accordingly:

* **it is not downloaded, not vendored and not referenced** by anything here;
* **no composition derived from it may enter production game assets**;
* **training a model on it is not authorised** under the Work Package J
  instruction, and the evaluation does not assume it;
* even analytical use is a rights question that would have to be answered before
  any engineering question.

See `docs/NESMDB_EVALUATION.md` §5.

---

## 5. Optional tooling, not a dependency

| Tool | Licence | Use | Required |
|---|---|---|---|
| `ffmpeg` | LGPL/GPL depending on build | WAV → MP3 review copies | **No.** The WAV is the artifact; the MP3 is a convenience |

The locally available build (ffmpeg 9.1, `--enable-gpl --enable-version3`) is
GPL-licensed. It is **invoked as an external program and nothing links against
it**, so no copyleft obligation reaches this repository. It must not become a
build dependency; if MP3 review copies are ever required rather than optional,
that decision needs its own licence review.

---

## 6. Compliance checklist for a release

1. `third_party/<component>/LICENSE` present and unmodified for every vendored
   component — **asserted by a test**.
2. `third_party/<component>/VENDORED.md` records upstream URL, revision,
   retrieval date, licence and whether the file was modified — **asserted by a
   test**.
3. The vendored playback engine is byte-identical to upstream — **asserted by a
   test** on its SHA-256.
4. No commercial soundtrack material is present or referenced in the source
   tree — **asserted by two tests**.
5. This page lists every component — **manual**, and the thing to check first
   when a dependency is added.
6. The release package carries the MIT notice for the FamiStudio Sound Engine.
7. All original music carries an author and an asset ID.
