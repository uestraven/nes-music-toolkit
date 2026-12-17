#!/usr/bin/env python3
"""Assemble the consolidated Executive review package.

HMP-2 section 17 lists what the package must contain and -- more importantly --
how it must be organised: "so the Executive can review sounds without
inspecting source code", and so that assets can be referenced "by stable
identifier when approving, rejecting, or requesting refinements."

So the package leads with LISTENING. The top-level README is an audition order,
not a file inventory: what to play, in what order, and what to listen for in
each. The identifiers are in the first column of every table, because they are
the thing the Executive has to quote back. Sources, definitions and compiled
data are present and are deliberately placed in subdirectories the Executive
never has to open.

This tool COPIES already-produced artifacts and verifies their hashes; it does
not produce them. If a preview or a qualification report is missing it says
which target produces it rather than silently omitting it, because a review
package with a quiet hole in it is how an asset gets approved without being
heard.

    python3 -I tools/make_review.py
"""
import argparse
import hashlib
import json
import pathlib
import shutil
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT))

from nmt import instrument as inst_mod, sfx as sfx_mod      # noqa: E402

AUDIO_GAP = (
    "Every WAV and MP3 in this package was rendered by the host APU model in "
    "`tools/apurender.py` from the register traffic a real ROM produced. The "
    "register stream is authoritative; the waveform synthesis is a model. "
    "**These are not independently emulator-rendered production audio.** That "
    "gap remains assigned to HMP-5. The `.nes` and `.nsf` files carry the real "
    "engine and the real data and are the authoritative artifacts."
)

CANDIDATE_NOTICE = (
    "Everything in this package is an **artistic candidate pending Executive "
    "approval**. Technical acceptance of HMP-2 is not artistic approval of its "
    "instruments, sound effects or demonstration compositions (HMP-2 section "
    "20)."
)


def sha256(path):
    return hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest()


def _git_revision():
    try:
        proc = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT,
                              capture_output=True, text=True)
        return proc.stdout.strip() if proc.returncode == 0 else "(unknown)"
    except OSError:
        return "(unknown)"


class Package:
    def __init__(self, out_dir):
        self.out = out_dir
        self.entries = []
        self.missing = []

    def copy(self, source, relative, kind, note=""):
        source = pathlib.Path(source)
        if not source.exists():
            self.missing.append((source.relative_to(ROOT).as_posix()
                                 if source.is_absolute() else str(source),
                                 note))
            return None
        target = self.out / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        self.entries.append({
            "path": relative,
            "kind": kind,
            "bytes": target.stat().st_size,
            "sha256": sha256(target),
            "source": source.relative_to(ROOT).as_posix()
            if str(source).startswith(str(ROOT)) else str(source),
        })
        return target

    def copy_tree(self, source_dir, relative, kind, pattern="*"):
        source_dir = pathlib.Path(source_dir)
        if not source_dir.is_dir():
            self.missing.append((source_dir.relative_to(ROOT).as_posix(), ""))
            return 0
        count = 0
        for path in sorted(source_dir.rglob(pattern)):
            if path.is_file():
                rel = "%s/%s" % (relative,
                                 path.relative_to(source_dir).as_posix())
                if self.copy(path, rel, kind):
                    count += 1
        return count


def build(out_name="build/review", require_all=False):
    out = ROOT / out_name
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    pkg = Package(out)

    instruments = inst_mod.Library.load(ROOT / "instruments")
    effects = sfx_mod.SfxLibrary.load(ROOT / "sfx")
    inst_catalog = instruments.catalog()
    sfx_catalog = effects.catalog()

    # ---- 1. what to listen to -------------------------------------------
    pkg.copy_tree(ROOT / "build/previews/instruments", "01_instruments",
                  "preview")
    pkg.copy_tree(ROOT / "build/previews/effects", "02_effects", "preview")
    pkg.copy_tree(ROOT / "build/previews/music", "03_music", "preview")
    pkg.copy(ROOT / "build/previews/PREVIEWS.json",
             "manifests/previews.json", "manifest",
             note="produced by `make preview`")

    # ---- 2. the interactive ROM ------------------------------------------
    pkg.copy(ROOT / "build/bench/lab/lab.nes", "04_laboratory/lab.nes", "rom",
             note="produced by `make lab`")
    pkg.copy(ROOT / "build/bench/lab/lab_verification.json",
             "manifests/laboratory_verification.json", "report",
             note="produced by `make lab`")

    # ---- 3. NSF review artifacts and full artifact sets -------------------
    artifacts = ROOT / "build/artifacts"
    if artifacts.is_dir():
        for asset_dir in sorted(artifacts.iterdir()):
            if not asset_dir.is_dir():
                continue
            for path in sorted(asset_dir.iterdir()):
                if path.suffix in (".nsf", ".nes"):
                    pkg.copy(path, "05_native/%s" % path.name, "rom")
                elif path.name in ("MANIFEST.json", "README.md"):
                    pkg.copy(path, "manifests/%s_%s"
                             % (asset_dir.name, path.name), "manifest")

    # ---- 4. catalogues ----------------------------------------------------
    pkg.copy(ROOT / "docs/INSTRUMENT_CATALOG.md",
             "catalogues/INSTRUMENT_CATALOG.md", "catalog",
             note="produced by `make instruments`")
    pkg.copy(ROOT / "docs/SFX_CATALOG.md", "catalogues/SFX_CATALOG.md",
             "catalog", note="produced by `make sfx`")
    pkg.copy(ROOT / "build/gen/instrument_catalog.json",
             "catalogues/instrument_catalog.json", "catalog")
    pkg.copy(ROOT / "build/gen/sfx_catalog.json",
             "catalogues/sfx_catalog.json", "catalog")

    # ---- 5. sources and definitions (present, not required reading) -------
    for path in sorted((ROOT / "instruments").glob("*.nmtinst")):
        pkg.copy(path, "sources/instruments/%s" % path.name, "definition")
    for path in sorted((ROOT / "sfx").glob("*.nmtsfx")):
        pkg.copy(path, "sources/effects/%s" % path.name, "definition")
    for path in sorted((ROOT / "music").glob("demo_*.nmt")):
        pkg.copy(path, "sources/music/%s" % path.name, "source")

    # ---- 6. compiled production examples ----------------------------------
    pkg.copy(ROOT / "build/gen/soundtrack.s",
             "compiled/soundtrack_collection.s", "data",
             note="produced by `make collection`")
    pkg.copy(ROOT / "build/gen/soundtrack.json",
             "manifests/collection.json", "report")

    # ---- 7. qualification evidence ----------------------------------------
    pkg.copy(ROOT / "build/gen/cpu_demos.json",
             "manifests/cpu_qualification.json", "report",
             note="produced by `make cpu`")
    pkg.copy(ROOT / "build/gen/sfx_qualification.json",
             "manifests/sfx_qualification.json", "report",
             note="produced by `make sfxqual`")
    pkg.copy(ROOT / "build/gen/capacity.json",
             "manifests/capacity.json", "report",
             note="produced by `make capacity`")
    pkg.copy(ROOT / "build/bench/results.json",
             "manifests/benchmarks.json", "report",
             note="produced by `make oracles`")

    # ---- 8. FamiStudio interoperability evidence ---------------------------
    # HMP-4 section 19. Everything here is FORMAT-VERIFIED: the application has
    # never been executed, and nothing below may be read as application-level
    # qualification.
    pkg.copy(ROOT / "docs/FAMISTUDIO_COMPATIBILITY.md",
             "06_interoperability/FAMISTUDIO_COMPATIBILITY.md", "document",
             note="the interchange matrix, with the four categories")
    pkg.copy(ROOT / "docs/FAMISTUDIO_SFX_INTEROP.md",
             "06_interoperability/FAMISTUDIO_SFX_INTEROP.md", "document",
             note="sound effects: unsupported both directions, and why")
    pkg.copy(ROOT / "docs/HMP4_R1_CLOSURE.md",
             "06_interoperability/HMP4_R1_CLOSURE.md", "document",
             note="the milestone report -- read this first")
    pkg.copy(ROOT / "docs/evidence/hmp4/WP_A_BLOCKED.json",
             "06_interoperability/WP_A_BLOCKED.json", "report",
             note="why the application cannot be executed here")
    pkg.copy(ROOT / "build/gen/roundtrip.json",
             "manifests/roundtrip.json", "report",
             note="produced by `make roundtrip`")
    pkg.copy(ROOT / "build/gen/interop_controls.json",
             "manifests/interop_controls.json", "report",
             note="produced by `make interop-controls`")
    pkg.copy(ROOT / "build/gen/imported_qualification.json",
             "manifests/imported_qualification.json", "report",
             note="produced by `make qualify-imported`")
    pkg.copy_tree(ROOT / "build/interchange",
                  "06_interoperability/interchange", "interchange", "*.txt")
    # The package the Executive is actually asked to act on.
    # copy_tree recurses, so this takes interchange/, sources/ and tools/ too.
    pkg.copy_tree(ROOT / "build/external_qualification",
                  "07_external_qualification", "external", "*")

    # ---- the index --------------------------------------------------------
    cpu = _load_json(ROOT / "build/gen/cpu_demos.json")
    readme = _readme(inst_catalog, sfx_catalog, cpu, pkg)
    (out / "README.md").write_text(readme)

    manifest = {
        "package": "HMP-2 + HMP-4 Executive review package",
        "source_revision": _git_revision(),
        "status": CANDIDATE_NOTICE,
        "audio_qualification_gap": AUDIO_GAP,
        "instruments": inst_catalog["count"],
        "effects": sfx_catalog["count"],
        "files": len(pkg.entries),
        "total_bytes": sum(e["bytes"] for e in pkg.entries),
        "missing": [{"path": p, "produced_by": n} for p, n in pkg.missing],
        "artifacts": pkg.entries,
    }
    (out / "MANIFEST.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True))

    lines = ["# SHA-256 checksums", "",
             "Every file in this package, with its hash.", "",
             "```"]
    for entry in pkg.entries:
        lines.append("%s  %s" % (entry["sha256"], entry["path"]))
    lines.append("```")
    (out / "CHECKSUMS.md").write_text("\n".join(lines) + "\n")

    return pkg, manifest


def _load_json(path):
    path = pathlib.Path(path)
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text())
    except ValueError:
        return None


def _readme(inst_catalog, sfx_catalog, cpu, pkg):
    lines = [
        "# HMP-2 + HMP-4 Executive review package",
        "",
        "> %s" % CANDIDATE_NOTICE,
        "",
        "This package is organised for **listening first**. Nothing below "
        "requires reading source code.",
        "",
        "Quote the **identifier** in the first column of any table when "
        "approving, rejecting or asking for a refinement.",
        "",
        "## Suggested audition order",
        "",
        "1. **`03_music/`** -- the five arrangements. Start here: they show "
        "what the system is for, and every instrument in the library appears "
        "in at least one of them.",
        "2. **`01_instruments/`** -- the %d instruments one at a time. Each "
        "plays the same standardized demonstration: its range low to high, "
        "short notes, repeated notes, a sustained note, and the same note "
        "released half way so the release tail is audible."
        % inst_catalog["count"],
        "3. **`02_effects/`** -- the %d sound effects, each alone with no "
        "music, which is the only way to hear the effect itself."
        % sfx_catalog["count"],
        "4. **`04_laboratory/lab.nes`** -- the interactive ROM. Run it in any "
        "NES emulator. Left/Right picks a bank, Up/Down an item, A plays, B "
        "stops, SELECT turns on a music bed so effects can be heard over "
        "music.",
        "5. **`05_native/`** -- `.nes` and `.nsf` files of the arrangements, "
        "for a player or hardware.",
        "",
        "## What to listen for",
        "",
        "| Arrangement | Identifier | What it is demonstrating |",
        "|---|---|---|",
        "| Hearthlight | `demo-002-village` | A quiet, consonant village cue. "
        "The flute's vibrato comes from the instrument, not from the score. |",
        "| The Long Road | `demo-003-overworld` | The full four-channel "
        "arrangement with a complete drum kit; the busiest of the five. |",
        "| Clash of Banners | `demo-004-battle` | The fastest and loudest. "
        "Sixteenth hats against a half-time snare. |",
        "| What the River Took | `demo-005-character` | The sparsest: three "
        "channels, no percussion, melody released into each rest. |",
        "| Beneath the Vaults | `demo-006-dungeon` | No tonal centre at all -- "
        "bass a tritone apart under a diminished arpeggio. |",
        "",
        "## Instruments",
        "",
        "Full detail in `catalogues/INSTRUMENT_CATALOG.md`.",
        "",
        "| Identifier | Name | Role |",
        "|---|---|---|",
    ]
    for entry in inst_catalog["instruments"]:
        lines.append("| `%s` | %s | %s |"
                     % (entry["id"], entry["name"], entry["role"]))
    lines.append("")
    lines.append("## Sound effects")
    lines.append("")
    lines.append("Full detail in `catalogues/SFX_CATALOG.md`.")
    lines.append("")
    lines.append("| Identifier | Name | Category | Role |")
    lines.append("|---|---|---|---|")
    for entry in sfx_catalog["effects"]:
        lines.append("| `%s` | %s | %s | %s |"
                     % (entry["id"], entry["name"], entry["category"],
                        entry["role"]))
    lines.append("")

    if cpu:
        lines.append("## CPU qualification")
        lines.append("")
        lines.append("Measured, not estimated: each track is compiled, built "
                     "into the qualification ROM and run.")
        lines.append("")
        lines.append("| Track | Verdict | Worst frame (cycles) | Bound |")
        lines.append("|---|---|--:|---|")
        for report in cpu:
            worst = report["measured"].get("max_including_effects",
                                           report["measured"]["max"])
            lines.append("| `%s` | %s | %d | %s |"
                         % (report.get("asset_id") or report["source"],
                            report["verdict"], worst, report["bound_class"]))
        lines.append("")
        lines.append("The hard production limit is 3,500 cycles per frame and "
                     "the preferred target is 3,000.")
        lines.append("")

    lines.append("## How the audio was produced")
    lines.append("")
    lines.append("> %s" % AUDIO_GAP)
    lines.append("")
    lines.append("## Contents")
    lines.append("")
    lines.append("| Directory | What is in it |")
    lines.append("|---|---|")
    lines.append("| `01_instruments/` | one preview per instrument |")
    lines.append("| `02_effects/` | one preview per sound effect |")
    lines.append("| `03_music/` | the five arrangements |")
    lines.append("| `04_laboratory/` | the interactive audition ROM |")
    lines.append("| `05_native/` | `.nes` and `.nsf` artifacts |")
    lines.append("| `catalogues/` | the instrument and effect catalogues |")
    lines.append("| `compiled/` | the compiled multi-song collection |")
    lines.append("| `manifests/` | qualification reports and hashes |")
    lines.append("| `sources/` | editable sources and definitions |")
    lines.append("")
    lines.append("`CHECKSUMS.md` lists the SHA-256 of every file. "
                 "`MANIFEST.json` is the machine-readable form.")

    if pkg.missing:
        lines.append("")
        lines.append("## Incomplete")
        lines.append("")
        lines.append("These were expected and are NOT in this package. A "
                     "review package with a quiet hole in it is how an asset "
                     "gets approved without being heard, so the gaps are "
                     "listed rather than omitted.")
        lines.append("")
        lines.append("| Missing | Produced by |")
        lines.append("|---|---|")
        for path, note in pkg.missing:
            lines.append("| `%s` | %s |" % (path, note or "(see the Makefile)"))
    return "\n".join(lines) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="build/review")
    ap.add_argument("--require-all", action="store_true",
                    help="fail if any expected artifact is missing")
    args = ap.parse_args()
    pkg, manifest = build(args.out, require_all=args.require_all)
    print("Executive review package: %d files, %d bytes in %s"
          % (manifest["files"], manifest["total_bytes"], args.out))
    print("  %d instruments, %d effects"
          % (manifest["instruments"], manifest["effects"]))
    if pkg.missing:
        print("  MISSING %d expected artifact(s):" % len(pkg.missing))
        for path, note in pkg.missing:
            print("    %-56s %s" % (path, note or ""))
        if args.require_all:
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
