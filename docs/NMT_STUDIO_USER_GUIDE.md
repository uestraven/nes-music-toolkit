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

## The seven things it is for

### 1. Open a composition
Every `.nmt` in `music/` is listed down the left. Click one. There is no File
dialog to navigate and nothing to import.

### 1a. Receive a composition from the Music Agent

**You do not need to move files into any directory.** Either:

- press **⬆ Import composition…** at the top left and choose the files, or
- **drag them anywhere onto the window** — the whole page is a drop target.

Three kinds of file are accepted:

| File | What it is | Where it goes |
|---|---|---|
| `.nmt` | a composition — the authoring source | `music/`, listed as a composition |
| `.nmtinst` | an instrument library | `instruments/` |
| `.txt` | **FamiStudio Text**, exported from FamiStudio | imported as a **revision**, listed separately |

A FamiStudio Text file is **not** written as a source. There is no way to turn
one back into NMT-MML — doing so would manufacture a source the composer never
wrote — so it becomes a revision you can play, inspect and compare against the
original, while the `.nmt` stays authoritative until a revision is promoted
deliberately.

**An `.nsf` cannot be imported.** It is a compiled output: 6502 code plus
engine-specific binary data, with no route back to a source. Export one, play
it anywhere, but it does not come back in.

Drop the `.nmt` **and any `.nmtinst` instrument libraries together**, in one
go. Libraries are written first, so a composition that depends on one resolves
immediately. Each file reports back under the button: a tick with its title, or
a cross with what is wrong and what to do about it.

If a file of that name already exists you are **asked before anything is
replaced**, and nothing at all is written until you confirm — a refused
delivery never leaves half of itself behind.

The list refreshes and the newly imported composition is selected, so the next
thing you do is press Play.

**What it will not accept:** anything that is not a `.nmt` or `.nmtinst`, a
name containing a path, or a name with unusual characters. Each refusal says
which rule it broke.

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

### 5a. Export

The **Export** row sits above the player on every composition:

| Button | What you get |
|---|---|
| **WAV** | lossless audio, EMULATOR-RENDERED |
| **NSF** | NES music file, playable in any chiptune player |
| **FamiStudio Text** | for editing in FamiStudio |
| **MP3** | convenient sharing (needs `ffmpeg`) |
| **Qualification JSON** | the measured figures, machine-readable |

Each one **downloads through your browser** to wherever your downloads go.

Two controls change what an audio export contains:

- **`loops`** — the same selector the player uses, so a two-loop WAV is two
  loops.
- **a soloed channel** — shift-click a channel first and the WAV contains only
  that channel. The file is named for it (`..._triangle_only.wav`) and is
  **an audition artifact, not the production mix**.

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

## The Analysis tab

HMP-5.5. Select a composition and open **Analysis**. It reports what the music
does against what it was declared to do.

### What the four cards tell you

| Card | Meaning |
|---|---|
| **Verdict** | what the analysis found — `NO PROBLEMS DETECTED`, `REVIEW RECOMMENDED`, `INTENT VIOLATIONS`, `STRUCTURAL ERRORS`. It says *"not artistic approval"* underneath, and means it |
| **Specification** | whether a `.nmtanalysis.json` was found beside the composition, and which one |
| **Documented exceptions** | how many findings a declared exception covered. They are still listed below |
| **Analysed in** | wall-clock seconds. Expect well under one |

### Reading a finding

Each finding shows its severity, where it is (bar, beat, channel, section), its
category, the confidence, and its rule id. Underneath:

- **the reason** — one sentence stating the defect;
- **the evidence** — the specific observations it rests on, prefixed `–`;
- **where it was written** — the source line and the pattern, which is the one
  place to edit even when the passage is heard four times;
- **a suggestion**, labelled `SUGGESTION, not a finding`. A finding is an
  observation; a remedy is an opinion about composition, and the two are kept
  apart deliberately;
- **the exception**, if one covered it, with the reason given.

`Inspect location` moves to the Arrangement tab so the bar can be seen in the
timeline.

### Filtering

Three dropdowns — severity, channel and section. Use them when a long report has
one thing in it you care about. The filters never hide the *Checks that did not
run* list below, which is the part people most need and least expect.

### Checks that did not run

Below the findings. Every check that could not run is named with its reason —
for example:

> `VOICE-LEADING-PARALLEL (pulse1 against pulse2)` — no specification forbids
> parallel fifths or octaves. They are a standard thickening device in NES
> arrangements, so they are not reported by default.

**This list is not a defect report.** It exists so a clean verdict can be told
apart from an absent one. A composition with no specification will have many
entries here, and that is expected.

### Exporting

- **Export report** — plain text, for review or a ticket.
- **Export JSON** — the machine-readable form, the same shape
  `nmt analyze --json-out` writes.

Both download through the browser to wherever your downloads go.

### Comparing revisions

The **Compare** tab now also reports which findings a revision **resolved**,
which it **introduced**, and which are **unchanged**, matched by rule, bar and
channel.

There is deliberately **no score**. A revision that resolves two findings and
introduces a structural error is a different composition, not a better one, so
there is no number to rank them by.

### It cannot change your music

The Analysis tab is read-only with respect to musical content, and **there is no
correction button anywhere** — none is authorised. Everything it reports is
something for a person to decide about.

## What it will not do

- It does not edit music. Composition happens in NMT-MML or in FamiStudio.
- It does not replace the production gate. An over-budget composition will
  still play here — a composer needs to hear what is too expensive in order to
  fix it — and it will still be rejected by `make cpu`.
- It does not claim hardware fidelity. The audio is **EMULATOR-RENDERED**: a
  real emulator executing the real engine, which is not the same as a real NES.
- It does not approve music. A clean analysis verdict means the analyzer
  found nothing it can state as an inconsistency. Whether the music is good,
  or right for the scene, is the Executive's judgement and not a measurement.
- It does not correct anything. There is no automatic fix, by design.

## If something goes wrong

| It says | What to do |
|---|---|
| "the playback backend is not built" | `make gme` |
| "the composition does not compile" | the message names the file, line and column |
| "unknown composition" | the studio serves only what is in `music/` — import it first |
| "… already exist(s)" | a file of that name is there; confirm the replacement or rename it |
| "is not an importable file type" | only `.nmt` and `.nmtinst` can be imported |
| "… is a FamiTracker text export, not FamiStudio Text" | the wrong export menu item. Open the piece in FamiStudio and use **File → Export → FamiStudio Text**. FamiStudio can open FamiTracker text, so a FamiTracker file goes in there first |
| "… is an NSF, which is a compiled output" | an NSF cannot be imported; see §1a |
| "… is an NMT-MML composition" | rename it `.nmt` and import it as a composition |
| "no such instrument library" | the composition imports a library that was not in the delivery; the message lists every path it tried |
| MP3 export refused | `ffmpeg` is not installed; export WAV instead |
| nothing is audible | check your browser's own volume and that the page shows `audio: EMULATOR-RENDERED` in the header |
| the Analysis tab says a specification "could not be read" | the `.nmtanalysis.json` beside the composition is malformed; the message names the file, the field and what would be valid |
| a whole channel is reported silent | check `docs/MAINTENANCE_DEFECTS.md` first — HMP-AUDIO-002 is an open defect in the audition backend that silences a render the cartridge plays correctly |
