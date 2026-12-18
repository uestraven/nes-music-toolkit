# NMT Studio — installation

Three steps. The first two are once per machine.

```sh
./install.sh                       # builds the playback backend
python3 nmt-cli.py studio          # or double-click the launcher
```

Then: open a `.nmt`, press Play.

## What the machine needs

| | Why | If it is missing |
|---|---|---|
| **Python 3.9+** | the whole toolkit | nothing works |
| **cmake and a C++ compiler** | to build the playback backend once | no audio; everything else works |
| **cc65 2.19** (`ca65`, `ld65`) | to compile a composition into playable data | no audio; inspection and comparison still work |
| A web browser | the interface, and the thing that plays the audio | no interface |

`./install.sh` builds the backend and then **reports exactly what it found and
what it did not**, so a missing dependency is a sentence rather than a
traceback later.

## Why there is no prebuilt binary in the package

The package contains **no compiled binaries**, deliberately. A playback library
built on the packaging host would not load on a different platform, and one
that silently failed to load would be worse than none at all — the application
would start, look fine, and play nothing. `install.sh` builds it from the
vendored source, which is two commands.

## Per platform

The toolkit itself is **identical on every platform**. Only four things differ,
and all four live in `nmt/platform.py`:

| | macOS | Linux | Windows |
|---|---|---|---|
| Launcher | `NMT Studio.command` | `nmt-studio.sh` | `NMT Studio.bat` |
| Playback library | `libgme.dylib` | `libgme.so` | `gme.dll` |
| cc65 | `brew install cc65`, or `~/.local/cc65-2.19/bin` | package manager, or the pinned tarball | `C:\cc65\bin` |
| Command-line audio | `afplay` | `ffplay` / `aplay` / `paplay` | PowerShell `SoundPlayer` |

Audio in NMT Studio itself does not use any of those players: the **browser**
plays it, which is why no audio library is needed anywhere.

### macOS

```sh
brew install cmake cc65
./install.sh
open "NMT Studio.command"
```

**Not yet executed on macOS.** The package is built and its contents are
verified, and no part of it has run on a Mac. The Executive validation session
is what closes that.

### Linux

```sh
sudo apt install cmake g++ cc65     # or your package manager's equivalent
./install.sh
./nmt-studio.sh
```

Verified here, with one limitation: this engineering host has **no `/dev/snd`**,
so nothing is audible on it. `nmt play` says so rather than reporting success,
and the studio serves audio the browser would play on a machine that has a
sound device.

### Windows

The platform tables cover it — `gme.dll`, a `.bat` launcher, PowerShell for
command-line audio — and **it has not been executed**. Recorded as untested
rather than claimed.

## Which package

`make dist` builds one per platform. The **shared content is byte-identical**
across all three — verified file by file — and only the launcher differs:

| Package | Launcher |
|---|---|
| `build/dist-macos` | `NMT Studio.command` |
| `build/dist-linux` | `nmt-studio.sh` |
| `build/dist-windows` | `NMT Studio.bat` |

That is the amendment's rule made visible: there is nothing else in a package
that could be wrong for the target, which is why one can be produced for any
platform from any host.

## Verifying the package

```sh
grep -E '^[0-9a-f]{64}  ' CHECKSUMS.md | sha256sum -c -
```

`MANIFEST.json` lists every file with its size and hash, which platform it was
built on, and which files are platform-specific.

## Offline

After `install.sh`, nothing is fetched at run time. The interface is one
self-contained page with no external asset of any kind, and a test asserts it
contains no `http://`, `https://`, CDN reference or external script tag.

## Licensing

The playback backend is **Game Music Emu 0.6.3, LGPL 2.1**, loaded as a shared
library and never statically linked. Its complete unmodified source is in
`third_party/gme` with its licence beside it. Full register in
`docs/LICENSES.md`.

## If it will not start

| Symptom | Cause |
|---|---|
| "the emulator playback backend is not built" | run `./install.sh` |
| the page loads but Play does nothing | the backend built but `ca65` is missing — the header shows which backend is active |
| "address already in use" | another copy is running; `nmt studio --port 8732` |
| nothing audible, page looks fine | your browser's volume, or a machine with no sound device |

The studio is bound to `127.0.0.1` and is not reachable from other machines.
That is deliberate and is not configurable from the interface.
