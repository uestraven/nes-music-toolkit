# Sound effect interoperability — WP I assessment

**Conclusion: UNSUPPORTED for bidirectional interchange. NMT-SFX is retained
as the authoring path for sound effects.** This is a bounded assessment, not a
deferral: the reason is structural, stated below, and it will not change by
spending more time on it.

Sources read: `FamiStudio/Source/IO/FamitoneSoundEffectFile.cs`,
`FamiStudio/Source/App/Common/Dialogs/ExportDialog.cs`,
`FamiStudio/Source/IO/FamistudioTextFile.cs`, and
`SoundEngine/famistudio_ca65.s` (`famistudio_sfx_init`, `famistudio_sfx_play`,
`famistudio_sfx_update`), all at rev `5695ff65d22acbc40f862c5142a643e5ccb8c9bc`.

## 1. What a FamiStudio sound effect actually is

**It is a song.** `FamitoneSoundEffectFile.Save(Project project, int[] songIds, …)`
takes song ids; the export dialog presents a checkbox list of the project's
songs and you tick the ones to emit as effects. There is no sound-effect object
in the project model, and consequently **no sound-effect construct in the text
format** — `FamistudioTextFile` writes Project, Instrument, Arpeggio,
DPCMSample, Song, Channel, Pattern, Note, PatternInstance and nothing else.

Two consequences follow immediately:

- A FamiStudio sound effect **already travels through the music import path**,
  because it is a song like any other. `nmt/import_fstext.py` will read it.
- The text format therefore cannot be the carrier for effect interchange,
  because nothing in it marks a song as an effect. That designation lives only
  in the project's export configuration (`FamiStudioSfxExportConfig`), which
  the text format does not write.

## 2. The target byte format is the same as ours

Both toolchains emit the same engine stream, because both target the same
engine:

```
$80+n, v    write value v into output-buffer slot n
1..127      hold the established state for that many frames
$00         end of effect
```

`FamitoneSoundEffectFile` builds it from `RegisterPlayer.GetRegisterValues`,
mapping hardware registers to slots through its `RegisterMap`; `nmt/sfx.py`
builds the same bytes from an authored NMT-SFX definition. The slot numbering
agrees — pulse 1 at 0–2, pulse 2 at 3–5, triangle at 6–8, noise at 9–10.

**This agreement is not interoperability.** It means both produce the same
*output*; it says nothing about either being able to read the other's *source*.

Worth recording: the FamiStudio effect exporter **forcibly disables smooth
vibrato** before rendering, with the comment that sweep registers are not
supported. That is the same restriction HMP-4 §4 imposes on this project,
reached independently by the upstream authors for the same reason — the sweep
registers are not in the engine's output buffer, so an effect cannot use them.

## 3. Why each direction fails

### FamiStudio → NMT-SFX

The interchange file does not say which songs are effects, and the effect bytes
are produced by `RegisterPlayer` — **part of the application**, not of the
format. Two routes exist and both are closed:

| Route | Why it is closed |
|---|---|
| Import the effect song through the text format and re-render it to a stream | Would require reimplementing `RegisterPlayer`'s frame-by-frame register output, which is the application's playback engine. Reimplementing it and calling the result equivalent is exactly the substitution HMP-4 §22 forbids. |
| Read FamiStudio's exported effect assembly directly | This is engine-ready output, not source. It can be assembled and played, but it cannot be edited, re-pitched or re-timed, and it carries no names, categories or roles. Reading it produces a binary blob, not an authorable effect. |

A third route — exporting to NSF and extracting — produces audio, not a stream.

### NMT-SFX → FamiStudio

This direction is **ill-posed**, not merely difficult. An NMT-SFX effect is a
sequence of raw slot writes. Reconstructing a FamiStudio project from it means
inferring, from a volume byte, which instrument and which envelope frame
produced that volume — and many instrument/envelope combinations produce the
same byte. There is no inverse. Inventing a convention to pick one would be
inventing an interchange format, which §13 forbids.

## 4. What is actually available

| Capability | Status |
|---|---|
| Author effects in NMT-SFX, compile to engine streams | **Supported** — unchanged, qualified under HMP-2 |
| Read a FamiStudio effect song as *music* through the text importer | **FORMAT-VERIFIED** — it is a song; nothing marks it as an effect |
| Convert a FamiStudio effect to an editable NMT-SFX definition | **UNSUPPORTED** — needs the application's register player |
| Convert an NMT-SFX definition to a FamiStudio project | **UNSUPPORTED** — no inverse exists |
| Play music and effects together at runtime | **Supported** — the engine mixes effect streams over music, per `famistudio_sfx_update` |
| Confirm any of this in the application | **BLOCKED** — see `docs/evidence/hmp4/WP_A_BLOCKED.json` |

## 5. Recommendation

Keep NMT-SFX. The practical workflow for an effect sketched in FamiStudio is to
import it as a song, listen, and then **author** the effect in NMT-SFX — a
transcription step, which the document above justifies rather than a conversion
the toolkit pretends to perform. The one thing that would change this
assessment is the ability to run the application and compare its exported
effect bytes against ours for the same material, which remains blocked.
