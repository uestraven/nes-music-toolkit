#!/usr/bin/env python3
"""Playback backends, and the provenance of the audio each one produces.

HMP-5 WP C defines a ladder of audio provenance, and the single most important
property of this module is that **a backend cannot be used without its
provenance travelling with the audio**. Every render returns a `Render` whose
`provenance` field is set by the backend that made it, and nothing here can
raise a classification.

    MODEL-RENDERED      synthesised from modelled register behaviour
    RUNTIME-TRACE       real runtime register traffic, no independent audio
    EMULATOR-RENDERED   PCM from executing the compiled music in an emulator
    CROSS-VERIFIED      emulator audio independently compared with a second path
    HARDWARE-VERIFIED   captured from physical hardware -- OUT OF SCOPE

THE TWO BACKENDS, AND WHY BOTH EXIST

`ModelBackend` is the HMP-1/HMP-2 path: run the real ROM under the
verification emulator, capture its APU register writes, and synthesise audio
from them with `tools/apurender.py`. The register stream is authoritative --
change one byte of music data and it changes -- but the waveform synthesis is
ours, so the audio is MODEL-RENDERED. HMP-5 AC-05 says plainly that a
model-only player cannot establish audio fidelity, and that is correct.

`EmulatorBackend` loads the NSF into Game Music Emu, which runs the NSF's own
init and play routines on Blargg's 6502 and synthesises through his 2A03. The
6502 code being executed is our compiled FamiStudio Sound Engine and the data
is our compiled music, so this is EMULATOR-RENDERED.

Neither is a re-interpretation of the score. That distinction is the whole
point of the hybrid architecture, and a host-side sequencer reading NMT-MML
directly would be weaker than either and is forbidden by §3.1.

WHY NOT ONE BACKEND

Keeping both is what makes CROSS-VERIFIED reachable: two independent
implementations of the same hardware, driven from the same compiled bytes,
disagreeing only where a real difference exists. Deleting the model path would
leave the emulator unchecked by anything.
"""
import ctypes
import hashlib
import json
import pathlib
import struct
import subprocess
import sys
import wave

from . import platform

ROOT = pathlib.Path(__file__).resolve().parent.parent

MODEL_RENDERED = "MODEL-RENDERED"
RUNTIME_TRACE = "RUNTIME-TRACE"
EMULATOR_RENDERED = "EMULATOR-RENDERED"
CROSS_VERIFIED = "CROSS-VERIFIED"
HARDWARE_VERIFIED = "HARDWARE-VERIFIED"

PROVENANCE_ORDER = (MODEL_RENDERED, RUNTIME_TRACE, EMULATOR_RENDERED,
                    CROSS_VERIFIED, HARDWARE_VERIFIED)

# The NES channels, in the order Game Music Emu reports them for an NSF. DMC is
# listed because the hardware has it; this project never emits DPCM and the
# channel is expected to stay silent.
CHANNELS = ("pulse1", "pulse2", "triangle", "noise", "dmc")
CHANNEL_VOICE = {"pulse1": 0, "pulse2": 1, "triangle": 2, "noise": 3,
                 "dmc": 4}

NTSC_FPS = 60.0988


class PlaybackError(Exception):
    pass


class Render:
    """PCM audio plus the claim that may honestly be made about it."""

    def __init__(self, samples, rate, channels, provenance, source,
                 backend, notes=None):
        self.samples = samples          # bytes, signed 16-bit little-endian
        self.rate = rate
        self.channels = channels        # 1 mono, 2 stereo
        self.provenance = provenance
        self.source = source
        self.backend = backend
        self.notes = notes or []

    @property
    def frame_count(self):
        return len(self.samples) // (2 * self.channels)

    @property
    def seconds(self):
        return self.frame_count / float(self.rate)

    def write_wav(self, path):
        path = pathlib.Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(path), "wb") as out:
            out.setnchannels(self.channels)
            out.setsampwidth(2)
            out.setframerate(self.rate)
            out.writeframes(self.samples)
        return path

    def peak(self):
        if not self.samples:
            return 0
        values = struct.unpack("<%dh" % (len(self.samples) // 2), self.samples)
        return max(abs(v) for v in values)

    def report(self):
        return {
            "backend": self.backend,
            "provenance": self.provenance,
            "source": self.source,
            "sample_rate": self.rate,
            "channels": self.channels,
            "frames": self.frame_count,
            "seconds": round(self.seconds, 4),
            "peak_amplitude": self.peak(),
            "notes": list(self.notes),
        }


# ------------------------------------------------------------------ emulator
class EmulatorBackend:
    """Game Music Emu, driven through its C API with ctypes.

    ctypes rather than a compiled extension on purpose: no build step for the
    Python side, no compiler needed at install time beyond the one that built
    the library, and the shared library stays replaceable, which is what the
    LGPL asks of us.
    """

    name = "game-music-emu"
    provenance = EMULATOR_RENDERED

    def __init__(self, library=None, rate=44100):
        self.rate = rate
        self.library_path = pathlib.Path(library) if library \
            else self.find_library()
        if self.library_path is None or not self.library_path.exists():
            raise PlaybackError(
                "the emulator playback backend is not built. Run "
                "`make gme` (tools/build_gme.py) to build the vendored "
                "Game Music Emu. Until then only MODEL-RENDERED playback is "
                "available, which cannot establish audio fidelity.")
        self.lib = ctypes.CDLL(str(self.library_path))
        self._declare()

    @staticmethod
    def find_library():
        # Platform-specific, so it lives in nmt/platform.py: the library is
        # libgme.so, libgme.dylib or gme.dll from the same source and the same
        # build script.
        return platform.find_library()

    def _declare(self):
        lib = self.lib
        p = ctypes.c_void_p
        lib.gme_open_file.argtypes = [ctypes.c_char_p, ctypes.POINTER(p),
                                      ctypes.c_int]
        lib.gme_open_file.restype = ctypes.c_char_p
        lib.gme_start_track.argtypes = [p, ctypes.c_int]
        lib.gme_start_track.restype = ctypes.c_char_p
        lib.gme_play.argtypes = [p, ctypes.c_int,
                                 ctypes.POINTER(ctypes.c_short)]
        lib.gme_play.restype = ctypes.c_char_p
        lib.gme_delete.argtypes = [p]
        lib.gme_voice_count.argtypes = [p]
        lib.gme_voice_count.restype = ctypes.c_int
        lib.gme_voice_name.argtypes = [p, ctypes.c_int]
        lib.gme_voice_name.restype = ctypes.c_char_p
        lib.gme_mute_voices.argtypes = [p, ctypes.c_int]
        lib.gme_seek.argtypes = [p, ctypes.c_int]
        lib.gme_seek.restype = ctypes.c_char_p
        lib.gme_tell.argtypes = [p]
        lib.gme_tell.restype = ctypes.c_int
        lib.gme_set_fade.argtypes = [p, ctypes.c_int]
        lib.gme_enable_accuracy.argtypes = [p, ctypes.c_int]
        lib.gme_ignore_silence.argtypes = [p, ctypes.c_int]

    def voices(self, nsf_path):
        emu = self._open(nsf_path)
        try:
            return [self.lib.gme_voice_name(emu, i).decode()
                    for i in range(self.lib.gme_voice_count(emu))]
        finally:
            self.lib.gme_delete(emu)

    def _open(self, nsf_path):
        emu = ctypes.c_void_p()
        err = self.lib.gme_open_file(str(nsf_path).encode(),
                                     ctypes.byref(emu), self.rate)
        if err:
            raise PlaybackError("%s: %s" % (nsf_path, err.decode()))
        return emu

    def render(self, nsf_path, seconds, track=0, mute=(), start_msec=0,
               fade_msec=None, accurate=True):
        """Render `seconds` of audio.

        `mute` is a set of channel names to silence. Muting happens inside the
        emulator, so the music data is untouched and the timing and
        interpretation of every other channel are unchanged -- which is what
        WP F requires of channel isolation.
        """
        nsf_path = pathlib.Path(nsf_path)
        if not nsf_path.exists():
            raise PlaybackError("no such NSF: %s" % nsf_path)
        emu = self._open(nsf_path)
        notes = []
        try:
            if accurate:
                self.lib.gme_enable_accuracy(emu, 1)
            # Silence is meaningful in this music: a composition may open with
            # rests, and a loop may end with them. Letting the library skip
            # silence would quietly shift every timestamp.
            self.lib.gme_ignore_silence(emu, 1)
            err = self.lib.gme_start_track(emu, track)
            if err:
                raise PlaybackError("%s: %s" % (nsf_path, err.decode()))
            if mute:
                unknown = sorted(set(mute) - set(CHANNEL_VOICE))
                if unknown:
                    raise PlaybackError("unknown channel(s): %s"
                                        % ", ".join(unknown))
                mask = 0
                for channel in mute:
                    mask |= 1 << CHANNEL_VOICE[channel]
                self.lib.gme_mute_voices(emu, mask)
                notes.append("muted in the emulator, not recompiled: %s"
                             % ", ".join(sorted(mute)))
            if start_msec:
                # Seeking re-runs the track from its beginning internally, so
                # envelope and instrument state at the destination is whatever
                # actually playing to that point produces. It is not a jump
                # into the middle of the data.
                err = self.lib.gme_seek(emu, int(start_msec))
                if err:
                    raise PlaybackError("seek: %s" % err.decode())
                notes.append("seeked to %d ms by replaying from the start, so "
                             "envelope and instrument state are correct"
                             % start_msec)
            if fade_msec is not None:
                self.lib.gme_set_fade(emu, int(fade_msec))
                notes.append("a listening fade was applied to this export "
                             "only; the composition is unchanged")

            total = int(seconds * self.rate) * 2       # stereo interleaved
            chunk = 8192
            buf = (ctypes.c_short * chunk)()
            out = bytearray()
            done = 0
            while done < total:
                n = min(chunk, total - done)
                err = self.lib.gme_play(emu, n, buf)
                if err:
                    raise PlaybackError("play: %s" % err.decode())
                out += struct.pack("<%dh" % n, *buf[:n])
                done += n
        finally:
            self.lib.gme_delete(emu)
        return Render(bytes(out), self.rate, 2, self.provenance,
                      str(nsf_path), self.name, notes)


# --------------------------------------------------------------------- model
class ModelBackend:
    """The existing register-trace renderer, kept and kept honest.

    It runs the real ROM, captures real register traffic and synthesises from
    it. The register stream is authoritative; the synthesis is a model, so the
    audio is MODEL-RENDERED and may never be presented as independent evidence
    of how the hardware sounds.
    """

    name = "apurender"
    provenance = MODEL_RENDERED

    def render_wav(self, wav_path, source):
        wav_path = pathlib.Path(wav_path)
        if not wav_path.exists():
            raise PlaybackError("no such WAV: %s" % wav_path)
        with wave.open(str(wav_path)) as src:
            channels = src.getnchannels()
            rate = src.getframerate()
            samples = src.readframes(src.getnframes())
        return Render(samples, rate, channels, self.provenance, source,
                      self.name,
                      ["synthesised from captured register traffic; the "
                       "register stream is authoritative, the waveform "
                       "synthesis is a model"])


def available_backends():
    """Which backends can actually run here, with the reason when one cannot."""
    out = {}
    library = EmulatorBackend.find_library()
    out["emulator"] = {
        "backend": EmulatorBackend.name,
        "provenance": EMULATOR_RENDERED,
        "available": bool(library and library.exists()),
        "library": str(library) if library else None,
        "why_not": None if (library and library.exists()) else
                   "not built; run `make gme`",
    }
    out["model"] = {
        "backend": ModelBackend.name,
        "provenance": MODEL_RENDERED,
        "available": True,
        "why_not": None,
    }
    return out
