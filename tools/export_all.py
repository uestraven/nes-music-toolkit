#!/usr/bin/env python3
"""HMP-5 WP I -- every production and review output for a composition.

    python3 -I tools/export_all.py music/demo_village.nmt -o build/export

FORMATS

  .nmt / .nmtinst   inputs, copied so the output set is self-describing
  .json             canonical IR, and the machine-readable qualification
  .s / .inc         production assembly from the production compiler
  .nsf              NES music playback
  .nes              standalone runtime demonstration ROM
  .txt              FamiStudio Text, for external editing
  .wav              lossless listening, EMULATOR-RENDERED
  .mp3              convenient review, transcoded from the WAV

RENDER OPTIONS: one loop, several loops, intro plus loop, an optional
listening fade, an explicit sample rate, and full arrangement or a named
channel isolation.

TWO THINGS THIS IS CAREFUL ABOUT

A FADE IS A PRESENTATION FEATURE OF AN AUDIO EXPORT. It is applied by the
player inside the emulator and changes nothing about the composition, the
compiled data or any other output. The manifest records that it was applied.

AN ISOLATED-CHANNEL EXPORT IS AN AUDITION ARTIFACT, NOT A MIX. WP F requires
that distinction to be visible rather than implied, so an isolated render is
named for the channels it carries and the manifest marks it `audition: true`.
Nothing with a channel muted is ever written as the composition's audio.

THE DUPLICATED BUILD WORK FROM HMP-2 IS ADDRESSED HERE. The previews step
built a separate ROM per preview -- about fifty of them for a full gate -- and
the ROM, the NSF and every audio render of one composition all derive from the
same compiled music data. This builds that data ONCE per composition and
reuses it for every output, and the NSF itself is cached by
`nmt.produce.build_nsf` across runs.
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

from nmt import emit_famistudio, emit_fstext, mml, playback, produce  # noqa

PY = [sys.executable, "-I"]


def sha256(path):
    return hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest()


def run(cmd):
    result = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    if result.returncode:
        raise SystemExit("%s failed:\n%s\n%s" % (cmd[2] if len(cmd) > 2
                                                 else cmd[0],
                                                 result.stdout[-1500:],
                                                 result.stderr[-1500:]))
    return result


def export(source, out_dir, loops=1, intro_plus_loop=False, fade_ms=None,
           rate=44100, mute=(), want_mp3=True, want_rom=True):
    source = pathlib.Path(source)
    score = mml.parse_file(ROOT / source if not source.is_absolute()
                           else source)
    stem = source.stem
    out = pathlib.Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    files = []

    def record(path, kind, note="", audition=False):
        path = pathlib.Path(path)
        files.append({"file": path.name, "kind": kind,
                      "bytes": path.stat().st_size,
                      "sha256": sha256(path), "note": note,
                      "audition": audition})

    # ---- inputs, so the set describes itself ---------------------------
    shutil.copyfile(ROOT / source, out / source.name)
    record(out / source.name, "source", "the canonical musical source")
    for library in mml.source_files(ROOT / source)[1:]:
        target = out / "instruments"
        target.mkdir(exist_ok=True)
        library = pathlib.Path(library)
        if library.is_dir():
            for definition in sorted(library.glob("*.nmtinst")):
                shutil.copyfile(definition, target / definition.name)
                record(target / definition.name, "instruments")
        else:
            shutil.copyfile(library, target / library.name)
            record(target / library.name, "instruments")

    # ---- canonical IR ---------------------------------------------------
    ir_path = out / ("%s.json" % stem)
    ir_path.write_text(score.to_json())
    record(ir_path, "canonical-ir")

    # ---- production assembly, built ONCE and reused ----------------------
    emitter = emit_famistudio.FamiStudioEmitter(score, name="bench")
    asm_text = emitter.emit()
    asm_path = out / ("%s.s" % stem)
    asm_path.write_text(asm_text)
    record(asm_path, "assembly", "production compiler output")
    inc_path = out / ("%s.inc" % stem)
    inc_path.write_text(
        '; Generated. Include the data and import its label.\n'
        '.import music_data_bench\n')
    record(inc_path, "include")

    # ---- FamiStudio Text -------------------------------------------------
    fst_path = out / ("%s_famistudio.txt" % stem)
    fst_path.write_text(emit_fstext.emit(score))
    record(fst_path, "famistudio-text", "for external editing")

    # ---- NSF, cached across runs ----------------------------------------
    nsf, info = produce.build_nsf(ROOT / source)
    nsf_path = out / ("%s.nsf" % stem)
    shutil.copyfile(nsf, nsf_path)
    record(nsf_path, "nsf", "playback artifact %s"
           % ("reused from cache" if info["cached"] else "built now"))

    # ---- standalone ROM, from the SAME assembly --------------------------
    if want_rom:
        rom_name = "export_%s" % stem
        run(PY + ["tools/build_bench.py", "--name", rom_name,
                  "--include-dir", "third_party/famistudio",
                  "--source", "bench/src/header.s",
                  "--source", "bench/src/harness.s",
                  "--source", str(asm_path.relative_to(ROOT)
                                  if str(asm_path).startswith(str(ROOT))
                                  else asm_path),
                  "--source", "bench/src/sfx_famistudio.s",
                  "--source", "bench/src/shim_famistudio.s",
                  "--define", "BENCH_NO_SFX=1"])
        built = ROOT / "build/bench" / rom_name / (rom_name + ".nes")
        rom_path = out / ("%s.nes" % stem)
        shutil.copyfile(built, rom_path)
        record(rom_path, "rom", "standalone runtime demonstration")

    # ---- audio -----------------------------------------------------------
    total_loops = loops
    if intro_plus_loop:
        # The intro is whatever precedes the loop point; playing it plus one
        # loop means one pass when the loop point is at the start.
        total_loops = loops + (1 if score.loop_frame else 0)
    render, _info = produce.render(ROOT / source, loops=total_loops,
                                   mute=mute, rate=rate, fade_msec=fade_ms)
    isolated = bool(mute)
    suffix = "_%s_only" % "+".join(
        c for c in playback.CHANNELS if c not in mute) if isolated else ""
    wav_path = out / ("%s%s.wav" % (stem, suffix))
    render.write_wav(wav_path)
    record(wav_path, "wav",
           "%s, %d loop(s)%s" % (render.provenance, total_loops,
                                 ", listening fade applied to this export "
                                 "only" if fade_ms else ""),
           audition=isolated)

    if want_mp3 and shutil.which("ffmpeg"):
        mp3_path = out / ("%s%s.mp3" % (stem, suffix))
        run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(wav_path),
             "-codec:a", "libmp3lame", "-q:a", "4", str(mp3_path)])
        record(mp3_path, "mp3", "transcoded from the WAV", audition=isolated)

    manifest = {
        "composition": source.as_posix(),
        "title": score.title,
        "asset_id": score.asset_id,
        "audio_provenance": render.provenance,
        "render": {"loops": total_loops, "intro_plus_loop": intro_plus_loop,
                   "sample_rate": rate, "fade_ms": fade_ms,
                   "muted_channels": sorted(mute)},
        "isolated_channel_export": isolated,
        "isolated_note": "An isolated-channel render is an AUDITION artifact, "
                         "not the canonical production mix."
                         if isolated else None,
        "fade_note": "A listening fade is a presentation feature of this "
                     "audio export. It changes nothing about the "
                     "composition or any other output." if fade_ms else None,
        "files": files,
        "file_count": len(files),
    }
    (out / "MANIFEST.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("sources", nargs="+")
    ap.add_argument("-o", "--out-dir", default="build/export")
    ap.add_argument("--loops", type=int, default=1)
    ap.add_argument("--intro-plus-loop", action="store_true")
    ap.add_argument("--fade-ms", type=int, default=None)
    ap.add_argument("--rate", type=int, default=44100)
    ap.add_argument("--solo", help="export only this channel, as an audition")
    ap.add_argument("--no-mp3", action="store_true")
    ap.add_argument("--no-rom", action="store_true")
    ap.add_argument("--json-out")
    args = ap.parse_args(argv)

    mute = ()
    if args.solo:
        if args.solo not in playback.CHANNELS:
            raise SystemExit("unknown channel %r" % args.solo)
        mute = tuple(c for c in playback.CHANNELS if c != args.solo)

    manifests = []
    for source in args.sources:
        stem = pathlib.Path(source).stem
        manifest = export(source, pathlib.Path(args.out_dir) / stem,
                          loops=args.loops,
                          intro_plus_loop=args.intro_plus_loop,
                          fade_ms=args.fade_ms, rate=args.rate, mute=mute,
                          want_mp3=not args.no_mp3,
                          want_rom=not args.no_rom)
        manifests.append(manifest)
        print("%-22s %2d file(s)  %s%s"
              % (stem, manifest["file_count"], manifest["audio_provenance"],
                 "  [AUDITION: isolated channel]"
                 if manifest["isolated_channel_export"] else ""))
        for entry in manifest["files"]:
            print("   %-28s %-16s %7d B%s"
                  % (entry["file"], entry["kind"], entry["bytes"],
                     "  AUDITION" if entry["audition"] else ""))
    if args.json_out:
        out = pathlib.Path(args.json_out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(manifests, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
