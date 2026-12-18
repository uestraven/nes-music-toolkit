# Channel isolation and mixing — WP F

Two different operations can both be called "listening to one channel", and
they are not interchangeable. This document says which one the toolkit does,
where, and why — because silently substituting one for the other would change
what the Executive is hearing without telling them.

## 1. The two mechanisms

| | **Emulator-side muting** | **Compiling an alternative arrangement** |
|---|---|---|
| What happens | the compiled data is unchanged; the emulator's mixer is told to drop a voice | a different composition is compiled, with channels removed from the source |
| Timing of the other channels | **identical** — every other channel runs exactly as written | can change: removing a channel changes the data, the stream and the engine's per-frame work |
| CPU cost | unchanged — the engine still processes every channel | lower, because there is less to process |
| What it answers | "what does this layer sound like **in this piece**" | "what would a piece **without** this layer be" |
| Where used | **everywhere in the toolkit**: `nmt play --solo`, `nmt render --mute`, NMT Studio's channel buttons, `tools/export_all.py --solo`, the fidelity tool | **nowhere, currently** |

**The toolkit uses emulator-side muting exclusively, and says so at the point
of use.** Every `Render` produced with a channel muted carries the note
`"muted in the emulator, not recompiled: …"`, and `tools/export_all.py` writes
`isolated_channel_export: true` into the manifest with the reason.

## 2. Why muting, and not recompiling

Because the question an Executive asks when they solo the triangle is *"what is
the bass line doing here"*, not *"what would this piece be without a melody"*.
Muting answers the first exactly. Recompiling answers the second and gives a
misleading answer to the first, because the remaining channels would be
playing in a piece that is no longer the one under review.

It is also the only one of the two that can be honest about CPU. A recompiled
single-channel arrangement costs less per frame than the real composition, so
measuring it would understate the real cost. Muting leaves the engine doing
all of its work.

## 3. An isolated render is an audition artifact

**No file produced with a channel muted is the composition's audio.** They are
named for what they carry — `demo_village_triangle_only.wav` — and the
manifest marks them:

```json
"isolated_channel_export": true,
"isolated_note": "An isolated-channel render is an AUDITION artifact, not the
                  canonical production mix."
```

A test asserts both the flag and the per-file `audition: true`, and asserts
that a full export is **not** marked as an audition. The canonical mix is the
full arrangement, always.

## 4. Verified

| Check | Result |
|---|---|
| Each channel renders alone with a distinct peak | pulse 1 / pulse 2 / triangle / noise all audible in isolation |
| **Muting everything is exactly silent** | peak **0** — the control that keeps every other isolation result meaningful |
| Muting a channel removes its pitch from the mix | energy at the written fundamental drops by orders of magnitude |
| A channel's pitch is present in the full mix | confirmed per channel on all six demonstrations |
| Unknown channel names are refused | `pulse3` is rejected by name |
| **A backend that ignores mute requests is detected** | negative control: the DMC silence check fails |

The mixing check deliberately does **not** compare the sum of isolated renders
against the full mix: the 2A03's mixer is non-linear, so they do not add up,
and demanding that they do would be wrong about the hardware.
