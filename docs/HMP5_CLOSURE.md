# HMP-5 closure report

**Status: COMPLETE — EXECUTIVE ACCEPTED, 14/14.**

*Closed 2026-12-19.* The Executive's validation passed **14 of 14** checks.
The first session returned **11/14**, with three failures all tracing to a
single defect and one design gap; both are recorded in §11 along with two
security corrections made during closure.

Thirteen of fourteen work packages are complete and verified. WP L awaits a
music delivery that has not been made, which is not a software defect. Browser
execution, audible playback and macOS usability are consolidated into the
Executive validation session, as directed.

---

## 1. What an Executive can now do

```sh
./install.sh                 # once
python3 nmt-cli.py studio
```

Open a `.nmt`, press Play, and hear the **real compiled composition** — the
same compiler, the same sound engine and the same data that would go on a
cartridge, executed by an NES emulator. Then: see the arrangement on a piano
roll, mute or solo any channel, audition any instrument, read the measured
qualification, and compare two revisions with A/B playback.

No assembly, no hexadecimal, no manual ROM build, no FamiStudio conversion, no
NES development environment, and no engineer.

## 2. The gap this milestone closed

At the start, **nothing in the toolkit could produce audio from an emulator.**
`tools/nesemu` captures APU *register writes* and models no analogue behaviour
at all; `apurender`'s waveform synthesis is ours. AC-05 says a model-only
player cannot establish fidelity, and that was exactly the position.

Game Music Emu 0.6.3 (LGPL 2.1, vendored, dynamically loaded) executes the
NSF's own init and play routines on Blargg's 6502 and 2A03. The code it runs is
our compiled FamiStudio Sound Engine over our compiled music data, so the PCM
is **EMULATOR-RENDERED** rather than a re-interpretation of the score.

## 3. Work packages

| WP | Subject | Outcome |
|---|---|---|
| A | playback backend | **Candidate D**, evidence in `HMP5_PLAYBACK_ARCHITECTURE.md` |
| B | native `.nmt` playback | `nmt play` / `render` / `inspect`, with an invalidating cache |
| C | audio fidelity | **6 of 6 FIDELITY CONFIRMED**, 4 of 4 controls detected |
| D | NMT Studio | implemented; **not yet run in a browser** |
| E | composition and instrument inspector | timeline, metadata, 23 instrument auditions through the production path |
| F | channel isolation | emulator-side muting, documented against the alternative |
| G | qualification dashboard | measured evidence **matched by fingerprint**, or NOT MEASURED |
| H | revision comparison | side-by-side, A, B, and a combined A-then-B render |
| I | audio and production exports | every required format, one compile per composition |
| J | loop fidelity | periodicity distinguished from a repeated maximum |
| K | FamiStudio workflow | export for editing; a promotion check that never promotes |
| L | MUS-001 | **awaiting source delivery** — see §7 |
| M | distribution | 256 files, all checksums verifying, clean-environment launch tested |
| N | independent verification | **10 of 10** studio controls, **4 of 4** fidelity controls, 328 tests |

## 3a. The comprehensive gate

`make qualify` from a clean tree, serially, **exit 0**. It now runs the HMP-5
steps alongside everything from HMP-2 and HMP-4.

| Check | Result |
|---|---|
| Regression suite | **329 tests, OK, zero skips** |
| Audio fidelity | **6 of 6 FIDELITY CONFIRMED**, 0 failed checks, 3 inconclusive |
| Audio fidelity controls | **4 of 4 detected** |
| Studio / cache / qualification controls | **10 of 10 detected** |
| Oracle negative controls | 18, 0 not discriminating |
| Interchange negative controls | 13, 0 not discriminating |
| Laboratory ROM | 28 checks, all passed |
| Sound effects | 22 timed, 0 skipped with a reason |
| Accounting vs `ld65` | 9 songs + 2 collections agree **to the byte** |
| Collection boundary | 18-song ceiling qualified, nineteenth refused |
| Imported music | ACCEPTED and REJECTED, both as expected |
| Distribution | 260 files, 2.5 MiB |
| Audio previews | 51 previews, 102 files |
| Review package | 183 files, 33.3 MB |

**Two tests skipped on the first run, that was not accepted, and refusing it
found a defective test.** The gate's export step produced only the
full-arrangement variant, so the tests covering WP I's two required labels —
"this is an audition artifact" and "this fade affects this export only" — had
no fixture and skipped. The gate now produces the isolated and faded variants
too.

Adding them turned a reported `OK (skipped=2)` into a genuine failure:
`test_an_instrument_edit_forces_a_rebuild` asserted that editing an instrument
makes the next build miss the cache, and that is the **wrong property**. It
failed for a correct reason — a negative control had already built the edited
state, so its artifact existed and reusing it was right, because the artifact
for that exact input is valid whenever it was made.

"Did it rebuild" is a question about history. The property that prevents stale
audio is that **different input states map to different artifacts**, so
neither can ever serve the other's audio. The test now asserts that, with a
separate check that a never-before-seen state really is built. Both are stable
across repeat runs, which is the condition the old assertion broke under.

This is the third assertion in this milestone that looked like the one wanted
and was not — alongside demanding sample-identical loop passes (real hardware
would fail it) and proving tempo from a render's length (the backend renders
exactly what it is asked for). **Final: 329 tests, OK, zero skips.**

## 4. Measured

| | Result | Target |
|---|--:|--:|
| Cached playback start | **0.010 s** | 0.5 s |
| Open to play | **0.157 s** | 3.0 s |
| Studio start | **0.033 s** | 5.0 s |
| Cold compile | 0.084 s | — |
| Audio export | **127× real time** | faster than real time |
| **Continuous playback** | **30.0 min, zero errors**, 48× real time | 30 min |
| Peak memory | 43 MiB (152 MiB during the long run) | — |
| Distribution | 2.52 MiB, 258 files | — |

Measured on the host named in `build/gen/performance.json`. A figure without
its machine is not a measurement.

## 5. Audio fidelity, and what it is not

**6 of 6 compositions FIDELITY CONFIRMED**, zero discrepancies, with three
INCONCLUSIVE duty-3 measurements reported as such.

Checked per channel in isolation: pulse frequency, pulse duty from the harmonic
series, triangle gating, noise period ordering, volume envelope shape, pitch
envelopes and vibrato, attacks, releases, tempo from attack spacing, loop
seams, channel mixing and sustained DMC inactivity.

**Not a waveform comparison**, and not by preference: HMP-4 measured that two
renders of the *same* score correlate at **r = −0.513** on per-frame loudness.
Every check measures a musical feature chosen to be insensitive to level,
mixing, filtering and sample rate.

### Two limitations stated rather than glossed

**Sound effect audio is unverified.** An NSF carries music only, so no effect
can be triggered through this backend. SFX *register* behaviour — timing,
replacement, concurrency, interruption, restoration — remains VERIFIED on the
ROM path. SFX *rendered audio* is an **OPEN LIMITATION**. Neither GME nor the
architecture was changed to close it.

**Not hardware-verified.** Game Music Emu's 2A03 is a good model and still a
model. HARDWARE-VERIFIED is unreached and out of scope.

## 6. Method faults found, and the pattern

Eleven measurement errors surfaced while building WP C, every one of which
first looked like a fidelity failure. The full table is in
`AUDIO_FIDELITY_QUALIFICATION.md` §7. The pattern is one mistake repeated:
**assuming instead of modelling what the engine does.** A triangle's volume
envelope that loops onto zero gates the channel off; a held note never reaches
its release tail; an arpeggio changes pitch every frame; "loudest bin" is not
the fundamental.

Three findings matter beyond that list:

- **Sample identity is the wrong criterion for a loop seam.** APU oscillator
  timers free-run, so differences exceed 100% of peak between passes. Real
  hardware does the same; demanding identity would fail a correct NES.
- **The tempo check was vacuous.** Comparing the render's length against the
  scored length tests the tool's own arithmetic, since the backend renders
  exactly what it is asked for. It now measures attack-to-attack spacing.
- **A verifier must not choose its own alignment.** An earlier version tried
  frame shifts and kept whichever correlated best. The offset is now
  calibrated once, frozen, and a disagreeing composition reports a discrepancy
  rather than adopting one.

## 7. MUS-001 — awaiting source delivery

**No MUS-001 source exists in this repository in any form**, and no substitute
has been made. WP L forbids composing a replacement and forbids treating an
experimental version as approved, so the correct action is to ask.

`MUSIC_COMMISSIONING_WORKFLOW.md` §3 lists exactly what is required: the
approved pre-experiment arrangement, any `.nmtinst` it imports that is not
already in the library, and — optionally, for the comparison demonstration —
the experimental arrangement, clearly distinguishable by filename and asset id.

Every WP L mechanism is built and exercised against the existing compositions.
The only thing missing is the music.

## 8. Cross-platform, per the amendment

The frontend, backend and production pipeline are **shared and byte-identical**;
`nmt/platform.py` is the only place platform behaviour lives, holding four
tables: native binaries, dependency resolution, launching and OS integration.
**A test asserts no other module in `nmt/` mentions `sys.platform`, `darwin` or
`win32`**, so adding a platform means adding rows — and if it ever means more,
that test fails.

The distribution carries **no compiled binaries**, deliberately: a library
built on this Linux host would not load on macOS, and one that silently failed
to load would be worse than none. `install.sh` builds it from the vendored
source.

| Platform | State |
|---|---|
| Linux | **verified**, including a clean-environment install and launch |
| macOS | tables complete, **not executed** |
| Windows | tables complete, **not executed** |

## 9. What remains, honestly

| Criterion | State |
|---|---|
| AC-02 NMT Studio **executes** | every endpoint serves and renders; **the page has never been opened in a browser** — this host has none |
| AC-03 compiled music **audible** | rendered and served; **nothing has been heard** — no `/dev/snd` on this host |
| AC-15 Executive playback and usability | **pending the validation session** |
| MUS-001 demonstration | **awaiting source** |
| SFX rendered audio | **open limitation** |
| Hardware verification | out of scope |

Serving every endpoint successfully is not the same as a browser rendering the
page, and rendering audio is not the same as hearing it. Those are stated as
pending rather than claimed.

## 10. Recommendation

**Accept the implementation and hold the validation session on this
distribution candidate.** The three things that cannot be established here —
browser execution, audible playback and macOS usability — are exactly the three
the session exists to establish, and they need a machine with a screen, a
speaker and a Mac.

For HMP-6, in priority order:

1. **CROSS-VERIFIED audio.** Both independent paths exist; comparing them
   rigorously is the next rung and needs no new dependency.
2. **Sound effect audio**, which needs a backend that renders music and effects
   together — a ROM-path renderer rather than an NSF one.
3. **MUS-001**, once delivered.
4. **Instrument import into the `.nmtinst` library**, the last HMP-4 secondary
   item.
5. Engine integration, which no milestone has yet authorised.


---

## 11. Acceptance record

### 11.1 Executive validation

| Session | Result |
|---|---|
| First | **11 / 14** |
| Final | **14 / 14 PASS** |

The first session's three failures — the Import button doing nothing,
drag-and-drop doing nothing, and the demonstration compositions appearing
unloaded — were **one defect**, not three. `PAGE` is a non-raw triple-quoted
Python string, so a `\n` written for a JavaScript string literal became a real
newline, breaking the literal and killing the entire page script at parse time.
No handler was ever attached and `boot()` never ran, so the sidebar was empty
and the demos looked missing although they had been shipping all along.

**The failure was invisible from the server side.** Every endpoint served
correctly throughout — `/api/list` returned the demos, `/api/audio` rendered,
the page returned 200 with the right bytes. Serving a page is not the same as
the page working, and nothing in the HTTP tests could tell the difference. That
is why the Executive found it and the suite did not. Two checks now exist: the
cause, as a ban on single-backslash escapes in the non-raw page string, and the
effect, as `node --check` on the extracted script.

### 11.2 The design gap

`.txt` was refused, which was expected from what had been built and wrong as a
design: FamiStudio Text is the application-qualified inbound path from HMP-4,
the CLI had `nmt import-fstext`, and the studio already **exported** `.txt`. It
is now imported as a **revision**, never as a source — there is no
IR-to-NMT-MML writer, and writing one would manufacture a source the composer
never wrote.

`.nsf` remains refused: it is a compiled output with no inverse, and for our
own NSFs the round trip would still lose phrase names, instrument names, the
composition id, the key and every comment.

A near-miss file is now **named** rather than answered with grammar. A
FamiTracker text export arrived twice — once as a returned qualification file
in HMP-4 and once as a composition delivery — and both times the message
explained `Type Key="Value"` when what went wrong was the menu item.

### 11.3 Two security corrections made during closure

Both were found by looking, not by failure, and both are real.

**Request provenance.** The loopback bind keeps other *machines* out; it does
not keep other *pages* out. A page on any website the Executive visits can
make their browser POST to `http://127.0.0.1:8731/api/import`, and the browser
will send it. A hostile name resolving to 127.0.0.1 reaches the same server
through a `Host` header this process never chose.

A request that **writes** must now show where it came from: `Host` must be a
loopback literal, and `Origin`, when the browser sends one, must be this
server. A request with no `Origin` is allowed, because that is a command-line
client rather than a browser being driven by someone else's page.
`/api/famistudio-export` is covered too — **a GET that creates a file is still
a write**.

| Probe | Result |
|---|---|
| cross-origin POST (`Origin: https://evil.example`) | **403** |
| rebinding host (`Host: attacker.test`) | **403** |
| foreign-origin GET that writes | **403** |
| same-origin POST | 200, imported |
| no `Origin` (command-line client) | 200, imported |
| foreign-origin **read-only** GET | 200 — reads are not restricted |

**Symlink protection.** A name is only half the problem: if `music/foo.nmt` is
a symbolic link, or `music/` itself is, a perfectly-named file lands wherever
the link points, outside the tree, having passed every name check. The
destination and every directory above it must now be real, and the resolved
path must still sit inside the directory it was meant for.

| Probe | Result |
|---|---|
| target is a symlink to `/tmp/...` | **refused**, and the target file was verified unchanged |
| a symlinked directory component | **refused** |
| an ordinary name | resolves normally |

### 11.4 Final state

| | |
|---|---|
| Tests | **368, OK, zero skips** (314 host-only) |
| Comprehensive gate | passed at `378c5e0`; **not re-run for closure**, as directed |
| Distribution | three packages — macOS, Linux, Windows — shared content byte-identical, only the launcher differs |
| Evidence | `docs/evidence/hmp5/ARTIFACT_IDENTITIES.json` |

### 11.5 What remains open

| | |
|---|---|
| **MUS-001** | awaiting source delivery; see `MUSIC_COMMISSIONING_WORKFLOW.md` §3 |
| **SFX rendered audio** | open limitation — an NSF carries music only; register behaviour remains verified on the ROM path |
| **Windows 11** | packaged and unexecuted |
| **HARDWARE-VERIFIED audio** | out of scope |
| **CROSS-VERIFIED audio** | both paths exist; comparing them is HMP-6 |
| Engine integration | unauthorised and unperformed |
