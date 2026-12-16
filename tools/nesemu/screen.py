#!/usr/bin/env python3
"""Read the diagnostic ROM's text back out of the emulated nametables.

The font maps ASCII 32..94 onto background tiles 0..62, so a nametable byte is
converted back to a character by adding 32. Anything outside that range is a
non-text tile and is shown as '.' so screen dumps stay readable.
"""

NT_BASE = 0x2000
COLS = 32
ROWS = 30


def tile_to_char(tile: int) -> str:
    if 0 <= tile <= 62:
        return chr(tile + 32)
    return "."


def read_row(nes, row: int, page: int = 0) -> str:
    base = NT_BASE + page * 0x400 + row * COLS
    return "".join(tile_to_char(nes.ppu.vram_read(base + c)) for c in range(COLS))


def read_text(nes, col: int, row: int, length: int, page: int = 0) -> str:
    base = NT_BASE + page * 0x400 + row * COLS + col
    return "".join(tile_to_char(nes.ppu.vram_read(base + i)) for i in range(length))


def dump(nes, page: int = 0) -> str:
    return "\n".join(f"{r:2d}|{read_row(nes, r, page)}|" for r in range(ROWS))


def find(nes, needle: str, page: int = 0):
    """Return (row, col) of the first occurrence of `needle`, or None."""
    for r in range(ROWS):
        line = read_row(nes, r, page)
        idx = line.find(needle)
        if idx >= 0:
            return r, idx
    return None


def contains(nes, needle: str, page: int = 0) -> bool:
    return find(nes, needle, page) is not None
