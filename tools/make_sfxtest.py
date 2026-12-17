#!/usr/bin/env python3
"""Build the host-driven sound effect qualification ROM.

The ROM itself is bench/src/sfxtest.s; it takes its orders from a RAM mailbox
so that the host can control exactly when an effect starts relative to another
effect and to the music. See tools/sfx_oracle.py for what is then checked.

The music it carries is the village arrangement, chosen because it is the
quietest of the five: an effect has to win its channel against whatever the
music is doing, and qualifying interruption against the loudest arrangement
would be qualifying it against the easiest case for the music rather than the
hardest case for the effect.
"""
import argparse
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from nmt import mml, emit_famistudio, sfx as sfx_mod   # noqa: E402

PY = [sys.executable, "-I"]
MUSIC = "music/demo_village.nmt"


def run(cmd):
    proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    if proc.returncode != 0:
        sys.stderr.write("FAILED: %s\n%s%s"
                         % (" ".join(map(str, cmd)), proc.stdout, proc.stderr))
        raise SystemExit(proc.returncode)
    return proc.stdout


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", default="sfxtest")
    args = ap.parse_args()

    gen = ROOT / "build/gen/sfxtest"
    gen.mkdir(parents=True, exist_ok=True)

    score = mml.parse_file(ROOT / MUSIC)
    music_s = gen / "sfxtest_music.s"
    music_s.write_text(
        emit_famistudio.FamiStudioEmitter(score, name="bench").emit())

    library = sfx_mod.SfxLibrary.load(ROOT / "sfx")
    source, _index = library.emit(name="bench")
    sfx_s = gen / "sfxtest_sfx.s"
    sfx_s.write_text(source)

    out = run(PY + ["tools/build_bench.py", "--name", args.name,
                    "--include-dir", "third_party/famistudio",
                    "--source", "bench/src/header.s",
                    "--source", "bench/src/sfxtest.s",
                    "--source", str(music_s.relative_to(ROOT)),
                    "--source", str(sfx_s.relative_to(ROOT)),
                    "--source", "bench/src/lab_engine.s"])
    print(out.strip())
    print("sound effect qualification ROM: %d effects, music %s"
          % (len(library), score.title))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
