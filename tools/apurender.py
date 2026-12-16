#!/usr/bin/env python3
"""Render a cycle-stamped 2A03 register-write stream to a WAV file.

WHAT THIS IS, PRECISELY, because HMP-0 §10 requires the distinction to be
visible rather than assumed:

  * The input is the APU register traffic that the ACTUAL PLAYBACK ENGINE
    produced while the ACTUAL MUSIC DATA played, captured cycle by cycle from
    the verification emulator running the real benchmark ROM. It is not a
    re-interpretation of the score by a host-side synthesiser. Change one byte
    of the music data or one instruction of the driver and this output changes.
  * The output is therefore an **approximate synthesised preview of native APU
    playback**: the register stream is authoritative, the waveform synthesis
    is a model. It is NOT emulator-rendered production audio and must never be
    described as one. A generic square-wave synthesiser fed from the score
    would be strictly weaker than this and §10 forbids treating that as proof
    of anything; this is one step better and still not the top of the ladder.

WHAT IS MODELLED
  * Pulse 1 and 2: the four duty sequences, the 11-bit timer, constant-volume
    output, the $4015 enable gate, and the "timer < 8 silences the channel"
    rule.
  * Triangle: the 32-step sequence, the 11-bit timer, the $4015 enable gate,
    and the linear-counter control bit in its hold configuration.
  * Noise: the 15-bit LFSR in both its modes, the NTSC period table, constant
    volume, and the $4015 enable gate.
  * The non-linear mixer, from the NESdev approximation.

WHAT IS NOT MODELLED, and therefore cannot be claimed
  * The hardware VOLUME ENVELOPE generator and the SWEEP units. Both engines
    under evaluation set constant volume and disable the sweep, so neither is
    exercised; a driver that used them would render wrongly here and the
    renderer would not say so.
  * The LENGTH COUNTER. Both engines set the halt bit on every channel they
    use, so counters never decrement. The $4015 enable bit IS honoured.
  * DPCM output. The channel's contribution to the mixer is taken as zero.
  * The frame sequencer, including the $4017 mode bit. Nothing modelled here
    depends on it -- but note that the FamiStudio engine with smooth vibrato
    DOES write $4017, so a future model that uses the frame sequencer must
    account for that.
  * Any analogue behaviour: the high-pass filters, the DAC's non-linearity
    beyond the mixer approximation, and the console's output stage.

References, all read 2026-12-16: https://www.nesdev.org/wiki/APU_Pulse,
https://www.nesdev.org/wiki/APU_Triangle, https://www.nesdev.org/wiki/APU_Noise,
https://www.nesdev.org/wiki/APU_Mixer.
"""
import argparse
import pathlib
import struct
import sys

CPU_HZ = 1789773.0

DUTY_SEQUENCES = (
    (0, 1, 0, 0, 0, 0, 0, 0),      # 12.5%
    (0, 1, 1, 0, 0, 0, 0, 0),      # 25%
    (0, 1, 1, 1, 1, 0, 0, 0),      # 50%
    (1, 0, 0, 1, 1, 1, 1, 1),      # 25% inverted
)

TRIANGLE_SEQUENCE = (
    15, 14, 13, 12, 11, 10, 9, 8, 7, 6, 5, 4, 3, 2, 1, 0,
    0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15,
)

# NTSC noise timer periods, in CPU cycles, indexed by the low four bits of
# $400E.
NOISE_PERIODS_NTSC = (4, 8, 16, 32, 64, 96, 128, 160,
                      202, 254, 380, 508, 762, 1016, 2034, 4068)


class Pulse:
    def __init__(self):
        self.timer = 0
        self.duty = 0
        self.volume = 0
        self.enabled = False
        self.phase = 0.0
        self.step = 0

    def write(self, reg, value):
        if reg == 0:
            self.duty = value >> 6
            # Bit 4 selects constant volume; both engines set it. When it is
            # clear the hardware runs its envelope generator, which is not
            # modelled, so the value is taken as a volume regardless and the
            # caller is told once.
            self.volume = value & 0x0F
        elif reg == 2:
            self.timer = (self.timer & 0x700) | value
        elif reg == 3:
            self.timer = (self.timer & 0x0FF) | ((value & 0x07) << 8)
            self.phase = 0.0            # a $4003 write resets the sequencer
            self.step = 0

    def sample(self, dt):
        if not self.enabled or self.timer < 8 or self.volume == 0:
            self._advance(dt)
            return 0
        self._advance(dt)
        return self.volume if DUTY_SEQUENCES[self.duty][self.step] else 0

    def _advance(self, dt):
        if self.timer < 8:
            return
        # The sequencer advances once every (timer + 1) APU cycles, and an APU
        # cycle is two CPU cycles.
        rate = CPU_HZ / (2.0 * (self.timer + 1))
        self.phase += rate * dt
        while self.phase >= 1.0:
            self.phase -= 1.0
            self.step = (self.step + 1) & 7


class Triangle:
    def __init__(self):
        self.timer = 0
        self.enabled = False
        self.control = False
        self.reload_value = 0
        self.phase = 0.0
        self.step = 0

    def write(self, reg, value):
        if reg == 0:
            self.control = bool(value & 0x80)
            self.reload_value = value & 0x7F
        elif reg == 2:
            self.timer = (self.timer & 0x700) | value
        elif reg == 3:
            self.timer = (self.timer & 0x0FF) | ((value & 0x07) << 8)

    def sample(self, dt):
        # The linear counter silences the channel when its reload value is
        # zero, which is how both engines stop the triangle: they write $4008
        # = 0. A non-zero reload with the control bit set holds for ever, which
        # is the configuration both engines use while a note sounds.
        silent = (not self.enabled) or self.reload_value == 0 or self.timer < 2
        if silent:
            return 0
        rate = CPU_HZ / (self.timer + 1)
        self.phase += rate * dt
        while self.phase >= 1.0:
            self.phase -= 1.0
            self.step = (self.step + 1) & 31
        return TRIANGLE_SEQUENCE[self.step]


class Noise:
    def __init__(self):
        self.period = NOISE_PERIODS_NTSC[0]
        self.mode = False
        self.volume = 0
        self.enabled = False
        self.shift = 1
        self.accum = 0.0

    def write(self, reg, value):
        if reg == 0:
            self.volume = value & 0x0F
        elif reg == 2:
            self.mode = bool(value & 0x80)
            self.period = NOISE_PERIODS_NTSC[value & 0x0F]

    def sample(self, dt):
        self.accum += CPU_HZ * dt
        steps = int(self.accum / self.period)
        if steps:
            self.accum -= steps * self.period
            # Stepping one at a time is what the hardware does and the LFSR is
            # not expressible in closed form, so the loop is bounded instead:
            # at period index 0 the timer is 4 CPU cycles, which is about ten
            # steps per 44.1 kHz sample.
            for _ in range(min(steps, 4096)):
                bit = 6 if self.mode else 1
                feedback = (self.shift ^ (self.shift >> bit)) & 1
                self.shift = (self.shift >> 1) | (feedback << 14)
        if not self.enabled or self.volume == 0:
            return 0
        return 0 if (self.shift & 1) else self.volume


def mix(p1, p2, triangle, noise, dmc=0):
    """The NESdev non-linear mixer approximation."""
    pulse_sum = p1 + p2
    pulse_out = 0.0 if pulse_sum == 0 else 95.88 / (8128.0 / pulse_sum + 100.0)
    tnd = triangle / 8227.0 + noise / 12241.0 + dmc / 22638.0
    tnd_out = 0.0 if tnd == 0 else 159.79 / (1.0 / tnd + 100.0)
    return pulse_out + tnd_out


class Renderer:
    def __init__(self, sample_rate=44100):
        self.sample_rate = sample_rate
        self.p1 = Pulse()
        self.p2 = Pulse()
        self.tri = Triangle()
        self.noise = Noise()
        self.warnings = set()

    def _apply(self, addr, value):
        if addr in (0x4000, 0x4001, 0x4002, 0x4003):
            if addr == 0x4000 and not (value & 0x10):
                self.warnings.add("pulse 1 used the hardware volume envelope, "
                                  "which is not modelled")
            self.p1.write(addr - 0x4000, value)
        elif addr in (0x4004, 0x4005, 0x4006, 0x4007):
            if addr == 0x4004 and not (value & 0x10):
                self.warnings.add("pulse 2 used the hardware volume envelope, "
                                  "which is not modelled")
            self.p2.write(addr - 0x4004, value)
        elif addr in (0x4008, 0x400A, 0x400B):
            self.tri.write({0x4008: 0, 0x400A: 2, 0x400B: 3}[addr], value)
        elif addr in (0x400C, 0x400E, 0x400F):
            if addr == 0x400C and not (value & 0x10):
                self.warnings.add("noise used the hardware volume envelope, "
                                  "which is not modelled")
            self.noise.write({0x400C: 0, 0x400E: 2, 0x400F: 3}[addr], value)
        elif addr == 0x4015:
            self.p1.enabled = bool(value & 0x01)
            self.p2.enabled = bool(value & 0x02)
            self.tri.enabled = bool(value & 0x04)
            self.noise.enabled = bool(value & 0x08)
            if value & 0x10:
                self.warnings.add("the DMC was enabled; its output is taken "
                                  "as zero")
        elif addr in (0x4001, 0x4005):
            if value & 0x80:
                self.warnings.add("a sweep unit was enabled, which is not "
                                  "modelled")

    def render(self, writes, total_cycles):
        """`writes` is an iterable of (cpu_cycle, address, value)."""
        dt = 1.0 / self.sample_rate
        cycles_per_sample = CPU_HZ * dt
        samples = int(total_cycles / cycles_per_sample)
        out = bytearray()
        writes = sorted(writes, key=lambda w: w[0])
        wi = 0
        n = len(writes)
        for s in range(samples):
            until = (s + 1) * cycles_per_sample
            while wi < n and writes[wi][0] <= until:
                self._apply(writes[wi][1], writes[wi][2])
                wi += 1
            value = mix(self.p1.sample(dt), self.p2.sample(dt),
                        self.tri.sample(dt), self.noise.sample(dt))
            # The mixer's range is 0.0 to about 1.0; centre it so the result is
            # not a DC-offset square. A real console's output stage high-passes
            # this and that filter is NOT modelled, so the offset is removed
            # arithmetically instead and said so here.
            pcm = int(max(-1.0, min(1.0, (value - 0.35) * 1.8)) * 32767)
            out += struct.pack("<h", pcm)
        return bytes(out)


def write_wav(path, pcm, sample_rate=44100):
    path = pathlib.Path(path)
    data_len = len(pcm)
    header = b"RIFF" + struct.pack("<I", 36 + data_len) + b"WAVE"
    header += b"fmt " + struct.pack("<IHHIIHH", 16, 1, 1, sample_rate,
                                    sample_rate * 2, 2, 16)
    header += b"data" + struct.pack("<I", data_len)
    path.write_bytes(header + pcm)


def main():
    ap = argparse.ArgumentParser(
        description="Render a benchmark ROM's native APU output to WAV.")
    ap.add_argument("rom")
    ap.add_argument("-o", "--out", required=True)
    ap.add_argument("--frames", type=int, default=600)
    ap.add_argument("--rate", type=int, default=44100)
    args = ap.parse_args()

    here = pathlib.Path(__file__).resolve().parent
    sys.path.insert(0, str(here))
    from nesemu import nes as nes_mod

    machine = nes_mod.NES(args.rom)
    machine.reset()
    start = machine.cpu.cycles
    machine.run_frames(args.frames)
    total = machine.cpu.cycles - start

    renderer = Renderer(sample_rate=args.rate)
    pcm = renderer.render([(c - start, a, v) for c, a, v in machine.apu_writes],
                          total)
    write_wav(args.out, pcm, sample_rate=args.rate)
    print("%s: %d frames, %d register writes, %.2f s of audio"
          % (args.out, args.frames, len(machine.apu_writes),
             len(pcm) / 2.0 / args.rate))
    for w in sorted(renderer.warnings):
        print("  note: %s" % w)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
