# FamiStudio Sound Engine — vendored copy

| Field | Value |
|---|---|
| Upstream | https://github.com/BleuBleu/FamiStudio |
| Revision | `5695ff65d22acbc40f862c5142a643e5ccb8c9bc` (2026-12-12) |
| Path upstream | `SoundEngine/famistudio_ca65.s`, `SoundEngine/NoteTables/famistudio_note_table_{lsb,msb}.bin` |
| Licence | MIT — see `LICENSE`, Copyright (c) 2019 BleuBleu |
| Retrieved | 2026-12-16 |
| Modified here | **No.** The file is byte-identical to upstream. |

Configuration is supplied entirely from outside via `FAMISTUDIO_CFG_EXTERNAL = 1`,
which upstream provides for exactly this purpose, so the vendored file never
needs editing and a future upstream bump is a file replacement rather than a
merge.

## Redistribution obligations

MIT requires the copyright notice and permission notice to be included in all
copies or substantial portions. `LICENSE` is that notice, it sits beside the
code it covers, and `docs/LICENSES.md` lists it. A ROM built from this engine
is an "object form" distribution of MIT-licensed source; the licence imposes
no obligation on the ROM itself beyond the notice travelling with the source,
but the notice is carried in the released package regardless.

## Partial copy of `NoteTables/`

Upstream ships note tables for PAL and for every audio expansion. Only the two
NTSC 2A03 tables are vendored, because **no expansion audio is authorised**
(HMP-0 section 11) and the target is NTSC (section 3). Carrying tables for
hardware the project may not use would suggest it might.

The two vendored tables are **not assembled into anything**. They are retained
as the reference that `HostFamiStudioEmitter` checks the toolkit's own
recomputed table against, entry for entry -- the one piece of evidence that the
index-to-pitch mapping used throughout `nmt/emit_famistudio.py` is correct.

## What was NOT taken

`SoundEngine/DemoSource/` contains demonstration songs transcribed from
*Journey to Silius*, *Shatterhand* and *Silver Surfer*. Those are commercial
game soundtracks. HMP-0 §12 forbids using copyrighted game soundtracks or
extracted commercial assets, so none of them is vendored, referenced or used
as benchmark material. Every note measured in this repository is original.
