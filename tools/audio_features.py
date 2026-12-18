#!/usr/bin/env python3
"""Feature extraction for audio fidelity work. No numpy on this host.

WHY FEATURES AND NOT WAVEFORMS. HMP-4 established, by measurement, that
comparing two renderers' waveforms is not a fidelity test: the per-frame
loudness contour of two renders of the SAME score correlated at r = -0.513,
while a render against itself gave 1.000 and deliberately wrong music gave
0.056. The instrument discriminated perfectly and measured the wrong thing,
because per-frame RMS follows whichever voice a renderer emphasises.

What survives a change of renderer is what the MUSIC says: which pitch, at
which frame, for how long, with what envelope SHAPE, and with what harmonic
RATIOS. Those are properties of the composition and the hardware model. What
does not survive is absolute level, absolute spectrum, and anything touched by
filtering, mixing or resampling.

So every function here returns a musical feature, normalised against the
signal itself wherever possible, and nothing here compares sample values.
"""
import math
import struct
import wave

NTSC_FPS = 60.0988

# Cycles of the note per analysis window. A Goertzel bin is rate/length wide
# and a semitone is about 0.0595*freq, so semitone resolution needs at least
# 16.8 cycles; 34 gives two bins of separation and puts the target exactly on
# a bin when the window is a whole number of cycles.
CYCLES_PER_WINDOW = 34


def read_wav_mono(path):
    """Read a WAV as a mono list of ints, with its sample rate."""
    with wave.open(str(path)) as src:
        channels = src.getnchannels()
        rate = src.getframerate()
        width = src.getsampwidth()
        raw = src.readframes(src.getnframes())
    if width != 2:
        raise ValueError("%s: expected 16-bit PCM" % path)
    values = struct.unpack("<%dh" % (len(raw) // 2), raw)
    if channels == 1:
        return list(values), rate
    return [sum(values[i:i + channels]) // channels
            for i in range(0, len(values), channels)], rate


def samples_to_mono(data, channels):
    values = struct.unpack("<%dh" % (len(data) // 2), data)
    if channels == 1:
        return list(values)
    return [sum(values[i:i + channels]) // channels
            for i in range(0, len(values), channels)]


def midi_hz(midi):
    return 440.0 * (2.0 ** ((midi - 69) / 12.0))


def goertzel(samples, start, length, freq, rate, k=None):
    """Energy at one frequency, second-order recurrence.

    `k` is the bin index. Passing it lets the caller choose a window that puts
    `freq` exactly on a bin; measuring a candidate OFF-bin makes it collect
    leakage from whatever else is loud, and in this music the bass is far
    louder than the melody.
    """
    if length <= 0 or start < 0 or start + length > len(samples):
        return 0.0
    if k is None:
        k = int(0.5 + (length * freq) / rate)
    omega = (2.0 * math.pi * k) / length
    coeff = 2.0 * math.cos(omega)
    s1 = s2 = 0.0
    for i in range(start, start + length):
        s0 = samples[i] + coeff * s1 - s2
        s2, s1 = s1, s0
    return s1 * s1 + s2 * s2 - coeff * s1 * s2


def tone_energy(samples, start, freq, rate, cycles=CYCLES_PER_WINDOW):
    """On-bin energy at `freq`, normalised so different windows compare."""
    length = int(round(cycles * rate / freq))
    if length <= 0 or start + length > len(samples):
        return 0.0
    return goertzel(samples, start, length, freq, rate, k=cycles) / (
        float(length) * length)


def rms(samples, start, length):
    if length <= 0 or start < 0 or start + length > len(samples):
        return 0.0
    total = 0.0
    for i in range(start, start + length):
        total += float(samples[i]) * samples[i]
    return math.sqrt(total / length)


def frame_rms(samples, rate, first_frame, frames):
    """RMS per NES frame over a span, for envelope SHAPE comparison."""
    spf = rate / NTSC_FPS
    out = []
    for n in range(frames):
        start = int((first_frame + n) * spf)
        out.append(rms(samples, start, int(spf)))
    return out


def harmonic_ratios(samples, start, freq, rate, count=6):
    """Energy at the first `count` harmonics, each divided by the fundamental.

    RATIOS rather than levels on purpose: a renderer's output level and its
    mixing are free to differ, and dividing by the fundamental cancels both.
    Filtering is NOT cancelled -- it shapes the ratios -- which is why a check
    built on this compares orderings and gross structure rather than demanding
    particular values.
    """
    base = tone_energy(samples, start, freq, rate)
    if base <= 0:
        return None
    out = []
    for n in range(1, count + 1):
        harmonic = freq * n
        if harmonic * 2 >= rate:         # above Nyquist, meaningless
            out.append(None)
            continue
        out.append(tone_energy(samples, start, harmonic, rate) / base)
    return out


def dominant_pitch(samples, start, rate, lo=36, hi=96):
    """The loudest equal-tempered pitch in a window, by on-bin energy."""
    best, best_energy = None, 0.0
    for midi in range(lo, hi):
        energy = tone_energy(samples, start, midi_hz(midi), rate)
        if energy > best_energy:
            best, best_energy = midi, energy
    return best, best_energy


def spectral_centroid(samples, start, length, rate, bands=24, lo=120.0,
                      hi=11000.0):
    """Energy-weighted mean frequency over log-spaced bands.

    Used for the noise channel, which has no fundamental to measure: its period
    register sets how fast the shift register is clocked, so a shorter period
    puts more energy higher up. The figure is only ever compared ACROSS periods
    within one render, never against an absolute expectation, because
    filtering moves it.
    """
    if length <= 0 or start + length > len(samples):
        return None
    total = weighted = 0.0
    for i in range(bands):
        freq = lo * (hi / lo) ** (i / float(bands - 1))
        energy = tone_energy(samples, start, freq, rate, cycles=12)
        total += energy
        weighted += energy * freq
    return (weighted / total) if total > 0 else None


def onsets(samples, rate, threshold=3.0, min_gap_frames=2):
    """Frames where the per-frame RMS rises sharply: note attacks.

    Relative to the preceding frame, so it measures a CHANGE rather than a
    level, and is unaffected by how loud the renderer is overall.
    """
    spf = rate / NTSC_FPS
    count = int(len(samples) / spf)
    levels = [rms(samples, int(n * spf), int(spf)) for n in range(count)]
    floor = max(levels) * 0.02 if levels else 0.0
    found = []
    for n in range(1, count):
        previous = levels[n - 1]
        if levels[n] < floor:
            continue
        if previous <= 0:
            if levels[n] > floor:
                found.append(n)
            continue
        if levels[n] / previous >= threshold:
            if not found or n - found[-1] >= min_gap_frames:
                found.append(n)
    return found, levels


def pearson(a, b):
    n = min(len(a), len(b))
    if n < 2:
        return None
    ma = sum(a[:n]) / n
    mb = sum(b[:n]) / n
    va = sum((x - ma) ** 2 for x in a[:n])
    vb = sum((x - mb) ** 2 for x in b[:n])
    if va <= 0 or vb <= 0:
        return None
    cov = sum((a[i] - ma) * (b[i] - mb) for i in range(n))
    return cov / math.sqrt(va * vb)
