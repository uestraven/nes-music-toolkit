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
        "# With one argument it imports and validates only -- use that for a\n"
        "# composition FamiStudio authored, which has no toolkit original.\n"
        "case $# in\n"
        "  1|2) ;;\n"
        "  *) echo 'usage: verify_returned.sh RETURNED.txt [ORIGINAL.nmt]'; "
        "exit 2 ;;\n"
        "esac\n"
        'python3 -I nmt-cli.py import-fstext "$1" -o /tmp/returned.json '
        '--json-out /tmp/returned_diag.json\n'
        'if [ $# -eq 1 ]; then\n'
        '  echo "imported and validated; no toolkit original to compare '
        'against"\n'
        '  exit 0\n'
        'fi\n'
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
        "expected_return": {
            "return/demo_village_unmodified.txt": {
                "step": 4,
                "required": True,
                "purpose": "application-generated round-trip baseline: "
                           "opened and exported with no edit, so any "
                           "difference is attributable to FamiStudio alone",
                "expected_result": "no musical differences from "
                                   "interchange/demo_village.txt",
            },
            "return/demo_village_edited.txt": {
                "step": 5,
                "required": True,
                "purpose": "does a deliberate edit survive export",
                "expected_result": "exactly the two deliberate edits, and "
                                   "nothing else",
            },
            "return/demo_battle_unmodified.txt": {
                "step": 6, "required": True,
                "purpose": "the same baseline on the busiest arrangement",
                "expected_result": "no musical differences",
            },
            "return/demo_battle_edited.txt": {
                "step": 6, "required": True,
                "purpose": "the same edit test on the busiest arrangement",
                "expected_result": "exactly the deliberate edits",
            },
            "return/famistudio_original.txt": {
                "step": 7,
                "required": True,
                "purpose": "qualifies the REVERSE authoring direction -- "
                           "music authored in FamiStudio first. Nothing in "
                           "interchange/ can do this, because the toolkit "
                           "wrote all of it.",
                "expected_result": "imports, validates and compiles",
                "if_not_supplied": "the FamiStudio-first authoring direction "
                                   "is recorded as UNQUALIFIED and NMT-MML "
                                   "remains the only qualified authoring "
                                   "path. It is not assumed to work.",
            },
        },
        "classification": "BLOCKED until these artifacts are returned; "
                          "FORMAT-VERIFIED is the most any row in "
                          "docs/FAMISTUDIO_COMPATIBILITY.md can claim today",
        "files": files,
        "file_count": len(files),
    }
    (out / "MANIFEST.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True))

    # README and MANIFEST are written first so that CHECKSUMS can cover them:
    # a package whose instructions are not hashed is not self-verifying.
    (out / "README.md").write_text(_readme(manifest, library))

    checksums = ["# SHA-256 of every file in this package",
                 "",
                 "Covers every file except this one, which cannot hash",
                 "itself. Verify from the package root with:",
                 "",
                 "```",
                 "grep -E '^[0-9a-f]{64}  ' CHECKSUMS.md | sha256sum -c -",
                 "```",
                 "",
                 "```"]
    hashed = [f["path"] for f in files] + ["MANIFEST.json", "README.md"]
    checksums += ["%s  %s" % (sha256(out / rel), rel)
                  for rel in sorted(hashed)]
    checksums.append("```")
    (out / "CHECKSUMS.md").write_text("\n".join(checksums) + "\n")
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

Allow about thirty minutes. Steps 1–3 are the ones that matter most; if any of
them fails, stop and tell us — that is the answer we need. **Step 4 must happen
before step 5**, and **step 7 is required**; both are explained where they
appear.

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

### 4. Export it straight back, WITHOUT changing anything  *(do this before editing)*

8. **Do not edit. Do not touch a note.**
9. **File → Export → FamiStudio Text**, save into `return/` as
   `demo_village_unmodified.txt`.

**Please do this before step 5, and please do not skip it.** It is the single
most informative file in the whole package, because it isolates what the
application itself does to a project when it merely reads and writes it. Any
difference between what we sent and what comes back is attributable to
FamiStudio alone — not to an edit, and not to our tools. That is the
application-generated round-trip baseline, and without it an edited file
cannot be interpreted: we would not know whether a change came from your edit
or from the application.

### 5. Now edit something, and export again

10. Change **one melody note** on Square 1 to a different pitch.
11. Change **one note's length**.
12. **File → Export → FamiStudio Text**, save into `return/` as
    `demo_village_edited.txt`.

### 6. Repeat both exports for one more file

13. Do steps 1, 2, 4 and 5 for `interchange/demo_battle.txt` — the busiest
    arrangement, with a full drum kit — saving
    `return/demo_battle_unmodified.txt` **and**
    `return/demo_battle_edited.txt`.

### 7. REQUIRED: compose something short in FamiStudio

14. Create a **short original piece** in FamiStudio — eight bars is plenty,
    2A03 only (Square 1, Square 2, Triangle, Noise), no expansion audio, no
    DPCM samples.
15. Export it as FamiStudio Text into `return/famistudio_original.txt`.

**This step is required, not optional.** It is the only way to qualify the
reverse authoring direction — music authored in FamiStudio first and brought
into the toolkit — and we cannot do it ourselves, because we cannot run the
application. Every file in `interchange/` was written by the toolkit, so a
round trip of one proves only that we can read our own output back.

**If this step cannot be completed**, say so plainly and return the rest. The
FamiStudio-first authoring direction will then be recorded as **UNQUALIFIED**
rather than assumed to work, and the toolkit will keep NMT-MML as the only
qualified authoring path until it can be tested. An honest "not done" is
useful; a silent omission is not.

## What to send back

The whole `return/` directory. Nothing else is needed.

If you would like to check your own work first, from a toolkit checkout with
this package beside it:

```
tools/verify_returned.sh return/demo_village_unmodified.txt sources/demo_village.nmt
tools/verify_returned.sh return/demo_village_edited.txt     sources/demo_village.nmt
```

The **unmodified** export should show no musical differences at all. If it
shows some, that is a finding about the application and exactly what we are
looking for. The **edited** export should show your two deliberate edits and
nothing else.

## What we will do with it

Every returned file goes through the toolkit's semantic comparison, production
compiler, CPU qualification and playback oracles. We will report which of your
edits survived, whether anything else changed, and whether the material still
passes the production profile.

Specifically:

- the **unmodified** exports establish what the application does on its own, so
  that everything else can be read against them;
- the **edited** exports show whether a real editing session survives the round
  trip;
- your **original composition** qualifies the reverse authoring direction, and
  is the only artifact that can.

Results that pass become **APPLICATION-VERIFIED** in
`docs/FAMISTUDIO_COMPATIBILITY.md`. Results that fail are recorded as failures.
Anything not returned stays **BLOCKED** or **UNQUALIFIED** — we will not
promote a row on the strength of the others.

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
