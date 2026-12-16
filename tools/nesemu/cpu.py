#!/usr/bin/env python3
"""A cycle-counting MOS 6502 interpreter covering the documented instruction set.

Scope and honesty about it:
  * All 151 officially documented opcodes are implemented. Undocumented opcodes
    raise, which is exactly what we want: the hardware contract for this project
    forbids them, so an accidental use fails the test suite loudly.
  * Cycle counts follow the published per-opcode table, including the extra cycle
    for a page-crossing indexed read and for a taken branch (plus one more when
    the branch crosses a page).
  * Decimal mode is not implemented (the 2A03 has no decimal ALU), and `sed`
    simply sets the flag. The ROM sets the documented state with `cld` and never
    relies on decimal arithmetic.
  * This is a verification tool, not a reference emulator. Results obtained with
    it are host-emulated evidence, which is weaker than real hardware. See
    docs/milestones/M0A_REPORT.md.
"""

# Addressing modes
IMP, ACC, IMM, ZP, ZPX, ZPY, ABS, ABX, ABY, IND, IZX, IZY, REL = range(13)

# opcode -> (mnemonic, mode, cycles, page_cross_penalty)
OPCODES = {}


def _op(code, name, mode, cycles, penalty=0):
    OPCODES[code] = (name, mode, cycles, penalty)


for code, mode, cyc, pen in (
    (0x69, IMM, 2, 0), (0x65, ZP, 3, 0), (0x75, ZPX, 4, 0), (0x6D, ABS, 4, 0),
    (0x7D, ABX, 4, 1), (0x79, ABY, 4, 1), (0x61, IZX, 6, 0), (0x71, IZY, 5, 1),
):
    _op(code, "ADC", mode, cyc, pen)
for code, mode, cyc, pen in (
    (0x29, IMM, 2, 0), (0x25, ZP, 3, 0), (0x35, ZPX, 4, 0), (0x2D, ABS, 4, 0),
    (0x3D, ABX, 4, 1), (0x39, ABY, 4, 1), (0x21, IZX, 6, 0), (0x31, IZY, 5, 1),
):
    _op(code, "AND", mode, cyc, pen)
for code, mode, cyc in ((0x0A, ACC, 2), (0x06, ZP, 5), (0x16, ZPX, 6),
                        (0x0E, ABS, 6), (0x1E, ABX, 7)):
    _op(code, "ASL", mode, cyc)
for code, name in ((0x90, "BCC"), (0xB0, "BCS"), (0xF0, "BEQ"), (0x30, "BMI"),
                   (0xD0, "BNE"), (0x10, "BPL"), (0x50, "BVC"), (0x70, "BVS")):
    _op(code, name, REL, 2)
_op(0x24, "BIT", ZP, 3)
_op(0x2C, "BIT", ABS, 4)
_op(0x00, "BRK", IMP, 7)
for code, name in ((0x18, "CLC"), (0xD8, "CLD"), (0x58, "CLI"), (0xB8, "CLV"),
                   (0x38, "SEC"), (0xF8, "SED"), (0x78, "SEI")):
    _op(code, name, IMP, 2)
for code, mode, cyc, pen in (
    (0xC9, IMM, 2, 0), (0xC5, ZP, 3, 0), (0xD5, ZPX, 4, 0), (0xCD, ABS, 4, 0),
    (0xDD, ABX, 4, 1), (0xD9, ABY, 4, 1), (0xC1, IZX, 6, 0), (0xD1, IZY, 5, 1),
):
    _op(code, "CMP", mode, cyc, pen)
for code, mode, cyc in ((0xE0, IMM, 2), (0xE4, ZP, 3), (0xEC, ABS, 4)):
    _op(code, "CPX", mode, cyc)
for code, mode, cyc in ((0xC0, IMM, 2), (0xC4, ZP, 3), (0xCC, ABS, 4)):
    _op(code, "CPY", mode, cyc)
for code, mode, cyc in ((0xC6, ZP, 5), (0xD6, ZPX, 6), (0xCE, ABS, 6),
                        (0xDE, ABX, 7)):
    _op(code, "DEC", mode, cyc)
_op(0xCA, "DEX", IMP, 2)
_op(0x88, "DEY", IMP, 2)
for code, mode, cyc, pen in (
    (0x49, IMM, 2, 0), (0x45, ZP, 3, 0), (0x55, ZPX, 4, 0), (0x4D, ABS, 4, 0),
    (0x5D, ABX, 4, 1), (0x59, ABY, 4, 1), (0x41, IZX, 6, 0), (0x51, IZY, 5, 1),
):
    _op(code, "EOR", mode, cyc, pen)
for code, mode, cyc in ((0xE6, ZP, 5), (0xF6, ZPX, 6), (0xEE, ABS, 6),
                        (0xFE, ABX, 7)):
    _op(code, "INC", mode, cyc)
_op(0xE8, "INX", IMP, 2)
_op(0xC8, "INY", IMP, 2)
_op(0x4C, "JMP", ABS, 3)
_op(0x6C, "JMP", IND, 5)
_op(0x20, "JSR", ABS, 6)
for code, mode, cyc, pen in (
    (0xA9, IMM, 2, 0), (0xA5, ZP, 3, 0), (0xB5, ZPX, 4, 0), (0xAD, ABS, 4, 0),
    (0xBD, ABX, 4, 1), (0xB9, ABY, 4, 1), (0xA1, IZX, 6, 0), (0xB1, IZY, 5, 1),
):
    _op(code, "LDA", mode, cyc, pen)
for code, mode, cyc, pen in ((0xA2, IMM, 2, 0), (0xA6, ZP, 3, 0),
                             (0xB6, ZPY, 4, 0), (0xAE, ABS, 4, 0),
                             (0xBE, ABY, 4, 1)):
    _op(code, "LDX", mode, cyc, pen)
for code, mode, cyc, pen in ((0xA0, IMM, 2, 0), (0xA4, ZP, 3, 0),
                             (0xB4, ZPX, 4, 0), (0xAC, ABS, 4, 0),
                             (0xBC, ABX, 4, 1)):
    _op(code, "LDY", mode, cyc, pen)
for code, mode, cyc in ((0x4A, ACC, 2), (0x46, ZP, 5), (0x56, ZPX, 6),
                        (0x4E, ABS, 6), (0x5E, ABX, 7)):
    _op(code, "LSR", mode, cyc)
_op(0xEA, "NOP", IMP, 2)
for code, mode, cyc, pen in (
    (0x09, IMM, 2, 0), (0x05, ZP, 3, 0), (0x15, ZPX, 4, 0), (0x0D, ABS, 4, 0),
    (0x1D, ABX, 4, 1), (0x19, ABY, 4, 1), (0x01, IZX, 6, 0), (0x11, IZY, 5, 1),
):
    _op(code, "ORA", mode, cyc, pen)
_op(0x48, "PHA", IMP, 3)
_op(0x08, "PHP", IMP, 3)
_op(0x68, "PLA", IMP, 4)
_op(0x28, "PLP", IMP, 4)
for code, mode, cyc in ((0x2A, ACC, 2), (0x26, ZP, 5), (0x36, ZPX, 6),
                        (0x2E, ABS, 6), (0x3E, ABX, 7)):
    _op(code, "ROL", mode, cyc)
for code, mode, cyc in ((0x6A, ACC, 2), (0x66, ZP, 5), (0x76, ZPX, 6),
                        (0x6E, ABS, 6), (0x7E, ABX, 7)):
    _op(code, "ROR", mode, cyc)
_op(0x40, "RTI", IMP, 6)
_op(0x60, "RTS", IMP, 6)
for code, mode, cyc, pen in (
    (0xE9, IMM, 2, 0), (0xE5, ZP, 3, 0), (0xF5, ZPX, 4, 0), (0xED, ABS, 4, 0),
    (0xFD, ABX, 4, 1), (0xF9, ABY, 4, 1), (0xE1, IZX, 6, 0), (0xF1, IZY, 5, 1),
):
    _op(code, "SBC", mode, cyc, pen)
for code, mode, cyc in ((0x85, ZP, 3), (0x95, ZPX, 4), (0x8D, ABS, 4),
                        (0x9D, ABX, 5), (0x99, ABY, 5), (0x81, IZX, 6),
                        (0x91, IZY, 6)):
    _op(code, "STA", mode, cyc)
for code, mode, cyc in ((0x86, ZP, 3), (0x96, ZPY, 4), (0x8E, ABS, 4)):
    _op(code, "STX", mode, cyc)
for code, mode, cyc in ((0x84, ZP, 3), (0x94, ZPX, 4), (0x8C, ABS, 4)):
    _op(code, "STY", mode, cyc)
for code, name in ((0xAA, "TAX"), (0xA8, "TAY"), (0xBA, "TSX"), (0x8A, "TXA"),
                   (0x9A, "TXS"), (0x98, "TYA")):
    _op(code, name, IMP, 2)

FLAG_C, FLAG_Z, FLAG_I, FLAG_D, FLAG_B, FLAG_U, FLAG_V, FLAG_N = (
    0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80)


class IllegalOpcode(Exception):
    pass


class CPU:
    def __init__(self, bus):
        self.bus = bus
        self.a = self.x = self.y = 0
        self.sp = 0xFD
        self.pc = 0
        self.p = FLAG_I | FLAG_U
        self.cycles = 0
        self.nmi_pending = False
        self.irq_line = False
        self.instructions = 0
        self.last_was_nmi = False

    # ------------------------------------------------------------------ flags
    def _set_zn(self, value):
        self.p = (self.p & ~(FLAG_Z | FLAG_N)) | (FLAG_Z if value == 0 else 0) \
            | (FLAG_N if value & 0x80 else 0)

    def _set_flag(self, mask, on):
        if on:
            self.p |= mask
        else:
            self.p &= ~mask

    # ------------------------------------------------------------- memory ops
    def _read(self, addr):
        return self.bus.cpu_read(addr & 0xFFFF)

    def _write(self, addr, value):
        self.bus.cpu_write(addr & 0xFFFF, value & 0xFF)

    def _read16(self, addr):
        return self._read(addr) | (self._read(addr + 1) << 8)

    def _push(self, value):
        self._write(0x0100 | self.sp, value)
        self.sp = (self.sp - 1) & 0xFF

    def _pull(self):
        self.sp = (self.sp + 1) & 0xFF
        return self._read(0x0100 | self.sp)

    # ------------------------------------------------------------------ reset
    def reset(self):
        self.pc = self._read16(0xFFFC)
        self.sp = 0xFD
        self.p = FLAG_I | FLAG_U
        self.cycles += 7

    def nmi(self):
        self._push((self.pc >> 8) & 0xFF)
        self._push(self.pc & 0xFF)
        self._push(self.p | FLAG_U)
        self.p |= FLAG_I
        self.pc = self._read16(0xFFFA)
        self.cycles += 7

    def irq(self):
        if self.p & FLAG_I:
            return False
        self._push((self.pc >> 8) & 0xFF)
        self._push(self.pc & 0xFF)
        self._push(self.p | FLAG_U)
        self.p |= FLAG_I
        self.pc = self._read16(0xFFFE)
        self.cycles += 7
        return True

    # ------------------------------------------------------- addressing modes
    def _operand(self, mode, penalty):
        """Return (address, extra_cycles). address is None for IMP/ACC."""
        if mode in (IMP, ACC):
            return None, 0
        if mode == IMM:
            addr = self.pc
            self.pc = (self.pc + 1) & 0xFFFF
            return addr, 0
        if mode == ZP:
            addr = self._read(self.pc)
            self.pc = (self.pc + 1) & 0xFFFF
            return addr, 0
        if mode == ZPX:
            addr = (self._read(self.pc) + self.x) & 0xFF
            self.pc = (self.pc + 1) & 0xFFFF
            return addr, 0
        if mode == ZPY:
            addr = (self._read(self.pc) + self.y) & 0xFF
            self.pc = (self.pc + 1) & 0xFFFF
            return addr, 0
        if mode == ABS:
            addr = self._read16(self.pc)
            self.pc = (self.pc + 2) & 0xFFFF
            return addr, 0
        if mode in (ABX, ABY):
            base = self._read16(self.pc)
            self.pc = (self.pc + 2) & 0xFFFF
            idx = self.x if mode == ABX else self.y
            addr = (base + idx) & 0xFFFF
            extra = penalty if (base & 0xFF00) != (addr & 0xFF00) else 0
            return addr, extra
        if mode == IND:
            ptr = self._read16(self.pc)
            self.pc = (self.pc + 2) & 0xFFFF
            # The 6502 does not carry across a page when fetching the high byte.
            lo = self._read(ptr)
            hi = self._read((ptr & 0xFF00) | ((ptr + 1) & 0xFF))
            return lo | (hi << 8), 0
        if mode == IZX:
            zp = (self._read(self.pc) + self.x) & 0xFF
            self.pc = (self.pc + 1) & 0xFFFF
            lo = self._read(zp)
            hi = self._read((zp + 1) & 0xFF)
            return lo | (hi << 8), 0
        if mode == IZY:
            zp = self._read(self.pc)
            self.pc = (self.pc + 1) & 0xFFFF
            lo = self._read(zp)
            hi = self._read((zp + 1) & 0xFF)
            base = lo | (hi << 8)
            addr = (base + self.y) & 0xFFFF
            extra = penalty if (base & 0xFF00) != (addr & 0xFF00) else 0
            return addr, extra
        if mode == REL:
            offset = self._read(self.pc)
            self.pc = (self.pc + 1) & 0xFFFF
            if offset & 0x80:
                offset -= 0x100
            return (self.pc + offset) & 0xFFFF, 0
        raise AssertionError(mode)

    # ------------------------------------------------------------------- step
    def step(self):
        start = self.cycles
        self.last_was_nmi = False
        if self.nmi_pending:
            self.nmi_pending = False
            self.nmi()
            self.last_was_nmi = True
            return self.cycles - start
        if self.irq_line and not (self.p & FLAG_I):
            self.irq()
            return self.cycles - start

        opcode = self._read(self.pc)
        self.pc = (self.pc + 1) & 0xFFFF
        entry = OPCODES.get(opcode)
        if entry is None:
            raise IllegalOpcode(
                f"undocumented opcode ${opcode:02X} at ${(self.pc - 1) & 0xFFFF:04X}")
        name, mode, cyc, penalty = entry
        addr, extra = self._operand(mode, penalty)
        self.cycles += cyc + extra
        self.instructions += 1
        getattr(self, "_i_" + name)(mode, addr)
        return self.cycles - start

    # --------------------------------------------------------- instructions
    def _i_LDA(self, mode, addr):
        self.a = self._read(addr)
        self._set_zn(self.a)

    def _i_LDX(self, mode, addr):
        self.x = self._read(addr)
        self._set_zn(self.x)

    def _i_LDY(self, mode, addr):
        self.y = self._read(addr)
        self._set_zn(self.y)

    def _i_STA(self, mode, addr):
        self._write(addr, self.a)

    def _i_STX(self, mode, addr):
        self._write(addr, self.x)

    def _i_STY(self, mode, addr):
        self._write(addr, self.y)

    def _i_TAX(self, mode, addr):
        self.x = self.a
        self._set_zn(self.x)

    def _i_TAY(self, mode, addr):
        self.y = self.a
        self._set_zn(self.y)

    def _i_TXA(self, mode, addr):
        self.a = self.x
        self._set_zn(self.a)

    def _i_TYA(self, mode, addr):
        self.a = self.y
        self._set_zn(self.a)

    def _i_TSX(self, mode, addr):
        self.x = self.sp
        self._set_zn(self.x)

    def _i_TXS(self, mode, addr):
        self.sp = self.x

    def _i_PHA(self, mode, addr):
        self._push(self.a)

    def _i_PHP(self, mode, addr):
        self._push(self.p | FLAG_B | FLAG_U)

    def _i_PLA(self, mode, addr):
        self.a = self._pull()
        self._set_zn(self.a)

    def _i_PLP(self, mode, addr):
        self.p = (self._pull() & ~FLAG_B) | FLAG_U

    def _i_ADC(self, mode, addr):
        value = self._read(addr)
        total = self.a + value + (1 if self.p & FLAG_C else 0)
        self._set_flag(FLAG_C, total > 0xFF)
        result = total & 0xFF
        self._set_flag(FLAG_V, bool((~(self.a ^ value) & (self.a ^ result) & 0x80)))
        self.a = result
        self._set_zn(self.a)

    def _i_SBC(self, mode, addr):
        value = self._read(addr) ^ 0xFF
        total = self.a + value + (1 if self.p & FLAG_C else 0)
        self._set_flag(FLAG_C, total > 0xFF)
        result = total & 0xFF
        self._set_flag(FLAG_V, bool((~(self.a ^ value) & (self.a ^ result) & 0x80)))
        self.a = result
        self._set_zn(self.a)

    def _i_AND(self, mode, addr):
        self.a &= self._read(addr)
        self._set_zn(self.a)

    def _i_ORA(self, mode, addr):
        self.a |= self._read(addr)
        self._set_zn(self.a)

    def _i_EOR(self, mode, addr):
        self.a ^= self._read(addr)
        self._set_zn(self.a)

    def _i_BIT(self, mode, addr):
        value = self._read(addr)
        self._set_flag(FLAG_Z, (self.a & value) == 0)
        self._set_flag(FLAG_N, bool(value & 0x80))
        self._set_flag(FLAG_V, bool(value & 0x40))

    def _compare(self, reg, addr):
        value = self._read(addr)
        diff = (reg - value) & 0xFF
        self._set_flag(FLAG_C, reg >= value)
        self._set_zn(diff)

    def _i_CMP(self, mode, addr):
        self._compare(self.a, addr)

    def _i_CPX(self, mode, addr):
        self._compare(self.x, addr)

    def _i_CPY(self, mode, addr):
        self._compare(self.y, addr)

    def _i_INC(self, mode, addr):
        value = (self._read(addr) + 1) & 0xFF
        self._write(addr, value)
        self._set_zn(value)

    def _i_DEC(self, mode, addr):
        value = (self._read(addr) - 1) & 0xFF
        self._write(addr, value)
        self._set_zn(value)

    def _i_INX(self, mode, addr):
        self.x = (self.x + 1) & 0xFF
        self._set_zn(self.x)

    def _i_INY(self, mode, addr):
        self.y = (self.y + 1) & 0xFF
        self._set_zn(self.y)

    def _i_DEX(self, mode, addr):
        self.x = (self.x - 1) & 0xFF
        self._set_zn(self.x)

    def _i_DEY(self, mode, addr):
        self.y = (self.y - 1) & 0xFF
        self._set_zn(self.y)

    def _shift(self, mode, addr, fn):
        if mode == ACC:
            self.a = fn(self.a)
            self._set_zn(self.a)
        else:
            value = fn(self._read(addr))
            self._write(addr, value)
            self._set_zn(value)

    def _i_ASL(self, mode, addr):
        def fn(v):
            self._set_flag(FLAG_C, bool(v & 0x80))
            return (v << 1) & 0xFF
        self._shift(mode, addr, fn)

    def _i_LSR(self, mode, addr):
        def fn(v):
            self._set_flag(FLAG_C, bool(v & 0x01))
            return v >> 1
        self._shift(mode, addr, fn)

    def _i_ROL(self, mode, addr):
        def fn(v):
            carry_in = 1 if self.p & FLAG_C else 0
            self._set_flag(FLAG_C, bool(v & 0x80))
            return ((v << 1) | carry_in) & 0xFF
        self._shift(mode, addr, fn)

    def _i_ROR(self, mode, addr):
        def fn(v):
            carry_in = 0x80 if self.p & FLAG_C else 0
            self._set_flag(FLAG_C, bool(v & 0x01))
            return (v >> 1) | carry_in
        self._shift(mode, addr, fn)

    def _i_JMP(self, mode, addr):
        self.pc = addr

    def _i_JSR(self, mode, addr):
        ret = (self.pc - 1) & 0xFFFF
        self._push((ret >> 8) & 0xFF)
        self._push(ret & 0xFF)
        self.pc = addr

    def _i_RTS(self, mode, addr):
        lo = self._pull()
        hi = self._pull()
        self.pc = ((lo | (hi << 8)) + 1) & 0xFFFF

    def _i_RTI(self, mode, addr):
        self.p = (self._pull() & ~FLAG_B) | FLAG_U
        lo = self._pull()
        hi = self._pull()
        self.pc = lo | (hi << 8)

    def _i_BRK(self, mode, addr):
        self.pc = (self.pc + 1) & 0xFFFF
        self._push((self.pc >> 8) & 0xFF)
        self._push(self.pc & 0xFF)
        self._push(self.p | FLAG_B | FLAG_U)
        self.p |= FLAG_I
        self.pc = self._read16(0xFFFE)

    def _branch(self, addr, taken):
        if not taken:
            return
        self.cycles += 1
        if (addr & 0xFF00) != (self.pc & 0xFF00):
            self.cycles += 1
        self.pc = addr

    def _i_BCC(self, mode, addr):
        self._branch(addr, not self.p & FLAG_C)

    def _i_BCS(self, mode, addr):
        self._branch(addr, bool(self.p & FLAG_C))

    def _i_BEQ(self, mode, addr):
        self._branch(addr, bool(self.p & FLAG_Z))

    def _i_BNE(self, mode, addr):
        self._branch(addr, not self.p & FLAG_Z)

    def _i_BMI(self, mode, addr):
        self._branch(addr, bool(self.p & FLAG_N))

    def _i_BPL(self, mode, addr):
        self._branch(addr, not self.p & FLAG_N)

    def _i_BVC(self, mode, addr):
        self._branch(addr, not self.p & FLAG_V)

    def _i_BVS(self, mode, addr):
        self._branch(addr, bool(self.p & FLAG_V))

    def _i_CLC(self, mode, addr):
        self._set_flag(FLAG_C, False)

    def _i_SEC(self, mode, addr):
        self._set_flag(FLAG_C, True)

    def _i_CLI(self, mode, addr):
        self._set_flag(FLAG_I, False)

    def _i_SEI(self, mode, addr):
        self._set_flag(FLAG_I, True)

    def _i_CLD(self, mode, addr):
        self._set_flag(FLAG_D, False)

    def _i_SED(self, mode, addr):
        self._set_flag(FLAG_D, True)

    def _i_CLV(self, mode, addr):
        self._set_flag(FLAG_V, False)

    def _i_NOP(self, mode, addr):
        pass
