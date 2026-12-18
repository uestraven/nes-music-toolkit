#!/usr/bin/env python3
"""The ONLY place platform-specific behaviour lives.

HMP-5 amendment: the frontend, the backend and the production pipeline are
shared across platforms, and platform-specific code is limited to dependency
resolution, native binaries, launching and operating system integration. This
module is that limit, made enforceable: `tests/test_hmp5.py` asserts that no
other module in `nmt/` branches on `sys.platform`.

Everything that decides WHAT the toolkit does -- the parser, the canonical
representation, the compiler, the emitter, the playback pipeline, the studio
page and its API -- is identical everywhere. Only the four concerns below
differ, and each is a lookup rather than a code path:

  dependency resolution   where cc65 was installed
  native binaries         libgme.so / .dylib / .dll
  launching               which command plays a WAV, and whether a device exists
  OS integration          how a desktop launcher is created

ADDING A PLATFORM MEANS ADDING ROWS TO THE TABLES BELOW. It must not mean
touching anything else, and if it ever does, that is a design failure rather
than a new platform's fault.
"""
import os
import pathlib
import shutil
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent

MACOS = "darwin"
LINUX = "linux"
WINDOWS = "win32"


def name():
    if sys.platform.startswith("darwin"):
        return MACOS
    if sys.platform.startswith("win"):
        return WINDOWS
    return LINUX


def label():
    return {MACOS: "macOS", LINUX: "Linux", WINDOWS: "Windows"}[name()]


# ------------------------------------------------- 1. native binaries
# The shared library the emulator backend loads. Same source, same build
# script, different filename.
LIBRARY_NAMES = {
    MACOS: ("libgme.dylib", "libgme.0.dylib"),
    LINUX: ("libgme.so", "libgme.so.0"),
    WINDOWS: ("gme.dll", "libgme.dll"),
}


def library_names():
    return LIBRARY_NAMES[name()]


def find_library(search_root=None):
    """The built Game Music Emu shared library, or None."""
    root = pathlib.Path(search_root) if search_root else ROOT / "build/gme"
    if not root.exists():
        return None
    for candidate in library_names():
        for found in root.rglob(candidate):
            return found
    return None


# -------------------------------------------- 2. dependency resolution
# Where the pinned cc65 lives. It is not on PATH in this project, and looking
# only there reported both tools as unavailable and silently dropped them out
# of the playback cache key.
CC65_DIRS = {
    MACOS: ("~/.local/cc65-2.19/bin", "/opt/homebrew/bin", "/usr/local/bin"),
    LINUX: ("~/.local/cc65-2.19/bin", "/usr/local/bin"),
    WINDOWS: ("~/.local/cc65-2.19/bin", "C:/cc65/bin"),
}
EXE_SUFFIX = {MACOS: "", LINUX: "", WINDOWS: ".exe"}


def find_tool(tool):
    """`ca65` or `ld65`: an explicit override, then the pinned location, then
    PATH. Returns the name unchanged when nothing is found, so the caller
    reports a missing tool rather than this function raising."""
    override = os.environ.get(tool.upper())
    if override:
        return override
    filename = tool + EXE_SUFFIX[name()]
    for directory in CC65_DIRS[name()]:
        candidate = pathlib.Path(directory).expanduser() / filename
        if candidate.exists():
            return str(candidate)
    return shutil.which(filename) or tool


# --------------------------------------------------------- 3. launching
# Which command plays a WAV file. The browser is what plays audio in NMT
# Studio, so this is only for the command line.
PLAYERS = {
    MACOS: (("afplay", lambda p: ["afplay", str(p)]),),
    LINUX: (("ffplay", lambda p: ["ffplay", "-nodisp", "-autoexit",
                                  "-loglevel", "error", str(p)]),
            ("aplay", lambda p: ["aplay", "-q", str(p)]),
            ("paplay", lambda p: ["paplay", str(p)])),
    WINDOWS: (("powershell", lambda p: [
        "powershell", "-NoProfile", "-Command",
        "(New-Object Media.SoundPlayer '%s').PlaySync()" % p]),),
}


def find_player():
    for command, build in PLAYERS[name()]:
        if shutil.which(command):
            return command, build
    return None, None


def audio_device_available():
    """Whether audio can actually reach a device, with the reason when not.

    A player binary existing is not the same as a device existing: this
    engineering host has ffplay and paplay and no /dev/snd at all, so playback
    would be discarded in silence. Reporting that is better than reporting
    success.
    """
    command, _ = find_player()
    if command is None:
        return False, ("no audio player found (looked for %s)"
                       % ", ".join(c for c, _ in PLAYERS[name()]))
    if name() == LINUX and not pathlib.Path("/dev/snd").is_dir():
        return False, ("%s is installed but /dev/snd does not exist, so "
                       "there is no audio device to play to" % command)
    return True, None


def open_browser(url):
    """OS integration: hand a URL to the desktop."""
    try:
        import webbrowser
        return webbrowser.open(url)
    except Exception:
        return False


# ------------------------------------------------- 4. OS integration
LAUNCHER = {
    MACOS: ("NMT Studio.command",
            '#!/bin/sh\ncd "$(dirname "$0")"\nexec python3 nmt-cli.py studio\n'),
    LINUX: ("nmt-studio.sh",
            '#!/bin/sh\ncd "$(dirname "$0")"\nexec python3 nmt-cli.py studio\n'),
    WINDOWS: ("NMT Studio.bat",
              '@echo off\r\ncd /d "%~dp0"\r\npython nmt-cli.py studio\r\n'),
}


def write_launcher(directory, for_platform=None):
    """A double-clickable launcher.

    `for_platform` builds one for a platform other than this host's, so a
    package can be produced for macOS or Windows from anywhere. The launcher
    is the ONLY platform-specific file in a distribution, which is what makes
    that possible at all.
    """
    key = for_platform or name()
    if key not in LAUNCHER:
        raise ValueError("unknown platform %r" % key)
    filename, body = LAUNCHER[key]
    path = pathlib.Path(directory) / filename
    path.write_text(body)
    if key != WINDOWS:
        path.chmod(0o755)
    return path


def requirements():
    """What this platform needs, for the installation document and for a
    clear error rather than a traceback."""
    library = find_library()
    ca65 = find_tool("ca65")
    ok, why = audio_device_available()
    return {
        "platform": label(),
        "python": sys.version.split()[0],
        "playback_library": str(library) if library else None,
        "playback_library_names": list(library_names()),
        "assembler": ca65 if pathlib.Path(ca65).exists() else None,
        "audio_player": find_player()[0],
        "audio_device": ok,
        "audio_device_note": why,
        "browser_launch": "webbrowser (stdlib)",
    }
