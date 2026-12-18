#!/usr/bin/env python3
"""HMP-5 section 6 -- host-side usability measurements.

These are usability targets for the application, NOT NES runtime limits. The
3,000/3,500-cycle profile is unaffected by anything here.

    python3 -I tools/measure_performance.py [--long-minutes 30]

Measured on the host this runs on, and the host is identified in the output: a
figure without the machine it came from is not a measurement.
"""
import argparse
import json
import os
import pathlib
import platform as host_platform
import resource
import shutil
import sys
import time
import urllib.request

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT))

from nmt import playback, produce, studio                       # noqa: E402

SOURCE = ROOT / "music/demo_village.nmt"

TARGETS = {
    "cached_playback_start_s": 0.5,
    "open_to_play_s": 3.0,
    "studio_start_s": 5.0,
}


def peak_memory_mib():
    usage = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    # Linux reports KiB, macOS bytes.
    return usage / 1024.0 if sys.platform.startswith("linux") \
        else usage / 1048576.0


def host():
    return {
        "platform": host_platform.platform(),
        "machine": host_platform.machine(),
        "processor": host_platform.processor() or "unknown",
        "cpu_count": os.cpu_count(),
        "python": sys.version.split()[0],
    }


def measure(long_minutes=0):
    out = {"host": host(), "targets": TARGETS, "measurements": {}}
    m = out["measurements"]
    backend = playback.EmulatorBackend()

    # Cold: no cached artifact.
    t0 = time.time()
    produce.build_nsf(SOURCE, force=True)
    m["cold_compile_s"] = round(time.time() - t0, 3)

    # Cached playback start: artifact reuse plus the first audio samples.
    t0 = time.time()
    nsf, info = produce.build_nsf(SOURCE)
    backend.render(nsf, 0.25)
    m["cached_playback_start_s"] = round(time.time() - t0, 3)
    m["cached_artifact_reused"] = info["cached"]

    # Open to play: parse, compile, render one full loop.
    t0 = time.time()
    render, _ = produce.render(SOURCE, loops=1)
    m["open_to_play_s"] = round(time.time() - t0, 3)
    m["rendered_seconds"] = round(render.seconds, 2)
    m["render_speed_x_realtime"] = round(
        render.seconds / max(1e-6, m["open_to_play_s"]), 1)

    # Studio start: the server accepting its first request.
    t0 = time.time()
    httpd, _thread = studio.serve(port=8794, background=True)
    try:
        for _ in range(200):
            try:
                with urllib.request.urlopen(
                        "http://127.0.0.1:8794/api/list", timeout=5) as r:
                    r.read()
                break
            except Exception:
                time.sleep(0.02)
        m["studio_start_s"] = round(time.time() - t0, 3)
        t0 = time.time()
        with urllib.request.urlopen(
                "http://127.0.0.1:8794/", timeout=10) as r:
            page = r.read()
        m["studio_page_s"] = round(time.time() - t0, 3)
        m["studio_page_bytes"] = len(page)
    finally:
        httpd.shutdown()
        httpd.server_close()

    # Export, faster than real time where practical.
    t0 = time.time()
    render, _ = produce.render(SOURCE, loops=1)
    path = ROOT / "build/gen/perf_export.wav"
    render.write_wav(path)
    elapsed = time.time() - t0
    m["audio_export_s"] = round(elapsed, 3)
    m["audio_export_x_realtime"] = round(render.seconds / max(1e-6, elapsed), 1)

    m["peak_memory_mib"] = round(peak_memory_mib(), 1)

    dist = ROOT / "build/dist"
    if dist.is_dir():
        total = sum(p.stat().st_size for p in dist.rglob("*") if p.is_file())
        m["distribution_mib"] = round(total / 1048576.0, 2)
        m["distribution_files"] = sum(1 for p in dist.rglob("*")
                                      if p.is_file())

    # Long-duration stability: a continuous render, discarded as it goes so
    # the test is of the backend rather than of host memory.
    if long_minutes:
        t0 = time.time()
        seconds = long_minutes * 60
        chunk = 30.0
        done = 0.0
        errors = []
        peak = 0
        while done < seconds:
            try:
                piece = backend.render(nsf, min(chunk, seconds - done),
                                       start_msec=int(done * 1000))
                peak = max(peak, piece.peak())
            except Exception as exc:                    # noqa: BLE001
                errors.append("%s at %.0f s" % (exc, done))
                break
            done += chunk
        m["long_render_minutes"] = round(done / 60.0, 2)
        m["long_render_wall_s"] = round(time.time() - t0, 1)
        m["long_render_errors"] = errors
        m["long_render_peak_amplitude"] = peak
        m["long_render_x_realtime"] = round(
            done / max(1e-6, time.time() - t0), 1)
        m["peak_memory_mib"] = round(peak_memory_mib(), 1)

    out["within_target"] = {
        key: (m.get(key) is not None and m[key] <= target)
        for key, target in TARGETS.items()
    }
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--long-minutes", type=int, default=0)
    ap.add_argument("--json-out")
    args = ap.parse_args(argv)
    report = measure(args.long_minutes)
    print("host-side performance (%s, %s)"
          % (report["host"]["platform"], report["host"]["machine"]))
    print("-" * 78)
    for key, value in sorted(report["measurements"].items()):
        target = TARGETS.get(key)
        mark = ""
        if target is not None:
            mark = "  target %.1fs  %s" % (
                target, "MET" if report["within_target"][key] else "MISSED")
        print("  %-32s %s%s" % (key, value, mark))
    if args.json_out:
        p = pathlib.Path(args.json_out)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(report, indent=2) + "\n")
        print("wrote %s" % p)
    return 0


if __name__ == "__main__":
    sys.exit(main())
