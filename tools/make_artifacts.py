#!/usr/bin/env python3
"""Produce the review artifacts for one composition, with a hashed manifest.

HMP-1 section 11 lists what an auditioning package must contain and requires
the audio rendering methodology to be clearly labelled. The labels here are
deliberately blunt, because the distinction HMP-0 section 10 draws is the
whole point:

  * the ROM and the NSF carry the REAL playback engine and the REAL music data;
  * the WAV and the MP3 are rendered from the register traffic that ROM
    produced, by the host APU MODEL in tools/apurender.py. They are **not**
    independently emulator-rendered production audio, and the authoritative
    production audio qualification gap remains assigned to HMP-5.

    python3 -I tools/make_artifacts.py music/demo_wayfarer.nmt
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

import cpu_budget                                 # noqa: E402
from nmt import mml, emit_famistudio, emit_fstext  # noqa: E402

PY = [sys.executable, "-I"]

RENDERING_METHODS = {
    "rom": "native NES cartridge image carrying the real playback engine and "
           "the real compiled music data",
    "nsf": "NSF carrying the same engine and the same data as the ROM; the "
           "player supplies the machine",
    "model": "rendered by the host APU MODEL in tools/apurender.py from the "
             "cycle-stamped register traffic the ROM produced. The register "
             "stream is authoritative; the waveform synthesis is a model. "
             "This is NOT independently emulator-rendered production audio",
    "mp3": "lossy review copy of the model-rendered WAV, produced with ffmpeg. "
           "Convenience only; the WAV is the artifact. It inherits the WAV's "
           "status exactly: this is NOT independently emulator-rendered "
           "production audio",
    "source": "editable composition source",
    "ir": "serialised canonical representation; the archival artifact",
    "data": "compiled playback-engine data, as ca65 assembly source",
    "report": "CPU qualification report",
}


def run(cmd, **kw):
    proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, **kw)
    if proc.returncode != 0:
        sys.stderr.write("FAILED: %s\n%s%s"
                         % (" ".join(map(str, cmd)), proc.stdout, proc.stderr))
        raise SystemExit(proc.returncode)
    return proc.stdout


def sha256(path):
    return hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest()


def build(source, frames=None):
    source = pathlib.Path(source)
    score = mml.parse_file(source)
    stem = source.stem
    out = ROOT / "build/artifacts" / stem
    out.mkdir(parents=True, exist_ok=True)
    artifacts = []

    def record(path, kind, note=None):
        rel = pathlib.Path(path).relative_to(ROOT).as_posix()
        entry = {"path": rel, "kind": kind, "sha256": sha256(path),
                 "bytes": pathlib.Path(path).stat().st_size,
                 "rendering_method": RENDERING_METHODS[kind]}
        if note:
            entry["note"] = note
        artifacts.append(entry)

    # ---- source, representation, compiled data -------------------------
    src_copy = out / source.name
    shutil.copyfile(source, src_copy)
    record(src_copy, "source")

    ir_path = out / ("%s.ir.json" % stem)
    ir_path.write_text(score.to_json())
    record(ir_path, "ir")

    data_path = out / ("%s_famistudio.s" % stem)
    emitter = emit_famistudio.FamiStudioEmitter(score, name="bench")
    data_path.write_text(emitter.emit())
    record(data_path, "data",
           note="%d bytes of engine data: %d in phrases, %d in channel "
                "streams, %d in envelopes, %d pattern references"
                % (emitter.stats["total_data_bytes"],
                   emitter.stats["phrase_bytes"],
                   emitter.stats["channel_bytes"],
                   emitter.stats["envelope_bytes"],
                   emitter.stats["references"]))

    # ---- the FamiStudio text interchange -------------------------------
    txt_path = out / ("%s_famistudio.txt" % stem)
    txt_path.write_text(emit_fstext.emit(score))
    record(txt_path, "source",
           note="FamiStudio Text interchange. GENERATED, NOT ROUND-TRIP "
                "VERIFIED: no file this toolkit produced has been opened by "
                "the FamiStudio application")

    # ---- the standalone demonstration ROM ------------------------------
    rom_name = "demo-%s" % stem.replace("_", "-")
    run(PY + ["tools/build_bench.py", "--name", rom_name,
              "--config", "bench/cfg/banked.cfg",
              "--define", "BENCH_BANKED=1",
              "--include-dir", "third_party/famistudio",
              "--source", "bench/src/header.s",
              "--source", "bench/src/harness.s",
              "--source", "bench/src/farcall.s",
              "--source", "bench/src/shim_banked.s",
              "--source", str(data_path.relative_to(ROOT)),
              "--source", "bench/src/sfx_famistudio.s",
              "--source", "bench/src/shim_famistudio.s"])
    built_rom = ROOT / "build/bench" / rom_name / (rom_name + ".nes")
    rom_path = out / ("%s.nes" % stem)
    shutil.copyfile(built_rom, rom_path)
    record(rom_path, "rom",
           note="banked placement: the runtime and the music data share one "
                "switchable bank, entered once per frame through the far-call "
                "trampoline")

    # ---- NSF ------------------------------------------------------------
    nsf_path = out / ("%s.nsf" % stem)
    run(PY + ["tools/make_nsf.py", "--name", stem,
              "--include-dir", "third_party/famistudio",
              "--source", "bench/src/nsf_entry.s",
              "--source", str(data_path.relative_to(ROOT)),
              "--source", "bench/src/sfx_famistudio.s",
              "--source", "bench/src/shim_famistudio.s",
              "--title", score.title or stem,
              "--artist", score.author or "",
              "--copyright", "2026 Music Project Headquarters",
              "-o", str(nsf_path.relative_to(ROOT))])
    record(nsf_path, "nsf")

    # ---- model-rendered audio -------------------------------------------
    wav_path = out / ("%s.wav" % stem)
    render_frames = frames or min(1800, score.length_frames + 60)
    run(PY + ["tools/apurender.py", str(rom_path.relative_to(ROOT)),
              "-o", str(wav_path.relative_to(ROOT)),
              "--frames", str(render_frames)])
    record(wav_path, "model",
           note="%d frames (%.1f s) of the ROM's own register traffic"
                % (render_frames, render_frames / 60.0988))

    mp3_path = out / ("%s.mp3" % stem)
    if shutil.which("ffmpeg"):
        subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                        "-i", str(wav_path), "-codec:a", "libmp3lame",
                        "-b:a", "128k", str(mp3_path)], check=True)
        record(mp3_path, "mp3")

    # ---- the CPU qualification report ------------------------------------
    # REUSED, not recomputed. `cpu_budget.qualify` builds four ROMs and
    # emulates the song plus several loop passes, which takes minutes; the
    # qualification gate runs it for every track in its own step and writes the
    # reports to build/gen/cpu_demos.json. Calling it again here measured
    # exactly the same thing a second time and added about twenty-two minutes
    # to every gate run for no new information.
    report = _existing_report(score.asset_id, source) \
        or cpu_budget.qualify(source, verbose=False)
    report_path = out / ("%s_cpu_qualification.json" % stem)
    report_path.write_text(json.dumps(report, indent=2, sort_keys=True))
    record(report_path, "report")

    manifest = {
        "asset_id": score.asset_id,
        "title": score.title,
        "author": score.author,
        "source_revision": _git_revision(),
        "notes": score.notes,
        "status": "TECHNICAL AND MUSICAL DEMONSTRATION. Not approved "
                  "soundtrack canon; the Music Director retains "
                  "responsibility for composition approval.",
        "cpu_verdict": report["verdict"],
        "cpu_bound_class": report["bound_class"],
        "cpu_worst_service_cycles": report["measured"].get(
            "max_including_effects", report["measured"]["max"]),
        "cpu_hard_limit": cpu_budget.HARD_LIMIT_CYCLES,
        "audio_qualification_gap": (
            "The WAV and MP3 are rendered by the host APU model from the "
            "ROM's register traffic. They are NOT independently "
            "emulator-rendered production audio. That gap remains assigned to "
            "HMP-5."),
        "artifacts": artifacts,
    }
    (out / "MANIFEST.json").write_text(json.dumps(manifest, indent=2,
                                                  sort_keys=True))
    lines = ["# %s -- review artifacts" % (score.title or stem), ""]
    lines.append("Asset ID `%s`. %s" % (score.asset_id, manifest["status"]))
    lines.append("")
    lines.append("CPU qualification: **%s**, bound class %s, worst measured "
                 "audio-service frame %d cycles against a hard limit of %d."
                 % (report["verdict"], report["bound_class"],
                    manifest["cpu_worst_service_cycles"],
                    cpu_budget.HARD_LIMIT_CYCLES))
    lines.append("")
    lines.append("| Artifact | Bytes | SHA-256 | How it was produced |")
    lines.append("|---|--:|---|---|")
    for a in artifacts:
        lines.append("| `%s` | %d | `%s` | %s |"
                     % (pathlib.Path(a["path"]).name, a["bytes"],
                        a["sha256"][:16] + "...", a["rendering_method"]))
    lines.append("")
    lines.append("> %s" % manifest["audio_qualification_gap"])
    (out / "README.md").write_text("\n".join(lines) + "\n")

    print("%s: %d artifacts in %s"
          % (score.asset_id or stem, len(artifacts),
             out.relative_to(ROOT)))
    for a in artifacts:
        print("  %-44s %s" % (pathlib.Path(a["path"]).name, a["sha256"]))
    return manifest


def _existing_report(asset_id, source):
    """A CPU qualification report already produced for this composition.

    Matched on `asset_id` first and on the source path second, so a report
    written by `make cpu` is reused rather than recomputed. Returns None when
    there is none, in which case the caller measures it properly -- an artifact
    set must never carry a verdict nobody produced.
    """
    path = ROOT / "build/gen/cpu_demos.json"
    if not path.exists():
        return None
    try:
        reports = json.loads(path.read_text())
    except ValueError:
        return None
    wanted_source = pathlib.Path(source).as_posix()
    for report in reports:
        if asset_id and report.get("asset_id") == asset_id:
            return report
        if pathlib.Path(report.get("source", "")).as_posix() == wanted_source:
            return report
    return None


def _git_revision():
    try:
        proc = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT,
                              capture_output=True, text=True)
        return proc.stdout.strip() if proc.returncode == 0 else "(unknown)"
    except OSError:
        return "(unknown)"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("sources", nargs="+")
    ap.add_argument("--frames", type=int)
    args = ap.parse_args()
    for src in args.sources:
        build(src, frames=args.frames)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
