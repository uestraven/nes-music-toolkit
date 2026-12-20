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

Four kinds of file are accepted:

| File | What it is | Where it goes |
|---|---|---|
| `.nmt` | a composition — the authoring source | `music/`, listed as a composition |
| `.nmtinst` | an instrument library | `instruments/` |
| `.nmtanalysis.json` | a **musical specification** — what the piece is declared to do | `music/`, beside the composition it names |
| `.txt` | **FamiStudio Text**, exported from FamiStudio | imported as a **revision**, listed separately |

A plain `.json` is **not** importable. Only the two-part `.nmtanalysis.json`
extension is matched, and it is matched literally, so no other JSON file on
your machine can be mistaken for a specification.

A FamiStudio Text file is **not** written as a source. There is no way to turn
one back into NMT-MML — doing so would manufacture a source the composer never
wrote — so it becomes a revision you can play, inspect and compare against the
original, while the `.nmt` stays authoritative until a revision is promoted
deliberately.

**An `.nsf` cannot be imported.** It is a compiled output: 6502 code plus
engine-specific binary data, with no route back to a source. Export one, play
it anywhere, but it does not come back in.

Drop the `.nmt`, **any `.nmtinst` instrument libraries and its
`.nmtanalysis.json` specification together**, in one go. Libraries are written
first, then compositions, then specifications — so a composition resolves its
instruments immediately, and a specification can be checked against the
composition that arrived with it. Each file reports back under the button: a tick with its title, or
a cross with what is wrong and what to do about it.

If a file of that name already exists you are **asked before anything is
replaced**, and nothing at all is written until you confirm — a refused
delivery never leaves half of itself behind.

The list refreshes and the newly imported composition is selected, so the next
thing you do is press Play.

#### Importing a specification

A specification is checked **before** it is written, which is the opposite of
the rule for everything else here and deliberate: a malformed specification
sitting beside a composition makes that composition *unanalysable*, so a broken
one would break a working score and then report the breakage. If the JSON will
not parse, or a field is not one the schema knows, nothing is written at all
and the message names the field and what to do.

Once written, the row reports:

- the **asset it declares** and how many chords, motifs and sections;
- whether its **identity agrees** with the composition beside it. A
  specification that names another work is accepted and *reported as wrong*,
  because one piece measured against another piece's intentions is the quiet
  failure this check exists to make loud;
- or that **no composition of that name is present yet** — in which case
  nothing reads it until one is imported.

After a specification arrives the **Analysis tab opens and re-runs**, because
the analysis is the only thing a specification changes and you should not have
to go looking for the effect.

**What it will not accept:** anything that is not a `.nmt`, `.nmtinst`,
`.nmtanalysis.json` or `.txt`, a name containing a path, or a name with unusual
characters. Each refusal says which rule it broke.

### 2. Press Play

**A moving cursor shows where the music is.** A white line crosses every
channel lane in time with the audio, and the transport row reads the position
in seconds, frames and bars. It is driven by the audio element's own clock, so
it cannot drift: it freezes when you pause, resumes from where it stopped,
follows the scrub bar if you drag it, and folds back to the **loop point** —
not to bar 1 — when playback passes the end of the piece.

Switching tabs during playback no longer interrupts it. The player moves to
the transport row and keeps going.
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

Each button fetches the file and hands it to the browser as a download. The
message beside the buttons names the file and its size, or says why it failed
and what to do; the buttons are disabled while an export is running, so a
second click cannot start a second render on top of the first. **Nothing
navigates away** — exporting never disturbs the page, the playback, or any
other tab.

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

### What the cards tell you

| Card | Meaning |
|---|---|
| **Verdict** | what the analysis found — `NO PROBLEMS DETECTED`, `REVIEW RECOMMENDED`, `INTENT VIOLATIONS`, `STRUCTURAL ERRORS`. It says *"not artistic approval"* underneath, and means it |
| **Specification** | whether a `.nmtanalysis.json` was found beside the composition, and which one |
| **Documented exceptions** | how many findings a declared exception covered. They are still listed below |
| **Analysed in** | wall-clock seconds. Expect well under one |
| **Harmony classified** | how many harmonic units produced a chord reading, **over the total** — "10 of 16 · 62.5%" — with the number that could not be classified underneath |
| **Bars examined** | how many bars, and which pitched voices were searched |
| **Checks unavailable** | how many checks could not run. They are named below, never silently dropped |
| **Intentions** | whether the specification's intentions are **PROPOSED, awaiting confirmation**, **APPROVED**, or declared without saying which |

**Why the denominator is there.** "No problems detected" over a harmony the
analyzer could read in ten places out of sixteen is a much weaker statement
than the same words over all sixteen, and without the total you cannot tell
them apart. Every coverage figure here is a count over a named total. None of
them is a score.

**Proposed is not confirmed.** Three of the four specifications in this
repository were derived by the engineering agent from a composition's own
header comments and are marked `"status": "proposed"`. A finding against a
proposed intention may mean the music is wrong *or* that the proposal is, and
the interface says so rather than presenting a derived reading as the
composer's intention.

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

### Going to the place a finding is about

Each finding with a musical position carries two controls:

- **Go to bar N · channel** — switches to the Arrangement tab, scrolls the
  piano roll into view, draws a marker and a highlighted band over the region,
  outlines the **channel the finding names**, and highlights the individual
  **events** inside it. A card above the roll repeats the severity, the bar and
  beat, the channel, the frame and the rule id. (Before HMP-5.5-R1 this button
  switched tabs and did nothing else, leaving you to find the bar yourself.)
- **▶ Audition region** — plays the passage without leaving the findings list.
  Playback starts at the region, advances through it and **stops at its end**;
  pressing the button again starts a fresh audition. If the render fails, the
  reason is printed where the player would be instead of nothing happening.

**How the audition gets the runtime state right.** The audio is rendered from
the *beginning of the piece*, exactly as playback produces it, and only the
**listening** starts at the region — two seconds before it, and stopping a
second after. Every envelope, instrument and held note is therefore in the
state real playback would put it in. Starting a render in the middle would mean
inventing a runtime state, and an invented state is not evidence about the
music.

A finding with no bar offers neither control, and a finding with no channel
highlights no lane rather than all of them: claiming every voice is implicated
would be a louder claim than the finding makes.

### Filtering

Four dropdowns — severity, channel, **category** and **section**. The one
labelled "section" used to filter by category, so a reader asking *what is
wrong in the B section* was shown findings grouped by rule family instead; they
are separate filters now, and a finding's section is the declared section its
bar falls in.

Below the findings, two tables say what was examined: **by category** (findings,
actionable, passed) and **by section** (bar range, findings, actionable). A
category with no findings had nothing to report, which is not the same as not
having been examined — and not the same as a category that *could not* run,
which is named in the next list.

The filters never hide the *Checks that could not run* list below, which is the
part people most need and least expect.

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

The **Compare** tab has two halves, answering two different questions.

#### Revision comparison (HMP-5.6)

Choose **A** and **B** from any compositions or imported revisions, pick how to
align them, and press **Load comparison**.

| Alignment | Use it when |
|---|---|
| **musical position** | the default. Finds the shift that explains the most bars — an added introduction costs four bars of difference instead of three hundred |
| absolute time | the two are known to share a structure |
| loop-relative | comparing equivalent positions inside the repeating section |
| section-relative | both candidates declare a form |

The alignment card shows the shift, the confidence, how many bars agree at it
and how many at the runner-up. If the evidence is thin it says **inconclusive**
and asks for manual anchors rather than inventing a correspondence.

**Prepare comparison playback** renders both candidates through the emulator
and decodes them once. After that:

- **Play, Pause, Stop, Restart** and a seek bar;
- **A / B** or **⇄ Switch** — immediately, or at *the next beat* or *the next
  measure*;
- **◀ difference / difference ▶** to step through what changed;
- **loop** to repeat the piece from its own loop target.

Both candidates play on **one clock** with one of them muted, so the position
is identical in both and cannot drift. Switching measured at **under a
millisecond**. A 12 ms gain ramp at the crossover stops a click; it exists in
this transport only and never in an export.

Keyboard: **space** play or pause · **x** switch · **a** / **b** choose a
side · **,** / **.** previous or next difference · **l** loop · **s** stop.
Ignored while you are typing in a field.

#### The harmonic bar grid

One cell per bar for each candidate, showing the bar number, the chord, and
**where the chord came from**:

| Colour | Authority |
|---|---|
| green | **declared** — the specification states it |
| plain | **inferred** — read from the sounding pitches |
| amber | **ambiguous** — another reading is equally available |
| grey `—` | **unavailable** — nothing sounding there spelled a chord |

An empty cell is a real answer. No label is invented to fill the grid, and the
coverage figures are printed under it. Cells are grouped into **introduction**
and **repeating body**, marked ◆ where a difference falls, and lit as playback
passes through them. **Click a cell to hear that bar.**

#### Musical differences

A table of what changed, in bars, beats, channels and note names — *bar 3 beat
3, Triangle, A2 → F2* — with **Go** to jump to it. Where one edit inside a
reused pattern is heard in several bars, it is listed **once** under *One edit,
several bars*: a count of differences is not a count of decisions.

#### Focused audition

Pick what to hear — the measure, with the measure before or after, the phrase,
a range, out of the introduction, or **the loop seam** — and in what order: A
then B, A then B then A, or either alone, with a configurable gap, pre-roll and
post-roll.

The audio always starts at the **beginning of the piece** and only the
listening starts at the region, so every envelope, instrument and held note is
in the state real playback would put it in. The **loop seam** plays the end of
one pass, the engine's own return to the loop target, and the start of the
next — it is not two pieces glued together.

**Channel buttons apply to both candidates**: click to mute, shift-click to
solo, and both are re-rendered through the emulator so what you hear is the
qualified isolation rather than a browser mute.

#### Composer revision notes

If a `.nmtreview.json` sits beside a candidate, its explanations appear in
their own section, each marked:

- **found** — the comparison found a difference where the note describes one;
- **not found by the comparison** — either the change was not implemented, or
  it is of a kind the comparison does not detect. Neither is assumed.

Notes written for an **earlier version** of the composition say `outdated`, and
notes naming **another work** say so loudly. A composer's explanation is
evidence of intention; it is not proof that the change was made.

#### Blind test

Press **Blind test** to put the two candidates behind *Version 1* and *Version
2*, assigned at random. Filenames, titles, notes, status, verdicts, every
measurement, both grids and the difference table are hidden; the position
readout shows seconds only, because a bar number would tell you which
arrangement you are in.

State a preference — including **no meaningful preference** or **another
pass** — and write your notes *before* revealing. Then **Reveal identities**
says which was which. A preference is recorded as a preference: the panel says
in those words that it is not an objective quality score.

#### Executive review record

Record a decision, preferred passages, observations, requested refinements and
undecided findings, and **export** them as JSON or text to return to the Music
Composition Agent. Nothing in the toolkit reads the record back and acts on it,
and **nothing combines preferred passages into a new arrangement** — realising
a musical decision is the composer's work.

#### Canonical representation

The second half of the tab is the original frame-by-frame comparison, kept
unchanged. It answers whether two canonical scores are equivalent event for
event — which is the right question for a FamiStudio round trip, and the wrong
one for choosing between arrangements.

### Portable review packages

`make review-package`, or:

```sh
nmt review A.nmt B.nmt C.nmt -o review.html --profile standard --loops 2
```

produces **one HTML file** that opens in any browser with no toolkit, no
server and no network: the audio, both grids, the differences, the composer's
notes, A/B switching, focused audition, blind mode, the provenance of every
candidate, and an observations export.

| Profile | Contents | Two candidates, two passes |
|---|---|--:|
| `standard` | full mixes, MP3 | ~5.8 MB |
| `detailed` | + per-channel renders | ~14 MB |
| `archival` | lossless WAV, every channel | ~110 MB |

Send the file, or keep it. See `docs/PORTABLE_REVIEW_PACKAGES.md`.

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
