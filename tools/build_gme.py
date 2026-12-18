#!/usr/bin/env python3
"""Build the vendored Game Music Emu into build/gme/.

Two CMake flags are needed and neither is guessable, so they are recorded here
rather than in a shell command someone has to remember:

  CMAKE_POLICY_VERSION_MINIMUM=3.5
      Game Music Emu 0.6.3 declares `cmake_minimum_required(VERSION 2.8)`.
      Current CMake refuses that outright: "Compatibility with CMake < 3.5 has
      been removed". The flag tells CMake to configure anyway.

  ENABLE_UBSAN=OFF
      The upstream build turns UndefinedBehaviorSanitizer ON by default. The
      resulting libgme.so could not be loaded at all on this host --
      "libubsan.so.0: cannot open shared object file" -- so the first build
      produced a library that looked fine and was unusable.

    python3 -I tools/build_gme.py [--force]
"""
import argparse
import hashlib
import json
import pathlib
import shutil
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
SOURCE = ROOT / "third_party/gme"
BUILD = ROOT / "build/gme"
# Platform-specific filenames come from nmt/platform.py so there is one place
# that knows them.
sys.path.insert(0, str(ROOT))
from nmt import platform as plat                                # noqa: E402

LIB_NAMES = plat.library_names()


def vendored_hash():
    """Hash of every vendored file's path and content."""
    digest = hashlib.sha256()
    for path in sorted(p for p in SOURCE.rglob("*") if p.is_file()):
        digest.update(path.relative_to(SOURCE).as_posix().encode())
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def find_library(where=BUILD):
    for name in LIB_NAMES:
        for found in where.rglob(name):
            return found
    return None


def build(force=False):
    if not SOURCE.is_dir():
        raise SystemExit("vendored source missing: %s" % SOURCE)
    stamp_path = BUILD / "build_stamp.json"
    want = {"vendored_tree_sha256": vendored_hash(), "version": "0.6.3"}

    existing = find_library()
    if existing and stamp_path.exists() and not force:
        have = json.loads(stamp_path.read_text())
        if have.get("vendored_tree_sha256") == want["vendored_tree_sha256"]:
            print("game-music-emu already built: %s"
                  % existing.relative_to(ROOT))
            return existing

    for tool in ("cmake", "make"):
        if shutil.which(tool) is None:
            raise SystemExit(
                "%s is required to build the playback backend and was not "
                "found. Without it, emulator-rendered audio is unavailable "
                "and only MODEL-RENDERED playback can be offered." % tool)

    BUILD.mkdir(parents=True, exist_ok=True)
    configure = ["cmake", "-DCMAKE_BUILD_TYPE=Release",
                 "-DBUILD_SHARED_LIBS=ON",
                 "-DCMAKE_POLICY_VERSION_MINIMUM=3.5",
                 "-DENABLE_UBSAN=OFF",
                 str(SOURCE)]
    print("configuring: %s" % " ".join(configure))
    result = subprocess.run(configure, cwd=BUILD, capture_output=True,
                            text=True)
    if result.returncode:
        raise SystemExit("cmake failed:\n%s\n%s"
                         % (result.stdout[-3000:], result.stderr[-3000:]))
    print("building")
    result = subprocess.run(["make", "-j4"], cwd=BUILD, capture_output=True,
                            text=True)
    if result.returncode:
        raise SystemExit("make failed:\n%s\n%s"
                         % (result.stdout[-3000:], result.stderr[-3000:]))

    library = find_library()
    if library is None:
        raise SystemExit("build reported success but no libgme was produced")
    want["library"] = library.relative_to(ROOT).as_posix()
    stamp_path.write_text(json.dumps(want, indent=2) + "\n")
    print("built %s" % library.relative_to(ROOT))
    return library


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args(argv)
    build(force=args.force)
    return 0


if __name__ == "__main__":
    sys.exit(main())
