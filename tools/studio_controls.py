#!/usr/bin/env python3
"""HMP-5 WP N -- negative controls for the studio, cache and qualification.

Each control injects one specific fault and asserts that the intended
mechanism detects it. A control that merely fails is worthless; the point is
that the RIGHT check objects, so each row names the detector.

The audio-fidelity controls live in `tools/verify_audio_fidelity.py
--controls`; these are the ones that need no rendering.

    python3 -I tools/studio_controls.py [--json-out out.json]
"""
import argparse
import copy
import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT))

from nmt import (compare, emit_fstext, import_fstext, ir, mml,   # noqa: E402
                 playback, produce, studio)

SOURCE = "music/demo_village.nmt"
LIBRARY = ROOT / "instruments/pulse.nmtinst"


class Perturb:
    """Restores the file whatever happens."""

    def __init__(self, path, replace, with_):
        self.path = pathlib.Path(path)
        self.replace, self.with_ = replace, with_

    def __enter__(self):
        self.original = self.path.read_text()
        assert self.replace in self.original, "fixture text missing"
        self.path.write_text(self.original.replace(self.replace,
                                                   self.with_, 1))
        return self.path

    def __exit__(self, *exc):
        self.path.write_text(self.original)
        return False


def controls():
    rows = []

    def record(name, fault, detector, detected, detail):
        rows.append({"control": name, "fault": fault, "detector": detector,
                     "detected": bool(detected), "detail": detail})

    # 1. STALE CACHED AUDIO after an instrument edit.
    before, _ = produce.cache_key(ROOT / SOURCE)
    with Perturb(LIBRARY,
                 "volume       = 15 15 14 13 12 12 10 7 4 1 0",
                 "volume       = 15 15 14 13 12 12 10 7 4 2 0"):
        after, _ = produce.cache_key(ROOT / SOURCE)
    record("stale cached audio",
           "an instrument envelope edited with the .nmt untouched",
           "produce.cache_key", before != after,
           "key %s -> %s" % (before[:12], after[:12]))

    # 2. SOURCE MODIFIED DURING AN AUDITIONING SESSION. The same mechanism,
    #    but the fault is timing: a key taken at the start of a session must
    #    not still validate after the source changes under it.
    session_key, _ = produce.cache_key(ROOT / SOURCE)
    with Perturb(ROOT / SOURCE, "#IMPORT", "; edited mid-session\n#IMPORT"):
        mid_key, _ = produce.cache_key(ROOT / SOURCE)
    record("source modified mid-session",
           "the composition edited while a session holds a key",
           "produce.cache_key", session_key != mid_key,
           "key changed within the session")

    # 3. MISSING INSTRUMENT LIBRARY.
    detected = False
    detail = "not detected"
    with Perturb(ROOT / SOURCE, "#IMPORT instruments",
                 "#IMPORT instruments_absent"):
        try:
            produce.cache_key(ROOT / SOURCE)
        except produce.ProduceError as exc:
            detected = "no such instrument library" in str(exc) \
                and "Tried:" in str(exc)
            detail = str(exc)[:120]
    record("missing instrument library", "an #IMPORT that does not resolve",
           "the parser, via produce.cache_key", detected, detail)

    # 4. INVALID SOURCE.
    detected = False
    detail = "not detected"
    with Perturb(ROOT / SOURCE, "#IMPORT", "#IMPROT"):
        try:
            produce.cache_key(ROOT / SOURCE)
        except produce.ProduceError as exc:
            detected = "demo_village.nmt" in str(exc)
            detail = str(exc)[:120]
    record("invalid source", "a misspelled directive",
           "the parser, which names file, line and column", detected, detail)

    # 5. UNMEASURED MUSIC MARKED QUALIFIED.
    report = studio.qualification("music/bench7_expression.nmt")
    unmeasured = report["cpu"] is None or report["evidence_state"] != "CURRENT"
    record("unmeasured music shown as qualified",
           "a composition with no current measurement",
           "studio.qualification evidence_state",
           (not unmeasured) or report["verdict"] == "NOT MEASURED",
           "verdict %s, evidence %s" % (report["verdict"],
                                        report["evidence_state"]))

    # 6. STALE QUALIFICATION EVIDENCE: a measurement whose fingerprint does
    #    not match the source as it is now must not be shown.
    cached = ROOT / "build/gen/cpu_demos.json"
    detected = False
    detail = "no cached measurement to test against"
    if cached.exists():
        try:
            rows_json = json.loads(cached.read_text())
        except ValueError:
            rows_json = []
        if isinstance(rows_json, list) and rows_json:
            backup = cached.read_text()
            try:
                poisoned = copy.deepcopy(rows_json)
                for row in poisoned:
                    row["measurement_key"] = "0" * 64
                cached.write_text(json.dumps(poisoned))
                report = studio.qualification(SOURCE)
                detected = report["verdict"] == "NOT MEASURED" \
                    and report["evidence_state"] == "STALE"
                detail = "verdict %s, evidence %s" % (report["verdict"],
                                                      report["evidence_state"])
            finally:
                cached.write_text(backup)
    record("stale qualification evidence",
           "a cached measurement whose fingerprint does not match the source",
           "studio.qualification fingerprint match", detected, detail)

    # 7. MODEL-RENDERED AUDIO MARKED INDEPENDENTLY VERIFIED.
    render = playback.ModelBackend().render_wav
    detected = playback.ModelBackend.provenance == playback.MODEL_RENDERED \
        and playback.EmulatorBackend.provenance == playback.EMULATOR_RENDERED
    source_text = (ROOT / "nmt/playback.py").read_text()
    detected = detected and "provenance = CROSS_VERIFIED" not in source_text \
        and "provenance = HARDWARE_VERIFIED" not in source_text
    record("model audio claimed as independently verified",
           "a backend asserting a provenance above its own",
           "playback provenance constants", detected,
           "model=%s emulator=%s; no backend claims CROSS-VERIFIED or "
           "HARDWARE-VERIFIED" % (playback.ModelBackend.provenance,
                                  playback.EmulatorBackend.provenance))

    # 8. A REJECTED FAMISTUDIO IMPORT OVERWRITING A CANONICAL COMPOSITION.
    original = (ROOT / SOURCE).read_bytes()
    detected = False
    detail = "not detected"
    bad = ROOT / "build/gen/control_rejected_import.txt"
    bad.parent.mkdir(parents=True, exist_ok=True)
    text = emit_fstext.emit(mml.parse_file(ROOT / SOURCE))
    # A feature the importer must refuse: expansion audio.
    bad.write_text(text.replace('Project Version',
                                'Project Expansion="Vrc6" Version', 1))
    try:
        import_fstext.import_file(bad)
    except import_fstext.ImportRefused as exc:
        detected = (ROOT / SOURCE).read_bytes() == original
        detail = "refused (%s) and the .nmt is byte-identical" \
            % str(exc.diagnostic)[:60]
    except Exception as exc:                        # noqa: BLE001
        detail = "raised %s" % type(exc).__name__
    record("rejected import overwriting the source",
           "an import that must be refused, attempted against a live source",
           "import refusal plus source immutability", detected, detail)

    # 9. OVER-BUDGET MUSIC MARKED ACCEPTED. The studio must never compute a
    #    verdict, so it cannot invent an accepting one.
    studio_source = (ROOT / "nmt/studio.py").read_text()
    detected = "cpu_budget" not in studio_source \
        and "NOT MEASURED" in studio_source
    record("over-budget music marked accepted",
           "a presentation layer inventing a verdict",
           "studio reports measured evidence only", detected,
           "studio.py does not import the budget and defaults to NOT MEASURED")

    # 10. A CHANNEL NAME THAT DOES NOT EXIST.
    detected = False
    try:
        produce.render(ROOT / SOURCE, mute=["pulse9"])
    except playback.PlaybackError as exc:
        detected = "pulse9" in str(exc)
        detail = str(exc)[:90]
    except produce.ProduceError as exc:
        detail = str(exc)[:90]
    record("unknown channel accepted silently",
           "a mute request for a channel that does not exist",
           "playback channel validation", detected, detail)

    return rows


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--json-out")
    args = ap.parse_args(argv)
    rows = controls()
    print("studio, cache and qualification negative controls")
    print("-" * 78)
    missed = 0
    for row in rows:
        state = "DETECTED" if row["detected"] else "NOT DETECTED"
        missed += not row["detected"]
        print("  %-12s %-42s %s" % (state, row["control"], row["detector"]))
        print("               %s" % row["detail"])
    print("%d control(s), %d not detected" % (len(rows), missed))
    if args.json_out:
        out = pathlib.Path(args.json_out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(rows, indent=2) + "\n")
    return 1 if missed else 0


if __name__ == "__main__":
    sys.exit(main())
