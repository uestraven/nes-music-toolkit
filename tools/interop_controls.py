#!/usr/bin/env python3
"""Negative controls for the FamiStudio interchange path.

HMP-4 §16 requires controls that demonstrate conversion defects are DETECTED,
and says a control does not pass unless the intended defect is actually caught.
That is the same bar `tools/run_controls.py` applies to the playback oracles,
and it is applied here for the same reason: a comparison tool that reports no
difference is worthless until something has made it report one.

Each control takes a known-good export, introduces one defect, and requires a
named detector to catch it:

  * `importer` -- `nmt/import_fstext.py` refuses the file outright;
  * `comparison` -- `nmt/compare.py` reports a MATERIAL difference;
  * `reader-grammar` -- the file is rejected by the upstream reader's own
    line grammar, which this toolkit reproduces exactly.

The last of those exists because of the defect that prompted it: the exporter
emitted `Copyright=""`, the reader cannot parse an empty attribute value, and
the whole `Project` line was therefore discarded -- which makes
`LooksLikeFamiStudioText` return false and the file unrecognisable as
FamiStudio Text. Headquarters asked for that case to be reproduced
permanently, and it is `malformed_empty_attribute` below.

CLASSIFICATION: every result here is FORMAT-VERIFIED. These controls prove the
toolkit's own detectors work against the format as the upstream reader defines
it. They are not, and are never reported as, evidence about the application
(`docs/evidence/hmp4/WP_A_BLOCKED.json`).

    python3 -I tools/interop_controls.py
"""
import argparse
import json
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT))

from nmt import compare, emit_fstext, import_fstext, ir, mml   # noqa: E402

SOURCE = "music/demo_village.nmt"
EXPRESSIVE = "music/demo_wayfarer.nmt"      # has a pitch slide and releases


def _export(source=SOURCE):
    return mml.parse_file(ROOT / source), emit_fstext.emit(
        mml.parse_file(ROOT / source))


# --------------------------------------------------------------- defects
def _break_empty_attribute(text):
    """Put back the empty attribute that made every export unrecognisable."""
    lines = text.splitlines()
    lines[0] = lines[0] + ' Copyright=""'
    return "\n".join(lines) + "\n"


def _break_note_pitch(text):
    """Move one note up a semitone."""
    def once(match):
        once.done = True
        return 'Value="D4"'
    once.done = False
    out = re.sub(r'Value="C4"', once, text, count=1)
    if not once.done:
        out = re.sub(r'Value="([A-G]#?)(\d)"',
                     lambda m: 'Value="%s%d"' % (m.group(1),
                                                 int(m.group(2)) + 1),
                     text, count=1)
    return out


def _break_note_duration(text):
    return re.sub(r'Duration="(\d+)"',
                  lambda m: 'Duration="%d"' % (int(m.group(1)) + 7),
                  text, count=1)


def _break_missing_envelope(text):
    """Delete an instrument's volume envelope entirely."""
    lines = [l for l in text.splitlines()
             if not (l.strip().startswith("Envelope")
                     and 'Type="Volume"' in l)]
    return "\n".join(lines) + "\n"


def _break_envelope_loop(text):
    return re.sub(r'(Envelope [^\n]*?)Loop="(\d+)"',
                  lambda m: '%sLoop="0"' % m.group(1), text, count=1)


def _break_loop_boundary(text):
    return re.sub(r'LoopPoint="(\d+)"',
                  lambda m: 'LoopPoint="%d"' % (int(m.group(1)) + 1),
                  text, count=1)


def _break_tempo(text):
    """Change the song's note length, which is its tempo in this format."""
    return re.sub(r'NoteLength="(\d+)"', 'NoteLength="2"', text, count=1)


def _break_channel_assignment(text):
    """Move the triangle part onto pulse 2."""
    return text.replace('Channel Type="Triangle"',
                        'Channel Type="Square2"', 1)


def _break_dropped_effect(text):
    """Remove every pitch slide."""
    return re.sub(r'\s*SlideTarget="[^"]*"', "", text)


def _break_dropped_release(text):
    """Remove every note release -- the defect the exporter actually had."""
    return re.sub(r'\s*Release="\d+"', "", text)


def _break_noise_translation(text):
    """Shift every noise pitch by the 16 the importer used to wrap by."""
    out = []
    in_noise = False
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("Channel "):
            in_noise = 'Type="Noise"' in stripped
        if in_noise and stripped.startswith("Note ") and "Value=" in stripped:
            line = re.sub(
                r'Value="([A-G]#?)(-?\d)"',
                lambda m: 'Value="%s%d"' % (m.group(1), int(m.group(2)) + 1),
                line)
        out.append(line)
    return "\n".join(out) + "\n"


def _break_expansion_audio(text):
    lines = text.splitlines()
    lines[0] = lines[0].replace('TempoMode="FamiStudio"',
                                'Expansion="Vrc6" TempoMode="FamiStudio"')
    return "\n".join(lines) + "\n"


def _break_famitracker_tempo(text):
    lines = text.splitlines()
    lines[0] = lines[0].replace('TempoMode="FamiStudio"',
                                'TempoMode="FamiTracker"')
    return "\n".join(lines) + "\n"


CONTROLS = {
    "malformed_empty_attribute": {
        "why": "the Project line carries Copyright=\"\". The reader's "
               "AttributeRegex requires at least one character in a value, so "
               "the attribute never matches, SplitLine finds residue and "
               "discards the whole line, and LooksLikeFamiStudioText -- which "
               "tests SplitLine(lines[0]) == \"Project\" -- returns false. "
               "This is the defect every previously generated file carried",
        "patch": _break_empty_attribute,
        "detector": "reader-grammar",
        "source": SOURCE,
    },
    "note_pitch_changed": {
        "why": "one note is transposed a semitone; nothing about the file's "
               "structure changes",
        "patch": _break_note_pitch,
        "detector": "comparison",
        "source": SOURCE,
    },
    "note_duration_changed": {
        "why": "one note is seven frames longer; the note count is identical",
        "patch": _break_note_duration,
        "detector": "comparison",
        "source": SOURCE,
    },
    "instrument_envelope_missing": {
        "why": "an instrument loses its volume envelope, so it plays at a "
               "default level instead of its voiced shape",
        "patch": _break_missing_envelope,
        "detector": "comparison",
        "source": SOURCE,
    },
    "envelope_loop_point_changed": {
        "why": "an envelope's loop point moves to zero, so the instrument "
               "replays its attack instead of sustaining",
        "patch": _break_envelope_loop,
        "detector": "comparison",
        "source": SOURCE,
    },
    "loop_boundary_shifted": {
        "why": "the song's loop point moves by one pattern, so the music "
               "repeats from the wrong place",
        "patch": _break_loop_boundary,
        # REFUSAL, not comparison, and the reason is structural: an imported
        # channel is a single inline item, so its only item boundaries are 0
        # and the end. The canonical representation requires a loop point to
        # fall on an item boundary -- because both target engines implement a
        # loop as a jump into the channel stream -- so a shifted loop point is
        # INVALID rather than merely wrong, and is refused outright.
        "detector": "either",
        "source": SOURCE,
    },
    "tempo_changed": {
        "why": "the song's NoteLength changes, which is its tempo in this "
               "format; every note then lands on a different frame",
        "patch": _break_tempo,
        "detector": "either",
        "source": SOURCE,
    },
    "channel_assignment_altered": {
        "why": "the triangle part is moved onto pulse 2, which sounds an "
               "octave out and takes a channel the harmony needs",
        "patch": _break_channel_assignment,
        "detector": "comparison",
        "source": SOURCE,
    },
    "pitch_slide_dropped": {
        "why": "every SlideTarget is removed, so a slide becomes a plain note "
               "-- the fifth importer defect, where a valueless slide line was "
               "silently discarded",
        "patch": _break_dropped_effect,
        "detector": "comparison",
        "source": EXPRESSIVE,
    },
    "note_release_dropped": {
        "why": "every Release attribute is removed. This is exactly what the "
               "exporter used to do: it never wrote one, so every note "
               "release was silently lost",
        "patch": _break_dropped_release,
        "detector": "comparison",
        "source": EXPRESSIVE,
    },
    "noise_translation_wrong": {
        "why": "every noise pitch is shifted an octave, which is the class of "
               "error the importer made when it wrapped the index modulo 16 "
               "instead of subtracting the exporter's 24-semitone base",
        "patch": _break_noise_translation,
        "detector": "comparison",
        "source": SOURCE,
    },
    "expansion_audio_declared": {
        "why": "the project declares VRC6 expansion audio, which the "
               "qualified 2A03-only runtime cannot play at all",
        "patch": _break_expansion_audio,
        "detector": "importer",
        "source": SOURCE,
    },
    "famitracker_tempo_mode": {
        "why": "the project uses FamiTracker tempo, whose speed/tempo row "
               "model the canonical representation has no equivalent for",
        "patch": _break_famitracker_tempo,
        "detector": "importer",
        "source": SOURCE,
    },
}


def run_control(name, spec, verbose=True):
    score, clean = _export(spec["source"])
    broken = spec["patch"](clean)
    result = {"name": name, "why": spec["why"], "detector": spec["detector"],
              "source": spec["source"], "classification":
                  import_fstext.FORMAT_VERIFIED}

    if broken == clean:
        result["status"] = "NOT APPLIED -- the patch changed nothing"
        return result

    # The file must still be a legal baseline: the clean export must import.
    try:
        baseline = import_fstext.import_text(clean, source="clean.txt")
    except (import_fstext.ImportError_, import_fstext.ImportRefused) as exc:
        result["status"] = ("BASELINE BROKEN -- the clean export does not "
                            "import: %s" % exc)
        return result

    detected_by = None
    detail = ""
    try:
        imported = import_fstext.import_text(broken, source="broken.txt")
    except import_fstext.ImportError_ as exc:
        # Distinguish a GRAMMAR rejection from a canonical-validation refusal:
        # both are legitimate detections but they are different layers, and
        # reporting one as the other would misdescribe what caught the defect.
        detected_by = ("validator"
                       if "valid canonical score" in str(exc)
                       else "reader-grammar")
        detail = str(exc)[:200]
    except import_fstext.ImportRefused as exc:
        detected_by = "importer"
        detail = str(exc)[:200]
    except ir.IRError as exc:
        # Should not happen: the importer wraps canonical validation. Recorded
        # as a detection but named distinctly so an unwrapped internal error is
        # visible rather than silently counted as a clean refusal.
        detected_by = "importer"
        detail = "UNWRAPPED IRError: %s" % str(exc)[:160]
    else:
        report = compare.compare(baseline.score, imported.score)
        if report["material_differences"]:
            detected_by = "comparison"
            first = report["material_differences"][0]
            detail = ("%d material difference(s); first: %s @%s %s.%s %r vs %r"
                      % (len(report["material_differences"]),
                         first["channel"] or "-", first["frame"],
                         first["kind"], first["field"], first["left"],
                         first["right"]))

    expected = spec["detector"]
    ok = detected_by is not None and (
        expected == "either" or detected_by == expected
        or (expected == "importer"
            and detected_by in ("reader-grammar", "validator")))
    result["detected_by"] = detected_by
    result["detail"] = detail
    result["status"] = "DISCRIMINATING" if ok else (
        "NOT DETECTED" if detected_by is None
        else "DETECTED BY THE WRONG LAYER (%s, expected %s)"
             % (detected_by, expected))
    if verbose:
        print("%-32s %s" % (name, result["status"]))
        print("%-32s why: %s" % ("", spec["why"]))
        if detail:
            print("%-32s %s" % ("", detail))
        print()
    return result


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json-out")
    ap.add_argument("--only")
    args = ap.parse_args()
    print("FamiStudio interchange negative controls [FORMAT-VERIFIED]")
    print("These prove the toolkit's own detectors work against the format as")
    print("the upstream reader defines it. They are NOT evidence about the")
    print("application, which could not be executed. See")
    print("docs/evidence/hmp4/WP_A_BLOCKED.json.")
    print("-" * 78)
    results = []
    for name in sorted(CONTROLS):
        if args.only and args.only != name:
            continue
        results.append(run_control(name, CONTROLS[name]))
    bad = [r for r in results if r["status"] != "DISCRIMINATING"]
    doc = {"classification": import_fstext.FORMAT_VERIFIED,
           "application_verified": False,
           "controls": results, "failing": len(bad)}
    if args.json_out:
        out = ROOT / args.json_out
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(doc, indent=2, sort_keys=True))
        print("wrote %s" % out.relative_to(ROOT).as_posix())
    print("%d control(s), %d not discriminating" % (len(results), len(bad)))
    for r in bad:
        print("  %s: %s" % (r["name"], r["status"]))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
