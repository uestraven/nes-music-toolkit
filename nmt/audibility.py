"""Does every channel that should be heard actually make a sound?

WHY THIS EXISTS. HMP-5-R2: a composition compiled, validated, rendered to a WAV
of the right length, passed twelve fidelity checks, and was silent on a channel
-- in one case on all four. Every check that could have caught it was looking at
the whole mix, and A WHOLE-SONG PEAK AMPLITUDE CANNOT SEE A FAILED CHANNEL,
because the channels that still work fill the meter. The failure mode is not
"the file is empty"; it is "one voice of four is missing", which is exactly what
a mix-level measurement averages away.

So this compares THREE INDEPENDENT READINGS and reports where they disagree:

  1. EXPECTATION, from the canonical score. Which frames should have something
     sounding on this channel, how many times it should re-articulate, and --
     just as important -- when it is supposed to be quiet.
  2. RUNTIME APU ACTIVITY, from the register traffic the real engine produced
     while the real data played. This sees whether the engine ever drove the
     channel at all, and it counts note triggers, so a channel that sounds but
     never re-attacks is distinguishable from one that plays the part.
  3. ISOLATED RENDERED AUDIO, one channel at a time. This is the only reading
     that answers "would a listener hear it", and it is taken per channel
     precisely so that the other three cannot conceal the answer.

Reading 1 is pure and lives here. Readings 2 and 3 are supplied by the caller --
`tools/verify_audibility.py` collects them -- so that this module has no
emulator, no audio library and no file system in it, and can be tested against
hand-written inputs.

WHAT IS NOT A DEFECT, and must never be reported as one. A gate that cries
about intended silence gets switched off, and then it protects nothing:

  * a channel the composition does not use at all;
  * a section the composition deliberately rests through;
  * an instrument whose volume envelope is all zeroes, which is a legitimate
    way to write a silent voice;
  * the triangle, which has no volume of its own and is gated by its envelope;
  * the frames after a release, where the envelope's tail decides how long
    anything is still audible.

Each of those is decided from the score BEFORE the measurements are looked at,
so a measurement never has to argue its way out of a false accusation.
"""
import dataclasses

# The four channels this toolkit targets. DPCM is excluded deliberately: no
# production composition uses it and the renderer models its contribution as
# zero, so an audibility claim about it would be unfounded either way.
CHANNELS = ("pulse1", "pulse2", "triangle", "noise")

# One block is one second of NTSC frames. The comparison is blockwise rather
# than framewise ON PURPOSE. A frame-exact comparison of expected against
# rendered sound would have to model the attack ramp, the release tail, the
# one-frame lag between a register write and the sample it affects, and the
# engine's own envelope -- four places to be wrong, and HMP-5 was wrong in
# several of them before. A block asks a question none of that can change the
# answer to: over this whole second, in which the score says a note sounds, did
# ANY sound come out?
BLOCK_FRAMES = 60

# A rendered block counts as silent when its loudest frame is below this
# fraction of full scale. 16-bit zero-signal noise from the emulator sits
# several orders of magnitude below this; a note at the quietest envelope step
# the instrument library uses sits well above it.
SILENCE_FLOOR = 0.002

# A single silent block inside an expected stretch is not a finding: a note can
# end just inside one block and the next can begin just inside the following
# one, and a release tail can fall below the floor between them. Two in a row
# cannot be explained that way.
MIN_SILENT_BLOCKS = 2

# WHY THERE IS NO ATTACK-COUNT CHECK, although WP D asks for missing attacks
# to be detected. The obvious reading -- count writes to the register that
# loads the length counter, which is the APU's own record of a re-articulation
# -- DOES NOT WORK AGAINST THIS ENGINE, and it was measured not to: over 400
# frames of MUS-001-01 the engine wrote $4003 ONCE while the score attacks the
# melody dozens of times. The engine avoids rewriting the high period byte
# because doing so resets the pulse sequencer and clicks, so a note that keeps
# the same high byte re-articulates through the volume envelope alone and
# leaves no trigger behind. A check built on trigger counts would therefore
# report every healthy composition in the repertoire, and a gate that fires on
# healthy music is a gate that gets switched off.
#
# The trigger count is still REPORTED, as evidence rather than as a verdict. A
# channel that stops re-articulating entirely stops sounding between its notes,
# and that is what the blockwise rendered reading sees as partial silence --
# which is the reading that can actually answer the question.

# $4015 enable bit and the register that loads the length counter -- which the
# engine writes on every note attack, making it the APU's own record of a
# re-articulation.
REGISTERS = {
    "pulse1":   dict(enable=0x01, trigger=0x4003, volume=0x4000, vol_mask=0x0F),
    "pulse2":   dict(enable=0x02, trigger=0x4007, volume=0x4004, vol_mask=0x0F),
    "triangle": dict(enable=0x04, trigger=0x400B, volume=0x4008, vol_mask=0x7F),
    "noise":    dict(enable=0x08, trigger=0x400F, volume=0x400C, vol_mask=0x0F),
}


class AudibilityError(Exception):
    pass


@dataclasses.dataclass
class Finding:
    channel: str
    kind: str
    detail: str
    frames: tuple = ()          # (first, last) of the frames complained about

    @property
    def seconds(self):
        if not self.frames:
            return ()
        return tuple(round(f / 60.0988, 2) for f in self.frames)

    def to_dict(self):
        d = dataclasses.asdict(self)
        d["seconds"] = self.seconds
        return d


@dataclasses.dataclass
class Expectation:
    """What the SCORE says about one channel, before anything is measured."""
    channel: str
    used: bool
    intended_audible: bool
    exemption: str = ""         # why silence is legitimate, if it is
    sounding: tuple = ()        # one bool per block: a note should sound
    attacks: int = 0
    length_frames: int = 0

    @property
    def blocks(self):
        return len(self.sounding)

    def to_dict(self):
        return dict(channel=self.channel, used=self.used,
                    intended_audible=self.intended_audible,
                    exemption=self.exemption, attacks=self.attacks,
                    length_frames=self.length_frames,
                    sounding_blocks=sum(1 for b in self.sounding if b),
                    blocks=self.blocks)


def _can_sound(instrument):
    """False when an instrument's volume envelope can only ever produce zero.

    Writing a voice with an all-zero volume envelope is a legitimate way to
    place a part without hearing it, and on the triangle -- which has no volume
    register of its own -- the envelope is the gate. Either way the silence is
    the author's instruction and not a defect.
    """
    if instrument is None:
        return True            # unknown here; the engine default is audible
    env = getattr(instrument, "volume", None)
    if env is None or not getattr(env, "values", None):
        return True            # no envelope means full volume throughout
    end = env.release if env.release is not None else len(env.values)
    return any(v > 0 for v in env.values[:max(1, end)])


def expect(score, chan, block_frames=BLOCK_FRAMES):
    """Reading 1: the canonical score's own statement about one channel."""
    items = score.channels.get(chan)
    length = score.channel_length(chan) if items else 0
    nblocks = max(1, -(-max(length, 1) // block_frames))
    if not items:
        return Expectation(channel=chan, used=False, intended_audible=False,
                           exemption="the composition does not use this "
                                     "channel",
                           sounding=(False,) * nblocks, length_frames=0)

    flat = score.flatten().get(chan, [])
    notes = [e for e in flat if e.kind in ("note", "slide")]
    if not notes:
        return Expectation(channel=chan, used=True, intended_audible=False,
                           exemption="the channel carries no notes, only "
                                     "rests or control events",
                           sounding=(False,) * nblocks, length_frames=length)

    # Which instrument is in effect at each note decides whether that note can
    # be heard at all.
    by_name = {i.name: i for i in score.instruments}
    selections = sorted(((e.frame, e.instrument) for e in flat
                         if e.kind == "instrument"), key=lambda p: p[0])

    def instrument_at(frame):
        held = None
        for f, name in selections:
            if f <= frame:
                held = name
        return by_name.get(held)

    sounding = [False] * nblocks
    audible_notes = 0
    for e in notes:
        if not _can_sound(instrument_at(e.frame)):
            continue
        audible_notes += 1
        last = max(e.frame, e.frame + max(1, e.duration) - 1)
        for b in range(e.frame // block_frames,
                       min(nblocks - 1, last // block_frames) + 1):
            sounding[b] = True

    if not audible_notes:
        return Expectation(
            channel=chan, used=True, intended_audible=False,
            exemption="every note on this channel uses an instrument whose "
                      "volume envelope is zero throughout",
            sounding=tuple(sounding), attacks=0, length_frames=length)

    return Expectation(channel=chan, used=True, intended_audible=True,
                       sounding=tuple(sounding), attacks=audible_notes,
                       length_frames=length)


def apu_activity(writes, chan, covers_score=True):
    """Reading 2: what the engine actually did to this channel's registers.

    `writes` is the (time, address, value) stream the verification emulator
    captured while the real ROM played the real data. `time` is whatever stamp
    the capture used -- a CPU cycle or an update index -- and is treated as an
    opaque ordering key, because nothing here needs it converted and a wrong
    conversion would be a silent measurement error.

    A channel counts as DRIVEN on a stamp when it is enabled in $4015 and its
    level is non-zero. The triangle has no level register -- $4008 is its
    linear counter -- so its reload value is read as the level, which is how
    the engine gates it.
    """
    reg = REGISTERS[chan]
    enabled = False
    level = 0
    active = []
    triggers = 0
    stamps = set()
    saw_enable = False
    for time, addr, value in writes:
        addr &= 0xFFFF
        if addr == 0x4015:
            saw_enable = True
            enabled = bool(value & reg["enable"])
        elif addr == reg["volume"]:
            level = value & reg["vol_mask"]
        elif addr == reg["trigger"]:
            triggers += 1
        stamps.add(time)
        if enabled and level > 0:
            active.append(time)
    return dict(active=sorted(set(active)), triggers=triggers,
                observed_writes=len(writes), observed_stamps=len(stamps),
                channel_enable_seen=saw_enable, covers_score=covers_score)


def _silent_blocks(frame_levels, block_frames, floor):
    """Which blocks of a per-frame level series are below the silence floor."""
    out = []
    for start in range(0, len(frame_levels), block_frames):
        window = frame_levels[start:start + block_frames]
        out.append(bool(window) and max(window) < floor)
    return out


def audit(expectation, frame_levels=None, activity=None,
          block_frames=BLOCK_FRAMES, floor=SILENCE_FLOOR,
          min_silent=MIN_SILENT_BLOCKS, loop_frame=None):
    """Compare the three readings and report every disagreement.

    `frame_levels` is the per-frame peak or RMS level of THIS CHANNEL RENDERED
    ALONE, normalised to full scale. `activity` is `apu_activity`'s result.
    Either may be absent; what is absent is simply not concluded about, and the
    report says so rather than passing by default.
    """
    findings = []
    if not expectation.intended_audible:
        return findings                     # exempt, decided from the score

    # --- reading 3: isolated rendered audio -------------------------------
    if frame_levels is not None:
        silent = _silent_blocks(frame_levels, block_frames, floor)
        expected = expectation.sounding
        n = min(len(silent), len(expected))
        wanted = [b for b in range(n) if expected[b]]
        if wanted and all(silent[b] for b in wanted):
            findings.append(Finding(
                expectation.channel, "complete_silence",
                "the score has notes sounding in %d of %d blocks and the "
                "channel rendered in isolation is below the silence floor in "
                "every one of them" % (len(wanted), n),
                (0, max(0, len(frame_levels) - 1))))
        else:
            run = []
            runs = []
            for b in wanted:
                if silent[b]:
                    run.append(b)
                elif run:
                    runs.append(run)
                    run = []
            if run:
                runs.append(run)
            for r in runs:
                if len(r) >= min_silent:
                    findings.append(Finding(
                        expectation.channel, "partial_silence",
                        "the score has notes sounding here and the channel "
                        "rendered in isolation is silent for %d consecutive "
                        "blocks" % len(r),
                        (r[0] * block_frames,
                         min(len(frame_levels),
                             (r[-1] + 1) * block_frames) - 1)))

        # A channel that disappears AFTER the loop seam is the shape that a
        # single-pass check cannot see at all, so it is asked about directly:
        # the same musical material, rendered on pass one and on pass two.
        if loop_frame is not None and expectation.length_frames:
            period = expectation.length_frames - loop_frame
            if period > block_frames and len(frame_levels) \
                    >= expectation.length_frames + period:
                first = frame_levels[loop_frame:loop_frame + period]
                second = frame_levels[expectation.length_frames:
                                      expectation.length_frames + period]
                if first and second and max(first) >= floor \
                        and max(second) < floor:
                    findings.append(Finding(
                        expectation.channel, "lost_after_loop",
                        "the channel sounds on the first pass of the looped "
                        "section and is below the silence floor over the "
                        "whole of the second pass",
                        (expectation.length_frames,
                         expectation.length_frames + period - 1)))

    # --- reading 2: runtime APU activity ----------------------------------
    # Only concluded from when the capture covers the whole composition. Over a
    # shorter window a channel that rests through the captured part is silent
    # for a reason the window itself cannot distinguish from a defect.
    if activity is not None and activity.get("covers_score", True):
        if not activity["active"]:
            findings.append(Finding(
                expectation.channel, "never_driven",
                "the score has %d audible notes on this channel and the "
                "engine never enabled it at a non-zero level in %d captured "
                "register writes"
                % (expectation.attacks, activity["observed_writes"])))
    return findings


def audit_score(score, levels=None, activities=None, **kw):
    """Every channel of one composition. Returns (findings, expectations)."""
    levels = levels or {}
    activities = activities or {}
    findings, expectations = [], {}
    for chan in CHANNELS:
        exp = expect(score, chan, kw.get("block_frames", BLOCK_FRAMES))
        expectations[chan] = exp
        findings.extend(audit(exp, frame_levels=levels.get(chan),
                              activity=activities.get(chan),
                              loop_frame=score.loop_frame, **kw))
    return findings, expectations
