#!/usr/bin/env python3
"""Generate the standardized audition material for every library instrument.

HMP-2 section 7 lists what an instrument demonstration must contain: pitch,
register, short and sustained notes, repeated notes, articulation, attack,
sustain, release, and whatever is distinctive about the instrument's envelope
or modulation. For percussion it asks for individual hits and a representative
rhythmic combination.

The demonstrations are GENERATED from each instrument's own definition rather
than hand-written, for two reasons that are both about honesty:

  * a hand-written demonstration tends to flatter the instrument it was written
    for, and twenty-three hand-written ones are twenty-three different
    standards. Generating them from the declared range means every instrument
    is heard doing the same things, so a comparison between two of them is a
    comparison of the instruments;
  * the generator emits NMT-MML text and compiles it through the ordinary
    front end, so an audition artifact goes through exactly the same validator,
    frame clock, phrase de-duplication and emitter as production music. An
    audition that took a shortcut past the compiler would not be evidence about
    the compiler.

The generated source is kept as an artifact, so the Executive can read what was
played and the Music Director can edit a copy of it.
"""
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))

from nmt import instrument as inst_mod, mml      # noqa: E402

# One audition is deliberately short: the Executive listens to twenty-three of
# them. 120 BPM realises as 30 frames per beat, so an eighth is 15 frames.
AUDITION_TEMPO = 120
TICKS_PER_BEAT = 48


def _register_notes(definition):
    """Three notes spanning the instrument's declared range.

    Chosen a semitone inside each end rather than exactly at it, so that an
    audition never sits on the boundary the validator checks -- a demonstration
    that fails its own range check would be testing the generator rather than
    the instrument.
    """
    lo, hi = definition.range_lo, definition.range_hi
    if lo is None:
        lo, hi = 48, 84
    span = hi - lo
    return [lo + 1, lo + span // 2, hi - 1]


def _note_token(midi):
    """A note as absolute MML: an explicit octave then the letter.

    Absolute rather than relative because a generated phrase has no author to
    notice an octave drift, and `o` before every note costs two bytes of source
    and removes the whole class of mistake.
    """
    name = inst_mod.NOTE_NAMES[midi % 12]
    octave = midi // 12 - 1
    letter = name[0].lower()
    accidental = "+" if len(name) > 1 else ""
    return "o%d %s%s" % (octave, letter, accidental)


def pitched_audition(definition, channel):
    """The demonstration for a pulse or triangle instrument."""
    low, mid, high = _register_notes(definition)
    lines = []

    # 1. REGISTER: the same figure at the bottom, middle and top of the range,
    #    which is where an instrument voiced for one register betrays itself.
    lines.append("  ; register sweep: low, middle, high")
    lines.append("  " + " ".join("%s4" % _note_token(n)
                                 for n in (low, mid, high)))

    # 2. ATTACK and ARTICULATION: four short notes, so the attack is heard
    #    repeatedly and any click or slow onset is obvious.
    lines.append("  ; short notes: attack and articulation")
    lines.append("  " + " ".join("%s8" % _note_token(mid) for _ in range(4)))

    # 3. REPEATED NOTES at one pitch. On an instrument whose envelopes are all
    #    constant this is deliberately the case that produces NO register
    #    change -- the audition shows what re-attacking does and does not do.
    lines.append("  ; repeated notes at one pitch")
    lines.append("  " + " ".join("%s16" % _note_token(mid) for _ in range(4)))

    # 4. SUSTAIN: one long note, which is where a sustain loop either holds or
    #    is revealed to decay to nothing.
    lines.append("  ; sustained note: the sustain loop")
    lines.append("  %s1" % _note_token(mid))

    # 5. RELEASE: the same note released half way through, so the release tail
    #    is heard against the sustain that preceded it.
    lines.append("  ; sustained note, released half way: the release tail")
    lines.append("  %s1^2" % _note_token(mid))

    return lines


def percussive_audition(definition, channel):
    """The demonstration for a noise instrument.

    Individual hits across the declared period range first, then a rhythmic
    figure, which is HMP-2 section 7's requirement for percussion and is also
    the only way to tell two short noise instruments apart -- in isolation they
    are a click, and in a rhythm they are a part.
    """
    lo, hi = definition.range_lo, definition.range_hi
    if lo is None:
        lo, hi = 0, 15
    span = max(1, hi - lo)
    picks = sorted({lo, lo + span // 2, hi})
    lines = ["  ; individual hits across the declared period range"]
    lines.append("  " + " ".join("n%d%%24" % p for p in picks))
    lines.append("  ; the same hits, spaced, so each is heard alone")
    lines.append("  " + " ".join("n%d%%48 r%%48" % p for p in picks))
    lines.append("  ; a representative rhythmic figure")
    mid = picks[len(picks) // 2]
    figure = []
    for _ in range(2):
        figure.append("n%d%%24" % mid)
        figure.append("n%d%%12" % mid)
        figure.append("n%d%%12" % mid)
        figure.append("n%d%%48" % mid)
    lines.append("  " + " ".join(figure))
    return lines


def audition_source(definition, library_path="instruments"):
    """The NMT-MML source for one instrument's audition."""
    channel = definition.channels[0]
    chan_label = {"pulse1": "PULSE1", "pulse2": "PULSE2",
                  "triangle": "TRIANGLE", "noise": "NOISE"}[channel]
    body = (percussive_audition(definition, channel)
            if definition.wave == "noise"
            else pitched_audition(definition, channel))

    head = [
        "; GENERATED instrument audition -- do not edit; edit tools/audition.py",
        "; Instrument %s (%s): %s" % (definition.id, definition.name,
                                      definition.role),
        "#FORMAT 3",
        '#TITLE "Audition: %s"' % definition.name,
        '#ASSET_ID "audition-%s"' % definition.id.replace(".", "-"),
        "#TEMPO %d" % AUDITION_TEMPO,
        "#TIME 4/4",
        "#TICKS_PER_BEAT %d" % TICKS_PER_BEAT,
        "#IMPORT %s" % library_path,
        '#NOTE "Generated audition. The instrument is an artistic candidate '
        'pending Executive approval."',
        "",
        "%s:" % chan_label,
        "  @%s" % definition.id,
    ]
    # No loop marker: an audition plays once and stops, because a looping
    # audition in a laboratory ROM gives the listener no way to tell where it
    # began.
    return "\n".join(head + body) + "\n"


def build_auditions(library_root="instruments", out_dir="build/gen/auditions"):
    """Write every audition source and compile each one.

    Returns `[(definition, path, score)]` in library order.
    """
    library = inst_mod.Library.load(ROOT / library_root)
    out = ROOT / out_dir
    out.mkdir(parents=True, exist_ok=True)
    results = []
    for key in library:
        definition = library.get(key)
        text = audition_source(definition, library_path=library_root)
        path = out / ("%s.nmt" % key.replace(".", "_"))
        path.write_text(text)
        score = mml.parse_string(text, source=str(path),
                                 search_root=str(ROOT))
        results.append((definition, path, score))
    return library, results


def main():
    library, results = build_auditions()
    print("%-22s %-9s %6s %7s %s"
          % ("instrument", "channel", "frames", "seconds", "source"))
    for definition, path, score in results:
        print("%-22s %-9s %6d %7.2f %s"
              % (definition.id, definition.wave, score.length_frames,
                 score.length_frames / 60.0988,
                 path.relative_to(ROOT).as_posix()))
    print("\n%d auditions generated" % len(results))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
