#!/usr/bin/env python3
"""Minimal NES machine model: MMC3 mapper, PPU register/memory behaviour,
controllers and PRG NVRAM, driven by the 6502 core in cpu.py.

Modelled faithfully enough for M0 verification:
  * MMC3 PRG banking in both modes, CHR banking in both modes, the ignored low
    bit of the 2 KiB CHR registers, mapper-controlled nametable mirroring, and
    the $A001 PRG-RAM enable / write-protect bits.
  * PPU registers $2000-$2007 with the two-write $2005/$2006 latch, the one-byte
    read buffer on $2007 reads below $3F00, palette mirroring, OAM and OAM DMA
    (513 or 514 CPU cycles depending on alignment).
  * NTSC frame timing: 29780 or 29781 CPU cycles per frame, vblank raised at
    scanline 241 and cleared at scanline 261, NMI asserted on the vblank edge
    when enabled.
  * Standard controller shift registers on $4016/$4017.

NOT modelled, and therefore explicitly outside what any result from this tool can
claim (see docs/milestones/M0A_REPORT.md):
  * Pixel rendering, sprite evaluation and the 8-sprites-per-scanline limit.
    Tests read the nametables and OAM directly instead.
  * DMC DMA cycle stealing, and the APU in general beyond capturing writes.
  * MMC3 scanline IRQ counting (mapper IRQs are disabled for all of M0; a write
    that would enable them is recorded so a test can assert it never happens).
  * Analogue and CRT behaviour of any kind.
"""
import pathlib

from . import cpu as cpu_mod

# Button masks as the ROM sees them after assembling the serial stream: the
# handler rotates each bit in from the left, so the first bit out of the
# controller (A) ends up in bit 7. The hardware shift register itself holds the
# same set in the opposite order, which _to_hardware_order converts to.
BUTTON_A = 0x80
BUTTON_B = 0x40
BUTTON_SELECT = 0x20
BUTTON_START = 0x10
BUTTON_UP = 0x08
BUTTON_DOWN = 0x04
BUTTON_LEFT = 0x02
BUTTON_RIGHT = 0x01


def _to_hardware_order(mask: int) -> int:
    out = 0
    for i in range(8):
        if mask & (1 << i):
            out |= 1 << (7 - i)
    return out


# DMC timer periods in CPU cycles, NTSC (NESdev APU DMC, verified 2026-12-05).
# One sample byte covers eight output-unit clocks, so a DMA fetch happens about
# once every 8 * period CPU cycles.
DMC_PERIODS_NTSC = (428, 380, 340, 320, 286, 254, 226, 214,
                    190, 160, 142, 128, 106, 84, 72, 54)

# A DMC fetch halts the CPU for 3 or 4 cycles (NESdev DMA, verified 2026-12-05);
# a failed halt on a write cycle can add up to 3 more. The model charges the
# pessimistic 4, and 2 extra when a fetch lands inside an OAM DMA.
DMC_FETCH_CYCLES = 4
DMC_DURING_OAM_EXTRA = 2

CYCLES_PER_FRAME_EVEN = 29781
CYCLES_PER_FRAME_ODD = 29780
VBLANK_START_CYCLE = 27394      # scanline 241, dot 1
VBLANK_END_CYCLE = 29670        # scanline 261, dot 1


class Cartridge:
    def __init__(self, rom_path):
        data = pathlib.Path(rom_path).read_bytes()
        if data[0:4] != b"NES\x1a":
            raise ValueError("not an iNES/NES 2.0 image")
        self.header = data[:16]
        prg_banks_16k = data[4] | ((data[9] & 0x0F) << 8)
        chr_banks_8k = data[5] | ((data[9] & 0xF0) << 4)
        self.prg = data[16:16 + prg_banks_16k * 16384]
        self.chr = data[16 + len(self.prg):
                        16 + len(self.prg) + chr_banks_8k * 8192]
        mapper = (data[6] >> 4) | (data[7] & 0xF0) | ((data[8] & 0x0F) << 8)
        if mapper != 4:
            raise ValueError(f"only mapper 4 is modelled, image declares {mapper}")
        self.prg_bank_count = len(self.prg) // 8192
        self.chr_unit_count = len(self.chr) // 1024
        nvram_shift = data[10] >> 4
        self.nvram_bytes = 0 if nvram_shift == 0 else 64 << nvram_shift


class MMC3:
    def __init__(self, cart, power_on=0xFF):
        self.cart = cart
        # Power-on state is deliberately configurable and NOT zero by default:
        # the hardware contract forbids assuming any particular value, so the
        # test suite boots the ROM from several different power-on states.
        self.bank_select = power_on
        self.regs = [power_on] * 8
        self.mirroring = power_on
        self.ram_protect = power_on & 0x80
        self.irq_latch = 0
        self.irq_counter = 0
        self.irq_enabled = False
        self.irq_enable_writes = 0
        self.prg_ram = bytearray(cart.nvram_bytes or 8192)

    # ------------------------------------------------------------- registers
    def write(self, addr, value):
        region = addr & 0xE001
        if region == 0x8000:
            self.bank_select = value
        elif region == 0x8001:
            self.regs[self.bank_select & 0x07] = value
        elif region == 0xA000:
            self.mirroring = value & 0x01
        elif region == 0xA001:
            self.ram_protect = value
        elif region == 0xC000:
            self.irq_latch = value
        elif region == 0xC001:
            self.irq_counter = 0
        elif region == 0xE000:
            self.irq_enabled = False
        elif region == 0xE001:
            self.irq_enabled = True
            self.irq_enable_writes += 1

    # ---------------------------------------------------------- PRG mapping
    def prg_bank_for(self, addr):
        last = self.cart.prg_bank_count - 1
        second_last = self.cart.prg_bank_count - 2
        inverted = bool(self.bank_select & 0x40)
        window = (addr - 0x8000) >> 13
        if window == 0:
            bank = second_last if inverted else self.regs[6]
        elif window == 1:
            bank = self.regs[7]
        elif window == 2:
            bank = self.regs[6] if inverted else second_last
        else:
            bank = last
        return bank & (self.cart.prg_bank_count - 1)

    def prg_read(self, addr):
        bank = self.prg_bank_for(addr)
        return self.cart.prg[bank * 8192 + (addr & 0x1FFF)]

    # ---------------------------------------------------------- CHR mapping
    def chr_unit_for(self, addr):
        slot = (addr >> 10) & 0x07
        inverted = bool(self.bank_select & 0x80)
        if inverted:
            slot ^= 0x04
        if slot == 0:
            unit = (self.regs[0] & 0xFE)
        elif slot == 1:
            unit = (self.regs[0] & 0xFE) | 1
        elif slot == 2:
            unit = (self.regs[1] & 0xFE)
        elif slot == 3:
            unit = (self.regs[1] & 0xFE) | 1
        else:
            unit = self.regs[slot - 2]
        return unit & (self.cart.chr_unit_count - 1)

    def chr_read(self, addr):
        unit = self.chr_unit_for(addr)
        return self.cart.chr[unit * 1024 + (addr & 0x03FF)]

    # ------------------------------------------------------------- PRG NVRAM
    @property
    def ram_enabled(self):
        return bool(self.ram_protect & 0x80)

    @property
    def ram_writable(self):
        return self.ram_enabled and not (self.ram_protect & 0x40)

    def ram_read(self, addr):
        if not self.ram_enabled:
            return 0xFF        # open bus; real boards float here
        return self.prg_ram[addr & 0x1FFF]

    def ram_write(self, addr, value):
        if self.ram_writable:
            self.prg_ram[addr & 0x1FFF] = value


class PPU:
    def __init__(self, mapper):
        self.mapper = mapper
        self.vram = bytearray(2048)        # two internal nametables
        self.palette = bytearray(32)
        self.oam = bytearray(256)
        self.oam_addr = 0
        self.ctrl = 0
        self.mask = 0
        self.status = 0
        self.latch = 0                      # $2005/$2006 write toggle
        self.vaddr = 0
        self.taddr = 0
        self.fine_x = 0
        self.read_buffer = 0
        self.scroll_writes = []
        self.mask_writes = []

    # ----------------------------------------------------------- addressing
    def _nametable_index(self, addr):
        # MMC3 $A000: 0 = vertical mirroring ($2000 aliases $2800),
        #             1 = horizontal mirroring ($2000 aliases $2400)
        if self.mapper.mirroring & 0x01:
            return (addr >> 11) & 0x01
        return (addr >> 10) & 0x01

    def vram_read(self, addr):
        addr &= 0x3FFF
        if addr < 0x2000:
            return self.mapper.chr_read(addr)
        if addr < 0x3F00:
            a = addr & 0x2FFF
            return self.vram[self._nametable_index(a) * 1024 + (a & 0x03FF)]
        return self.palette[self._palette_index(addr)]

    def vram_write(self, addr, value):
        addr &= 0x3FFF
        if addr < 0x2000:
            return                          # CHR ROM: writes are discarded
        if addr < 0x3F00:
            a = addr & 0x2FFF
            self.vram[self._nametable_index(a) * 1024 + (a & 0x03FF)] = value
            return
        self.palette[self._palette_index(addr)] = value & 0x3F

    @staticmethod
    def _palette_index(addr):
        idx = addr & 0x1F
        if idx in (0x10, 0x14, 0x18, 0x1C):
            idx -= 0x10
        return idx

    # ------------------------------------------------------------- registers
    def read_register(self, index):
        if index == 2:
            value = self.status
            self.status &= ~0x80
            self.latch = 0
            return value
        if index == 4:
            return self.oam[self.oam_addr]
        if index == 7:
            addr = self.vaddr & 0x3FFF
            if addr >= 0x3F00:
                value = self.palette[self._palette_index(addr)]
                self.read_buffer = self.vram_read(addr & 0x2FFF)
            else:
                value = self.read_buffer
                self.read_buffer = self.vram_read(addr)
            self._advance()
            return value
        return 0

    def write_register(self, index, value):
        if index == 0:
            self.ctrl = value
        elif index == 1:
            self.mask = value
            self.mask_writes.append(value)
        elif index == 3:
            self.oam_addr = value
        elif index == 4:
            self.oam[self.oam_addr] = value
            self.oam_addr = (self.oam_addr + 1) & 0xFF
        elif index == 5:
            self.scroll_writes.append(value)
            self.latch ^= 1
        elif index == 6:
            if self.latch == 0:
                self.taddr = (self.taddr & 0x00FF) | ((value & 0x3F) << 8)
                self.latch = 1
            else:
                self.taddr = (self.taddr & 0xFF00) | value
                self.vaddr = self.taddr
                self.latch = 0
        elif index == 7:
            self.vram_write(self.vaddr, value)
            self._advance()

    def _advance(self):
        step = 32 if self.ctrl & 0x04 else 1
        self.vaddr = (self.vaddr + step) & 0x7FFF


class NES:
    """The bus, the frame clock and the run loop."""

    def __init__(self, rom_path, ram_seed=0x5B, mapper_power_on=0xFF,
                 nvram=None, model_dmc_dma=False):
        self.cart = Cartridge(rom_path)
        self.mapper = MMC3(self.cart, power_on=mapper_power_on)
        if nvram is not None:
            self.mapper.prg_ram = bytearray(nvram)
        self.ppu = PPU(self.mapper)
        self.ram = bytearray(2048)
        # Power-on RAM is explicitly garbage, not zero: reset.s must clear it,
        # and the pattern is seeded so tests can boot from different garbage.
        for i in range(2048):
            self.ram[i] = (i * 73 + ram_seed) & 0xFF
        self.cpu = cpu_mod.CPU(self)
        self.apu_writes = []
        self.apu_regs = bytearray(0x18)
        self.pad = [0, 0]
        self.pad_shift = [0, 0]
        self.strobe = 0
        self.frame = 0
        self.frame_cycle = 0
        self.vblank_done = False
        self.vblank_cleared = False
        # Accesses the hardware contract forbids the runtime from depending on.
        self.violations = []
        self.prg_ram_writes = []
        # DMC DMA cycle stealing. Off unless model_dmc_dma is set, so the
        # figures in FRAME_TIMING.md can be reported with and without it.
        self.model_dmc_dma = model_dmc_dma
        self.dmc_stolen_cycles = 0
        self.dmc_fetches = 0
        self._dmc_next_fetch = None
        self.nmi_cycle_samples = []          # whole handler, entry to rti
        self.nmi_critical_samples = []       # entry to the last PPU access
        # $2007 writes performed inside the NMI handler, per frame. This is the
        # quantity Q_BUDGET_BYTES in src/engine.inc bounds, so a test can
        # enforce the documented budget instead of trusting it.
        self.nmi_vram_write_samples = []
        self._nmi_vram_writes = 0
        # $2007 reads taken while the DMC is enabled. NESdev records that a DMC
        # DMA collision causes three extra reads of $2007 on the 2A03, which
        # would silently corrupt a CHR or nametable readback, so the ROM must
        # never do it. Recorded here so a test can assert the list is empty.
        self.ppudata_reads_with_dmc = []
        self.last_ppu_access_cycle = -1
        self._nmi_entry_cycle = None
        self._nmi_target_sp = None
        self.open_bus = 0

    # --------------------------------------------------------------- the bus
    def cpu_read(self, addr):
        if addr < 0x2000:
            return self.ram[addr & 0x07FF]
        if addr < 0x4000:
            reg = addr & 0x07
            if reg == 7 and (self.apu_regs[0x15] & 0x10):
                self.ppudata_reads_with_dmc.append((self.cpu.cycles, addr))
            return self.ppu.read_register(reg)
        if addr < 0x4018:
            if addr == 0x4015:
                return 0x00
            if addr in (0x4016, 0x4017):
                port = addr - 0x4016
                value = self.pad_shift[port] & 0x01
                self.pad_shift[port] = (self.pad_shift[port] >> 1) | 0x80
                return value | 0x40      # open-bus bits 6-7 as on hardware
            self.violations.append(("read_cpu_test_register", addr,
                                    self.cpu.cycles))
            return self.open_bus
        if addr < 0x6000:
            self.violations.append(("read_expansion_region", addr,
                                    self.cpu.cycles))
            return self.open_bus         # $4020-$5FFF: no cartridge decoding
        if addr < 0x8000:
            return self.mapper.ram_read(addr)
        return self.mapper.prg_read(addr)

    def cpu_write(self, addr, value):
        if addr < 0x2000:
            self.ram[addr & 0x07FF] = value
            return
        if addr < 0x4000:
            reg = addr & 0x07
            self.ppu.write_register(reg, value)
            self.last_ppu_access_cycle = self.cpu.cycles
            if reg == 7 and self._nmi_entry_cycle is not None:
                self._nmi_vram_writes += 1
            return
        if addr == 0x4014:
            self._oam_dma(value)
            return
        if addr == 0x4016:
            if self.strobe and not (value & 0x01):
                pass
            if value & 0x01:
                self.pad_shift[0] = self.pad[0]
                self.pad_shift[1] = self.pad[1]
            self.strobe = value & 0x01
            return
        if addr < 0x4018:
            self.apu_regs[addr - 0x4000] = value
            self.apu_writes.append((self.cpu.cycles, addr, value))
            return
        if addr < 0x4020:
            self.violations.append(("write_cpu_test_register", addr,
                                    self.cpu.cycles))
            return
        if addr < 0x6000:
            self.violations.append(("write_expansion_region", addr,
                                    self.cpu.cycles))
            return
        if addr < 0x8000:
            self.prg_ram_writes.append((self.cpu.cycles, addr, value,
                                        self.mapper.ram_writable))
            self.mapper.ram_write(addr, value)
            return
        self.mapper.write(addr, value)

    def _oam_dma(self, page):
        base = (page & 0xFF) << 8
        for i in range(256):
            self.ppu.oam[(self.ppu.oam_addr + i) & 0xFF] = self.cpu_read(base + i)
        # 513 cycles, plus one more if the DMA starts on an odd CPU cycle.
        self.cpu.cycles += 514 if (self.cpu.cycles & 1) else 513
        if self.model_dmc_dma:
            # DMC wins the bus, so a fetch due during the transfer pauses OAM
            # DMA and costs it an extra realignment cycle.
            self._service_dmc_dma(in_oam_dma=True)
        self.last_ppu_access_cycle = self.cpu.cycles

    # ------------------------------------------------------------- run loop
    def reset(self):
        self.cpu.reset()

    def _frame_length(self):
        return CYCLES_PER_FRAME_EVEN if (self.frame & 1) == 0 \
            else CYCLES_PER_FRAME_ODD

    def step_instruction(self):
        before = self.cpu.cycles
        used = self.cpu.step()
        if self.model_dmc_dma:
            used += self._service_dmc_dma(in_oam_dma=False)
        self.frame_cycle += used
        self._service_timing()
        self._sample_nmi(before)
        return used

    def _dmc_active(self):
        """True when $4015 bit 4 is set and a sample length was programmed."""
        return bool(self.apu_regs[0x15] & 0x10) and self.apu_regs[0x13] != 0

    def _dmc_period(self):
        return DMC_PERIODS_NTSC[self.apu_regs[0x10] & 0x0F] * 8

    def _service_dmc_dma(self, in_oam_dma):
        """Charge DMC DMA cycle theft that is due by now. Returns cycles added.

        This is an approximation, and the approximations are stated rather than
        hidden: the fetch interval is derived from the rate index rather than
        tracked through the DMC output unit; every fetch is charged the
        pessimistic 4 cycles; the extra reads that a collision causes on
        $2007/$4016/$4017 are not reproduced. It is enough to show the budget
        effect and to drive the fault-injection test, not to be cycle-exact.
        """
        if not self._dmc_active():
            self._dmc_next_fetch = None
            return 0
        if self._dmc_next_fetch is None:
            self._dmc_next_fetch = self.cpu.cycles + self._dmc_period()
            return 0
        added = 0
        while self.cpu.cycles >= self._dmc_next_fetch:
            cost = DMC_FETCH_CYCLES + (DMC_DURING_OAM_EXTRA if in_oam_dma else 0)
            self.cpu.cycles += cost
            added += cost
            self.dmc_stolen_cycles += cost
            self.dmc_fetches += 1
            self._dmc_next_fetch += self._dmc_period()
        return added

    def _sample_nmi(self, before):
        # The NMI handler's duration is measured by watching the stack pointer.
        # Interrupt entry pushes three bytes, so the handler runs with the stack
        # pointer at least three below where it started, and only the closing rti
        # restores it. This costs the emulated machine nothing and does not
        # perturb the ROM in any way.
        if self.cpu.last_was_nmi:
            self._nmi_entry_cycle = before
            self._nmi_target_sp = (self.cpu.sp + 3) & 0xFF
            self._nmi_vram_writes = 0
        elif self._nmi_entry_cycle is not None \
                and self.cpu.sp == self._nmi_target_sp:
            self.nmi_cycle_samples.append(self.cpu.cycles - self._nmi_entry_cycle)
            # The vblank-critical part of the handler is everything up to its
            # last PPU access. Work after that point (counters, controller
            # polling, the audio tick) runs during the visible frame, which is
            # harmless for graphics -- it only consumes frame time.
            if self.last_ppu_access_cycle >= self._nmi_entry_cycle:
                self.nmi_critical_samples.append(
                    self.last_ppu_access_cycle - self._nmi_entry_cycle)
            self.nmi_vram_write_samples.append(self._nmi_vram_writes)
            self._nmi_entry_cycle = None

    def _service_timing(self):
        if not self.vblank_done and self.frame_cycle >= VBLANK_START_CYCLE:
            self.vblank_done = True
            self.ppu.status |= 0x80
            if self.ppu.ctrl & 0x80:
                self.cpu.nmi_pending = True
        if not self.vblank_cleared and self.frame_cycle >= VBLANK_END_CYCLE:
            self.vblank_cleared = True
            self.ppu.status &= ~0x80
        if self.frame_cycle >= self._frame_length():
            self.frame_cycle -= self._frame_length()
            self.frame += 1
            self.vblank_done = False
            self.vblank_cleared = False

    def run_frames(self, count, instruction_limit=40_000_000):
        target = self.frame + count
        executed = 0
        while self.frame < target:
            self.step_instruction()
            executed += 1
            if executed > instruction_limit:
                raise RuntimeError("instruction limit exceeded; ROM is probably "
                                   "stuck in a loop")
        return executed

    def run_cycles(self, count):
        target = self.cpu.cycles + count
        while self.cpu.cycles < target:
            self.step_instruction()

    # ------------------------------------------------------------- input API
    def set_buttons(self, port, mask):
        """mask uses the BUTTON_* constants, i.e. the same bit assignment the
        ROM's pad1/pad2 variables use."""
        self.pad[port] = _to_hardware_order(mask & 0xFF)

    def press(self, mask, frames=2, release_frames=2):
        """Hold `mask` for `frames` frames, then release for `release_frames`."""
        self.set_buttons(0, mask)
        self.run_frames(frames)
        self.set_buttons(0, 0)
        if release_frames:
            self.run_frames(release_frames)
