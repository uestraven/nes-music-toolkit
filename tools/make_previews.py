#!/usr/bin/env python3
"""Render an individual audio preview for every instrument, every effect and
every demonstration arrangement.

HMP-2 section 7 requires individual WAV previews and optional MP3 review copies
for each instrument, and section 9 an individual preview for each effect, so
that the Executive can audition assets without a game build.

HOW THE AUDIO IS PRODUCED, and what that does and does not prove
===============================================================

Each preview is rendered from the REGISTER TRAFFIC OF A REAL ROM: the asset is
compiled by the production compiler, linked against the vendored playback
runtime, run under the verification emulator, and the resulting cycle-stamped
APU writes are synthesised by the host model in `tools/apurender.py`.

So the register stream is authoritative -- change one byte of the compiled data
and the preview changes -- and the waveform synthesis is a MODEL. These files
are **not** independently emulator-rendered production audio, and that gap
remains assigned to HMP-5. Every manifest entry says so in those words, because
HMP-2 section 7 requires the rendering methodology to be clearly disclosed and
forbids describing this output as production audio.

    python3 -I tools/make_previews.py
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

import audition                                              # noqa: E402
from nmt import (emit_famistudio, instrument as inst_mod, mml,  # noqa: E402
                 sfx as sfx_mod)

PY = [sys.executable, "-I"]

RENDERING_NOTE = (
    "Rendered by the host APU model in tools/apurender.py from the "
    "cycle-stamped register traffic a real ROM produced. The register stream is "
    "authoritative; the waveform synthesis is a model. This is NOT "
    "independently emulator-rendered production audio."
)

DEMOS = ["music/demo_village.nmt", "music/demo_overworld.nmt",
         "music/demo_battle.nmt", "music/demo_character.nmt",
         "music/demo_dungeon.nmt"]


def run(cmd):
    proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    if proc.returncode != 0:
        sys.stderr.write("FAILED: %s\n%s%s"
                         % (" ".join(map(str, cmd)), proc.stdout, proc.stderr))
        raise SystemExit(proc.returncode)
    return proc.stdout


def sha256(path):
    return hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest()


def _build_song_rom(name, data_source, sfx_source=None):
    """Link one preview ROM.

    With an effect library the SFX PREVIEW shim is used, which plays effect 0
    once at boot and never starts the song; without one the ordinary benchmark
    shim plays the song with sound effects compiled out.
    """
    sources = ["bench/src/header.s", "bench/src/harness.s",
               str(data_source.relative_to(ROOT))]
    if sfx_source is not None:
        sources.append(str(sfx_source.relative_to(ROOT)))
    cmd = PY + ["tools/build_bench.py", "--name", name,
                "--include-dir", "third_party/famistudio"]
    for s in sources:
        cmd += ["--source", s]
    if sfx_source is None:
        cmd += ["--define", "BENCH_NO_SFX=1",
                "--source", "bench/src/shim_famistudio.s"]
    else:
        cmd += ["--source", "bench/src/shim_sfxpreview.s",
                "--source", "bench/src/lab_engine.s"]
    run(cmd)
    out = ROOT / "build/bench" / name
    return out / (name + ".nes")


def _render(rom, wav, frames, mp3=True):
    wav.parent.mkdir(parents=True, exist_ok=True)
    run(PY + ["tools/apurender.py", str(rom.relative_to(ROOT)),
              "-o", str(wav.relative_to(ROOT)), "--frames", str(frames)])
    entries = [{"path": wav.relative_to(ROOT).as_posix(), "kind": "wav",
                "bytes": wav.stat().st_size, "sha256": sha256(wav),
                "frames": frames, "seconds": round(frames / 60.0988, 2),
                "rendering_method": RENDERING_NOTE}]
    if mp3 and shutil.which("ffmpeg"):
        target = wav.with_suffix(".mp3")
        subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                        "-i", str(wav), "-codec:a", "libmp3lame",
                        "-b:a", "128k", str(target)], check=True)
        entries.append({
            "path": target.relative_to(ROOT).as_posix(), "kind": "mp3",
            "bytes": target.stat().st_size, "sha256": sha256(target),
            "rendering_method":
                "Lossy review copy of the model-rendered WAV, produced with "
                "ffmpeg. It inherits the WAV's status exactly: this is NOT "
                "independently emulator-rendered production audio."})
    return entries


def instrument_previews(out_dir, mp3=True):
    """One preview per instrument, from its generated audition."""
    _library, auditions = audition.build_auditions()
    gen = ROOT / "build/gen/previews"
    gen.mkdir(parents=True, exist_ok=True)
    results = []
    for definition, _path, score in auditions:
        slug = definition.id.replace(".", "_")
        data = gen / ("%s.s" % slug)
        data.write_text(
            emit_famistudio.FamiStudioEmitter(score, name="bench").emit())
        rom = _build_song_rom("preview-%s" % slug.replace("_", "-"), data)
        frames = score.length_frames + 30
        files = _render(rom, out_dir / "instruments" / ("%s.wav" % slug),
                        frames, mp3=mp3)
        results.append({
            "id": definition.id, "name": definition.name,
            "kind": "instrument", "wave": definition.wave,
            "role": definition.role, "files": files,
        })
        print("  %-22s %4d frames  %s" % (definition.id, frames,
                                          files[0]["sha256"][:16]))
    return results


def effect_previews(out_dir, mp3=True):
    """One preview per effect.

    Each effect is rendered ALONE, with no music at all, which is the only way
    to hear what the effect itself sounds like: over music the runtime's volume
    arbitration means part of it may never reach the APU.
    """
    library = sfx_mod.SfxLibrary.load(ROOT / "sfx")
    catalog = library.catalog()
    gen = ROOT / "build/gen/previews"
    gen.mkdir(parents=True, exist_ok=True)
    results = []
    for entry in catalog["effects"]:
        effect = library.get(entry["id"])
        slug = entry["id"].replace(".", "_")
        # A one-effect library so the effect is index 0 and the ROM's boot
        # trigger plays it without the host having to drive anything.
        source, _index = sfx_mod.emit_library([effect], name="bench")
        sfx_s = gen / ("sfx_%s.s" % slug)
        sfx_s.write_text(source)
        # A silent one-note song, so the music path is initialised but
        # contributes nothing the effect has to win against.
        silent = mml.parse_string(
            '#TITLE "silence"\n#TEMPO 120\nPULSE1: r1 r1\n',
            source="<preview>", search_root=str(ROOT))
        data = gen / ("silent_%s.s" % slug)
        data.write_text(
            emit_famistudio.FamiStudioEmitter(silent, name="bench").emit())
        rom = _build_song_rom("preview-sfx-%s" % slug.replace("_", "-"),
                              data, sfx_source=sfx_s)
        frames = entry["frames"] + 40
        files = _render(rom, out_dir / "effects" / ("%s.wav" % slug),
                        frames, mp3=mp3)
        results.append({
            "id": entry["id"], "name": entry["name"], "kind": "effect",
            "category": entry["category"], "role": entry["role"],
            "index": entry["index"], "files": files,
        })
        print("  %-22s %4d frames  %s" % (entry["id"], frames,
                                          files[0]["sha256"][:16]))
    return results


def demonstration_previews(out_dir, sources, mp3=True):
    gen = ROOT / "build/gen/previews"
    gen.mkdir(parents=True, exist_ok=True)
    results = []
    for src in sources:
        path = pathlib.Path(src)
        score = mml.parse_file(ROOT / src)
        slug = path.stem
        data = gen / ("%s.s" % slug)
        data.write_text(
            emit_famistudio.FamiStudioEmitter(score, name="bench").emit())
        rom = _build_song_rom("preview-%s" % slug.replace("_", "-"), data)
        # One full pass plus a little of the loop, so the Executive hears the
        # seam as well as the body.
        frames = min(2400, score.length_frames + 120)
        files = _render(rom, out_dir / "music" / ("%s.wav" % slug), frames,
                        mp3=mp3)
        results.append({
            "id": score.asset_id or slug, "name": score.title,
            "kind": "arrangement", "source": src, "files": files,
        })
        print("  %-22s %4d frames  %s" % (score.asset_id or slug, frames,
                                          files[0]["sha256"][:16]))
    return results


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("sources", nargs="*", default=None,
                    help="compositions to preview; defaults to the five "
                         "demonstration arrangements")
    ap.add_argument("--out", default="build/previews")
    ap.add_argument("--no-instruments", action="store_true")
    ap.add_argument("--no-effects", action="store_true")
    ap.add_argument("--no-mp3", action="store_true")
    args = ap.parse_args()

    out_dir = ROOT / args.out
    out_dir.mkdir(parents=True, exist_ok=True)
    mp3 = not args.no_mp3
    manifest = {"rendering_method": RENDERING_NOTE,
                "audio_qualification_gap":
                    "Authoritative emulator audio rendering remains assigned "
                    "to HMP-5. Nothing here is production audio.",
                "previews": []}

    if not args.no_instruments:
        print("instrument previews:")
        manifest["previews"] += instrument_previews(out_dir, mp3=mp3)
    if not args.no_effects:
        print("effect previews:")
        manifest["previews"] += effect_previews(out_dir, mp3=mp3)
    print("arrangement previews:")
    manifest["previews"] += demonstration_previews(
        out_dir, args.sources or DEMOS, mp3=mp3)

    files = sum(len(p["files"]) for p in manifest["previews"])
    manifest["count"] = len(manifest["previews"])
    manifest["files"] = files
    (out_dir / "PREVIEWS.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True))
    print("\n%d previews, %d files in %s"
          % (len(manifest["previews"]), files,
             out_dir.relative_to(ROOT).as_posix()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
