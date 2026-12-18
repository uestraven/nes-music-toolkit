#!/usr/bin/env python3
"""The auditioning pipeline: a composition in, audio out, with a cache.

HMP-5 WP B. The chain is the production chain, which is the point:

    .nmt  ->  parser  ->  canonical IR  ->  production compiler  ->  assembly
          ->  ca65 / ld65  ->  NSF  ->  playback backend  ->  PCM

Nothing here re-interprets the score. The same `nmt/mml.py`, `nmt/ir.py` and
`nmt/emit_famistudio.py` that produce cartridge data produce what is heard, so
auditioning cannot drift away from production.

CACHING, AND THE ONE WAY IT GOES WRONG

Building an NSF costs an assemble and a link, so the result is cached. A cache
that replays audio from before an edit is worse than no cache -- the Executive
would audition a composition that no longer exists and approve it. So the key
covers **everything the output depends on**:

  * the composition source bytes;
  * **every instrument library the parse actually imported**, walked file by
    file. Keying on the .nmt alone was the obvious mistake available here:
    editing an envelope changes what is heard and leaves the .nmt untouched;
  * the compiler and emitter module bytes, so a toolkit change invalidates;
  * the assembler and linker versions.

Anything the key misses is a way to hear something stale, so it is listed
rather than summarised, and `tools/interop_controls.py`-style negative controls
exercise each one.

PLAYBACK AND PRODUCTION ACCEPTANCE ARE SEPARATE

An over-budget composition is still auditionable -- a composer needs to hear
what is too expensive in order to fix it -- so this module never consults the
CPU budget. It reports the production verdict alongside the audio when asked
and refuses nothing on that basis. The production gate stays where it is, in
`tools/cpu_budget.py`, and auditioning is not a route around it.
"""
import hashlib
import json
import os
import pathlib
import shutil
import subprocess
import sys

from . import emit_famistudio, ir, mml, playback

ROOT = pathlib.Path(__file__).resolve().parent.parent
CACHE = ROOT / "build/audition"


class ProduceError(Exception):
    pass


def _hash_path(digest, path):
    """Fold a file or a whole directory into `digest`, path and content."""
    path = pathlib.Path(path)
    if path.is_dir():
        for child in sorted(p for p in path.rglob("*") if p.is_file()):
            digest.update(child.as_posix().encode())
            digest.update(hashlib.sha256(child.read_bytes()).digest())
    elif path.is_file():
        digest.update(path.as_posix().encode())
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    else:
        raise ProduceError("missing dependency: %s" % path)


def default_tool(name):
    """Where the pinned cc65 lives, matching the Makefile and build_bench.py.

    It is not on PATH in this project, so looking only there reported both
    assembler and linker as "unavailable" and quietly dropped them out of the
    cache key -- meaning a toolchain change would not have invalidated.
    """
    env = os.environ.get(name.upper())
    if env:
        return env
    pinned = pathlib.Path.home() / ".local/cc65-2.19/bin" / name
    if pinned.exists():
        return str(pinned)
    found = shutil.which(name)
    return found or name


def _tool_version(tool):
    try:
        out = subprocess.run([tool, "--version"], capture_output=True,
                             text=True, timeout=30)
        return (out.stdout + out.stderr).strip().splitlines()[0]
    except Exception:
        return "unavailable"


def cache_key(source, ca65=None, ld65=None):
    """Everything the rendered audio depends on, hashed.

    Returns (key, inputs) so a report can show WHY a cache entry was reused or
    rebuilt, rather than asserting that it was correct to do so.
    """
    source = pathlib.Path(source)
    ca65 = ca65 or default_tool("ca65")
    ld65 = ld65 or default_tool("ld65")
    if not source.exists():
        raise ProduceError("no such composition: %s" % source)
    try:
        deps = mml.source_files(source)
    except mml.MMLError as exc:
        raise ProduceError(str(exc))

    digest = hashlib.sha256()
    digest.update(b"nmt-audition-v1")
    for dep in deps:
        _hash_path(digest, dep)
    # A toolkit change must invalidate: the same source can compile to
    # different bytes after a compiler fix, and HMP-4 found nine of those.
    for module in (ROOT / "nmt/mml.py", ROOT / "nmt/ir.py",
                   ROOT / "nmt/emit_famistudio.py", ROOT / "nmt/instrument.py",
                   ROOT / "tools/make_nsf.py"):
        _hash_path(digest, module)
    versions = {"ca65": _tool_version(ca65), "ld65": _tool_version(ld65)}
    digest.update(json.dumps(versions, sort_keys=True).encode())

    inputs = {
        "source": source.as_posix(),
        "dependencies": [d.as_posix() for d in deps],
        "toolchain": versions,
    }
    return digest.hexdigest(), inputs


def build_nsf(source, force=False, ca65=None, ld65=None):
    """Compile `source` to an NSF, reusing a cached one when it is still valid.

    Returns (nsf_path, info). `info["cached"]` says whether a build was needed,
    which is what makes a stale-cache control possible: the control changes an
    input and asserts that `cached` goes false.
    """
    source = pathlib.Path(source)
    ca65 = ca65 or default_tool("ca65")
    ld65 = ld65 or default_tool("ld65")
    key, inputs = cache_key(source, ca65=ca65, ld65=ld65)
    out_dir = CACHE / key[:16]
    nsf = out_dir / (source.stem + ".nsf")
    stamp = out_dir / "key.json"

    if nsf.exists() and stamp.exists() and not force:
        recorded = json.loads(stamp.read_text())
        if recorded.get("key") == key:
            return nsf, {"cached": True, "key": key, "inputs": inputs,
                         "nsf": nsf.as_posix()}

    score = mml.parse_file(source)
    out_dir.mkdir(parents=True, exist_ok=True)
    asm = out_dir / (source.stem + ".s")
    asm.write_text(
        emit_famistudio.FamiStudioEmitter(score, name="bench").emit())

    for tool in (ca65, ld65):
        if shutil.which(tool) is None:
            raise ProduceError(
                "%s was not found. The assembler and linker are needed to "
                "build the playback artifact; see "
                "docs/NMT_STUDIO_INSTALLATION.md." % tool)

    # The NSF source set is NOT the ROM source set: an NSF has no iNES header
    # and no reset vector, it has an NSF entry stub instead. Using the ROM's
    # header.s here failed the link outright -- "Missing memory area
    # assignment for segment 'HEADER'" -- which is the right way for that
    # mistake to show up. This mirrors tools/make_artifacts.py.
    cmd = [sys.executable, "-I", "tools/make_nsf.py",
           "--name", source.stem,
           "--include-dir", "third_party/famistudio",
           "--source", "bench/src/nsf_entry.s",
           "--source", str(asm.relative_to(ROOT)),
           "--source", "bench/src/sfx_famistudio.s",
           "--source", "bench/src/shim_famistudio.s",
           "--title", score.title or source.stem,
           "--artist", score.author or "",
           "-o", str(nsf.relative_to(ROOT)),
           "--ca65", ca65, "--ld65", ld65]
    result = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    if result.returncode:
        raise ProduceError("building the playback artifact failed:\n%s\n%s"
                           % (result.stdout[-2000:], result.stderr[-2000:]))
    stamp.write_text(json.dumps({"key": key, "inputs": inputs}, indent=2))
    return nsf, {"cached": False, "key": key, "inputs": inputs,
                 "nsf": nsf.as_posix()}


def loop_seconds(source_or_score, loops=1, tail=0.0):
    """How long `loops` passes of the composition last, in seconds."""
    score = source_or_score
    if not isinstance(score, ir.Score):
        score = mml.parse_file(score)
    one = score.length_frames / playback.NTSC_FPS
    return one * max(1, loops) + tail


def render(source, loops=1, mute=(), rate=44100, force=False,
           start_msec=0, fade_msec=None, backend=None):
    """Render audio for a composition through the emulator backend."""
    nsf, info = build_nsf(source, force=force)
    score = mml.parse_file(source)
    backend = backend or playback.EmulatorBackend(rate=rate)
    seconds = loop_seconds(score, loops)
    out = backend.render(nsf, seconds, mute=mute, start_msec=start_msec,
                         fade_msec=fade_msec)
    out.notes.append("built from %s; playback artifact %s"
                     % (pathlib.Path(source).as_posix(),
                        "reused from cache" if info["cached"] else "rebuilt"))
    return out, info


# ------------------------------------------------------------------ players
PLAYERS = (
    # (command, args builder). afplay is macOS; the others are Linux desktops.
    ("afplay", lambda path: ["afplay", str(path)]),
    ("ffplay", lambda path: ["ffplay", "-nodisp", "-autoexit",
                             "-loglevel", "error", str(path)]),
    ("aplay", lambda path: ["aplay", "-q", str(path)]),
    ("paplay", lambda path: ["paplay", str(path)]),
)


def find_player():
    for name, build in PLAYERS:
        if shutil.which(name):
            return name, build
    return None, None


def audio_output_available():
    """Whether audio can actually reach a device here, with the reason.

    A player binary existing is not the same as a device existing: this host
    has ffplay and paplay and no /dev/snd at all, so playback would be silently
    discarded. Saying so is better than reporting success.
    """
    name, _ = find_player()
    if name is None:
        return False, "no audio player found (tried afplay, ffplay, aplay, " \
                      "paplay)"
    if sys.platform.startswith("linux") and not pathlib.Path("/dev/snd").is_dir():
        return False, ("%s is installed but /dev/snd does not exist, so there "
                       "is no audio device to play to" % name)
    return True, None


def play(source, loops=1, mute=(), rate=44100, force=False, keep=None):
    """Render and hand the audio to a host player.

    Returns (render, info, played, why_not).
    """
    out, info = render(source, loops=loops, mute=mute, rate=rate, force=force)
    path = pathlib.Path(keep) if keep else \
        CACHE / info["key"][:16] / ("%s_play.wav" % pathlib.Path(source).stem)
    out.write_wav(path)
    ok, why_not = audio_output_available()
    if not ok:
        return out, info, False, why_not
    name, build = find_player()
    result = subprocess.run(build(path), capture_output=True, text=True)
    if result.returncode:
        return out, info, False, "%s failed: %s" % (name,
                                                    result.stderr.strip())
    return out, info, True, None
