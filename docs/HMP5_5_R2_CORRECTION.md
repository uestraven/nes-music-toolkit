# HMP-5.5-R2 — Application Stability Correction Report

**Baseline `99e49fe`.** Three defects found in Executive validation: a region
audition that never played, a playback cursor that did not exist, and an export
that crashed Google Chrome — *including unrelated tabs*, which is why the third
was treated as a critical stability defect with possible loss of unrelated
work.

Nothing here changes a note of music. No `.nmt`, no instrument library, no
specification, no NES resource, no production CPU limit.

---

## 1. Root cause: one defect, two symptoms

HMP55-006 (audition) and HMP55-008 (export crash) were investigated separately
and share a mechanism.

**The region audition set `currentTime` inside a `canplay` handler, and a seek
makes `canplay` fire again.** The same handler also rebuilt the player's DOM,
which reset the element. So every seek caused a `canplay`, every `canplay`
caused a seek, and the audition sat at the start of the piece spinning through
the media pipeline. Measured in both engines before the correction, by reading
the element's own counters:

| after | canplay | seeking | seeked | timeupdate | play | currentTime |
|--:|--:|--:|--:|--:|--:|--:|
| 1.5 s | 217 | 217 | 217 | 217 | 0 | **0.000** |
| 6.0 s | 849 | 849 | 849 | 849 | 0 | **0.000** |
| 12.0 s | 1 511 | 1 511 | 1 511 | 1 511 | 0 | **0.000** |

`play` never fired once. That is the audition defect exactly, and it is also a
continuous decode-and-seek load on the media stack: in Chrome, resident memory
rose about **250 MB within twelve seconds** of starting one. Chrome runs audio
in a process shared with *every* tab, which is the shape of a failure that takes
unrelated tabs with it.

**A second cause made the first unavoidable.** `/api/audio` answered every
request with `200` and the whole body, with no `Accept-Ranges`. A media element
seeks by asking for a byte range; a server that cannot answer one leaves the
element unable to seek past what it has buffered, so it re-requests from zero
and arrives back at the start — feeding the same loop. Byte ranges are answered
properly now, and the rendered WAV is cached (bounded at 64 MB) so a seeking
client does not re-render a 68-second arrangement for every request. A range
request fell from **0.504 s to 0.001 s**.

**What could not be reproduced.** The Chrome *browser crash* itself did not
occur in this environment. Headless Chrome 151 with an isolated profile
survived the Executive's sequence — export stopped, export during the spinning
audition, export repeated — with the browser alive and the download valid. The
difference from the Executive's machine is material and is stated rather than
explained away: **headless, no GPU process, no audio output device, no other
tabs, and no window compositor** (this host has no X server, so headed Chrome
cannot be run here at all). What *was* reproduced is the mechanism above, in
Chrome, with figures. The corrected candidate is offered for targeted Executive
verification in headed Chrome.

**What was ruled out by measurement, not assumption:**

| Hypothesis | Finding |
|---|---|
| FamiStudio Text generation is slow or large | 9 484 bytes in 0.05 s |
| The response is malformed | valid `Project Version="4.5.5" TempoMode="FamiStudio"`, parsed by the reader |
| Headers or the filename are malformed | ASCII filename, correct `Content-Disposition`, `Content-Length` exact |
| The server dies | it stayed up through every run; one **server-side exception existed** and was fixed — see below |
| JavaScript exceptions | none on export, in either engine |
| Application navigation | none: `location.href` unchanged across every export |
| Repeated requests exhaust resources | four consecutive exports, identical 9 484-byte files, browser alive |

**The server-side exception that did exist.** Chrome routinely *cancels* a media
request — it opens one, learns the length, aborts and re-asks with a range — and
every cancellation raised `BrokenPipeError` out of `wfile.write`, printing a
traceback and taking that connection's thread down. It is not an error; it is
what media clients do, and it is now handled quietly.

---

## 2. WP A — the region audition

Rewritten as a single media session with five rules, each answering a numbered
requirement:

| Rule | Requirement it answers |
|---|---|
| One session per request, identified by a token every handler checks | *initialization and seeking exactly once*; *stale handlers must not control subsequent playback* |
| Listeners bound to an `AbortController`, aborted on teardown | *cancel previous playback safely* |
| The seek runs once, from `loadedmetadata`, behind a flag — never from `canplay` | *prevent recursive seeking and playback event cycles* |
| The DOM is built once, up front; no handler rebuilds it | the element cannot be reset mid-flight |
| `play()` rejections and media errors become a sentence in the interface | *surface playback errors instead of silently suppressing them* |
| The render still starts at frame zero; only the listening starts at the region | *preserve the actual compiled musical state* |
| `timeupdate` **pauses** at the region end and never seeks | *stop at the intended endpoint* |

Measured after the correction, Firefox, the audition at bar 13 (region
49.12–56.37 s):

```
  2s  t=49.119  playing     8s  t=54.397  playing
  4s  t=50.381  playing    10s  t=56.406  playing
  6s  t=52.389  playing    12s  t=56.446  PAUSED, and still 56.446 at 14s
```

One `canplay`, one seek, `play` fired once.

---

## 3. WP B — the playback cursor

A white line, 3 px with a glow, on **every channel lane**, plus a readout of
seconds, frame and bar in the transport row.

- driven by `requestAnimationFrame` reading **the audio element's own clock**,
  never a timer counting from when Play was pressed, because a timer and the
  audio drift apart within seconds;
- a single loop, guarded by the session token, so two auditions cannot animate
  at once;
- stops on `pause` and leaves the line where it was; restarts on `play`;
- follows a manual seek, including while paused;
- past the end of the piece it folds to the **loop target**, not to zero, using
  the composition's own `loop_frame`;
- repainted after every redraw, so opening a tab mid-playback does not lose it.

A related defect was found while building it: **`draw()` rebuilt the transport
row the player lives in, detaching the audio element**. Measured in Chrome —
`document.contains(audio)` was false one second after pressing Play. The live
element is now moved into the newly built host, falling back to the transport
row when its own host is gone (an audition's player lives in the findings list,
which the Arrangement tab does not have).

Measured, Chrome: cursor at 0.93% → 2.98% → 5.06% → 7.11%; frozen at 1.79844%
across 2.5 s of pause; 5.43862% after resuming; after a seek to 40.89 s it read
60.00% where the server's timeline puts that frame at 60.00%.

---

## 4. WP C — exporting

The export was an anchor pointed at `/api/export` with an empty `download`
attribute. Three things follow, and the Executive met all three: the *browser*
decides what the click means, so a `text/plain` response can be navigated to
rather than saved; an HTTP error arrives as a blank page because nothing looks
at the status; and nothing bounds how many exports are in flight.

An export is now **fetched**, so the status is readable; **named** by a header
the server sets (`X-NMT-Filename`); handed over as a **blob the page revokes**
after twenty seconds, because an object URL holds its bytes until it is
revoked and a WAV is twelve megabytes; **serialized**, with the buttons
disabled while one runs; and **reported**, success or failure, in a sentence.
Nothing navigates, and playback is untouched.

Verified in Chrome and Firefox: export with playback stopped, during a regional
audition, and three times in a row — each a valid 9 484-byte FamiStudio Text
file, with the browser alive and the interface still rendering afterwards.

---

## 5. WP D — browser qualification

Twelve new controls, **BR-09 to BR-20**, each reading the media element's clock
or the DOM after a real input event, and each printing its readings.

BR-08 is the reason they exist: it passed on the broken audition because it
asked whether an `<audio>` element had appeared. A control that confirms a
button exists cannot establish that anything played.

**Both engines, every control.** Chrome over the DevTools Protocol and Firefox
over Marionette — both loopback socket protocols written out in the harness
rather than pulled in, because installing a driver is not authorized. Chrome
came from the binary already present on this machine; nothing was downloaded.
Clicks are dispatched as real input events, because Chrome grants user
activation only to genuine input and refuses `play()` without it.

```
Chrome    20 verified, 0 failed
Firefox   20 verified, 0 failed
```

Three harness defects were found and fixed while building these, and they are
worth recording because each would have produced a false pass:

1. a wait on `document.body.textContent` also matches the page's **own script
   source** — the `<script>` is a child of `<body>` — so it returned true
   instantly, before anything had rendered;
2. `open_` marks the sidebar button selected *before* awaiting
   `/api/inspect`, so waiting on the mark raced the first draw;
3. the page's `let` bindings are not reachable from a Marionette sandbox, so a
   control that read `info` to compute its own expectation failed in Firefox —
   and would have been circular anyway. BR-15 now computes the expected cursor
   position from the **server's** timeline.

---

## 6. WP E — regression and distribution

| Measure | Before | After |
|---|--:|--:|
| Regression tests | 584 | **615** |
| Skips | 0 | **0** |
| Analysis controls `MA-01`–`MA-40` | 40 of 40 | **40 of 40** |
| Browser controls | 8, Firefox only | **20 × 2 engines = 40** |

One existing assertion was corrected: `test_the_audition_renders_from_the_
beginning_and_only_listens_later` required the literal string
`audio.currentTime = from`, which was an exact quotation of the defective
implementation — the seek that ran on every `canplay`. A test that required it
was requiring the defect.

`tests/test_hmp55r2.py` adds 31 tests that pin the three causes where they are
cheap to check: no seek inside a `canplay` handler, a guarded one-shot seek, a
`timeupdate` that pauses and never seeks, abortable listeners, a session token
on every handler, `reattachAudio` in `draw`, a cursor driven by the audio clock
with one animation loop, a visible cursor rule, an export that is fetched
rather than navigated to, byte ranges, the bounded render cache, and quiet
handling of a client that walks away.

The compositions, their specifications and the reference renders are untouched;
import and export were exercised end to end in both engines (BR-07, BR-16,
BR-18). The NMT Studio distribution was rebuilt for all three platforms.

---

## 7. Limitations

1. **The Chrome browser crash was not reproduced.** Headless Chrome on a host
   with no display, no GPU process and no audio device survived the Executive's
   sequence. The mechanism was reproduced and corrected; the crash itself needs
   headed Chrome to confirm, and this environment cannot run it.
2. **Targeted verification is requested**, in this order: open NMT Studio in
   Chrome, press Play and watch the cursor; audition a finding's region and
   confirm it plays from that bar and stops; then Export → FamiStudio Text,
   with playback stopped, during an audition, and three times in a row.
3. **Audio output is muted in the harness.** Chrome is driven with
   `--mute-audio` and neither engine has a real output device here, so what is
   verified is the media pipeline's clock and state, not sound in a room.
4. **HMP-AUDIO-002 remains open** and is unaffected.


---

## 8. Commit

`96d4c20` — *HMP-5.5-R2: three application stability defects*, on
`hmp5-r2-instrument-initialization`, baseline `99e49fe`. **`main` is not
advanced, no tag is created and nothing is published**, as the delegation
directs.
