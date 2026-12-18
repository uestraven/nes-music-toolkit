# NMT Studio — operating instructions

A local application for auditioning, inspecting and comparing NMT compositions.
No account, no network service, nothing to configure.

## Start it

```sh
make gme            # once: builds the audio backend
python3 nmt-cli.py studio
```

It prints a `http://127.0.0.1:8731/` address and opens your browser. **It is
bound to your own machine only** and is not reachable from anywhere else.

Stop it with Ctrl-C.

## The six things it is for

### 1. Open a composition
Every `.nmt` in `music/` is listed down the left. Click one. There is no File
dialog to navigate and nothing to import.

### 2. Press Play
The **▶ Play** button renders the composition and plays it. What you hear is
the **real compiled music** — the same compiler, the same sound engine and the
same data that would go on a cartridge, executed by an NES emulator. It is not
a preview synthesised from the score.

The first play of a composition takes a second or two to compile; afterwards it
is immediate, because the compiled artifact is cached. The cache notices if you
edit the composition **or any instrument it uses**, so you never hear a stale
version.

`loops` plays the piece more than once if you want to hear how it repeats.

### 3. Hear individual layers
The four channel buttons — **Pulse 1, Pulse 2, Triangle, Noise** — control what
you hear:

- **click** to mute a channel
- **shift-click** to solo it
- **All channels** restores everything

Then press Play again. Muting happens inside the emulator, so the timing and
interpretation of every other channel are exactly as written — nothing is
recompiled or rearranged to make it happen.

Useful combinations: solo Triangle for the bass line, mute Noise to hear the
music without percussion, solo Pulse 1 for the melody alone.

### 4. See the arrangement
The **Arrangement** tab draws a piano roll: one lane per channel, with every
note positioned by time and pitch. Hover a note to see its MIDI number, its
frame, its length and its instrument.

**Noise is drawn as percussion, not as pitched notes** — the noise channel has
no pitch, and drawing it on a stave would be misleading.

Below it: the loop point, and how many reusable phrases the composition has.

### 5. Inspect the instruments
The **Instruments** tab lists every instrument with its envelopes.

Two things there are easy to misread, so they are noted on the page itself:

- a **triangle** instrument's volume envelope is a **gate**, not a level — the
  triangle channel has no volume control at all;
- a **noise** instrument's duty envelope is the **mode bit**, not a timbre.

### 6. Check qualification, and compare revisions
The **Qualification** tab shows source validation, compiled data size,
instrument count, measured CPU against the budget, bound classification, audio
provenance and the production verdict.

**If a composition has not been measured it says NOT MEASURED.** It never shows
a successful badge for something that has not been through the gate, and it
never computes a verdict of its own — it reports measured evidence or the
absence of it.

The **Compare** tab puts two compositions side by side: duration, compiled
size, instruments, and every material musical difference. Both have a play
button, so you can switch between them while listening. Channel mutes apply to
both, so you can compare one layer at a time.

## What it will not do

- It does not edit music. Composition happens in NMT-MML or in FamiStudio.
- It does not replace the production gate. An over-budget composition will
  still play here — a composer needs to hear what is too expensive in order to
  fix it — and it will still be rejected by `make cpu`.
- It does not claim hardware fidelity. The audio is **EMULATOR-RENDERED**: a
  real emulator executing the real engine, which is not the same as a real NES.

## If something goes wrong

| It says | What to do |
|---|---|
| "the playback backend is not built" | `make gme` |
| "the composition does not compile" | the message names the file, line and column |
| "unknown composition" | the studio serves only what is in `music/` |
| nothing is audible | check your browser's own volume and that the page shows `audio: EMULATOR-RENDERED` in the header |
