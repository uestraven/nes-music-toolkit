#!/usr/bin/env python3
"""Generate the laboratory ROM's 8x8 text font as CHR data.

The audition ROM has to put words on the screen -- an instrument's name, its
channel, which bank is selected -- so it needs a character set. Generating one
rather than vendoring one keeps the ROM free of any third-party asset and
keeps the whole image reproducible from source.

The glyphs are 5x7 inside an 8x8 tile, which is the usual NES text metric: it
leaves one blank column and one blank row so adjacent characters do not touch.

TILE INDEX IS `ASCII - 32`, so the renderer converts a byte of text to a tile
by subtracting 32 and nothing else. Characters outside 32..95 are not in the
set and the renderer maps them to the blank tile rather than reading past the
end of the table.

CHR layout, per https://www.nesdev.org/wiki/PPU_pattern_tables (read
2026-12-16): sixteen bytes per tile, the first eight being bit plane 0 and the
second eight bit plane 1. The font is one colour, so plane 1 is all zero and
every glyph is palette entry 1.
"""
import argparse
import pathlib

# Each glyph is seven rows of five characters; "#" is ink. Written out rather
# than drawn from a rule, because a legible 5x7 letterform is not derivable.
GLYPHS = {
    " ": ("     ",) * 7,
    "!": ("  #  ", "  #  ", "  #  ", "  #  ", "  #  ", "     ", "  #  "),
    '"': (" # # ", " # # ", "     ", "     ", "     ", "     ", "     "),
    "#": (" # # ", "#####", " # # ", " # # ", "#####", " # # ", "     "),
    "$": ("  #  ", " ####", "# #  ", " ### ", "  # #", "#### ", "  #  "),
    "%": ("##  #", "##  #", "   # ", "  #  ", " #   ", "#  ##", "#  ##"),
    "&": (" ##  ", "#  # ", " ##  ", " ## #", "#  ##", "#  # ", " ## #"),
    "'": ("  #  ", "  #  ", "     ", "     ", "     ", "     ", "     "),
    "(": ("   # ", "  #  ", " #   ", " #   ", " #   ", "  #  ", "   # "),
    ")": (" #   ", "  #  ", "   # ", "   # ", "   # ", "  #  ", " #   "),
    "*": ("     ", " # # ", "  #  ", "#####", "  #  ", " # # ", "     "),
    "+": ("     ", "  #  ", "  #  ", "#####", "  #  ", "  #  ", "     "),
    ",": ("     ", "     ", "     ", "     ", "  ## ", "  ## ", "  #  "),
    "-": ("     ", "     ", "     ", "#####", "     ", "     ", "     "),
    ".": ("     ", "     ", "     ", "     ", "     ", "  ## ", "  ## "),
    "/": ("    #", "   # ", "   # ", "  #  ", " #   ", " #   ", "#    "),
    "0": (" ### ", "#   #", "#  ##", "# # #", "##  #", "#   #", " ### "),
    "1": ("  #  ", " ##  ", "  #  ", "  #  ", "  #  ", "  #  ", " ### "),
    "2": (" ### ", "#   #", "    #", "   # ", "  #  ", " #   ", "#####"),
    "3": ("#####", "   # ", "  #  ", "   # ", "    #", "#   #", " ### "),
    "4": ("   # ", "  ## ", " # # ", "#  # ", "#####", "   # ", "   # "),
    "5": ("#####", "#    ", "#### ", "    #", "    #", "#   #", " ### "),
    "6": ("  ## ", " #   ", "#    ", "#### ", "#   #", "#   #", " ### "),
    "7": ("#####", "    #", "   # ", "  #  ", " #   ", " #   ", " #   "),
    "8": (" ### ", "#   #", "#   #", " ### ", "#   #", "#   #", " ### "),
    "9": (" ### ", "#   #", "#   #", " ####", "    #", "   # ", " ##  "),
    ":": ("     ", "  ## ", "  ## ", "     ", "  ## ", "  ## ", "     "),
    ";": ("     ", "  ## ", "  ## ", "     ", "  ## ", "  #  ", " #   "),
    "<": ("   # ", "  #  ", " #   ", "#    ", " #   ", "  #  ", "   # "),
    "=": ("     ", "     ", "#####", "     ", "#####", "     ", "     "),
    ">": (" #   ", "  #  ", "   # ", "    #", "   # ", "  #  ", " #   "),
    "?": (" ### ", "#   #", "    #", "   # ", "  #  ", "     ", "  #  "),
    "@": (" ### ", "#   #", "# ###", "# # #", "# ###", "#    ", " ### "),
    "A": (" ### ", "#   #", "#   #", "#####", "#   #", "#   #", "#   #"),
    "B": ("#### ", "#   #", "#   #", "#### ", "#   #", "#   #", "#### "),
    "C": (" ### ", "#   #", "#    ", "#    ", "#    ", "#   #", " ### "),
    "D": ("###  ", "#  # ", "#   #", "#   #", "#   #", "#  # ", "###  "),
    "E": ("#####", "#    ", "#    ", "#### ", "#    ", "#    ", "#####"),
    "F": ("#####", "#    ", "#    ", "#### ", "#    ", "#    ", "#    "),
    "G": (" ### ", "#   #", "#    ", "# ###", "#   #", "#   #", " ### "),
    "H": ("#   #", "#   #", "#   #", "#####", "#   #", "#   #", "#   #"),
    "I": (" ### ", "  #  ", "  #  ", "  #  ", "  #  ", "  #  ", " ### "),
    "J": ("    #", "    #", "    #", "    #", "#   #", "#   #", " ### "),
    "K": ("#   #", "#  # ", "# #  ", "##   ", "# #  ", "#  # ", "#   #"),
    "L": ("#    ", "#    ", "#    ", "#    ", "#    ", "#    ", "#####"),
    "M": ("#   #", "## ##", "# # #", "#   #", "#   #", "#   #", "#   #"),
    "N": ("#   #", "##  #", "# # #", "#  ##", "#   #", "#   #", "#   #"),
    "O": (" ### ", "#   #", "#   #", "#   #", "#   #", "#   #", " ### "),
    "P": ("#### ", "#   #", "#   #", "#### ", "#    ", "#    ", "#    "),
    "Q": (" ### ", "#   #", "#   #", "#   #", "# # #", "#  # ", " ## #"),
    "R": ("#### ", "#   #", "#   #", "#### ", "# #  ", "#  # ", "#   #"),
    "S": (" ####", "#    ", "#    ", " ### ", "    #", "    #", "#### "),
    "T": ("#####", "  #  ", "  #  ", "  #  ", "  #  ", "  #  ", "  #  "),
    "U": ("#   #", "#   #", "#   #", "#   #", "#   #", "#   #", " ### "),
    "V": ("#   #", "#   #", "#   #", "#   #", "#   #", " # # ", "  #  "),
    "W": ("#   #", "#   #", "#   #", "#   #", "# # #", "## ##", "#   #"),
    "X": ("#   #", "#   #", " # # ", "  #  ", " # # ", "#   #", "#   #"),
    "Y": ("#   #", "#   #", " # # ", "  #  ", "  #  ", "  #  ", "  #  "),
    "Z": ("#####", "    #", "   # ", "  #  ", " #   ", "#    ", "#####"),
    "[": ("  ###", "  #  ", "  #  ", "  #  ", "  #  ", "  #  ", "  ###"),
    "\\": ("#    ", " #   ", " #   ", "  #  ", "   # ", "   # ", "    #"),
    "]": ("###  ", "  #  ", "  #  ", "  #  ", "  #  ", "  #  ", "###  "),
    "^": ("  #  ", " # # ", "#   #", "     ", "     ", "     ", "     "),
    "_": ("     ", "     ", "     ", "     ", "     ", "     ", "#####"),
}

FIRST = 32
LAST = 95          # '_' -- tile index 63, so the set is a clean 64 tiles


def tile_bytes(rows):
    """One 8x8 tile: eight bytes of plane 0, then eight of plane 1.

    The glyph is drawn one pixel in from the left, so the five-wide cell
    occupies bits 6..2 of each byte and columns 0 and 7 stay blank.
    """
    plane0 = []
    for row in rows:
        value = 0
        for x, cell in enumerate(row):
            if cell == "#":
                value |= 1 << (6 - x)
        plane0.append(value)
    plane0.append(0)                      # the eighth row is always blank
    return bytes(plane0) + bytes(8)       # plane 1 is empty: one colour


def build():
    out = bytearray()
    missing = []
    for code in range(FIRST, LAST + 1):
        ch = chr(code)
        rows = GLYPHS.get(ch)
        if rows is None:
            missing.append(ch)
            rows = GLYPHS[" "]
        out += tile_bytes(rows)
    # Pad to a full 8 KiB CHR bank. The PPU addresses pattern tables as two
    # 4 KiB halves and the header declares one 8 KiB CHR bank, so the file has
    # to be that size whether or not the tiles fill it.
    out += bytes(8192 - len(out))
    return bytes(out), missing


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("-o", "--out", default="build/gen/font.chr")
    ap.add_argument("--asm-out",
                    help="also write the data as a ca65 source")
    args = ap.parse_args()
    data, missing = build()
    root = pathlib.Path(__file__).resolve().parent.parent
    path = root / args.out
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    if args.asm_out:
        lines = ['; GENERATED by tools/make_font.py -- do not edit.',
                 '; 8x8 text font, tile index = ASCII - %d.' % FIRST,
                 '.segment "CHR"']
        for i in range(0, len(data), 16):
            lines.append("\t.byte " + ", ".join("$%02X" % b
                                                for b in data[i:i + 16]))
        (root / args.asm_out).write_text("\n".join(lines) + "\n")
    print("%s: %d bytes, %d glyphs%s"
          % (args.out, len(data), LAST - FIRST + 1,
             (", blank for " + " ".join(missing)) if missing else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
