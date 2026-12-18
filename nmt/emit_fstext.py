#!/usr/bin/env python3
"""NMT-IR -> FamiStudio Text format (the `.txt` FamiStudio imports and exports).

This is the interoperability path for HMP-0 §9. It is a TEXT format that
FamiStudio documents as an interchange format and whose reader and writer are
both in the open-source tree, which is the reason it is preferred over the
binary `.fms` project format: §9 forbids committing to maintain an
undocumented proprietary parser without demonstrating necessity, and nothing
here demonstrates it.

Field semantics were read from `FamiStudio/Source/IO/FamistudioTextFile.cs`
(both the writer and the reader) at revision
5695ff65d22acbc40f862c5142a643e5ccb8c9bc on 2026-12-16. The reader is the
authority for anything the writer leaves ambiguous, because the reader is what
will consume this output.

VERIFICATION STATUS: **generated, not round-trip verified.** Running the
FamiStudio binary was not possible in the HMP-0 environment (the sandbox
refused to execute the downloaded release), so no file produced here has been
opened by FamiStudio. The structure follows the reader's own parsing rules
field for field, which is evidence about the format and NOT evidence that
FamiStudio accepts the file. HMP-4 must open a generated file in FamiStudio
and compare before this path is relied on.

KNOWN LOSSY CONVERSION, and it is a timing-GRID loss rather than a timing loss:
NMT-IR places every event on an exact NTSC frame. FamiStudio's editor grid is
built from a `NoteLength` in frames plus a `Groove`, and an arbitrary BPM does
not divide into a whole number of frames per row -- 120 BPM gives 7.51 frames
per sixteenth. FamiStudio solves that with an uneven groove chosen by an
iterative optimiser. This exporter does not reproduce that optimiser; it
exports `NoteLength=1`, so every note lands on the frame it was authored on and
is heard exactly as composed, while FamiStudio's displayed note-length and BPM
read as a one-frame grid. A round trip preserves WHAT IS HEARD and discards
THE EDITOR'S GRID. §9 asks for an explicit supported subset where lossless
round-trip is impractical; this is that subset's one named exclusion.
"""
from . import ir

CHANNEL_TYPE = {
    "pulse1": "Square1",
    "pulse2": "Square2",
    "triangle": "Triangle",
    "noise": "Noise",
    "dpcm": "DPCM",
}

ENVELOPE_TYPE = {
    "volume": "Volume",
    "arpeggio": "Arpeggio",
    "pitch": "Pitch",
    "duty": "DutyCycle",
}

NOTE_NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")

PATTERN_FRAMES = 256       # the writer's own maximum pattern length


def friendly_name(midi):
    """FamiStudio's note names. Its C0 is MIDI 12, which is the same offset the
    engine's note table implies (index 1 = C1 = MIDI 24), so the two agree."""
    if midi < 12:
        raise ir.IRError("MIDI note %d is below FamiStudio's C0" % midi)
    return "%s%d" % (NOTE_NAMES[(midi - 12) % 12], (midi - 12) // 12)


def _attr(name, value):
    """One attribute, with quotes in the value escaped as the reader expects.

    A value containing `"` is written `""`, matching the writer's
    `GenerateAttribute`.
    """
    return ' %s="%s"' % (name, str(value).replace('"', '""'))


def _attr_if(name, value):
    """An attribute, OMITTED ENTIRELY when its value is empty.

    THE READER CANNOT PARSE AN EMPTY VALUE. Its `AttributeRegex` is

        ([^"=\\s]+)\\s*=\\s*"((?:""|[^"])+)"

    and the value group requires at least one character; on `Copyright=""` the
    `""` alternative consumes both quotes and no closing quote remains, so the
    attribute does not match. `SplitLine` then finds residue after substituting
    the attributes it did match, returns null, and the WHOLE LINE is discarded.
    For the `Project` line that is fatal: `LooksLikeFamiStudioText` tests
    exactly `SplitLine(lines[0]) == "Project"`, so a file with an empty
    attribute on line 1 **is not recognised as FamiStudio Text at all**.

    Upstream has `GenerateAttributeIfNonEmpty` for precisely this reason. This
    exporter emitted `Copyright=""` unconditionally, which means every file it
    has ever produced would have been rejected by the application. Found at
    HMP-4 by reading the reader's grammar; the application itself still has not
    been run (`docs/evidence/hmp4/WP_A_BLOCKED.json`).
    """
    return _attr(name, value) if str(value) else ""


def emit(score):
    """Export a score as FamiStudio Text.

    The format has no equivalent of a phrase reference -- a FamiStudio pattern
    is placed on a timeline, not called -- so the score is FLATTENED first,
    through `ir.Score.flat_score()`, which is the one implementation of that
    derivation. HMP-1 section 5 asks that pattern structure survive
    COMPILATION; it cannot survive a format that has nowhere to put it, and
    dropping it here is visible rather than silent because the flattening is a
    named step.
    """
    score = score.validate().flat_score()
    frames = max(1, score.length_frames)
    pattern_count = max(1, (frames + PATTERN_FRAMES - 1) // PATTERN_FRAMES)

    out = []
    add = out.append

    add('Project%s%s%s%s%s' % (
        _attr("Version", "4.5.5"),
        _attr("TempoMode", "FamiStudio"),
        _attr("Name", score.title or "Untitled"),
        _attr_if("Author", score.author or ""),
        _attr_if("Copyright", "")))

    for inst in score.instruments:
        add('\tInstrument%s' % _attr("Name", inst.name))
        for field in ("volume", "arpeggio", "pitch", "duty"):
            env = getattr(inst, field)
            if not env:
                continue
            line = '\t\tEnvelope%s%s' % (
                _attr("Type", ENVELOPE_TYPE[field]),
                _attr("Length", len(env.values)))
            if env.loop is not None:
                line += _attr("Loop", env.loop)
            if env.release is not None:
                line += _attr("Release", env.release)
            if field == "pitch" and inst.pitch_relative:
                line += _attr("Relative", "True")
            line += _attr("Values", ",".join(str(v) for v in env.values))
            add(line)

    loop_pattern = 0
    if score.loop_frame is not None:
        loop_pattern = score.loop_frame // PATTERN_FRAMES

    add('\tSong%s%s%s%s%s%s%s%s' % (
        _attr("Name", score.title or "Song"),
        _attr("Length", pattern_count),
        _attr("LoopPoint", loop_pattern),
        _attr("PatternLength", PATTERN_FRAMES),
        _attr("BeatLength", max(1, int(round(ir.NTSC_FRAME_HZ * 60.0
                                             / score.tempo_bpm)))),
        _attr("NoteLength", 1),
        _attr("Groove", "1"),
        _attr("GroovePaddingMode", "Middle")))

    flat = score.flatten()
    for chan in ir.CHANNELS:
        events = flat.get(chan)
        if not events:
            continue
        add('\t\tChannel%s' % _attr("Type", CHANNEL_TYPE[chan]))
        # One pattern per 256-frame block, named after its index so a
        # PatternInstance line can reference it unambiguously.
        per_pattern = {}
        for ev in events:
            per_pattern.setdefault(ev.frame // PATTERN_FRAMES, []).append(ev)
        # CHANNEL-WIDE running state, deliberately outside the pattern loop.
        # Both of these cross pattern boundaries in the music: a volume set in
        # one pattern is still in force in the next, and so is an instrument
        # selection. Resetting them per pattern lost the volume that a slide
        # starts from -- bench7_expression sets volume 8 at frame 240 and
        # slides at frame 288, which are in different 256-frame patterns, and
        # the slide exported as 15 -> 15, a slide with nothing to slide.
        # This is the same mistake as HMP-4 defect 6, where rest gaps were
        # measured within one pattern.
        current_instrument = None
        current_volume = 15          # full volume: what a channel with no
                                     # volume track plays at
        for p in sorted(per_pattern):
            add('\t\t\tPattern%s' % _attr("Name", "p%02d" % p))
            pending = {}
            for ev in per_pattern[p]:
                t = ev.frame % PATTERN_FRAMES
                if ev.kind == "instrument":
                    current_instrument = ev.instrument
                    continue
                if ev.kind == "volume":
                    pending.setdefault(t, {})["Volume"] = ev.value
                    current_volume = ev.value
                    continue
                if ev.kind == "duty":
                    pending.setdefault(t, {})["DutyCycle"] = ev.value
                    continue
                if ev.kind == "vibrato":
                    slot = pending.setdefault(t, {})
                    slot["VibratoDepth"] = ev.depth
                    slot["VibratoSpeed"] = ev.speed
                    continue
                if ev.kind == "note":
                    slot = pending.setdefault(t, {})
                    if chan == "noise":
                        # FamiStudio drives the noise channel from the same
                        # note names; its period register takes the low four
                        # bits of the note, so an NMT noise pitch 0..15 maps
                        # onto an octave of names starting at C1.
                        slot["Value"] = friendly_name(24 + (ev.note & 0x0F))
                    else:
                        slot["Value"] = friendly_name(ev.note)
                    slot["Duration"] = ev.duration
                    if ev.release_at is not None:
                        # The reader accepts `Release="N"` on a musical note:
                        # `if (note.IsMusical && parameters.TryGetValue(
                        # "Release", ...)) note.Release = int.Parse(...)`.
                        # It was not being written at all, so every note
                        # release was silently dropped on export -- and "note
                        # releases" is a feature HMP-4 section 6 requires to be
                        # qualified.
                        slot["Release"] = ev.release_at
                    if ev.instrument or current_instrument:
                        slot["Instrument"] = ev.instrument or current_instrument
                    continue
                if ev.kind == "slide":
                    pending.setdefault(t, {})["SlideTarget"] = \
                        friendly_name(ev.note)
                    continue
                if ev.kind == "rest":
                    pending.setdefault(t, {})["Value"] = "Stop"
                    continue
                if ev.kind == "volume_slide":
                    # FamiStudio's two attributes are START and TARGET, not
                    # target twice: Channel.ComputeVolumeSlideNoteParams does
                    # `volumeDelta = note.Volume - note.VolumeSlideTarget`.
                    # Writing ev.value into both gave a delta of zero, so every
                    # exported volume slide was a slide that did not slide --
                    # silently, which is what §7 forbids.
                    #
                    # The start is the channel volume currently in force, which
                    # the canonical representation carries as preceding
                    # `volume` events rather than on the slide itself.
                    slot = pending.setdefault(t, {})
                    slot["Volume"] = current_volume
                    slot["VolumeSlideTarget"] = ev.value
                    current_volume = ev.value
                    continue
                if ev.kind in ("tempo", "loop", "release", "arpeggio"):
                    # Tempo and loop are song-level; release and channel
                    # arpeggio have no direct Note attribute in this format
                    # and are deliberately dropped rather than approximated.
                    continue
            for t in sorted(pending):
                line = '\t\t\t\tNote%s' % _attr("Time", t)
                for key in ("Value", "Duration", "Release", "Instrument",
                            "SlideTarget", "Volume", "VolumeSlideTarget",
                            "VibratoDepth", "VibratoSpeed", "DutyCycle"):
                    if key in pending[t]:
                        line += _attr(key, pending[t][key])
                add(line)
        for p in sorted(per_pattern):
            add('\t\t\tPatternInstance%s%s'
                % (_attr("Time", p), _attr("Pattern", "p%02d" % p)))

    return "\n".join(out) + "\n"
