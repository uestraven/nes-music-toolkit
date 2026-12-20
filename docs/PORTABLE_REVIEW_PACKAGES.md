# Portable review packages

HMP-5.6 WP I. One file the Executive opens in an ordinary browser — no
toolkit, no server, no account, no network — and auditions several candidates
against each other.

```sh
python3 nmt-cli.py review \
  music/mus001_01_periodI.nmt \
  music/mus001_01_periodI_intro_candidate.nmt \
  music/the_watermill_village_period_1_intro_fixed.nmt \
  --label Original --label "Restoration A" --label "Restoration B" \
  --title "The Watermill Village — Period I" \
  --profile standard --loops 2 \
  -o watermill_review.html
```

or `make review-package`, which builds whichever of the Watermill candidates
are present.

---

## 1. What is in it

| | |
|---|---|
| **Audio** | rendered by Game Music Emu from the NSF the production compiler built from the composer's source, embedded as base64 and decoded in the page |
| **Comparison** | the alignment, every musical difference, the source modifications behind them |
| **Grids** | both candidates, bar by bar, with each chord's authority |
| **Notes** | the composer's own, reconciled against the findings |
| **Transport** | two candidates on one clock, A/B switching at once or on the next beat or measure |
| **Audition** | click a bar to hear it; *Hear it* on any difference plays the passage in A then in B |
| **Blind mode** | neutral labels, assigned at random, with identities concealed until a preference is stated |
| **Observations** | recorded in the page and exported as JSON for return to the composer |
| **Provenance** | source and compiled SHA-256 for every candidate, the codec, the profile, the disclosures |

**No synthesis.** §I.2 forbids reproducing the reference HTML's oscillator;
nothing in the package generates a sound. It decodes WAV or MP3 produced by
the qualified backend and plays it.

---

## 2. Profiles

| Profile | Contents | Period I, two candidates, two passes |
|---|---|--:|
| `standard` | full mixes, MP3 | **5.8 MB** |
| `detailed` | full mixes **and per-channel renders**, MP3 | ~14 MB |
| `archival` | lossless WAV, every channel, full provenance | ~110 MB |

The trade-off, measured rather than estimated: one candidate's 153-second mix
is **27.05 MB as WAV and 2.23 MB as MP3** — about 12:1. MP3 at `-q:a 2` is
transparent for comparing arrangements; `archival` exists for when it must be
lossless, and for keeping.

If **ffmpeg is not installed** no lossy encode is available. The package is
still built — with WAV — and the codec line says so, because a reviewer
comparing candidates needs to know what they are hearing.

### Channel isolation

`detailed` and `archival` embed a render per channel, each produced by the
**qualified emulator backend** with the other channels muted — not by muting
in the browser.

> Isolated channel renders **do not sum to the full mix**: the NES mixer is
> non-linear. The full mixes are the reference playback and the isolated
> renders are an aid to hearing one voice.

That sentence travels inside every package (§I.3).

---

## 3. Offline, and verified offline

§I.5 is explicit that testing the hosted Studio does not qualify a standalone
package. So the controls load the **generated file from a `file://` path**:

| Control | What it establishes |
|---|---|
| RC-24 | the HTML contains no `http://`, no `//cdn`, no `<script src`, no `<link`, no `<img`, and no `fetch`, `XMLHttpRequest`, `WebSocket` or `EventSource` |
| RC-25 | each candidate's embedded lossless audio is **byte-identical to a fresh render of its own source**, and the two differ from each other |
| RC-26 | no path from the building machine appears in the output, and the file copies byte-identically elsewhere |
| RC-27 | hostile metadata is embedded as JSON with every `</` neutralised; the page assigns `innerHTML` **zero** times |
| RC-28 | a failed build refuses with the reason named and leaves no partial file |
| BR-37 | opened from `file://`: **0 external requests**, 64 grid cells, playback advances |
| BR-38 | a note containing `</script><img onerror=…>` renders as **text**: 0 images, 0 svgs, 0 event handlers, no global set |
| BR-39 | a package copied to a directory it was never built in still plays; navigating away leaves nothing running |
| BR-40 | blind mode inside the package hides the grid and leaks no identifying token |

---

## 4. Safety

§I.4, and the measures are structural rather than hopeful:

1. **Everything embedded is untrusted text.** Titles, filenames, chord labels
   and composer notes all come from files the builder did not write.
2. **Data is embedded as JSON** inside `<script type="application/json">`,
   with the one sequence that could close the block early (`</`) escaped.
3. **The page never assigns `innerHTML`.** Every value reaches the document
   through `textContent`, which cannot create an element. There is no `eval`,
   no `Function`, and no inline event attribute anywhere in the output.
4. **No filesystem path leaves the machine.** Candidates are identified by
   file *name* and SHA-256; the notes' own path is reduced to its file name.
5. **No credentials, no accounts, no storage.** The package writes nothing
   except the observations file the Executive chooses to download.

---

## 5. What the package does not do

1. **It does not consolidate.** There is no control that combines passages
   from two candidates, and none is authorised (§G.2, §9).
2. **It does not judge.** A preference is recorded as a preference and the
   page says, in those words, that it is not an objective quality score.
3. **It does not re-render.** Every sound in it was rendered when it was
   built; a package is a snapshot, and its provenance table says when.
4. **It does not reach the toolkit.** Nothing in it can recompile, re-analyse
   or modify a source — there is nothing to reach.
5. **HMP-AUDIO-002 remains open** and is disclosed inside every package: a
   composition whose noise channel rests on its first row renders silent
   through this backend, and where that applies the silence is the backend's,
   not the music's.
