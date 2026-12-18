# NMT Studio — architecture

## 1. The shape

```
 .nmt  ──►  nmt/mml.py  ──►  nmt/ir.py  ──►  nmt/emit_famistudio.py
 (source)    (parser)      (canonical IR)      (production compiler)
                                                       │
                                        ca65 / ld65 ───┤
                                                       ▼
                         ┌──────────────────────── .nsf ────────────┐
                         │                                          │
          third_party/gme (LGPL)                          bench/ shim + ROM
          Blargg 6502 + 2A03                              (the ROM path)
                         │                                          │
                         ▼                                          ▼
                 PCM, EMULATOR-RENDERED                  register traffic
                         │                                          │
          nmt/playback.py  ◄── provenance ──►   tools/oracle.py, cpu_budget
                         │
          nmt/produce.py (cache, loops, isolation)
                         │
        ┌────────────────┼─────────────────┐
        ▼                ▼                 ▼
   nmt/cli.py      nmt/studio.py     tools/export_all.py
   play/render      HTTP + page       every output format
```

**Nothing re-interprets the score.** The same parser, canonical representation
and compiler that produce cartridge data produce what is heard, which is the
property that keeps auditioning from drifting away from production. A
host-side sequencer reading NMT-MML would be faster to write, would sound
approximately right, and is forbidden by §3.1 for exactly that reason.

## 2. Modules, and what each is allowed to decide

| Module | Responsibility | May not |
|---|---|---|
| `nmt/mml.py`, `nmt/ir.py`, `nmt/emit_famistudio.py` | the production pipeline, unchanged from HMP-1/2 | — |
| `nmt/playback.py` | backends, and the **provenance** of their audio | raise a classification — provenance is set where audio is made |
| `nmt/produce.py` | compile, cache, loop, isolate | consult the CPU budget; auditioning is not the gate |
| `nmt/studio.py` | serve the interface and the data behind it | compute a verdict of its own |
| `nmt/platform.py` | the **only** place platform behaviour lives | contain anything but the four permitted concerns |
| `tools/` | measurement and verification | — |

Each of those prohibitions has a test.

## 3. Three decisions worth the space

**A locally served page, not a desktop toolkit.** The browser already has the
audio device. A desktop framework would need a Python audio binding — another
dependency, one more thing to build on macOS, and the exact class of dependency
that blocked HMP-4 for a milestone. An `<audio>` element plays a WAV the server
renders, and no audio library exists anywhere in the stack.

**Two backends, not one.** `apurender` (MODEL-RENDERED) is kept alongside Game
Music Emu (EMULATOR-RENDERED) because two independent implementations of the
same hardware, driven from the same compiled bytes, are what make
CROSS-VERIFIED reachable. Deleting the model path would leave the emulator
checked by nothing.

**The cache key covers more than the composition.** It covers the source, every
instrument library the parse actually imported, the compiler modules and the
toolchain. Keying on the `.nmt` alone looks right and is wrong: editing an
envelope changes what is heard and leaves the `.nmt` untouched.

## 4. Where the platform boundary runs

`nmt/platform.py` holds four tables and nothing else:

| Concern | Content |
|---|---|
| native binaries | `libgme.so` / `libgme.dylib` / `gme.dll` |
| dependency resolution | where cc65 lives, per platform |
| launching | which command plays a WAV; whether a device exists |
| OS integration | the browser hand-off; a desktop launcher |

Everything else is byte-identical on every platform, and the distribution
package proves it: only the launcher is platform-specific. A test asserts no
other module in `nmt/` mentions `sys.platform`, `darwin` or `win32`.

## 5. Security

The studio opens a listening socket, so the bind is a release gate.
`DEFAULT_HOST = "127.0.0.1"` is a constant rather than a parameter a caller
must remember. This is a single-user desktop application, the audience is the
person at the machine, and the loopback bind is the boundary — there are no
accounts, no remote access and no external service.

A composition path arrives from a query string, so it is checked by
**membership** of the served list, not by prefix: `music/../../etc/passwd`
starts with `music/` and is not a composition. Tested, and the endpoint returns
400.

Verified while running: `LISTEN 127.0.0.1:8798`. A project-wide sweep for
`0.0.0.0`, `[::]`, `--host`, `listen(` and `bind-address` finds nothing outside
`third_party/`, and a test keeps it that way.

## 6. What the interface will not claim

| Situation | What is shown |
|---|---|
| no measurement for this composition | **NOT MEASURED** — never a success badge |
| a measurement whose fingerprint does not match | **NOT MEASURED**, evidence `STALE` |
| a measurement with no fingerprint | **NOT MEASURED**, evidence `UNFINGERPRINTED` |
| a channel muted | the render is marked an **audition artifact** |
| a listening fade applied | recorded as affecting that export only |
| a returned FamiStudio revision | differences shown; **nothing is promoted** |

The studio reports measured evidence or the absence of it. It never computes a
verdict, and a test asserts it does not import the budget — a verdict invented
in the presentation layer would be the worst possible place for one.
