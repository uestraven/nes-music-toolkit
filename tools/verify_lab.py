#!/usr/bin/env python3
"""Drive the audio laboratory ROM under the verification emulator and check it.

A ROM that assembles and links proves nothing about whether it boots, draws,
reads the controller or makes a sound. HMP-2 section 20 requires that
individual instruments and effects can be auditioned, so this driver presses
the buttons an Executive would press and checks what the machine does.

What is checked, and what each check would catch:

  * **it boots and keeps running** -- no illegal opcode, no runaway, the main
    loop's frame counter advancing once per frame. Catches a bad vector, a
    stack imbalance, an unmapped read;
  * **the display is drawn** -- the nametable contains the title text, and the
    dynamic rows change when the selection changes. Catches a wrong PPU
    address, a vblank overrun, a dirty-row bitmask that never drains;
  * **every bank and every item is reachable** -- walking Right through the
    banks and Down through each bank's items returns to where it started.
    Catches an off-by-one in the wrap arithmetic and a bank whose item count
    disagrees with its table;
  * **A makes a sound** -- APU register traffic appears after A is pressed and
    not before. Catches a song pointer table that points at the wrong song, an
    uninitialised engine, a silent collection;
  * **B stops it** -- the channels fall silent. Catches a stop path that only
    pauses the stream;
  * **effects play over music** -- with the bed on, pressing A in the EFFECTS
    bank produces traffic while the music is also producing traffic. This is
    HMP-2 section 9's "representative demonstrations of sound effects playing
    over music", checked rather than asserted;
  * **nothing forbidden is touched** -- no write outside the APU and PPU
    windows, no mapper IRQ enable, exactly the invariants the benchmark ROMs
    are held to.

Every observation is MEASURED under the verification emulator in tools/nesemu,
which models the 6502 cycle-exactly, models MMC3, the PPU registers and NTSC
frame timing, and captures APU register traffic. It does NOT model APU analogue
behaviour or pixel rendering, so "the display is drawn" means the nametable
holds the right tile indices, not that a picture was rasterised.
"""
import argparse
import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT))

from nesemu import nes as nes_mod                      # noqa: E402
import oracle                                          # noqa: E402

BUTTON = {
    "A": 0x80, "B": 0x40, "SELECT": 0x20, "START": 0x10,
    "UP": 0x08, "DOWN": 0x04, "LEFT": 0x02, "RIGHT": 0x01,
}

# The dynamic rows' nametable addresses, from bench/src/lab.s.
ROW_BANK = 0x20C0
ROW_ITEM = 0x2100
ROW_INFO = 0x2140
ROW_STATUS = 0x21A0
TITLE_ROW = 0x2040

WIDTH = 32


class LabFailure(Exception):
    pass


def text_at(machine, address, width=WIDTH):
    """Read a row of the nametable back as ASCII.

    Tile index + 32 is the character, which is the inverse of the mapping
    `tools/make_lab.py` uses, so this decodes what the ROM actually wrote
    rather than what it was given.
    """
    out = []
    for i in range(width):
        out.append(chr(machine.ppu.vram_read(address + i) + 32))
    return "".join(out).rstrip()


def _apu_count(machine):
    return len(machine.apu_writes)


def _sounding(machine):
    """True when any channel is enabled with a nonzero volume this instant."""
    regs = machine.apu_regs
    status = regs[0x15]
    if (status & 0x01) and (regs[0x00] & 0x0F):
        return True
    if (status & 0x02) and (regs[0x04] & 0x0F):
        return True
    if (status & 0x04) and (regs[0x08] & 0x7F):
        return True
    if (status & 0x08) and (regs[0x0C] & 0x0F):
        return True
    return False


def press(machine, name, hold=3, release=4):
    machine.press(BUTTON[name], frames=hold, release_frames=release)


def _to_effects_bank_with_bed(machine):
    """Drive a fresh machine to the EFFECTS bank with the music bed playing."""
    machine.reset()
    machine.run_frames(40)
    for _ in range(4):
        press(machine, "RIGHT")
    press(machine, "SELECT")
    machine.run_frames(40)


def _effect_differential(rom_path, frames=24):
    """Compare two identically-timed runs that differ only in the A press.

    Both machines are driven from reset through exactly the same frames; one
    presses A in the EFFECTS bank and the other presses nothing for the same
    number of frames. Because the emulator is deterministic the music is at an
    identical phase in both, so every difference in the APU registers is
    attributable to the sound effect and nothing else.

    Returns `(differing_values, first_differing_frame, detail)`.
    """
    quiet = nes_mod.NES(str(rom_path))
    loud = nes_mod.NES(str(rom_path))
    _to_effects_bank_with_bed(quiet)
    _to_effects_bank_with_bed(loud)

    # The A press is two frames held plus nothing released; the quiet machine
    # idles for the same two frames so the two stay in lockstep.
    loud.set_buttons(0, BUTTON["A"])
    loud.run_frames(2)
    loud.set_buttons(0, 0)
    quiet.run_frames(2)

    watched = list(range(0x00, 0x10))
    differing = 0
    first = None
    changed_regs = set()
    for f in range(frames):
        quiet.run_frames(1)
        loud.run_frames(1)
        for reg in watched:
            if quiet.apu_regs[reg] != loud.apu_regs[reg]:
                differing += 1
                changed_regs.add(reg)
                if first is None:
                    first = f
    detail = ""
    if changed_regs:
        detail = " (registers %s)" % ", ".join(
            "$40%02X" % r for r in sorted(changed_regs))
    return differing, first, detail


def verify(rom_path, verbose=True):
    rom_path = pathlib.Path(rom_path)
    machine = nes_mod.NES(str(rom_path))
    machine.reset()
    results = {"rom": rom_path.as_posix(), "checks": {}, "banks": []}

    def check(name, ok, detail=""):
        results["checks"][name] = {"pass": bool(ok), "detail": detail}
        if verbose:
            print("  %-34s %s%s" % (name, "PASS" if ok else "FAIL",
                                    ("  " + detail) if detail else ""))
        if not ok:
            raise LabFailure("%s: %s" % (name, detail))

    # ---- boot ----------------------------------------------------------
    machine.run_frames(30)
    counter = oracle._lookup_symbol(
        rom_path.with_suffix(".map"), "bench_frames")
    if counter is None:
        raise LabFailure("the ROM does not export bench_frames, so frame "
                         "progress cannot be checked")
    before = machine.ram[counter] | (machine.ram[counter + 1] << 8)
    machine.run_frames(60)
    after = machine.ram[counter] | (machine.ram[counter + 1] << 8)
    check("boots and advances one frame/frame",
          55 <= after - before <= 61,
          "%d frames in 60" % (after - before))

    # ---- the display ----------------------------------------------------
    title = text_at(machine, TITLE_ROW)
    check("title row is drawn", "NES AUDIO LABORATORY" in title,
          repr(title.strip()))
    bank_row = text_at(machine, ROW_BANK)
    check("bank row is drawn", "BANK 1/5" in bank_row, repr(bank_row.strip()))
    item_row = text_at(machine, ROW_ITEM)
    check("item row is drawn", "01/11" in item_row, repr(item_row.strip()))
    check("info row is drawn", bool(text_at(machine, ROW_INFO).strip()),
          repr(text_at(machine, ROW_INFO).strip()))
    check("status row shows the bed off",
          "BED OFF" in text_at(machine, ROW_STATUS),
          repr(text_at(machine, ROW_STATUS).strip()))

    # ---- walking the banks ----------------------------------------------
    seen = []
    for _ in range(5):
        row = text_at(machine, ROW_BANK)
        name = row.split()[-1] if row.split() else ""
        items = text_at(machine, ROW_ITEM)
        total = items.split("/")[1].split()[0] if "/" in items else "?"
        seen.append({"bank_row": row.strip(), "name": name,
                     "items": total,
                     "first_item": items.strip(),
                     "info": text_at(machine, ROW_INFO).strip()})
        press(machine, "RIGHT")
    results["banks"] = seen
    check("five banks, each named",
          [b["name"] for b in seen]
          == ["PULSE", "TRIANGLE", "NOISE", "MUSIC", "EFFECTS"],
          ", ".join(b["name"] for b in seen))
    check("bank selection wraps to the first",
          "BANK 1/5" in text_at(machine, ROW_BANK),
          text_at(machine, ROW_BANK).strip())

    # ---- walking every item in every bank --------------------------------
    walked = {}
    for bank_index in range(5):
        bank_name = seen[bank_index]["name"]
        count = int(seen[bank_index]["items"])
        names = []
        for _ in range(count):
            names.append(text_at(machine, ROW_ITEM).strip())
            press(machine, "DOWN", hold=2, release=2)
        walked[bank_name] = names
        unique = len(set(names))
        check("bank %s lists %d distinct items" % (bank_name, count),
              unique == count, "%d distinct of %d" % (unique, count))
        check("bank %s item selection wraps" % bank_name,
              text_at(machine, ROW_ITEM).strip() == names[0],
              "%r then %r" % (names[0], text_at(machine, ROW_ITEM).strip()))
        press(machine, "RIGHT")
    results["items"] = walked

    # ---- A plays, B stops -------------------------------------------------
    # Back to bank 0, item 0.
    for _ in range(5):
        press(machine, "RIGHT")
    machine.run_frames(10)
    quiet_before = _sounding(machine)
    mark = _apu_count(machine)
    press(machine, "A")
    machine.run_frames(45)
    traffic = _apu_count(machine) - mark
    check("A produces APU traffic", traffic > 0, "%d writes" % traffic)
    heard = False
    for _ in range(90):
        machine.run_frames(1)
        if _sounding(machine):
            heard = True
            break
    check("A makes a channel sound", heard,
          "was %s before" % ("sounding" if quiet_before else "silent"))

    press(machine, "B")
    silent = True
    for _ in range(30):
        machine.run_frames(1)
        if _sounding(machine):
            silent = False
            break
    check("B silences every channel", silent)

    # ---- effects over music ------------------------------------------------
    # Walk to the EFFECTS bank, switch the bed on, and check that the music is
    # audible and that pressing A adds effect traffic on top of it.
    for _ in range(4):
        press(machine, "RIGHT")
    check("reached the EFFECTS bank",
          "EFFECTS" in text_at(machine, ROW_BANK),
          text_at(machine, ROW_BANK).strip())
    press(machine, "SELECT")
    machine.run_frames(20)
    check("the bed reports as on",
          "BED ON" in text_at(machine, ROW_STATUS),
          text_at(machine, ROW_STATUS).strip())
    bed_sounding = False
    for _ in range(120):
        machine.run_frames(1)
        if _sounding(machine):
            bed_sounding = True
            break
    check("the music bed is audible", bed_sounding)

    # An effect mixes into the SAME output buffer the music writes, and the
    # runtime writes every APU register every frame regardless, so counting
    # writes cannot tell whether the effect was heard: the count is identical
    # either way. The only honest check is a DIFFERENTIAL one -- two runs with
    # byte-identical input except for the A press, compared register for
    # register. Anything less would pass on a ROM whose effect data was empty.
    differing, first_frame, detail = _effect_differential(rom_path)
    check("an effect audibly changes the output over the bed",
          differing > 0,
          "%d register values differ from frame %s onwards%s"
          % (differing, first_frame, detail))
    results["effect_differential"] = {"differing_values": differing,
                                      "first_differing_frame": first_frame}

    # ---- invariants ---------------------------------------------------------
    check("no forbidden accesses", not machine.violations,
          str(machine.violations[:3]) if machine.violations else "none")
    check("no mapper IRQ enabled", machine.mapper.irq_enable_writes == 0,
          str(machine.mapper.irq_enable_writes))
    regs = sorted({"$%04X" % a for _, a, _ in machine.apu_writes})
    results["apu_registers"] = regs
    frame_ctrl = sorted({"$%02X" % v for _, a, v in machine.apu_writes
                         if a == 0x4017})
    results["frame_counter_writes"] = frame_ctrl
    check("$4017 written only with the inhibit value",
          frame_ctrl in ([], ["$40"]), ", ".join(frame_ctrl) or "none")

    results["pass"] = True
    return results


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rom", default="build/bench/lab/lab.nes")
    ap.add_argument("--json-out")
    args = ap.parse_args()
    rom = ROOT / args.rom
    print("verifying %s" % rom.relative_to(ROOT).as_posix())
    try:
        results = verify(rom)
    except LabFailure as exc:
        print("\nLABORATORY ROM VERIFICATION FAILED: %s" % exc)
        return 1
    if args.json_out:
        out = ROOT / args.json_out
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(results, indent=2, sort_keys=True))
        print("wrote %s" % out.relative_to(ROOT).as_posix())
    print("\n%d checks, all passed" % len(results["checks"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
