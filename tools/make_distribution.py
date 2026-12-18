#!/usr/bin/env python3
"""HMP-5 WP M -- the Executive distribution package.

    python3 -I tools/make_distribution.py [--out build/dist]

WHAT IS IN IT: the shared toolkit, the demonstration compositions, the
instrument libraries, the vendored playback-backend source, a platform
launcher, installation instructions and a SHA-256 manifest.

WHAT IS *NOT* IN IT, AND WHY

No compiled binary. The playback library and the assembler are built on the
target machine by `install.sh`, for one reason that is not negotiable: a
binary built on this Linux host would not run on macOS, and shipping one that
silently failed to load would be worse than shipping none. The build is two
commands and the script runs them.

PLATFORM-SPECIFIC CONTENT IS LIMITED to the launcher and the dependency notes,
both generated from `nmt/platform.py`. The toolkit itself is byte-identical on
every platform -- the amendment's rule, and this script is where it would be
broken first if it were going to be.
"""
import argparse
import hashlib
import json
import pathlib
import shutil
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))

from nmt import platform as plat                                # noqa: E402

# The shared toolkit: identical on every platform.
SHARED = [
    "nmt-cli.py", "Makefile",
    "nmt/", "tools/", "bench/", "instruments/", "music/", "sfx/",
    "third_party/", "tests/",
]
SKIP_DIRS = {"__pycache__", ".git", "build"}
DOCS = [
    "docs/NMT_STUDIO_USER_GUIDE.md",
    "docs/NMT_STUDIO_INSTALLATION.md",
    "docs/PLAYBACK_BACKENDS.md",
    "docs/AUDIO_FIDELITY_QUALIFICATION.md",
    "docs/CHANNEL_ISOLATION.md",
    "docs/MUSIC_COMMISSIONING_WORKFLOW.md",
    "docs/LICENSES.md",
]

INSTALL_SH = """#!/bin/sh
# NMT Studio -- one-time setup. Builds the playback backend from the vendored
# source, because a binary built elsewhere would not run here.
set -e
cd "$(dirname "$0")"

echo "== checking Python =="
python3 --version

echo "== building the playback backend (Game Music Emu, LGPL 2.1) =="
python3 -I tools/build_gme.py

echo "== checking the assembler =="
if python3 -I -c "import sys,pathlib;sys.path.insert(0,'.');\\
from nmt import platform as p;\\
sys.exit(0 if pathlib.Path(p.find_tool('ca65')).exists() else 1)"; then
  echo "   found"
else
  cat <<'EOT'
   NOT FOUND.

   cc65 2.19 is needed to compile a composition into playable audio. Install
   it and re-run this script, or set CA65 and LD65 to its binaries.

       macOS:  brew install cc65
       Linux:  your package manager, or build from the pinned tarball

   Everything except audio works without it.
EOT
fi

echo
echo "== ready =="
python3 -I -c "import sys;sys.path.insert(0,'.');\\
from nmt import platform as p;import json;\\
print(json.dumps(p.requirements(), indent=1))"
echo
echo "Start NMT Studio with:  python3 nmt-cli.py studio"
"""


def sha256(path):
    return hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest()


def copy_into(source, out, files):
    source = pathlib.Path(source)
    if source.is_dir():
        for child in sorted(source.rglob("*")):
            if any(part in SKIP_DIRS for part in child.parts):
                continue
            if child.is_file():
                rel = child.relative_to(ROOT)
                target = out / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(child, target)
                files.append(rel.as_posix())
    elif source.is_file():
        rel = source.relative_to(ROOT)
        target = out / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        files.append(rel.as_posix())


def build(out_dir="build/dist", for_platform=None):
    out = ROOT / out_dir
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    files = []
    for entry in SHARED:
        copy_into(ROOT / entry, out, files)
    for doc in DOCS:
        if (ROOT / doc).exists():
            copy_into(ROOT / doc, out, files)

    # Platform-specific: the launcher and nothing else. Which is what lets a
    # macOS or Windows package be produced from any host -- there is nothing
    # else in the package that could be wrong for the target.
    launcher = plat.write_launcher(out, for_platform=for_platform)
    files.append(launcher.name)
    install = out / "install.sh"
    install.write_text(INSTALL_SH)
    install.chmod(0o755)
    files.append("install.sh")

    manifest = {
        "package": "NMT Studio",
        "built_on": plat.label(),
        "built_for_platform": for_platform or plat.name(),
        "built_for": "any platform -- the toolkit is shared; only the "
                     "launcher and the dependency notes differ",
        "platform_specific_files": [launcher.name],
        "requires_on_target": {
            "python3": "3.9 or newer",
            "cc65": "2.19, for compiling a composition to audio",
            "cmake and a C++ compiler": "to build the playback backend once",
        },
        "contains_compiled_binaries": False,
        "why_no_binaries": "a library built on the packaging host would not "
                           "load on a different platform, and one that "
                           "silently failed to load would be worse than none. "
                           "install.sh builds it from the vendored source.",
        "file_count": len(files),
        "files": {},
    }
    for rel in sorted(set(files)):
        path = out / rel
        if path.is_file():
            manifest["files"][rel] = {"bytes": path.stat().st_size,
                                      "sha256": sha256(path)}
    (out / "MANIFEST.json").write_text(json.dumps(manifest, indent=2) + "\n")

    checksums = ["# SHA-256 of every file in this package", "",
                 "Verify from the package root with:", "",
                 "```",
                 "grep -E '^[0-9a-f]{64}  ' CHECKSUMS.md | sha256sum -c -",
                 "```", "", "```"]
    for rel, entry in sorted(manifest["files"].items()):
        checksums.append("%s  %s" % (entry["sha256"], rel))
    checksums.append("```")
    (out / "CHECKSUMS.md").write_text("\n".join(checksums) + "\n")
    return manifest, out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", default="build/dist")
    ap.add_argument("--for", dest="for_platform",
                    choices=("macos", "linux", "windows"),
                    help="build for a platform other than this host's; only "
                         "the launcher differs")
    ap.add_argument("--all-platforms", action="store_true",
                    help="build one package per platform")
    ap.add_argument("--json-out")
    args = ap.parse_args(argv)
    # The friendly names used on the command line, mapped to the platform
    # constants. `macos` is `darwin` and `windows` is `win32`; spelling them
    # the friendly way on the command line and the real way internally keeps
    # both readable.
    KEYS = {"macos": plat.MACOS, "linux": plat.LINUX,
            "windows": plat.WINDOWS}
    if args.all_platforms:
        targets = [(KEYS["macos"], args.out + "-macos"),
                   (KEYS["linux"], args.out + "-linux"),
                   (KEYS["windows"], args.out + "-windows")]
    elif args.for_platform:
        targets = [(KEYS[args.for_platform], args.out)]
    else:
        targets = [(None, args.out)]

    manifests = []
    for key, out_dir in targets:
        manifest, out = build(out_dir, for_platform=key)
        manifests.append(manifest)
        total = sum(e["bytes"] for e in manifest["files"].values())
        print("NMT Studio distribution for %-8s %d files, %.2f MiB in %s"
              % (manifest["built_for_platform"], manifest["file_count"],
                 total / 1048576.0, out.relative_to(ROOT)))
        print("   platform-specific: %s"
              % ", ".join(manifest["platform_specific_files"]))
    print("  no compiled binaries -- install.sh builds the backend on target")
    if args.json_out:
        p = pathlib.Path(args.json_out)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(manifests if len(manifests) > 1
                                else manifests[0], indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
