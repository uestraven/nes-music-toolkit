# Open maintenance defects

Defects that are **known, reproduced, root-caused where possible, and not
fixed**. A defect leaves this register in one of two ways: it is corrected, or
the Executive accepts it as permanent and it moves into a closure document as a
standing limitation.

This register exists because an open defect recorded only inside an evidence
JSON is an open defect nobody will read. Each entry states what it costs, what
it does **not** cost, and what the next step would be.

---

## HMP-AUDIO-002 — a noise rest on the first row silences the whole NSF

| | |
|---|---|
| **Status** | **OPEN** — root cause determined, not fixed |
| **Opened** | 2026-12-19, HMP-5-R2 |
| **Root-caused** | 2026-12-19, HMP-5-R2.1 |
| **Severity** | High where it occurs — total silence on every channel, with no diagnostic |
| **Located in** | **Game Music Emu 0.6.3**, the vendored audition backend. *Not* the compiler, *not* the playback engine, *not* the music data. |
| **Production impact** | **None.** The production artifact is the cartridge ROM, which plays the affected data correctly and is verified to. |
| **Reproduction** | `tests/fixtures/hmp5r2/defect_noise_leading_rest.nmt`, with its minimal-pair control alongside it |
| **Full record** | `docs/evidence/hmp5r2/HMP_AUDIO_002_ROOT_CAUSE.json` |
| **Regression coverage** | `tests/test_hmp5r2.RuntimeNsfContainer` |

### What happens

A composition whose noise channel rests on the **first row of its channel
stream** renders to digital zero on **every** channel through Game Music Emu,
while the cartridge ROM built from the same data plays it correctly.

The trigger is the first noise state a track programs: `$400C = $F0` then
`$400E = $00` — volume zero at period index 0, which is what a rest on the first
row compiles to. A rest anywhere later in the same part plays normally, so it is
the state at **track start** that matters, not the rest.

### How it was located

The NSF images were executed in the verification emulator, under a machine built
to the NSF specification, by `tools/nsf_to_rom.py`. The failing image and a
one-byte-patched working variant each produce **1,115 APU writes**, and their
sequences differ at exactly one place and in exactly the way the score requires.
A conformant machine plays the failing image correctly and drives the pulse
channels identically in both — so nothing in the image can account for silence
on the pulses.

### Why it is not fixed

1. The fault is in a **vendored third-party library**. HMP-4 §4 forbids
   modifying the vendored engine without escalation, and the same restraint
   applies to the vendored audio backend: patching it would make every audio
   result in this project depend on a local modification of the tool that
   produced it.
2. **No safe compiler workaround exists.** The obvious one — do not emit a stop
   note on a stream's first row, since nothing is sounding at frame 0 — is
   **wrong for a loop-at-zero song**, where that row is also the loop target:
   something *is* sounding on every return to it, and dropping the note-off
   would hold the previous note across the seam. Considered and rejected rather
   than shipped.

### What it costs

The **audition and review path**. A reviewer auditioning an affected
composition through the studio, or listening to a WAV export, is shown silence
for music the production artifact plays. No composition in `music/` is
affected — all 26 pass the silent-channel gate — so nothing in the current
repertoire is misrepresented today; a future composition could be.

### Next step, if authorized

Narrow it inside Game Music Emu's `Nes_Noise` and `Nes_Apu`. The suspect is the
noise channel's state at track start when period index 0 is programmed before
any non-zero period, and the open question is why that silences the pulse
channels, which share only the non-linear mixer and the `Blip_Buffer` with it.
An upstream report would need that narrowing; the record does not claim it.

Detection is already in place, and was measured rather than assumed: pointed at
the reproduction fixture, the silent-channel gate returns **SILENT_CHANNEL**,
reporting `complete_silence` on pulse 1, pulse 2 and noise. So an affected
composition is **caught before anyone auditions it** — the defect degrades to
"caught, with a diagnostic that blames the wrong layer" rather than "shipped
silently". A reviewer who sees that report should consult this register before
concluding the composition is at fault.
