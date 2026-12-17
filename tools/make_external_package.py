#!/usr/bin/env python3
"""Assemble the external FamiStudio qualification package.

HMP-4-R1 §5. The application cannot be executed in the engineering environment,
so the Executive may perform application-level verification on a compatible
computer. This builds a self-contained package for that.

It is written to MINIMISE EXECUTIVE WORK (§5): the checklist is short, the
comparisons are automated by a script included in the package, and nothing asks
the Executive to read source code or compare hexadecimal. What cannot be
automated -- opening a file in a GUI and editing a note -- is given as numbered
steps with the expected result stated, so a deviation is recognisable without
knowing anything about the format.
"""
import argparse
import hashlib
import json
import pathlib
import shutil
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from nmt import instrument as inst_mod                          # noqa: E402

PY = [sys.executable, "-I"]


def sha256(path):
    return hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest()


def _git_revision():
    try:
        proc = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT,
                              capture_output=True, text=True)
        return proc.stdout.strip() if proc.returncode == 0 else "(unknown)"
    except OSError:
        return "(unknown)"


def build(out_name="build/external_qualification"):
    out = ROOT / out_name
    if out.exists():
        shutil.rmtree(out)
    (out / "interchange").mkdir(parents=True)
    (out / "sources").mkdir(parents=True)
    (out / "tools").mkdir(parents=True)
    (out / "return").mkdir(parents=True)

    files = []

    def take(src, rel):
        src = pathlib.Path(src)
        if not src.exists():
            return None
        dst = out / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
        files.append({"path": rel, "bytes": dst.stat().st_size,
                      "sha256": sha256(dst)})
        return dst

    # The interchange files this qualification was performed on, so the
    # Executive's run starts from exactly these bytes.
    for path in sorted((ROOT / "build/interchange").glob("*.txt")):
        take(path, "interchange/%s" % path.name)
    for path in sorted((ROOT / "music").glob("demo_*.nmt")):
        take(path, "sources/%s" % path.name)
    for path in sorted((ROOT / "instruments").glob("*.nmtinst")):
        take(path, "sources/instruments/%s" % path.name)

    # The comparison the Executive runs on whatever FamiStudio exports. It is a
    # thin wrapper so the instruction is one command, not a Python lesson.
    verify = out / "tools/verify_returned.sh"
    verify.write_text(
        "#!/bin/sh\n"
        "# Compare a file FamiStudio exported against the original.\n"
        "#   ./verify_returned.sh returned.txt ../sources/demo_village.nmt\n"
        "# Run from the toolkit checkout, with this package beside it.\n"
        "set -e\n"
        "[ $# -eq 2 ] || { echo 'usage: verify_returned.sh RETURNED.txt "
        "ORIGINAL.nmt'; exit 2; }\n"
        'python3 -I nmt-cli.py import-fstext "$1" -o /tmp/returned.json '
        '--json-out /tmp/returned_diag.json\n'
        'python3 -I nmt-cli.py compare "$2" /tmp/returned.json\n')
    verify.chmod(0o755)
    files.append({"path": "tools/verify_returned.sh",
                  "bytes": verify.stat().st_size, "sha256": sha256(verify)})

    library = inst_mod.Library.load(ROOT / "instruments")
    manifest = {
        "package": "HMP-4 external FamiStudio qualification",
        "source_revision": _git_revision(),
        "why": "The FamiStudio application could not be executed in the "
               "engineering environment: the Linux build requires GLIBC 2.33 "
               "and 2.34 against a host at 2.26, the .NET 8 runtime it needs "
               "is absent, and installing one requires root. See "
               "docs/evidence/hmp4/WP_A_BLOCKED.json.",
        "recommended_application_version": {
            "version": "4.5.5",
            "why_this_one": "The vendored sound engine is FamiStudio "
                            "5695ff65d22acbc40f862c5142a643e5ccb8c9bc, and the "
                            "exporter writes Version=\"4.5.5\" to match the "
                            "text format that revision reads. A NEWER "
                            "APPLICATION IS NOT ASSUMED COMPATIBLE: HMP-4 "
                            "section 5 requires the boundary to be qualified "
                            "rather than guessed, so please report the exact "
                            "version used.",
            "official_download": "https://famistudio.org/ (or the GitHub "
                                 "releases page for BleuBleu/FamiStudio). "
                                 "Use an official release only.",
            "licence": "FamiStudio is MIT-licensed; the sound engine vendored "
                       "here carries its LICENSE at "
                       "third_party/famistudio/LICENSE.",
        },
        "platform_requirements": {
            "macos": "FamiStudio ships a native macOS build. On Apple "
                     "silicon it runs under Rosetta or natively depending on "
                     "the release; either is acceptable for this "
                     "qualification. No .NET install is needed -- the macOS "
                     "build is self-contained.",
            "windows": "A self-contained build is published; no .NET install "
                       "is needed.",
            "linux": "Requires .NET 8.0 and GLIBC 2.33 or newer, which is the "
                     "combination this engineering host cannot provide.",
            "note": "The macOS build is the lowest-effort route and is "
                    "recommended.",
        },
        "contents": {
            "interchange/": "the toolkit-generated FamiStudio Text files this "
                            "qualification was performed on",
            "sources/": "the original compositions and the instrument library",
            "tools/verify_returned.sh": "one command to compare a file "
                                        "FamiStudio exported against its "
                                        "original",
            "return/": "put exported files here and return the directory",
        },
        "files": files,
        "file_count": len(files),
    }
    (out / "MANIFEST.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True))

    checksums = ["# SHA-256 of every file in this package", "", "```"]
    checksums += ["%s  %s" % (f["sha256"], f["path"]) for f in files]
    checksums.append("```")
    (out / "CHECKSUMS.md").write_text("\n".join(checksums) + "\n")

    (out / "README.md").write_text(_readme(manifest, library))
    return manifest


def _readme(manifest, library):
    rec = manifest["recommended_application_version"]
    return """# FamiStudio application qualification — Executive checklist

The engineering environment **cannot run FamiStudio**: its Linux build needs
GLIBC 2.33/2.34 against a host at 2.26, the .NET 8 runtime is absent, and
installing one needs root. Everything in this milestone is therefore
**FORMAT-VERIFIED** — checked against FamiStudio's own documented reader, line
by line — and **not APPLICATION-VERIFIED**. This package closes that gap.

**You do not need to read any source code or compare any hexadecimal.**

## What to install

**FamiStudio %s** — %s

> %s

On **macOS** the build is self-contained: download, open, done. No .NET
install. This is the lowest-effort route and the one we recommend.

Please note the **exact version** you used and put it in your reply.

## The checklist

Allow about twenty minutes. Steps 1–3 are the ones that matter most; if any of
them fails, stop and tell us — that is the answer we need.

### 1. Does a toolkit file open at all?  *(the central question)*

1. Launch FamiStudio.
2. **File → Open**, choose `interchange/demo_village.txt`.
3. **Expected:** the project opens and shows a song called *Hearthlight* with
   four channels carrying notes — Square 1, Square 2, Triangle and Noise.

**If it refuses to open, or opens empty, stop here and tell us what it said.**
That is the single most valuable result in this package. Until recently every
file this toolkit produced carried a malformed attribute that would have made
FamiStudio reject it outright; we found and fixed that by reading FamiStudio's
own parser, but we have never watched the application accept a file.

### 2. Does it sound right?

4. Press play.
5. **Expected:** a gentle, consonant village tune — a flute-like melody over a
   warm harmony, a walking bass and a very quiet tick on the noise channel. It
   loops.

### 3. Do the instruments look right?

6. Open the instrument list.
7. **Expected:** four instruments named `lead.flute`, `harmony.warm`,
   `bass.walking` and `perc.tick`, each with a volume envelope, and
   `lead.flute` also with a pitch envelope sixteen steps long.

### 4. Edit something, then export

8. Change **one melody note** on Square 1 to a different pitch.
9. Change **one note's length**.
10. **File → Export → FamiStudio Text**, save into `return/`, keeping the name
    `demo_village_edited.txt`.

### 5. Repeat for one more file

11. Do steps 1, 2 and 4 for `interchange/demo_battle.txt` — the busiest
    arrangement, with a full drum kit — saving as
    `return/demo_battle_edited.txt`.

### 6. Optional, and genuinely useful: compose something

12. Create a **short original piece** in FamiStudio — eight bars is plenty,
    2A03 only, no expansion audio.
13. Export it as FamiStudio Text into `return/famistudio_original.txt`.

This is the only way to qualify the FamiStudio-first authoring direction, and
we cannot do it ourselves.

## What to send back

The whole `return/` directory. Nothing else is needed.

If you would like to check your own work first, from a toolkit checkout with
this package beside it:

```
tools/verify_returned.sh return/demo_village_edited.txt sources/demo_village.nmt
```

It prints the musical differences between what you exported and the original —
your two deliberate edits should appear, and nothing else should.

## What we will do with it

Every returned file goes through the toolkit's semantic comparison, production
compiler, CPU qualification and playback oracles. We will report which of your
edits survived, whether anything else changed, and whether the material still
passes the production profile.

## Please also tell us

- The exact FamiStudio version and your operating system.
- Anything FamiStudio warned about on import or export.
- Anything that looked wrong but still worked.

A failure here is a **useful result**, not a problem. The whole point of this
package is to find out what the application actually does, rather than what its
source code says it should.
""" % (rec["version"], rec["official_download"], rec["why_this_one"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="build/external_qualification")
    args = ap.parse_args()
    manifest = build(args.out)
    print("external qualification package: %d files in %s"
          % (manifest["file_count"], args.out))
    print("  recommended application version %s"
          % manifest["recommended_application_version"]["version"])
    print("  README.md is the Executive checklist; no source reading required")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
