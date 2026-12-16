#!/usr/bin/env python3
"""Build the standalone audio laboratory ROM.

HMP-2 sections 7 and 9 ask for an interactive ROM in which the Executive can
audition every instrument and every sound effect, and hear effects over music,
without a game build and without reading source.

This tool produces everything the ROM needs and then links it:

  * four music collections -- pulse auditions, triangle auditions, noise
    auditions, and the five demonstration arrangements;
  * the compiled sound effect library;
  * `lab_tables.s`, which holds every line of text the ROM can display,
    PRE-RENDERED as padded 32-byte rows of tile indices.

The text is pre-rendered deliberately. A ROM that formatted "ITEM 03/11" at
runtime would need decimal conversion, string copying and padding in 6502, all
of which is code that can be wrong in ways that look like a display bug rather
than like an arithmetic bug. Generating the rows at build time makes showing a
line a 32-byte copy, and makes the text itself reviewable as data.

    python3 -I tools/make_lab.py
"""
import argparse
import hashlib
import pathlib
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT))

import audition                                        # noqa: E402
from nmt import collection, instrument as inst_mod, sfx as sfx_mod  # noqa: E402

PY = [sys.executable, "-I"]

WIDTH = 32
FIRST_TILE = 32                 # tile index = ASCII - 32

DEMOS = [
    ("village", "music/demo_village.nmt"),
    ("overworld", "music/demo_overworld.nmt"),
    ("battle", "music/demo_battle.nmt"),
    ("character", "music/demo_character.nmt"),
    ("dungeon", "music/demo_dungeon.nmt"),
]

# The music bed used to demonstrate effects over music. Index 1 of the music
# collection is the overworld arrangement, which is the busiest of the five and
# therefore the hardest case for an effect to cut through.
BED_SONG_INDEX = 1

STATIC_ROWS = [
    (0x2040, "       NES AUDIO LABORATORY     "),
    (0x2060, "     NES MUSIC TOOLKIT  HMP-2   "),
    (0x2200, "  LEFT/RIGHT  SELECT BANK       "),
    (0x2240, "  UP/DOWN     SELECT ITEM       "),
    (0x2260, "  A           PLAY              "),
    (0x2280, "  B           STOP              "),
    (0x22A0, "  START       REPLAY            "),
    (0x22C0, "  SELECT      MUSIC BED ON/OFF  "),
    (0x2300, "  ALL MATERIAL IS A CANDIDATE   "),
    (0x2320, "  PENDING EXECUTIVE APPROVAL    "),
]

STATUS_ROWS = [
    "  BED OFF    STOPPED            ",
    "  BED OFF    PLAYING            ",
    "  BED ON     STOPPED            ",
    "  BED ON     PLAYING            ",
]


def tiles(text):
    """A padded 32-byte row of tile indices.

    Characters outside the generated font's range become spaces rather than
    reading past the end of the pattern table, and the result is always exactly
    `WIDTH` bytes so the ROM's copy loop needs no length.
    """
    out = []
    for ch in text.upper()[:WIDTH]:
        code = ord(ch)
        if not (FIRST_TILE <= code <= 95):
            code = FIRST_TILE
        out.append(code - FIRST_TILE)
    out += [0] * (WIDTH - len(out))
    return out


def row_bytes(label, text, comment=""):
    data = tiles(text)
    lines = []
    if comment:
        lines.append("; %s" % comment)
    lines.append("%s:" % label)
    lines.append("\t; %r" % text)
    for i in range(0, WIDTH, 16):
        lines.append("\t.byte " + ", ".join("$%02X" % b
                                            for b in data[i:i + 16]))
    return lines


def _seconds(frames):
    return frames / 60.0988


def build_collections():
    """Every music collection the laboratory offers, with its item metadata."""
    library, auditions = audition.build_auditions()

    by_wave = {"pulse": [], "triangle": [], "noise": []}
    for definition, path, score in auditions:
        by_wave[definition.wave].append((definition, score))

    banks = []
    for wave, title in (("pulse", "PULSE"), ("triangle", "TRIANGLE"),
                        ("noise", "NOISE")):
        coll = collection.Collection(name="lab_%s" % wave)
        items = []
        for definition, score in by_wave[wave]:
            coll.add(definition.id.replace(".", "-"), score)
            if definition.wave == "noise":
                info = "PERIOD %d-%d  %s" % (
                    definition.range_lo, definition.range_hi,
                    definition.articulation.upper())
            else:
                info = "%s-%s  %s" % (
                    inst_mod.note_name(definition.range_lo),
                    inst_mod.note_name(definition.range_hi),
                    definition.articulation.upper())
            items.append({
                "id": definition.id,
                "name": definition.name,
                "info": info,
                "kind": "instrument",
            })
        banks.append({"title": title, "collection": coll, "items": items,
                      "data_symbol": "music_data_lab_%s" % wave})

    music = collection.Collection(name="lab_music")
    music_items = []
    for _key, src in DEMOS:
        music.add_file(ROOT / src)
    for song in music.songs:
        music_items.append({
            "id": song.song_id,
            "name": song.title,
            "info": "%d FRAMES  %.0f SEC" % (song.score.length_frames,
                                             _seconds(song.score.length_frames)),
            "kind": "song",
        })
    banks.append({"title": "MUSIC", "collection": music, "items": music_items,
                  "data_symbol": "music_data_lab_music"})

    sfx_library = sfx_mod.SfxLibrary.load(ROOT / "sfx")
    catalog = sfx_library.catalog()
    sfx_items = []
    for entry in catalog["effects"]:
        sfx_items.append({
            "id": entry["id"],
            "name": entry["name"],
            "info": "%s  %dF  %s" % (",".join(entry["channels"]).upper(),
                                     entry["frames"],
                                     entry["category"].upper()),
            "kind": "effect",
        })
    banks.append({"title": "EFFECTS", "collection": None, "items": sfx_items,
                  "data_symbol": None})

    return banks, sfx_library, library


def emit_tables(banks):
    """`lab_tables.s`: every pointer table and every pre-rendered row."""
    sfx_bank = next(i for i, b in enumerate(banks) if b["collection"] is None)
    bed_bank = next(i for i, b in enumerate(banks) if b["title"] == "MUSIC")

    lines = [
        "; GENERATED by tools/make_lab.py -- do not edit.",
        "; Every line of text the laboratory ROM can display, pre-rendered as",
        "; padded 32-byte rows of tile indices (tile = ASCII - 32).",
        "",
        "LAB_BANK_COUNT = %d" % len(banks),
        "LAB_SFX_BANK = %d" % sfx_bank,
        "LAB_BED_BANK = %d" % bed_bank,
        "LAB_BED_SONG = %d" % BED_SONG_INDEX,
        "LAB_STATIC_ROW_COUNT = %d" % len(STATIC_ROWS),
        ".exportzp LAB_BANK_COUNT, LAB_SFX_BANK, LAB_BED_BANK, LAB_BED_SONG",
        ".exportzp LAB_STATIC_ROW_COUNT",
        "",
        ".export lab_bank_items, lab_bank_first",
        ".export lab_bank_row_lo, lab_bank_row_hi",
        ".export lab_bank_data_lo, lab_bank_data_hi",
        ".export lab_item_name_lo, lab_item_name_hi",
        ".export lab_item_info_lo, lab_item_info_hi",
        ".export lab_status_rows, lab_static_rows, lab_static_text",
        "",
    ]
    for bank in banks:
        if bank["data_symbol"]:
            lines.append(".import %s" % bank["data_symbol"])
    lines.append("")
    lines.append('.segment "LABTEXT"')
    lines.append("")

    # ---- per-bank tables -------------------------------------------------
    lines.append("lab_bank_items:")
    lines.append("\t.byte " + ", ".join(str(len(b["items"])) for b in banks))
    first = []
    total = 0
    for bank in banks:
        first.append(total)
        total += len(bank["items"])
    lines.append("lab_bank_first:")
    lines.append("\t.byte " + ", ".join(str(f) for f in first))
    lines.append("")

    lines.append("lab_bank_row_lo:")
    lines.append("\t.byte " + ", ".join("<lab_bank_row_%d" % i
                                        for i in range(len(banks))))
    lines.append("lab_bank_row_hi:")
    lines.append("\t.byte " + ", ".join(">lab_bank_row_%d" % i
                                        for i in range(len(banks))))
    lines.append("")

    # The EFFECTS bank has no collection of its own; it borrows the MUSIC
    # collection so that an effect can be auditioned over a music bed. Its
    # entry points at the music collection rather than at zero, so that a stray
    # read can never hand famistudio_init a null pointer.
    def data_sym(bank):
        return bank["data_symbol"] or banks[bed_bank]["data_symbol"]

    lines.append("lab_bank_data_lo:")
    lines.append("\t.byte " + ", ".join("<%s" % data_sym(b) for b in banks))
    lines.append("lab_bank_data_hi:")
    lines.append("\t.byte " + ", ".join(">%s" % data_sym(b) for b in banks))
    lines.append("")

    # ---- the flat item tables -------------------------------------------
    names, infos = [], []
    n = 0
    for bank in banks:
        for _item in bank["items"]:
            names.append("lab_item_name_%d" % n)
            infos.append("lab_item_info_%d" % n)
            n += 1
    for label, table in (("lab_item_name", names), ("lab_item_info", infos)):
        for half, op in (("lo", "<"), ("hi", ">")):
            lines.append("%s_%s:" % (label, half))
            for i in range(0, len(table), 8):
                lines.append("\t.byte " + ", ".join(
                    "%s%s" % (op, sym) for sym in table[i:i + 8]))
    lines.append("")

    lines.append("lab_status_rows:")
    for i in range(len(STATUS_ROWS)):
        lines.append("\t.word lab_status_row_%d" % i)
    lines.append("")

    lines.append("lab_static_rows:")
    for addr, _text in STATIC_ROWS:
        lines.append("\t.byte $%02X, $%02X" % (addr >> 8, addr & 0xFF))
    lines.append("")

    # ---- the rows themselves ---------------------------------------------
    for i, bank in enumerate(banks):
        lines.extend(row_bytes(
            "lab_bank_row_%d" % i,
            "  BANK %d/%d  %s" % (i + 1, len(banks), bank["title"]),
            "bank %d" % i))
    lines.append("")

    n = 0
    for bank in banks:
        count = len(bank["items"])
        for j, item in enumerate(bank["items"]):
            lines.extend(row_bytes(
                "lab_item_name_%d" % n,
                "  %02d/%02d %s" % (j + 1, count, item["name"]),
                "%s: %s" % (bank["title"], item["id"])))
            lines.extend(row_bytes("lab_item_info_%d" % n,
                                   "       %s" % item["info"]))
            n += 1
    lines.append("")

    for i, text in enumerate(STATUS_ROWS):
        lines.extend(row_bytes("lab_status_row_%d" % i, text))
    lines.append("")

    lines.append("lab_static_text:")
    for i, (_addr, text) in enumerate(STATIC_ROWS):
        lines.append("\t; row %d: %r" % (i, text))
        data = tiles(text)
        for k in range(0, WIDTH, 16):
            lines.append("\t.byte " + ", ".join("$%02X" % b
                                                for b in data[k:k + 16]))

    return "\n".join(lines) + "\n"


def run(cmd):
    proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    if proc.returncode != 0:
        sys.stderr.write("FAILED: %s\n%s%s"
                         % (" ".join(map(str, cmd)), proc.stdout, proc.stderr))
        raise SystemExit(proc.returncode)
    return proc.stdout


def build(out_name="lab"):
    gen = ROOT / "build/gen/lab"
    gen.mkdir(parents=True, exist_ok=True)

    banks, sfx_library, _library = build_collections()

    sources = []
    for bank in banks:
        if bank["collection"] is None:
            continue
        text = bank["collection"].emit()
        path = gen / ("%s.s" % bank["collection"].name)
        path.write_text(text)
        sources.append(path)

    sfx_source, sfx_index = sfx_library.emit(name="lab")
    sfx_path = gen / "lab_sfx.s"
    # The laboratory imports the effect data under one fixed name.
    sfx_path.write_text(sfx_source.replace("sfx_data_lab", "lab_sfx_data"))
    sources.append(sfx_path)

    tables_path = gen / "lab_tables.s"
    tables_path.write_text(emit_tables(banks))
    sources.append(tables_path)

    run(PY + ["tools/make_font.py", "--asm-out", "build/gen/lab/font.s"])
    sources.append(gen / "font.s")

    cmd = PY + ["tools/build_bench.py", "--name", out_name,
                "--config", "bench/cfg/lab.cfg",
                "--include-dir", "third_party/famistudio",
                "--source", "bench/src/header_lab.s",
                "--source", "bench/src/lab.s"]
    for src in sources:
        cmd += ["--source", str(src.relative_to(ROOT))]
    cmd += ["--source", "bench/src/lab_engine.s"]
    out = run(cmd)

    rom = ROOT / "build/bench" / out_name / (out_name + ".nes")
    print(out.strip())
    return rom, banks, sfx_index


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", default="lab")
    args = ap.parse_args()
    rom, banks, _sfx = build(args.name)
    total = sum(len(b["items"]) for b in banks)
    print("laboratory ROM: %d banks, %d auditionable items"
          % (len(banks), total))
    for i, bank in enumerate(banks):
        print("  bank %d  %-9s %2d item(s)" % (i, bank["title"],
                                              len(bank["items"])))
    print("  %s  %s" % (hashlib.sha256(rom.read_bytes()).hexdigest(),
                        rom.relative_to(ROOT).as_posix()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
