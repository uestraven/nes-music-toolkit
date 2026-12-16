#!/usr/bin/env python3
"""Shared measurement helpers for the HMP-0 playback-engine benchmarks.

Every figure this module produces is EMULATION-MEASURED under the purpose-built
verification emulator vendored in tools/nesemu (taken unmodified from the NES
JRPG Engine, where it is the M0-qualified verification model). That emulator
models the 6502 cycle-exactly and models MMC3, the PPU registers and NTSC frame
timing; it does NOT model the APU's analogue behaviour, pixel rendering, or
DMC DMA cycle stealing unless asked to. Nothing here may be reported as a
hardware measurement.
"""
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from nesemu import nes as nes_mod            # noqa: E402

SEG_RE = re.compile(r"^([A-Z0-9_]+)\s+([0-9A-F]{6})\s+([0-9A-F]{6})\s+"
                    r"([0-9A-F]{6})\s+([0-9A-F]{5})\s*$")
EXPORT_RE = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)\s+([0-9A-F]{6})\s+R?L?[AZ]")


def parse_map(path):
    """Return (segments, exports) from an ld65 map file.

    segments: name -> dict(start, end, size)
    exports:  name -> address
    """
    text = pathlib.Path(path).read_text()
    segments = {}
    in_segments = False
    for line in text.splitlines():
        if line.startswith("Segment list:"):
            in_segments = True
            continue
        if in_segments:
            if line.startswith("Exports list") or line.startswith("Imports list"):
                in_segments = False
                continue
            m = SEG_RE.match(line.rstrip())
            if m:
                segments[m.group(1)] = {
                    "start": int(m.group(2), 16),
                    "end": int(m.group(3), 16),
                    "size": int(m.group(4), 16),
                }
    exports = {}
    block = text.split("Exports list by name:")
    if len(block) > 1:
        tail = block[1].split("Exports list by value:")[0]
        for name, addr in EXPORT_RE.findall(tail):
            exports[name] = int(addr, 16)
    return segments, exports


class UpdateProfile:
    """Per-call cycle cost of one named routine, plus APU and stack evidence."""

    def __init__(self):
        self.samples = []          # cycles per call
        self.apu_writes = []       # (call_index, addr, value)
        self.min_sp = 0xFF
        self.calls = 0
        self.nmi_during_update = 0

    @property
    def count(self):
        return len(self.samples)

    @property
    def mean(self):
        return sum(self.samples) / len(self.samples) if self.samples else 0.0

    @property
    def worst(self):
        return max(self.samples) if self.samples else 0

    @property
    def best(self):
        return min(self.samples) if self.samples else 0

    def percentile(self, p):
        if not self.samples:
            return 0
        ordered = sorted(self.samples)
        idx = min(len(ordered) - 1, int(round((p / 100.0) * (len(ordered) - 1))))
        return ordered[idx]


def profile_rom(rom_path, update_addr, frames, init_addr=None,
                model_dmc_dma=False, ram_seed=0x5B, watch=None):
    """Run `rom_path` for `frames` frames and profile the update routine.

    Returns (UpdateProfile, NES). `watch` is an optional callable invoked as
    watch(machine) once per frame boundary, for scenario drivers that need to
    poke a variable (to start a sound effect, say).
    """
    machine = nes_mod.NES(str(rom_path), ram_seed=ram_seed,
                          model_dmc_dma=model_dmc_dma)
    machine.reset()
    prof = UpdateProfile()

    in_update = False
    entry_cycle = 0
    target_sp = 0
    nmi_at_entry = 0
    start_frame = machine.frame
    apu_mark = 0

    while machine.frame < start_frame + frames:
        if not in_update and machine.cpu.pc == update_addr:
            in_update = True
            entry_cycle = machine.cpu.cycles
            target_sp = (machine.cpu.sp + 2) & 0xFF
            nmi_at_entry = len(machine.nmi_cycle_samples)
            apu_mark = len(machine.apu_writes)
        machine.step_instruction()
        if machine.cpu.sp < prof.min_sp:
            prof.min_sp = machine.cpu.sp
        if in_update and machine.cpu.sp == target_sp:
            cost = machine.cpu.cycles - entry_cycle
            nmis = len(machine.nmi_cycle_samples) - nmi_at_entry
            if nmis:
                # An NMI inside the measured window would be charged to the
                # update. The harness is built so this cannot happen; if it
                # ever does, the sample is counted and excluded rather than
                # silently averaged in.
                prof.nmi_during_update += 1
            else:
                prof.samples.append(cost)
                for rec in machine.apu_writes[apu_mark:]:
                    prof.apu_writes.append((prof.calls, rec[1], rec[2]))
            prof.calls += 1
            in_update = False
        if watch is not None and machine.frame_cycle < 100:
            watch(machine)

    return prof, machine


def segment_bytes(segments, names):
    return sum(segments[n]["size"] for n in names if n in segments)
