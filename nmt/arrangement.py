"""NES arrangement and perceptual balance.

HMP-5.5 WP I. How four channels share a piece of music, measured three ways:
from the score, from rendered audio, and against CPU evidence that already
exists.

WHAT THE SCORE CAN SAY (§I.1). Occupancy, density, simultaneous attacks, rest
distribution, register overlap, melody and accompaniment separation. These are
counts over the authored material and they are certain.

WHAT ONLY AUDIO CAN SAY (§I.2). Whether a channel is actually prominent. The
score cannot know: a triangle part written busily may be inaudible, and a sparse
pulse line with a loud envelope may dominate. So relative channel energy is
measured from the ISOLATED renders the HMP-5 infrastructure already produces --
reusing it rather than building a second audio path.

THE LIMITATION THAT MUST TRAVEL WITH THOSE NUMBERS. Isolated channel energy is
not the same as prominence in the mix: the NES mixer is non-linear, so summing
four isolated renders does not reproduce the mix, and masking between channels
cannot be read from them individually. Every audio figure here is therefore
labelled with what it is. And HMP-AUDIO-002 remains open -- a composition whose
noise channel rests on its first row renders silent through the audition
backend -- so any audio-derived report for an affected composition carries a
qualification warning rather than a measurement.

WHAT THIS MODULE WILL NOT DO (§I.3). It associates previously measured CPU peaks
with musical locations. It does NOT compute a CPU verdict from musical
complexity: the production verdict comes from `tools/cpu_budget.py` running the
real engine over the real data, and a structural estimate dressed up as a budget
figure would be the most dangerous number this project could produce.
"""
import dataclasses
import statistics

from . import findings as F

CHANNELS = ("pulse1", "pulse2", "triangle", "noise")

# A melody and an accompaniment that spend more than this proportion of their
# notes inside the same octave are competing for the same register. Reported,
# not condemned: close voicing is a choice.
REGISTER_OVERLAP_FRACTION = 0.6

# More simultaneous attacks than this on one frame is worth noting, because the
# loop seam and section boundaries are where the engine's per-frame cost peaks.
COINCIDENT_ATTACKS = 3


@dataclasses.dataclass
class ChannelMetrics:
    channel: str
    notes: int = 0
    bars_occupied: int = 0
    notes_per_bar: float = 0.0
    rest_fraction: float = 0.0
    median_duration_ticks: float = 0.0
    longest_duration_ticks: int = 0
    instrument_changes: int = 0
    instruments: tuple = ()

    def to_dict(self):
        return dataclasses.asdict(self)


def channel_metrics(analysis, channel):
    """§I.1 measurements for one channel."""
    chan = analysis.channels.get(channel)
    metrics = ChannelMetrics(channel=channel)
    if chan is None or not chan.voices:
        return metrics
    voices = chan.voices
    metrics.notes = len(voices)
    metrics.bars_occupied = len({n.bar for n in voices})
    metrics.notes_per_bar = round(len(voices) / max(1, analysis.bars), 2)
    durations = [n.duration_ticks for n in voices if n.duration_ticks]
    if durations:
        metrics.median_duration_ticks = statistics.median(durations)
        metrics.longest_duration_ticks = max(durations)
    sounding = sum(n.duration_ticks for n in voices)
    total = analysis.loop_boundary_tick or 1
    metrics.rest_fraction = round(max(0.0, 1.0 - sounding / total), 3)
    instruments = [m.instrument for m in chan.moments
                   if m.kind == "instrument" and m.instrument]
    metrics.instruments = tuple(dict.fromkeys(instruments))
    metrics.instrument_changes = max(0, len(instruments) - 1)
    return metrics


def density_over_time(analysis, per_bar=1):
    """Notes attacking in each bar, across all channels (§I.1)."""
    out = {}
    for channel in analysis.used_channels:
        chan = analysis.channels[channel]
        counts = {}
        for note in chan.voices:
            counts[note.bar] = counts.get(note.bar, 0) + 1
        out[channel] = [counts.get(bar, 0)
                        for bar in range(1, analysis.bars + 1)]
    return out


def coincident_attacks(analysis):
    """Ticks where several channels attack together (§I.1, and §I.3's hint)."""
    by_tick = {}
    for channel in analysis.used_channels:
        for note in analysis.channels[channel].voices:
            by_tick.setdefault(note.tick, set()).add(channel)
    heavy = {tick: sorted(chans) for tick, chans in by_tick.items()
             if len(chans) >= COINCIDENT_ATTACKS}
    return {
        "ticks": {str(t): c for t, c in sorted(heavy.items())},
        "count": len(heavy),
        "busiest": (max(((len(c), t) for t, c in by_tick.items()),
                        default=(0, None))),
    }


def register_overlap(analysis, melody, accompaniment):
    """How much two voices share a register (§I.1)."""
    a = analysis.channels.get(melody)
    b = analysis.channels.get(accompaniment)
    if a is None or b is None or not a.pitched or not b.pitched:
        return None
    a_low, a_high = min(n.midi for n in a.pitched), max(n.midi
                                                        for n in a.pitched)
    b_low, b_high = min(n.midi for n in b.pitched), max(n.midi
                                                        for n in b.pitched)
    overlap_low, overlap_high = max(a_low, b_low), min(a_high, b_high)
    if overlap_high < overlap_low:
        return {"melody": melody, "accompaniment": accompaniment,
                "overlap_semitones": 0, "shared_fraction": 0.0,
                "separated": True}
    inside = sum(1 for n in a.pitched if overlap_low <= n.midi <= overlap_high)
    return {"melody": melody, "accompaniment": accompaniment,
            "overlap_semitones": overlap_high - overlap_low + 1,
            "shared_fraction": round(inside / len(a.pitched), 3),
            "separated": inside / len(a.pitched) < REGISTER_OVERLAP_FRACTION}


def score_metrics(analysis, *, intent=None):
    """All of §I.1."""
    roles = (intent.channel_roles if intent is not None else {}) or {}
    melody = next((c for c, r in roles.items() if r == "melody"), "pulse1")
    out = {
        "bars": analysis.bars,
        "channels": {c: channel_metrics(analysis, c).to_dict()
                     for c in CHANNELS},
        "density_by_bar": density_over_time(analysis),
        "coincident_attacks": coincident_attacks(analysis),
        "register_overlap": [
            r for r in (register_overlap(analysis, melody, other)
                        for other in analysis.pitched_channels
                        if other != melody) if r],
        "triangle_activity": channel_metrics(analysis, "triangle").to_dict(),
        "noise_density": channel_metrics(analysis, "noise").to_dict(),
        "measurement_note": ("counts over the authored material. These are "
                            "certain; whether a channel is AUDIBLE is a "
                            "different question, answered from rendered audio "
                            "in audio_metrics()."),
    }
    return out


def score_findings(analysis, metrics, *, intent=None):
    """The few §I.1 observations worth raising as findings."""
    out = []
    heavy = metrics["coincident_attacks"]
    if heavy["count"]:
        busiest_count, busiest_tick = heavy["busiest"]
        out.append(F.Finding(
            "ARRANGEMENT-COINCIDENT-001", F.ADVISORY,
            "%d point(s) in the composition attack on %d or more channels at "
            "once" % (heavy["count"], COINCIDENT_ATTACKS),
            category="arrangement", confidence="high",
            bar=analysis.bar_of(busiest_tick) if busiest_tick is not None
            else None,
            evidence=[
                "the busiest moment attacks %d channels together, at bar %s"
                % (busiest_count,
                   analysis.bar_of(busiest_tick) if busiest_tick is not None
                   else "?"),
                "coincident attacks are where the engine's per-frame cost "
                "peaks, so these are the locations to compare against measured "
                "CPU evidence",
                "this is a structural observation and NOT a CPU verdict",
            ],
            observed="%d coincident points" % heavy["count"]))

    for overlap in metrics["register_overlap"]:
        if overlap["separated"]:
            continue
        out.append(F.Finding(
            "ARRANGEMENT-REGISTER-OVERLAP-001", F.ADVISORY,
            "%s and %s share a register for %.0f%% of the melody"
            % (overlap["melody"], overlap["accompaniment"],
               overlap["shared_fraction"] * 100),
            category="arrangement", confidence="medium",
            channel="%s+%s" % (overlap["melody"], overlap["accompaniment"]),
            evidence=[
                "their ranges overlap by %d semitones"
                % overlap["overlap_semitones"],
                "%.0f%% of the melody's notes fall inside the shared span"
                % (overlap["shared_fraction"] * 100),
                "close voicing is a choice; this is reported so it is a "
                "choice that was noticed",
            ],
            observed="%.0f%% shared" % (overlap["shared_fraction"] * 100)))
    return out


# ------------------------------------------------------ I.2 from the audio
def audio_metrics(source, *, channels=None, loops=1, rate=11025,
                  backend=None):
    """Relative channel energy from the isolated renders (§I.2).

    Reuses the qualified HMP-5 rendering path rather than building a second
    one. Returns a dict that always states what the numbers are and are not.
    """
    from . import audibility, playback, produce
    try:
        import sys
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent
        sys.path.insert(0, str(root / "tools"))
        import verify_audibility
    except Exception as exc:                      # pragma: no cover
        return {"unavailable": "the audibility tooling is not importable: %s"
                % exc}

    score = produce.load_score(source)
    wanted = [c for c in (channels or audibility.CHANNELS)
              if audibility.expect(score, c).intended_audible]
    if not wanted:
        return {"unavailable": "no channel in this composition is intended to "
                               "be audible"}
    backend = backend or playback.EmulatorBackend(rate=rate)
    energies, peaks = {}, {}
    for channel in wanted:
        mute = tuple(c for c in playback.CHANNELS if c != channel)
        render, _info = produce.render(source, loops=loops, mute=mute,
                                       rate=rate, backend=backend)
        levels = verify_audibility.frame_peaks(render.samples, render.rate,
                                               render.channels)
        peaks[channel] = round(max(levels) if levels else 0.0, 6)
        active = [v for v in levels if v > audibility.SILENCE_FLOOR]
        energies[channel] = round(
            sum(v * v for v in active) / len(levels), 8) if levels else 0.0

    total = sum(energies.values()) or 1.0
    silent = [c for c, p in peaks.items() if p <= audibility.SILENCE_FLOOR]
    out = {
        "isolated_peak": peaks,
        "isolated_mean_square_energy": energies,
        "relative_energy": {c: round(v / total, 4)
                            for c, v in energies.items()},
        "channels_silent_in_isolation": silent,
        "limitations": [
            "Isolated channel energy is NOT prominence in the mix. The NES "
            "mixer is non-linear, so these renders do not sum to the mix and "
            "masking between channels cannot be read from them individually.",
            "Relative energy compares channels with each other, not with any "
            "absolute loudness standard.",
            "Envelope activity within a note is not separated from note "
            "density here: a channel can score highly by sustaining or by "
            "attacking often, and these figures do not distinguish them.",
        ],
    }
    if silent:
        out["qualification_warning"] = (
            "One or more channels rendered silent in isolation: %s. Before "
            "treating this as an arrangement property, check "
            "docs/MAINTENANCE_DEFECTS.md -- HMP-AUDIO-002 is an OPEN defect in "
            "the audition backend under which a composition whose noise "
            "channel rests on its first row renders to digital zero on every "
            "channel while the cartridge plays it correctly. An affected "
            "composition's audio figures describe the backend, not the music."
            % ", ".join(silent))
    return out


# -------------------------------------------- I.3 against measured CPU
def correlate_cpu(analysis, cpu_report, *, intent=None):
    """Associate a measured CPU peak with what the music is doing there.

    `cpu_report` is a row from `tools/cpu_budget.py`. NO VERDICT IS COMPUTED:
    §I.3 forbids calculating a production CPU verdict from musical complexity,
    and this only explains a figure that was already measured.
    """
    if not cpu_report:
        return {"unavailable": "no measured CPU evidence was supplied"}
    measured = cpu_report.get("measured") or {}
    frame = measured.get("worst_frame")
    if frame is None:
        return {"unavailable": "the CPU report names no worst frame"}

    # Frames to ticks, through the realised tempo. Approximate BY NATURE: the
    # frame clock rounds, so a frame maps to a tick window and not a tick.
    fps = 60.0988
    tempo = analysis.realised_tempo or analysis.declared_tempo
    ticks_per_second = (tempo / 60.0) * analysis.ticks_per_quarter \
        if tempo else None
    if not ticks_per_second:
        return {"unavailable": "the composition declares no tempo, so a frame "
                               "cannot be placed in musical time"}
    tick = int(round(frame / fps * ticks_per_second))
    bar = analysis.bar_of(tick) if analysis.bar_ticks else None

    attacks = coincident_attacks(analysis)
    near = {t: c for t, c in attacks["ticks"].items()
            if abs(int(t) - tick) <= analysis.ticks_per_quarter}
    loop = analysis.loop_tick
    at_loop = loop is not None and abs(tick - loop) <= \
        analysis.ticks_per_quarter
    boundaries = []
    for section in (intent.sections if intent is not None else []):
        lo = section.get("from_bar")
        if lo and bar and abs(lo - bar) <= 1:
            boundaries.append(section.get("name"))

    return {
        "measured_worst_frame": frame,
        "measured_cycles": measured.get("max_including_effects")
        or measured.get("max"),
        "verdict_from_the_measurement": cpu_report.get("verdict"),
        "musical_location": {"approximate_tick": tick, "bar": bar},
        "coincident_attacks_nearby": near,
        "at_the_loop_seam": at_loop,
        "near_declared_section_boundaries": boundaries,
        "worst_frame_events": measured.get("worst_frame_events"),
        "note": (
            "This explains a figure that was already measured by "
            "tools/cpu_budget.py running the real engine over the real data. "
            "HMP-5.5 section I.3 forbids computing a production CPU verdict "
            "from musical complexity, and none is computed here. The tick is "
            "APPROXIMATE: the frame clock rounds, so a frame corresponds to a "
            "window of musical time rather than a point."),
    }


def analyse(analysis, *, intent=None, cpu_report=None):
    """WP I from the score, plus any supplied CPU correlation."""
    metrics = score_metrics(analysis, intent=intent)
    found = score_findings(analysis, metrics, intent=intent)
    report = {"score_metrics": metrics}
    if cpu_report is not None:
        report["cpu_correlation"] = correlate_cpu(analysis, cpu_report,
                                                  intent=intent)
    return found, report
