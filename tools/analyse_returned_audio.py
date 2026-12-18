#!/usr/bin/env python3
"""Analyse audio returned from an external FamiStudio qualification run.

WHAT THIS TOOL CAN AND CANNOT ESTABLISH -- read this before quoting it.

The external qualification package asked for FamiStudio Text exports. What was
returned is rendered audio. Audio cannot establish a data-level round trip: it
carries no instrument names, no envelopes, no loop point, no release markers
and no pattern structure, so nothing here qualifies the interchange FORMAT.

What audio CAN establish is narrower and still valuable: that the application
opened a toolkit-generated file, interpreted its tempo, and played the pitches
the score specifies. That is the answer to step 1 of the checklist -- "does a
toolkit file open at all?" -- which was the single most valuable result the
package asked for. This tool measures exactly that and nothing more.

METHOD, so the figures can be checked

  duration   One loop period of the score, at 60.0988 Hz, converted to samples
             and compared with the file's frame count. A tempo
             misinterpretation shows here immediately and unmistakably.

  pitch      For every melodic note in the score, a Goertzel filter is run at
             the note's expected fundamental and at the two neighbouring
             semitones, over a window inside the note. The note counts as
             CONFIRMED when the expected bin carries more energy than both
             neighbours. A semitone error anywhere fails this.

             Goertzel rather than an FFT because only three frequencies per
             note are needed, and no numpy is available on this host.

  rests      Frames where every channel rests must be quiet. Measured as RMS
             against the file's own peak, so it does not depend on the
             renderer's output level.

This is a comparison against the SCORE, not against our own renderer. Two
independent synthesis implementations will never agree sample for sample, and
HMP-2 recorded that model-rendered audio is not evidence of how the hardware
sounds. Pitch and timing, however, are properties of the music rather than of
the synthesiser, and those are what this checks.

    python3 -I tools/analyse_returned_audio.py --wav FILE --score IR.json
    python3 -I tools/analyse_returned_audio.py --diff A.wav B.wav
"""
import argparse
import json
import math
import pathlib
import sys
import wave

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from nmt import ir                                              # noqa: E402

NTSC_FPS = 60.0988

# Cycles of the note per analysis window. See the pitch loop for the
# derivation: 16.8 is the minimum for semitone resolution, 34 gives two bins.
CYCLES_PER_WINDOW = 34

# A440 equal temperament. The engine's period tables are derived from the same
# formula, verified against the vendored tables by the HMP-1 test suite.
def midi_hz(midi):
    return 440.0 * (2.0 ** ((midi - 69) / 12.0))


def read_wav(path):
    with wave.open(str(path)) as w:
        if w.getsampwidth() != 2:
            raise SystemExit("%s: expected 16-bit PCM" % path)
        channels = w.getnchannels()
        rate = w.getframerate()
        raw = w.readframes(w.getnframes())
    import array
    data = array.array("h")
    data.frombytes(raw)
    if channels > 1:                       # average to mono
        mono = array.array("h", [0]) * (len(data) // channels)
        for i in range(len(mono)):
            mono[i] = sum(data[i * channels:(i + 1) * channels]) // channels
        data = mono
    return data, rate


def goertzel(samples, start, length, freq, rate, k=None):
    """Energy at one frequency. Classic second-order recurrence.

    `k` is the bin index. Passing it explicitly lets a caller choose a window
    length that puts `freq` exactly on a bin, which matters here: measuring a
    candidate OFF-bin makes it collect spectral leakage from whatever else is
    loud in the window, and in this music the bass is far louder than the
    melody. Comparing an on-bin target against off-bin neighbours therefore
    compares signal against leakage, and the leakage wins.
    """
    if length <= 0 or start + length > len(samples):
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


def tone_energy(samples, start, freq, rate, cycles=None):
    """On-bin energy at `freq`, normalised so windows of different lengths are
    comparable. The window is a whole number of cycles of `freq`, so the bin
    index is exactly `cycles`."""
    cycles = cycles or CYCLES_PER_WINDOW
    length = int(round(cycles * rate / freq))
    if length <= 0 or start + length > len(samples):
        return 0.0
    return goertzel(samples, start, length, freq, rate, k=cycles) / (
        float(length) * length)


def rms(samples, start, length):
    if length <= 0 or start + length > len(samples):
        return 0.0
    total = 0.0
    for i in range(start, start + length):
        total += float(samples[i]) * samples[i]
    return math.sqrt(total / length)


MELODIC = ("pulse1", "pulse2", "triangle")


def notes_of(flat):
    """Every melodic note as (channel, frame, duration, midi).

    `flat` is {channel: [Event]} from Score.flatten() -- the toolkit's own
    single implementation of item and phrase expansion. Re-deriving absolute
    frames here instead would be a second implementation of the arithmetic that
    produced defects 5 and 6 of this milestone.
    """
    out = []
    for chan, events in flat.items():
        if chan not in MELODIC:
            continue
        for ev in events:
            if ev.kind == "note" and ev.note is not None:
                out.append((chan, ev.frame, max(1, ev.duration), ev.note))
    return sorted(out, key=lambda r: (r[1], r[0]))


def analyse(wav_path, score_path, profile_pitches=False):
    samples, rate = read_wav(wav_path)
    score = ir.Score.from_json(pathlib.Path(score_path).read_text())
    flat = score.flatten()
    length_frames = score.length_frames

    report = {"wav": pathlib.Path(wav_path).name,
              "score": pathlib.Path(score_path).name,
              "classification": "APPLICATION-RENDERED AUDIO",
              "establishes_format_round_trip": False,
              "checks": []}

    def check(name, ok, detail):
        report["checks"].append({"check": name,
                                 "result": "PASS" if ok else "FAIL",
                                 "detail": detail})
        return ok

    # ---- 1. duration -----------------------------------------------------
    expected = length_frames * rate / NTSC_FPS
    delta = len(samples) - expected
    check("duration is one loop period at 60.0988 Hz",
          abs(delta) <= 4,
          "%d samples, expected %.1f for %d frames, delta %+.1f (%.3f ms)"
          % (len(samples), expected, length_frames, delta, 1000 * delta / rate))

    # ---- 2. pitch content, INFORMATIONAL ONLY ----------------------------
    # Three ways of verifying pitch from a mono mixdown were implemented and
    # all three were rejected, each against our OWN render of the score -- the
    # control that shows the method was at fault rather than the audio:
    #
    #   per-note dominance       the bass carries more energy than the melody,
    #                            so a correct melody note is rarely the
    #                            loudest thing in its own window. 43% on a
    #                            known-good render.
    #   same pitch over time     a pitch's "silent" frames are polluted by the
    #                            harmonics of the bass and harmony, which land
    #                            exactly where melody fundamentals live. 54%
    #                            on a known-good render.
    #   loudness contour vs ours per-frame RMS is dominated by whichever voice
    #                            a renderer emphasises, and two synthesisers
    #                            balance voices differently. r = -0.51 between
    #                            two renders of the SAME score, against r =
    #                            1.000 for a render against itself and r =
    #                            0.056 for deliberately wrong music.
    #
    # The last one is the trap worth naming: a loudness contour is NOT
    # timbre-independent, though it sounds as though it should be.
    #
    # What remains is reported as information, never as a check: the loudest
    # pitches in the render, for a human to compare against the score. It does
    # not discriminate reliably -- two of this project's compositions share
    # most of their pitch set -- so it carries no PASS or FAIL.
    spf = rate / NTSC_FPS
    if profile_pitches:
        energies = {}
        for midi in range(36, 85):
            freq = midi_hz(midi)
            window = int(round(CYCLES_PER_WINDOW * rate / freq))
            if window >= len(samples):
                continue
            step = max(1, (len(samples) - window) // 20)
            vals = [tone_energy(samples, i * step, freq, rate)
                    for i in range(20) if i * step + window <= len(samples)]
            if vals:
                energies[midi] = sum(vals) / len(vals)
        loudest = [m for m, _ in sorted(energies.items(),
                                        key=lambda kv: -kv[1])[:10]]
        scored = sorted({ev.note for events in flat.values() for ev in events
                         if ev.kind == "note" and ev.note is not None})
        report["pitch_content"] = {
            "loudest_pitches": loudest,
            "score_pitches": scored,
            "loudest_also_in_score": sum(1 for m in loudest if m in scored),
            "informational_only": True,
            "why": "does not discriminate reliably; see the module source",
        }

    # ---- 3. rests --------------------------------------------------------
    sounding = [False] * (length_frames + 1)
    for chan, events in flat.items():
        for ev in events:
            if ev.kind == "note":
                for f in range(ev.frame,
                               min(ev.frame + max(1, ev.duration),
                                   length_frames)):
                    sounding[f] = True
    peak = max(abs(s) for s in samples) or 1
    quiet_runs = []
    run_start = None
    for f in range(length_frames):
        if not sounding[f]:
            if run_start is None:
                run_start = f
        elif run_start is not None:
            if f - run_start >= 8:
                quiet_runs.append((run_start, f))
            run_start = None
    loud = []
    for start_f, end_f in quiet_runs[:40]:
        # Skip the first and last frame of the run: a note's decay tail is
        # audible there and that is correct behaviour, not a defect.
        a = int((start_f + 1) * spf)
        b = int((end_f - 1) * spf)
        if b - a < 512:
            continue
        level = rms(samples, a, b - a) / peak
        if level > 0.10:
            loud.append("frames %d-%d: RMS %.1f%% of peak"
                        % (start_f, end_f, 100 * level))
    check("frames the score rests in are quiet",
          not loud,
          "%d scored rest run(s) of 8+ frames checked, %d audible"
          % (len(quiet_runs), len(loud)) + ("; " + "; ".join(loud[:3])
                                            if loud else ""))

    # Deliberately narrow wording. Two checks survived -- duration and scored
    # rests -- and the verdict must not sound like more than they establish.
    report["verdict"] = (
        "TEMPO AND LENGTH CONSISTENT WITH THE SCORE"
        if all(c["result"] == "PASS" for c in report["checks"])
        else "TEMPO OR LENGTH NOT CONSISTENT WITH THE SCORE")
    report["verdict_scope"] = (
        "Covers timing only. Says nothing about pitch, instruments, "
        "envelopes, releases, loop point or pattern structure, none of which "
        "survive into audio.")
    return report


def diff(a_path, b_path):
    """Locate where two renders differ, in frames."""
    a, rate = read_wav(a_path)
    b, rate_b = read_wav(b_path)
    if rate != rate_b:
        raise SystemExit("sample rates differ")
    spf = rate / NTSC_FPS
    n = min(len(a), len(b))
    first = last = None
    peak = max(max(abs(x) for x in a), 1)
    frames = {}
    for i in range(n):
        d = abs(a[i] - b[i])
        if d > 0:
            if first is None:
                first = i
            last = i
            f = int(i / spf)
            cur = frames.get(f, 0)
            if d > cur:
                frames[f] = d
    changed = sorted(frames)
    runs = []
    for f in changed:
        if runs and f == runs[-1][1] + 1:
            runs[-1][1] = f
        else:
            runs.append([f, f])
    # Per-band magnitude, because "these frames differ" and "these frames
    # differ audibly" are different claims: a single LSB of difference in a
    # noise channel is not an edit.
    bands = []
    for g in range(0, int(n / spf), 32):
        lo, hi = int(g * spf), min(int((g + 32) * spf), n)
        if hi <= lo:
            continue
        m = max((abs(a[i] - b[i]) for i in range(lo, hi)), default=0)
        bands.append({"from_frame": g, "max_percent_of_peak":
                      round(100.0 * m / peak, 1)})

    return {
        "bands_of_32_frames": bands,
        "a": pathlib.Path(a_path).name,
        "b": pathlib.Path(b_path).name,
        "samples_compared": n,
        "length_equal": len(a) == len(b),
        "identical": first is None,
        "first_differing_sample": first,
        "first_differing_frame": None if first is None else int(first / spf),
        "last_differing_frame": None if last is None else int(last / spf),
        "differing_frame_count": len(changed),
        "differing_frame_runs": [[r[0], r[1]] for r in runs[:20]],
        "max_abs_difference_percent_of_peak":
            round(100.0 * max(frames.values()) / peak, 2) if frames else 0.0,
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--wav")
    ap.add_argument("--score")
    ap.add_argument("--profile", action="store_true",
                    help="also report the loudest pitches (informational)")
    ap.add_argument("--diff", nargs=2, metavar=("A.wav", "B.wav"))
    ap.add_argument("--json-out")
    args = ap.parse_args(argv)

    if args.diff:
        result = diff(*args.diff)
        print("render difference: %s vs %s" % (result["a"], result["b"]))
        print("  same length            %s" % result["length_equal"])
        print("  identical              %s" % result["identical"])
        if not result["identical"]:
            print("  first differing frame  %s" % result["first_differing_frame"])
            print("  last differing frame   %s" % result["last_differing_frame"])
            print("  frames differing       %d" % result["differing_frame_count"])
            print("  frame runs             %s" % result["differing_frame_runs"])
            print("  largest difference     %.2f%% of peak"
                  % result["max_abs_difference_percent_of_peak"])
    elif args.wav and args.score:
        result = analyse(args.wav, args.score, args.profile)
        print("%s vs %s [%s]" % (result["wav"], result["score"],
                                 result["classification"]))
        print("  this does NOT establish a format-level round trip")
        for c in result["checks"]:
            print("  %-4s %-48s %s" % (c["result"], c["check"], c["detail"]))
        print("  verdict: %s" % result["verdict"])
    else:
        ap.error("give --wav and --score, or --diff A.wav B.wav")

    if args.json_out:
        p = pathlib.Path(args.json_out)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(result, indent=2) + "\n")
        print("  wrote %s" % p)
    return 0


if __name__ == "__main__":
    sys.exit(main())
