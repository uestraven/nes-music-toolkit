# NES Music Database — evaluation

**Work Package J.** Read-only inspection of `github.com/chrisdonahue/nesmdb`
(cloned 2026-12-16) and the paper's abstract and description at
`arxiv.org/abs/1806.04278`.

---

## 0. Verdict

**NES-MDB does not reduce the engineering effort required for this project's
composition, conversion, analysis or auditioning systems, and must not become a
production dependency.** One component is worth adapting, three are worth
reading, and three should be rejected outright.

The reason is structural rather than incidental: NES-MDB exists to *shield*
researchers from the APU — its README says so — by flattening real register
traffic into fixed-rate piano rolls. This project needs the opposite. We
generate register traffic from musical intent and have to be exact about the
hardware at every step. A format designed to hide the synthesiser is the wrong
intermediate representation for a system that programs it.

---

## 1. Classification

| Component | Class | Reason |
|---|---|---|
| `nesmdb/apu.py` register and bit-field decomposition tables | **Adapt** | pure data, MIT, independently useful, and the one artifact here that saves real work |
| NES Language Modeling (NLM) format | **Reference only** | a good model for a register-trace archival format; not a composition format |
| Expressive and separated score formats | **Reference only** | a useful external check on NMT-IR's dimensionality |
| The NES synthesizer primer in the README | **Reference only** | accurate, concise, and already covered by NESdev |
| MIDI format | **Reject as a representation** | lossy against NMT-IR for every purpose here |
| Blended score format | **Reject** | its own authors recommend against it for NES generation |
| The VGMPlay rendering path | **Reject** | a compiled C dependency downloaded at install time, for a job already done better |
| The dataset itself | **Reject as a production input** | 5,278 songs from 397 commercial games |

---

## 2. What was examined

### 2.1 The formats

| Format | Shape | Rate | Assessment |
|---|---|---|---|
| **MIDI** | note / velocity / timbre events, four voices (`P1`, `P2`, `TR`, `NO`), velocity as CC11 and timbre as CC12 | 44.1 kHz timing resolution | The timbre-as-CC12 convention is a reasonable hack. It carries no envelope, no loop point, no pattern structure and no instrument identity — everything the production path needs |
| **Expressive score** (`exprsco`) | `numpy.uint8` array `N×4×3`: note, velocity, timbre per voice | **24 Hz, lossy by design** | The 24 Hz quantisation is disqualifying on its own. NES music is authored and played at 60.0988 Hz; a 24 Hz grid cannot express a 1-frame note, a 3-frame envelope step, or anything about attack timing |
| **Separated score** (`seprsco`) | `N×4`, notes only | 24 Hz | the same, with less information |
| **Blended score** (`blndsco`) | lists of sounding notes, voices flattened | 24 Hz | the authors themselves write *"we do not recommend studying it for the purposes of novel NES music generation"* |
| **NLM** | a text instruction stream: `function,value` lines and `w,samples` waits, at 44.1 kHz | sample-accurate | **The interesting one.** §4 |
| **Raw VGM** | timestamped register writes at 44.1 kHz, VGM 1.61 | sample-accurate | the source everything else is derived from |

### 2.2 Channel-specific musical attributes

`nesmdb/apu.py` decomposes each register into named bit fields: for the pulse
channels `du` duty, `lh` length halt, `cv` constant volume, `vo` volume, `se`
sweep enable, `sp` sweep period, `sn` sweep negate, `ss` sweep shift, `tl`
timer low, `ll` length load, `th` timer high; and the corresponding sets for
triangle, noise, DMC, `$4015` and `$4017`. The value ranges per voice are
documented and the triangle is correctly noted as carrying note information
only — it has no volume control.

This matches what this project derived independently from NESdev and from the
two playback engines, which is a useful confirmation. The table itself is the
**Adopt/Adapt** candidate: it is data, it is MIT, and transcribing it by hand is
exactly the kind of work that produces a quiet off-by-one.

### 2.3 Conversion architecture

A chain: `VGM → ndf → rawsco → exprsco → seprsco → blndsco`, with MIDI and NLM
hanging off it, and inverse functions for most steps. The design is clean and
the inverses are real; `rawsco_to_ndf` reconstructs register writes from the
score, including sweep handling and frame-counter mode changes.

**It is the right architecture for the wrong problem.** Every step downward
loses information deliberately, because the goal is a representation a model
can learn. This project's pipeline runs the other way: musical intent →
engine data → register traffic, with nothing lost in between and every step
exact.

### 2.4 Audio rendering

`convert.py` renders by writing a VGM and invoking **VGMPlay 0.40.8**, which
`setup.py` downloads from GitHub, patches (`USE_LIBAO = 1` commented out),
compiles and installs at `pip install` time.

Compare with what this project already has: `tools/apurender.py` takes the
cycle-stamped register traffic of **the actual benchmark ROM running the actual
playback engine on the actual music data** and renders it with a pure-stdlib
model. It has no network dependency, no C compiler, no install step, and it is
driven by the real driver rather than by a transcription.

Where NES-MDB's path would be better is fidelity: VGMPlay's APU emulation is
mature, and ours explicitly does not model the hardware envelope generator, the
sweep units, the length counters or DPCM output. But the feasibility report's
§13 already identifies a better answer to that — qualify an emulator with a
documented audio dump — and VGMPlay is not that emulator either, because it
plays VGM logs rather than running the ROM.

---

## 3. Python 3 modernisation requirements

The package states its own status: *"`nesmdb` is a Python 2 (support for
Python 3 forthcoming) package"*. That note is from 2018.

Measured on the clone:

| Issue | Extent |
|---|---|
| Python 2 `print` statements | 9 occurrences |
| `cPickle as pickle` | present |
| Implicit relative imports (`import apu`, `import cycle`, `import convert`) | throughout the package |
| `scipy.misc.imsave` | imported; **removed from SciPy since 1.3** |
| Python 2 idioms in six of the nine modules | `nesmdb/score/midi.py`, `blndsco.py`, `rawsco.py`, `exprsco.py`, `nesmdb/cycle.py`, `nesmdb/convert.py` |
| Third-party dependencies | `numpy`, `scipy`, `librosa`, `pretty_midi` — **none installed in this environment** |
| Native dependency | VGMPlay 0.40.8, downloaded and compiled at install |

A port is not difficult — it is mechanical, perhaps a day — but it buys access
to formats this project has already decided not to use, and it brings a
dependency tree (`librosa` alone pulls in a large scientific stack) into a
toolkit that currently needs **nothing beyond the Python standard library and
the pinned cc65**. That dependency-freedom is a design property worth keeping;
`docs/REPOSITORY_ARCHITECTURE.md` makes it explicit.

**Recommendation: do not port.** If the `apu.py` tables are adopted, transcribe
that one file's data with attribution rather than depending on the package.

### 3.1 Alternative modern rendering dependencies, assessed

| Option | Assessment |
|---|---|
| **The existing `tools/apurender.py`** | already works, zero dependencies, driven by the real ROM. **Keep as the offline reviewing path** |
| **An emulator with a documented WAV dump** (FCEUX `--soundrecord`, for instance) | **the recommended route to emulator-rendered production audio.** Qualify it the way Mesen was: pinned version, settings contract, verified behaviour |
| **Mesen 2.1.1, the already-pinned emulator** | cannot do it today. Its own container contract records *"audio is not verified in the container: the audio device is a dummy"*, and its sandboxed Lua exposes no audio-sample API |
| **libgme / Game Music Emu** | a mature NSF renderer and a reasonable fallback. The locally available ffmpeg 9.1 is **not** built with libgme, so this would mean a new native dependency |
| **VGMPlay** | plays VGM logs, not ROMs. Wrong tool for qualifying a playback engine |
| **FamiStudio's own `wav-export`** | available, and it renders FamiStudio's model of the music rather than the ROM's output. Fine for review, wrong for qualification |

---

## 4. The one idea worth importing

**NLM is a good model for a register-trace archival format**, and this project
has a use for one that NES-MDB did not anticipate.

`tools/apurender.py` already captures `(cpu_cycle, register, value)` from the
verification emulator. Serialising that trace — rather than only the rendered
WAV — would give each approved track a **register-level production artifact
identity**: a diffable, hashable record of exactly what the engine programmed,
independent of any renderer. Two builds that produce the same trace produce the
same music, whatever renders it. That is a stronger reproducibility claim than
comparing two WAV files, which depend on the renderer's own version.

Differences from NLM, all deliberate:

* **CPU cycles, not 44.1 kHz samples.** The source of truth is the CPU clock and
  converting to samples loses the relationship to the frame.
* **Binary or compact text, not one line per instruction.** NLM's verbosity is
  for language models; ours is for diffing and hashing.
* **One trace per track, named by asset ID and source revision**, so it fits
  the mandate §15 production lifecycle.

This is a small HMP-5 item, and NES-MDB is the reference for it.

---

## 5. Licensing and dataset rights

| | |
|---|---|
| **Code** | MIT, © 2018 Christopher Donahue. `LICENSE.txt`. Permissive; notice must travel with copies |
| **Dataset** | **separately distributed** via Google Drive links in the README, and **not covered by the code licence** |
| **Dataset contents** | 5,278 songs from the soundtracks of **397 commercial NES games**, 296 identified composers |
| **Provenance** | aggregated from VGMRips, i.e. logs captured from commercial ROMs |

**The dataset is commercial game music.** Its research use is one thing; this
project's use would be another entirely. HMP-0 §12 forbids using copyrighted
game soundtracks or extracted commercial game assets, and the Work Package J
instruction repeats it. Accordingly:

* **the dataset is not downloaded, not vendored and not referenced** by
  anything in this repository;
* **no composition derived from it may enter production game assets;**
* **training a model on it is not authorised** under this assignment, and this
  evaluation does not assume it;
* even for analysis, the composer attribution and the per-game provenance make
  it a rights question rather than an engineering one.

`HostArtifacts` already asserts that no benchmark material names the three
commercial soundtracks the FamiStudio demo carries; the same discipline applies
here.

---

## 6. DPCM

NES-MDB **excludes the DMC channel entirely** — "the audio sample playback
channel (excluded for simplicity)" — from every format except raw VGM.

That is consistent with this project's own conclusion but reached for a
different reason. NES-MDB drops DPCM because sample data is awkward to model.
This project recommends against DPCM because the engine's `$4012` sample
pointer addresses `$C000`–`$FFC0`, so a sample must live in a fixed bank, and
bank 63 has zero authorised capacity while bank 62's single free run is too
small for the playback runtime itself. See the feasibility report §7.5.

Two independent lines of reasoning arriving at "not DPCM" is weak corroboration,
and it is recorded as that rather than as support.

---

## 7. What would change this assessment

1. **A Python 3 port with no native dependency**, upstream. It would make the
   `apu.py` tables and the NLM tooling cheap to use rather than cheap to copy.
2. **A dataset with clear rights for derivative work.** There is no sign of one.
3. **A decision to build analytical tooling** — a style analyser, a "does this
   sound like NES music" check — where a corpus of real NES music is the point.
   That is not in the HMP roadmap and would need its own authorisation, with
   the rights question answered first.
