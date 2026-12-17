#!/usr/bin/env python3
"""Machine-readable and human-readable catalogues of the instrument and sound
effect libraries.

HMP-2 section 7 requires both a machine-readable and a human-readable
instrument catalogue, and section 9 the same for effects. They are generated
from the libraries rather than maintained alongside them, so the catalogue
cannot drift from what the compiler actually produces -- a catalogue that
disagrees with the data is worse than none, because the Executive approves
assets by reading it.

Both forms carry the STABLE IDENTIFIER prominently, because HMP-2 section 17
requires the Executive to be able to reference an asset by identifier when
approving, rejecting or requesting refinement.

    python3 -I tools/catalog.py --instruments --effects
"""
import argparse
import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))

from nmt import instrument as inst_mod, sfx as sfx_mod     # noqa: E402

CANDIDATE_NOTICE = (
    "Every asset listed here is an ARTISTIC CANDIDATE pending Executive "
    "approval. Technical acceptance of HMP-2 is not artistic approval of its "
    "instruments, sound effects or demonstration compositions (HMP-2 section "
    "20)."
)


def instrument_markdown(catalog):
    lines = [
        "# Instrument catalogue",
        "",
        "%d instruments, NMT-INST format v%d."
        % (catalog["count"], catalog["instrument_format"]),
        "",
        "> %s" % CANDIDATE_NOTICE,
        "",
        "Approve, reject or request refinement by the **identifier** in the "
        "first column.",
        "",
    ]
    by_wave = {}
    for entry in catalog["instruments"]:
        by_wave.setdefault(entry["wave"], []).append(entry)

    for wave in ("pulse", "triangle", "noise"):
        entries = by_wave.get(wave, [])
        if not entries:
            continue
        lines.append("## %s channel (%d)" % (wave.capitalize(), len(entries)))
        lines.append("")
        if wave == "triangle":
            lines.append(
                "The triangle has no volume control: the runtime writes the "
                "volume envelope into `$4008`, the linear counter load "
                "register, with the halt bit set, so a nonzero value sounds at "
                "full amplitude and only zero is silence. These instruments "
                "differ in DURATION and ARTICULATION, not in loudness.")
            lines.append("")
        if wave == "noise":
            lines.append(
                "A noise instrument's range is in APU PERIOD INDICES 0-15, not "
                "pitches: 0 is the shortest period and the hissiest, 15 the "
                "longest and lowest. `mode 1` selects the 93-step sequence, "
                "which is short enough to be heard as a pitch.")
            lines.append("")
        lines.append("| Identifier | Name | Role | Range | Articulation |")
        lines.append("|---|---|---|---|---|")
        for e in entries:
            if e["range"] is None:
                rng = "-"
            elif e["range_names"]:
                rng = "%s-%s" % tuple(e["range_names"])
            else:
                rng = "%d-%d" % tuple(e["range"])
            lines.append("| `%s` | %s | %s | %s | %s |"
                         % (e["id"], e["name"], e["role"], rng,
                            e["articulation"]))
        lines.append("")

    lines.append("## Definitions")
    lines.append("")
    for e in catalog["instruments"]:
        lines.append("### `%s` -- %s" % (e["id"], e["name"]))
        lines.append("")
        lines.append("%s" % (e["description"] or e["role"]))
        lines.append("")
        lines.append("| Field | Value |")
        lines.append("|---|---|")
        lines.append("| Role | %s |" % e["role"])
        lines.append("| Channels | %s |" % ", ".join(e["channels"]))
        lines.append("| Articulation | %s |" % e["articulation"])
        if e["tags"]:
            lines.append("| Tags | %s |" % ", ".join(e["tags"]))
        for field, value in sorted(e["envelopes"].items()):
            label = "mode" if (field == "duty" and e["wave"] == "noise") \
                else field
            lines.append("| %s envelope | `%s` |" % (label, value))
        lines.append("")
    return "\n".join(lines) + "\n"


def effect_markdown(catalog):
    lines = [
        "# Sound effect catalogue",
        "",
        "%d effects, NMT-SFX format v%d. %d bytes of stream data plus a "
        "%d-byte pointer table."
        % (catalog["count"], catalog["sfx_format"],
           catalog["total_stream_bytes"], catalog["table_bytes"]),
        "",
        "> %s" % CANDIDATE_NOTICE,
        "",
        "## How the runtime decides which sound wins",
        "",
        "Unchanged from the runtime; the toolkit adds no priority system "
        "(HMP-2 section 8).",
        "",
    ]
    for key in ("pulse_and_noise", "triangle", "stream_order", "restoration"):
        lines.append("- **%s** -- %s"
                     % (key.replace("_", " "), catalog["arbitration"][key]))
    lines.append("")
    lines.append(
        "`loudness` below is the band an effect was AUTHORED at and "
        "`stream` is advice to the game integration. Neither is a runtime "
        "mechanism: the runtime compares volume nibbles and stream order, "
        "and that is all.")
    lines.append("")
    lines.append("## Index")
    lines.append("")
    lines.append("The **index** is what `famistudio_sfx_play` takes in A. An "
                 "out-of-range index plays nothing and reports nothing.")
    lines.append("")

    by_category = {}
    for entry in catalog["effects"]:
        by_category.setdefault(entry["category"], []).append(entry)
    for category in sorted(by_category):
        entries = by_category[category]
        lines.append("### %s (%d)" % (category.capitalize(), len(entries)))
        lines.append("")
        lines.append("| Index | Identifier | Name | Role | Channels | Frames | "
                     "Seconds | Bytes | Loudness | Stream |")
        lines.append("|--:|---|---|---|---|--:|--:|--:|---|---|")
        for e in entries:
            lines.append("| %d | `%s` | %s | %s | %s | %d | %.2f | %d | %s | "
                         "%s |"
                         % (e["index"], e["id"], e["name"], e["role"],
                            ", ".join(e["channels"]), e["frames"],
                            e["seconds"], e["bytes"], e["loudness"],
                            e["stream_class"]))
        lines.append("")

    lines.append("## Descriptions")
    lines.append("")
    for e in catalog["effects"]:
        lines.append("### `%s` -- %s (index %d)"
                     % (e["id"], e["name"], e["index"]))
        lines.append("")
        lines.append(e["description"] or e["role"])
        lines.append("")
    return "\n".join(lines) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--instruments", action="store_true")
    ap.add_argument("--effects", action="store_true")
    ap.add_argument("--out", help="JSON output path for the selected catalogue")
    ap.add_argument("--docs-dir", default="docs")
    args = ap.parse_args()
    if not (args.instruments or args.effects):
        args.instruments = args.effects = True

    docs = ROOT / args.docs_dir
    docs.mkdir(parents=True, exist_ok=True)

    if args.instruments:
        catalog = inst_mod.Library.load(ROOT / "instruments").catalog()
        path = ROOT / (args.out or "build/gen/instrument_catalog.json")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(catalog, indent=2, sort_keys=True))
        (docs / "INSTRUMENT_CATALOG.md").write_text(
            instrument_markdown(catalog))
        print("%d instruments -> %s and docs/INSTRUMENT_CATALOG.md"
              % (catalog["count"], path.relative_to(ROOT).as_posix()))

    if args.effects:
        catalog = sfx_mod.SfxLibrary.load(ROOT / "sfx").catalog()
        path = ROOT / ((args.out if args.out and not args.instruments
                        else "build/gen/sfx_catalog.json"))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(catalog, indent=2, sort_keys=True))
        (docs / "SFX_CATALOG.md").write_text(effect_markdown(catalog))
        print("%d effects -> %s and docs/SFX_CATALOG.md"
              % (catalog["count"], path.relative_to(ROOT).as_posix()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
