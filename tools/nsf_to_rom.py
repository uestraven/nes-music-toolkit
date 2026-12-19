#!/usr/bin/env python3
"""Wrap an NSF image in an iNES ROM so the verification emulator can run it.

WHY. HMP-AUDIO-002 is silent through the NSF path and correct through the
cartridge path, with the SAME engine code and music data -- the two images
differ by one byte, both in the music data, and the ROM's register traffic is
identical for the failing and the working variant. Black-box differential
testing against Game Music Emu reached its limit: gme advances the track,
reports no warning, behaves the same with accuracy on or off, and emits digital
zero.

So the NSF's own image has to be executed somewhere observable. This builds a
32 KB NROM cartridge that does what an NSF player does, from the NSF
specification:

  * clears RAM to zero, which is what a player guarantees and what the
    cartridge harness does NOT do;
  * silences the APU, then writes $4015 = $0F;
  * calls INIT once with A = song number and X = 0 for NTSC;
  * calls PLAY once per frame, timed off the NMI, at the header's rate.

The NSF's own PRG is placed at its stated load address, so the engine code and
the music data are the same bytes at the same addresses as in the NSF. The
driver sits at the top of the bank, clear of a 3 KB image loaded at $8000.

This is a DIAGNOSTIC instrument, not a production path. It does not replace the
NSF, and an NSF that plays here has been shown to work on a machine behaving as
the specification describes -- which is a statement about the image, not about
any particular player.

Reference: https://www.nesdev.org/wiki/NSF
Usage: nsf_to_rom.py <image.nsf> -o <image.nes>
"""
import argparse
import pathlib
import struct
import sys

HEADER = 0x80                      # NSF header length
DRIVER_ORG = 0xF000                # where the driver is assembled
VECTORS = 0xFFFA

# MAPPER 4, not NROM, because the verification emulator models MMC3 and only
# MMC3 -- which is also the mapper the production cartridge uses, so the image
# runs under the same memory configuration the project targets. In MMC3's
# mode 0, $E000-$FFFF is fixed to the LAST bank, which is where the driver and
# the vectors go, and $8000-$BFFF is switched to the two banks holding the NSF
# image. The driver programs those two banks itself, because MMC3 bank state
# after reset is not defined.
PRG_BANK_SIZE = 0x2000


class NsfError(Exception):
    pass


def parse_nsf(data):
    if data[:5] != b"NESM\x1a":
        raise NsfError("not an NSF image: bad magic")
    version, songs, start = data[5], data[6], data[7]
    load, init, play = struct.unpack("<HHH", data[0x08:0x0E])
    speed_ntsc = struct.unpack("<H", data[0x6E:0x70])[0]
    banks = data[0x70:0x78]
    region = data[0x7A]
    chips = data[0x7B]
    return {
        "version": version, "songs": songs, "start_song": start,
        "load": load, "init": init, "play": play,
        "ntsc_speed_us": speed_ntsc, "bankswitched": any(banks),
        "region": region, "expansion_chips": chips,
        "prg": data[HEADER:],
    }


def driver(init, play, song):
    """6502 that does what an NSF player does, assembled by hand.

    Hand-assembled rather than run through ca65 because this must depend on
    nothing in the build: if the wrapper needed the project's assembler and
    linker configuration, it would share whatever the NSF path may be doing
    wrong and could not be used to judge it.
    """
    code = []

    def emit(*b):
        code.extend(b)

    # --- reset -------------------------------------------------------------
    emit(0x78)                                  # sei
    emit(0xD8)                                  # cld
    emit(0xA2, 0xFF, 0x9A)                      # ldx #$ff, txs
    # MMC3: disable its IRQ, then map the image into $8000-$BFFF. R6 selects
    # the $8000 bank and R7 the $A000 bank when the mode bit is clear.
    emit(0x8D, 0x00, 0xE0)                      # sta $e000  (irq disable)
    emit(0xA9, 0x06, 0x8D, 0x00, 0x80)          # lda #$06, sta $8000
    emit(0xA9, 0x00, 0x8D, 0x01, 0x80)          # lda #$00, sta $8001
    emit(0xA9, 0x07, 0x8D, 0x00, 0x80)          # lda #$07, sta $8000
    emit(0xA9, 0x01, 0x8D, 0x01, 0x80)          # lda #$01, sta $8001
    # silence the APU: $4000-$4013 = 0, $4015 = 0
    emit(0xA9, 0x00)                            # lda #$00
    emit(0xA2, 0x00)                            # ldx #$00
    emit(0x9D, 0x00, 0x40)                      # @sil: sta $4000,x
    emit(0xE8)                                  # inx
    emit(0xE0, 0x14)                            # cpx #$14
    emit(0xD0, 0xF8)                            # bne @sil
    emit(0x8D, 0x15, 0x40)                      # sta $4015
    # clear RAM $0000-$07FF to zero, as a player does
    emit(0xA9, 0x00)                            # lda #$00
    emit(0xA2, 0x00)                            # ldx #$00
    emit(0x9D, 0x00, 0x00)                      # @ram: sta $0000,x
    emit(0x9D, 0x00, 0x01)
    emit(0x9D, 0x00, 0x02)
    emit(0x9D, 0x00, 0x03)
    emit(0x9D, 0x00, 0x04)
    emit(0x9D, 0x00, 0x05)
    emit(0x9D, 0x00, 0x06)
    emit(0x9D, 0x00, 0x07)
    emit(0xE8)                                  # inx
    emit(0xD0, 0xE5)                            # bne @ram
    # enable all channels
    emit(0xA9, 0x0F, 0x8D, 0x15, 0x40)          # lda #$0f, sta $4015
    # INIT: A = song, X = 0 (NTSC)
    emit(0xA9, song & 0xFF)                     # lda #song
    emit(0xA2, 0x00)                            # ldx #$00
    emit(0x20, init & 0xFF, (init >> 8) & 0xFF)  # jsr init
    # enable NMI through the PPU so PLAY is called once per frame
    emit(0xA9, 0x80, 0x8D, 0x00, 0x20)          # lda #$80, sta $2000
    emit(0x58)                                  # cli
    emit(0x4C, 0, 0)                            # jmp @here  (patched below)
    forever = len(code) - 3
    here = DRIVER_ORG + forever
    code[forever + 1] = here & 0xFF
    code[forever + 2] = (here >> 8) & 0xFF

    nmi_at = DRIVER_ORG + len(code)
    emit(0x48, 0x8A, 0x48, 0x98, 0x48)          # pha, txa/pha, tya/pha
    emit(0x20, play & 0xFF, (play >> 8) & 0xFF)  # jsr play
    emit(0x68, 0xA8, 0x68, 0xAA, 0x68)          # pla/tay, pla/tax, pla
    emit(0x40)                                  # rti
    irq_at = DRIVER_ORG + len(code)
    emit(0x40)                                  # rti
    return bytes(code), DRIVER_ORG, nmi_at, irq_at


def build(nsf_path, out_path, song=None):
    info = parse_nsf(pathlib.Path(nsf_path).read_bytes())
    if info["bankswitched"]:
        raise NsfError("this wrapper does not implement NSF bankswitching; "
                       "the image declares bank values")
    if info["expansion_chips"]:
        raise NsfError("the image declares expansion chips (0x%02X) and the "
                       "2A03 wrapper would not reproduce them"
                       % info["expansion_chips"])
    if info["load"] < 0x8000:
        raise NsfError("load address $%04X is below $8000; this wrapper maps "
                       "PRG only" % info["load"])

    song = info["start_song"] - 1 if song is None else song
    # Four 8 KB banks. Banks 0 and 1 carry the image at $8000-$BFFF; bank 3 is
    # the fixed last bank at $E000-$FFFF and carries the driver and vectors.
    prg = bytearray(b"\xFF" * (4 * PRG_BANK_SIZE))
    off = info["load"] - 0x8000
    end = off + len(info["prg"])
    if end > 2 * PRG_BANK_SIZE:
        raise NsfError("the image is %d bytes at $%04X and would not fit in "
                       "the two banks mapped at $8000-$BFFF"
                       % (len(info["prg"]), info["load"]))
    prg[off:end] = info["prg"]

    code, org, nmi_at, irq_at = driver(info["init"], info["play"], song)
    dorg = 3 * PRG_BANK_SIZE + (org - 0xE000)
    if org < 0xE000:
        raise NsfError("the driver must sit in the fixed last bank")
    prg[dorg:dorg + len(code)] = code
    vec = 3 * PRG_BANK_SIZE + (VECTORS - 0xE000)
    prg[vec:vec + 6] = struct.pack("<HHH", nmi_at, org, irq_at)

    header = bytearray(16)
    header[0:4] = b"NES\x1a"
    header[4] = 2                                # 2 x 16 KB PRG = 32 KB
    header[5] = 0                                # no CHR ROM
    header[6] = 0x40                             # mapper 4, horizontal
    out = pathlib.Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(bytes(header) + bytes(prg))
    info["rom"] = out.as_posix()
    info["driver_org"] = org
    info["song_played"] = song
    del info["prg"]
    return info


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("nsf")
    ap.add_argument("-o", "--out", required=True)
    ap.add_argument("--song", type=int, default=None)
    args = ap.parse_args()
    info = build(args.nsf, args.out, args.song)
    for k in ("rom", "load", "init", "play", "songs", "song_played",
              "ntsc_speed_us", "driver_org"):
        v = info[k]
        print("%-16s %s" % (k, hex(v) if isinstance(v, int)
                            and k in ("load", "init", "play", "driver_org")
                            else v))
    return 0


if __name__ == "__main__":
    sys.exit(main())
