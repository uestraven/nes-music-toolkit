"""Musical time, channel alignment and metadata consistency.

HMP-5.5 WP F. The arithmetic is the easy part; the judgement is knowing which
disagreements matter.

TICKS, NOT FRAMES. Every figure here comes from the authored tick stream.
§F.1 forbids inferring musical ticks by reversing rounded NTSC frame values when
exact authored timing is available, and `nmt/analysis_model.py` preserves it for
exactly this reason. A bar length computed from frames would be out by a frame
here and there and every downstream bar number would drift.

THE CONVENTION, CONFIRMED RATHER THAN ASSUMED. `#TICKS_PER_BEAT` means ticks per
QUARTER NOTE however its name reads: `nmt/mml.py` computes a bar as
`beats_per_bar * (4 * ticks_per_beat) // beat_unit`. At 48 that is 192 for 4/4,
144 for 3/4, 144 for 6/8 and 96 for 2/4 -- the table §F.1 states. §F.1 also says
to confirm the convention before implementing, so it is checked against the
parser in the regression suite rather than trusted.

WHAT §F.2 WARNS AGAINST. A loop marker on one channel establishes the loop for
the composition; the canonical semantics already share it. Requiring a redundant
`$` on every channel would report every correct composition in the repertoire,
so an absent marker is reported as INHERITED and only CONFLICTING markers are a
finding.

WHAT §F.3 CANNOT DO. `#NOTE` carries prose. Prose is not a rule -- §A.2 is
explicit -- so this module reads structured directives, compares them with the
music, and REPORTS THE LIMITATION where a comment contains something it cannot
interpret. It never guesses a requirement out of a sentence.
"""
from . import findings as F


# NTSC frames per second, for the frame-grid arithmetic below.
NTSC_FPS = 60.0988

# A flat BPM tolerance for the declared-against-realised tempo comparison is
# WRONG, and was measured to be: at 96 BPM a candidate sketch realises 94.89,
# a drift of 1.11, and a flat one-BPM tolerance reported it. The frame grid can
# cause exactly that much.
#
# #FRAME_GRID rounds the beat onto a whole number of NTSC frames, so the
# realised tempo can differ from the declared one by up to HALF A FRAME per
# beat -- and half a frame is worth more BPM at a fast tempo than at a slow
# one. The tolerance is therefore derived from the mechanism, per composition,
# rather than picked. Tuning a flat threshold until the repertoire passed would
# have been the thing section K.2 forbids.
TEMPO_TOLERANCE_FLOOR_BPM = 0.05

# Retained for callers and tests that want the comparison without a score.
TEMPO_TOLERANCE_BPM = 1.0


def frame_grid_tolerance(declared_bpm, ticks_per_quarter=48):
    """How far the frame grid alone can move a declared tempo.

    A beat at `declared_bpm` lasts `NTSC_FPS * 60 / bpm` frames. #FRAME_GRID
    rounds that to an integer, so the realised tempo is
    `NTSC_FPS * 60 / round(frames)` and the error is bounded by what half a
    frame is worth at that tempo.
    """
    if not declared_bpm or declared_bpm <= 0:
        return TEMPO_TOLERANCE_BPM
    frames_per_beat = NTSC_FPS * 60.0 / declared_bpm
    if frames_per_beat <= 1:
        return TEMPO_TOLERANCE_BPM
    low = NTSC_FPS * 60.0 / (frames_per_beat + 0.5)
    high = NTSC_FPS * 60.0 / max(0.5, frames_per_beat - 0.5)
    return max(TEMPO_TOLERANCE_FLOOR_BPM,
               max(abs(high - declared_bpm), abs(declared_bpm - low)))


# ------------------------------------------------------------- F.1 meter
def meter_findings(analysis):
    """Bar length, and whether the music fills whole bars."""
    out = []
    num, den = analysis.meter
    expected = num * (4 * analysis.ticks_per_quarter) // den
    out.append(F.Finding(
        "TIMING-BAR-LENGTH-001", F.PASS,
        "a bar of %s at %d ticks to the quarter is %d ticks"
        % (analysis.time_signature, analysis.ticks_per_quarter, expected),
        category="metadata",
        evidence=["computed as numerator x 4 x ticks-per-quarter / "
                  "denominator, which is the parser's own formula"]))

    # A PER-CHANNEL "ends mid-bar" ADVISORY WAS WRITTEN HERE AND REMOVED.
    # It fired on three or four channels of every composition in the
    # repertoire, because a final note shorter than the bar it sits in is
    # ordinary music: Period II's melody ends on beat 4, Period III's on beat
    # 3. The observation was true, useless, and the kind of noise that teaches
    # a composer to stop reading the report. What it was reaching for -- do the
    # channels agree about the composition's length -- is measured properly in
    # `alignment_findings`, in BARS, where a voice resting through the final
    # bars is not mistaken for a truncated part.
    return out


def phrase_findings(analysis):
    """Pattern invocations whose length is not a whole number of bars."""
    out = []
    bar = analysis.bar_ticks
    for channel in analysis.used_channels:
        chan = analysis.channels[channel]
        seen = set()
        for inv in chan.invocations:
            span = inv.end_tick - inv.start_tick
            if span <= 0 or inv.pattern in seen:
                continue
            seen.add(inv.pattern)
            if span % bar == 0:
                continue
            out.append(F.Finding(
                "TIMING-PHRASE-LENGTH-001", F.ADVISORY,
                "pattern %s spans %d ticks, which is %.2f bars"
                % (inv.pattern, span, span / bar),
                category="metadata", channel=channel, confidence="high",
                bar=analysis.bar_of(inv.start_tick),
                evidence=[
                    "pattern %s runs from tick %d to %d" % (inv.pattern,
                                                            inv.start_tick,
                                                            inv.end_tick),
                    "a bar is %d ticks" % bar,
                    "a phrase that is not a whole number of bars shifts "
                    "everything after it off the barline, which is sometimes "
                    "the intention",
                ],
                observed="%.2f bars" % (span / bar)))
    return out


# ------------------------------------------------- F.2 channel alignment
def alignment_findings(analysis):
    """Do the channels agree about how long the composition is, and where it
    loops (§F.2)?"""
    out = []
    bar = analysis.bar_ticks
    lengths = {}
    for channel in analysis.used_channels:
        chan = analysis.channels[channel]
        if not chan.voices:
            continue
        lengths[channel] = max(m.end_tick for m in chan.voices)

    if lengths:
        # Compared in BARS, not ticks. A voice that rests through the final bar
        # legitimately stops earlier, and the composition is still the same
        # length; the engine pads a short channel to the loop period.
        in_bars = {c: -(-v // bar) for c, v in lengths.items()}
        longest = max(in_bars.values())
        short = {c: v for c, v in in_bars.items() if v != longest}
        if short:
            severity = F.ADVISORY
            detail = ["%s covers %d bar(s)" % (c, v)
                      for c, v in sorted(in_bars.items())]
            out.append(F.Finding(
                "TIMING-CHANNEL-LENGTH-001", severity,
                "the channels cover different numbers of bars: %s"
                % ", ".join("%s %d" % (c, v) for c, v in sorted(short.items())
                            ) + " against %d" % longest,
                category="metadata", confidence="high",
                evidence=detail + [
                    "a voice that rests through the final bars stops earlier "
                    "and the composition is unchanged, so this is reported "
                    "for inspection",
                    "the engine pads a short channel to the loop period, so "
                    "playback stays synchronised either way",
                ],
                observed="%s" % ", ".join("%s=%d" % (c, v)
                                          for c, v in sorted(in_bars.items()))))
        else:
            out.append(F.Finding(
                "TIMING-CHANNEL-LENGTH-001", F.PASS,
                "every active channel covers %d bar(s)" % longest,
                category="metadata",
                evidence=["measured from each channel's last sounding note"]))

    # Loop markers. An ABSENT marker is inherited, not a defect (§F.2).
    marks = analysis.loop_marks
    declared = {c: t for c, t in marks.items() if t is not None}
    if not declared:
        out.append(F.Finding(
            "TIMING-LOOP-MARKER-001", F.ADVISORY,
            "no channel declares a loop point",
            category="metadata", confidence="high",
            evidence=["the composition plays once and stops",
                      "if it should loop, one `$` on any channel establishes "
                      "the point for all of them"]))
    elif len(set(declared.values())) > 1:
        out.append(F.Finding(
            "TIMING-LOOP-MARKER-001", F.ERROR,
            "channels declare different loop points: %s"
            % ", ".join("%s at tick %d" % (c, t)
                        for c, t in sorted(declared.items())),
            category="metadata", confidence="high",
            evidence=[
                "a composition has one loop point, and these disagree",
                "the compiler resolves the conflict silently, so the music "
                "would loop from somewhere no channel asked for",
            ],
            observed="; ".join("%s=%d" % (c, t)
                               for c, t in sorted(declared.items())),
            expected="one loop point",
            remedy="remove the markers that are not wanted"))
    else:
        tick = next(iter(declared.values()))
        inherited = sorted(c for c in marks if marks[c] is None)
        evidence = ["%s declares the loop at tick %d, bar %d"
                    % (", ".join(sorted(declared)), tick,
                       analysis.bar_of(tick))]
        if inherited:
            evidence.append(
                "%s inherit it, which the canonical semantics already share -- "
                "a redundant marker on every channel is not required"
                % ", ".join(inherited))
        out.append(F.Finding(
            "TIMING-LOOP-MARKER-001", F.PASS,
            "the loop point is bar %d, declared once and inherited by the rest"
            % analysis.bar_of(tick) if inherited else
            "the loop point is bar %d" % analysis.bar_of(tick),
            category="metadata", evidence=evidence))
    return out


def silent_channel_findings(analysis, declared_roles=None):
    """An unused channel is excluded from findings, not reported as empty."""
    out = []
    roles = declared_roles or {}
    for channel in ("pulse1", "pulse2", "triangle", "noise"):
        chan = analysis.channels.get(channel)
        used = chan is not None and bool(chan.voices)
        role = roles.get(channel)
        if used:
            continue
        if role in (None, "unused"):
            out.append(F.Finding(
                "TIMING-CHANNEL-UNUSED-001", F.NOT_APPLICABLE,
                "%s is not used by this composition" % channel,
                category="metadata", channel=channel,
                evidence=["an unused channel is excluded from applicable "
                          "totals; it is not an empty part"]))
        else:
            out.append(F.Finding(
                "TIMING-CHANNEL-UNUSED-001", F.INTENT_VIOLATION,
                "%s is declared as %r and carries no notes" % (channel, role),
                category="metadata", channel=channel, confidence="high",
                observed="no notes", expected="a %s part" % role,
                evidence=["the specification assigns %s the %s role"
                          % (channel, role),
                          "and the composition writes nothing on it"],
                remedy="write the part, or declare the channel unused"))
    return out


# --------------------------------------------------- F.3 metadata vs music
def metadata_findings(analysis, *, intent=None):
    """Declared metadata against what the music does (§F.3)."""
    out, limitations = [], []
    declared = analysis.directives

    # #TEMPO. Compared against the DECLARED value, because `tempo_bpm` on the
    # score is the realised tempo after #FRAME_GRID quantisation.
    if analysis.declared_tempo is not None \
            and analysis.realised_tempo is not None:
        drift = abs(analysis.realised_tempo - analysis.declared_tempo)
        tolerance = frame_grid_tolerance(analysis.declared_tempo,
                                         analysis.ticks_per_quarter)
        if drift > tolerance:
            out.append(F.Finding(
                "METADATA-TEMPO-001", F.WARNING,
                "#TEMPO declares %g BPM and the realised tempo is %.2f"
                % (analysis.declared_tempo, analysis.realised_tempo),
                category="metadata", confidence="high",
                observed="%.2f BPM" % analysis.realised_tempo,
                expected="%g BPM" % analysis.declared_tempo,
                evidence=[
                    "a drift of %.2f BPM" % drift,
                    "#FRAME_GRID can move the realised tempo by up to %.2f "
                    "BPM at %g BPM, which is what half a frame per beat is "
                    "worth there; this drift is larger than that"
                    % (tolerance, analysis.declared_tempo),
                ]))
        else:
            out.append(F.Finding(
                "METADATA-TEMPO-001", F.PASS,
                "#TEMPO %g BPM is realised as %.2f, within the %.2f BPM the "
                "frame grid can account for at this tempo"
                % (analysis.declared_tempo, analysis.realised_tempo,
                   tolerance),
                category="metadata",
                evidence=["the difference is frame quantisation, which is the "
                          "frame grid working as designed"]))

    if intent is not None:
        out.extend(_intent_metadata(analysis, intent))

    # Prose. Read, never interpreted.
    if analysis.notes:
        limitations.append(
            "This composition carries %d #NOTE comment(s). They are context "
            "for human review and are NOT interpreted as musical requirements: "
            "section A.2 forbids silently converting ambiguous prose into "
            "mandatory rules. Any intention stated only in prose is therefore "
            "unverified by this analysis."
            % len(analysis.notes))
    return out, limitations


def _intent_metadata(analysis, intent):
    """Declared specification against the composition's own directives."""
    out = []
    if intent.declared("asset_id") and analysis.asset_id:
        matches = intent.asset_id.lower() == analysis.asset_id.lower()
        out.append(F.Finding(
            "METADATA-ASSET-001", F.PASS if matches else F.ERROR,
            "the specification and the composition %s on asset id"
            % ("agree" if matches else "disagree"),
            category="metadata", confidence="high",
            observed=analysis.asset_id, expected=intent.asset_id,
            evidence=["specification: %s; composition: %s"
                      % (intent.asset_id, analysis.asset_id)]
            if not matches else ["both declare %s" % analysis.asset_id],
            remedy=None if matches else "one of the two files is the wrong one"))

    meter = intent.meter
    if meter is not None:
        want = "%d/%d" % meter
        matches = want == analysis.time_signature
        out.append(F.Finding(
            "METADATA-METER-001", F.PASS if matches else F.INTENT_VIOLATION,
            "the specification declares %s and the composition %s"
            % (want, analysis.time_signature),
            category="metadata", confidence="high",
            observed=analysis.time_signature, expected=want,
            evidence=["a bar is %d ticks in %s and %d in %s"
                      % (meter[0] * (4 * analysis.ticks_per_quarter) // meter[1],
                         want, analysis.bar_ticks, analysis.time_signature)]
            if not matches else ["both declare %s" % want]))

    if intent.tempo is not None and analysis.declared_tempo is not None:
        matches = abs(intent.tempo - analysis.declared_tempo) <= \
            TEMPO_TOLERANCE_BPM
        out.append(F.Finding(
            "METADATA-TEMPO-002", F.PASS if matches else F.INTENT_VIOLATION,
            "the specification declares %g BPM and the composition %g"
            % (intent.tempo, analysis.declared_tempo),
            category="metadata", confidence="high",
            observed="%g" % analysis.declared_tempo,
            expected="%g" % intent.tempo,
            evidence=["#TEMPO is %g" % analysis.declared_tempo]))

    if intent.tonic:
        want = "%s %s" % (intent.tonic, intent.mode or "")
        declared_key = (analysis.key or "").strip()
        matches = declared_key.lower().startswith(intent.tonic.lower())
        out.append(F.Finding(
            "METADATA-KEY-001", F.PASS if matches else F.INTENT_VIOLATION,
            "the specification declares %s and the composition declares %r"
            % (want.strip(), declared_key or "no key"),
            category="metadata", confidence="high" if declared_key else "low",
            observed=declared_key or None, expected=want.strip(),
            evidence=["#KEY is %r" % declared_key] if declared_key else
            ["the composition declares no #KEY, so the specification's key "
             "cannot be confirmed from metadata alone"]))

    # Form: the declared introduction and loop against the music's own.
    form = intent.form
    intro = form.get("intro_bars")
    if intro is not None:
        loop_tick = analysis.loop_tick
        if loop_tick is None:
            out.append(F.Finding(
                "METADATA-FORM-001", F.INTENT_VIOLATION,
                "an introduction of %d bar(s) is declared and the composition "
                "has no loop point" % intro,
                category="metadata", confidence="high",
                observed="no loop point", expected="a loop after bar %d" % intro,
                evidence=["an introduction is the music before the loop point, "
                          "and without one there is nothing for it to precede"],
                remedy="add `$` after the introduction, or remove intro_bars"))
        else:
            actual = loop_tick // analysis.bar_ticks
            matches = actual == intro
            out.append(F.Finding(
                "METADATA-FORM-001",
                F.PASS if matches else F.INTENT_VIOLATION,
                "the declared introduction is %d bar(s) and the loop point is "
                "after bar %d" % (intro, actual),
                category="metadata", confidence="high",
                bar=actual + 1,
                observed="%d bar(s)" % actual, expected="%d bar(s)" % intro,
                evidence=["the loop marker sits at tick %d, which is %d whole "
                          "bar(s) in" % (loop_tick, actual)],
                remedy=None if matches else
                "move the loop marker, or correct intro_bars"))

    loop_bars = form.get("loop_bars")
    if loop_bars is not None and analysis.loop_tick is not None:
        actual = (analysis.loop_boundary_tick - analysis.loop_tick) \
            // analysis.bar_ticks
        matches = actual == loop_bars
        out.append(F.Finding(
            "METADATA-FORM-002", F.PASS if matches else F.INTENT_VIOLATION,
            "the declared loop is %d bar(s) and the music loops over %d"
            % (loop_bars, actual),
            category="metadata", confidence="high",
            observed="%d bar(s)" % actual, expected="%d bar(s)" % loop_bars,
            evidence=["the loop runs from tick %d to the final barline at %d"
                      % (analysis.loop_tick, analysis.loop_boundary_tick)],
            remedy=None if matches else
            "correct loop_bars, or adjust the composition's length"))

    for section in intent.sections:
        name = section.get("name")
        lo, hi = section.get("from_bar"), section.get("to_bar")
        if lo is None or hi is None:
            continue
        if hi > analysis.bars:
            out.append(F.Finding(
                "METADATA-SECTION-001", F.INTENT_VIOLATION,
                "section %r is declared to bar %d and the composition has %d"
                % (name, hi, analysis.bars),
                category="metadata", section=name, confidence="high",
                bar=min(hi, analysis.bars),
                observed="%d bars" % analysis.bars,
                expected="at least %d bars" % hi,
                evidence=["the composition's final barline is bar %d"
                          % analysis.bars],
                remedy="correct the section bounds"))
    return out


def analyse(analysis, *, intent=None):
    """All of WP F. Returns (findings, limitations)."""
    found = []
    found.extend(meter_findings(analysis))
    found.extend(phrase_findings(analysis))
    found.extend(alignment_findings(analysis))
    found.extend(silent_channel_findings(
        analysis, (intent.channel_roles if intent is not None else None)))
    more, limitations = metadata_findings(analysis, intent=intent)
    found.extend(more)
    return found, limitations
