#!/usr/bin/env python3
"""Qualify the maximum collection size against the pinned production runtime.

HMP-2-R1 §3. The 18-song ceiling was DERIVED from the runtime's offset
arithmetic -- `famistudio_music_play` computes `14 * index + 5` and, in a
five-channel build, leaves it in the Y register alone, so index 18 would need
257 and wrap. A derivation is not a qualification, and §3 asks for the boundary
to be demonstrated rather than reasoned about.

WHAT IS DEMONSTRATED

  1. **18 distinct song records play, including index 17.** Each song is one
     sustained note at a pitch unique to its index, so the host can read the
     programmed period back and say which song actually started. A pointer that
     resolved to the wrong record would play the wrong pitch, and an index that
     wrapped into the instrument table would play nothing or garbage.
  2. **A nineteenth song is refused by the compiler**, with a message naming
     the Y-register wrap.
  3. **An out-of-range index while music is already playing** leaves the
     playing song untouched. The runtime does `cmp (song_list),y / bcc / rts`,
     so it returns without playing and without reporting; what must be shown is
     that it does not corrupt what is already running.
  4. **No forbidden access and no mapper IRQ** across the whole sweep.

If index 17 cannot be qualified, §3 directs adopting the upstream conservative
17-song ceiling. This tool reports which ceiling the evidence supports rather
than assuming the derived one.

    python3 -I tools/verify_collection_boundary.py
"""
import argparse
import json
import pathlib
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT))

from nesemu import nes as nes_mod                            # noqa: E402
import oracle                                                # noqa: E402
from nmt import collection, mml                              # noqa: E402

PY = [sys.executable, "-I"]

# One sustained note per song, at a pitch unique to the index. C4 upwards in
# whole tones keeps every period comfortably inside the eleven-bit timer and
# far enough apart that a misread cannot be confused with its neighbour.
BASE_MIDI = 48                  # C3
STEP_SEMITONES = 2
CPU_HZ = 1789773.0


class BoundaryFailure(Exception):
    pass


# Semitone offset of each natural note letter, for turning a MIDI number back
# into MML. Accidentals are written with `+`, which the language raises by a
# semitone; a first version emitted naturals only and refused index 3, which
# maps to F sharp -- a defect in this generator and not a finding about the
# boundary.
_NATURALS = {0: "c", 2: "d", 4: "e", 5: "f", 7: "g", 9: "a", 11: "b"}


def _note_token(midi):
    semis = midi % 12
    if semis in _NATURALS:
        return _NATURALS[semis]
    return _NATURALS[semis - 1] + "+"


def _song_source(index):
    midi = BASE_MIDI + index * STEP_SEMITONES
    octave = midi // 12 - 1
    letter = _note_token(midi)
    return midi, (
        '#TITLE "Boundary %d"\n'
        '#ASSET_ID "boundary-%02d"\n'
        '#TEMPO 120\n'
        '#TICKS_PER_BEAT 48\n'
        '@instrument Probe\n  wave = pulse\n  volume = 15\nend\n'
        'PULSE1: @Probe o%d %s1 %s1\n' % (index, index, octave, letter, letter))


def _expected_period(midi):
    f = 440.0 * (2.0 ** ((midi - 69) / 12.0))
    return int(round(CPU_HZ / (16.0 * f))) - 1


def build_boundary_collection(count):
    """A collection of `count` single-note songs, each at a unique pitch."""
    coll = collection.Collection(name="bench")
    pitches = []
    for index in range(count):
        midi, text = _song_source(index)
        score = mml.parse_string(text, source="<boundary-%d>" % index,
                                search_root=str(ROOT))
        coll.add("boundary-%02d" % index, score)
        pitches.append(midi)
    return coll, pitches


def _link(coll, name):
    gen = ROOT / "build/gen/boundary"
    gen.mkdir(parents=True, exist_ok=True)
    path = gen / ("%s.s" % name)
    path.write_text(coll.emit())
    proc = subprocess.run(
        PY + ["tools/build_bench.py", "--name", name,
              "--include-dir", "third_party/famistudio",
              "--source", "bench/src/header.s",
              "--source", "bench/src/songtest.s",
              "--source", str(path.relative_to(ROOT)),
              "--define", "BENCH_NO_SFX=1",
              "--source", "bench/src/lab_engine.s"],
        cwd=ROOT, capture_output=True, text=True)
    if proc.returncode != 0:
        raise BoundaryFailure("link failed:\n%s%s" % (proc.stdout, proc.stderr))
    out = ROOT / "build/bench" / name
    return out / (name + ".nes"), out / (name + ".map")


class Driver:
    def __init__(self, rom, mapfile):
        self.machine = nes_mod.NES(str(rom))
        self.machine.reset()
        self.addr = {}
        for symbol in ("songtest_index", "songtest_play", "songtest_stop"):
            value = oracle._lookup_symbol(mapfile, symbol)
            if value is None:
                raise BoundaryFailure("the ROM does not export %r" % symbol)
            self.addr[symbol] = value
        self.machine.run_frames(10)

    def play(self, index):
        self.machine.ram[self.addr["songtest_index"]] = index & 0xFF
        self.machine.ram[self.addr["songtest_play"]] = 1

    def stop(self):
        self.machine.ram[self.addr["songtest_stop"]] = 1

    def run(self, frames=1):
        self.machine.run_frames(frames)

    def pulse1_period(self):
        regs = self.machine.apu_regs
        return regs[0x02] | ((regs[0x03] & 0x07) << 8)

    def pulse1_volume(self):
        return self.machine.apu_regs[0x00] & 0x0F


def verify(count=18, verbose=True):
    results = {"requested_count": count, "songs": [], "checks": {}}

    def check(name, ok, detail=""):
        results["checks"][name] = {"pass": bool(ok), "detail": detail}
        if verbose:
            print("  %-46s %s%s" % (name, "PASS" if ok else "FAIL",
                                    ("  " + detail) if detail else ""))
        if not ok:
            raise BoundaryFailure("%s: %s" % (name, detail))

    coll, pitches = build_boundary_collection(count)
    coll.emit()
    check("a %d-song collection compiles" % count, True,
          "%d bytes, %d instruments"
          % (coll.stats["total_data_bytes"], coll.stats["instruments"]))

    # The record for the LAST index must still be addressable in one byte.
    last_offset = (collection.SONG_RECORD_BYTES * (count - 1)
                   + collection.COLLECTION_HEADER_BYTES)
    check("the last song record is addressable in Y", last_offset <= 255,
          "index %d sits at offset %d" % (count - 1, last_offset))

    rom, mapfile = _link(coll, "boundary-%d" % count)

    # ---- every index plays its own song ---------------------------------
    driver = Driver(rom, mapfile)
    wrong = []
    for index in range(count):
        driver.stop()
        driver.run(2)
        driver.play(index)
        driver.run(6)
        observed = driver.pulse1_period()
        expected = _expected_period(pitches[index])
        ok = abs(observed - expected) <= 1
        results["songs"].append({
            "index": index, "midi": pitches[index],
            "expected_period": expected, "observed_period": observed,
            "volume": driver.pulse1_volume(), "correct": ok,
        })
        if not ok:
            wrong.append((index, expected, observed))
    check("all %d indices play their own song" % count, not wrong,
          "wrong: %s" % wrong[:4] if wrong
          else "periods matched within one")

    # Index count-1 specifically, because it is the one the derivation is about.
    last = results["songs"][-1]
    check("index %d plays correctly" % (count - 1), last["correct"],
          "expected period %d, observed %d"
          % (last["expected_period"], last["observed_period"]))

    # ---- an out-of-range index while music is already playing ------------
    driver.stop()
    driver.run(2)
    driver.play(3)
    driver.run(8)
    before = driver.pulse1_period()
    driver.play(count + 7)              # out of range
    driver.run(8)
    after = driver.pulse1_period()
    check("an out-of-range index leaves the playing song alone",
          before == after and after == _expected_period(pitches[3]),
          "period %d before, %d after" % (before, after))

    # ---- and from a stopped state ----------------------------------------
    quiet = Driver(rom, mapfile)
    quiet.play(count + 7)
    quiet.run(10)
    check("an out-of-range index from silence plays nothing",
          quiet.pulse1_volume() == 0,
          "pulse1 volume %d" % quiet.pulse1_volume())

    # ---- invariants ------------------------------------------------------
    check("no forbidden accesses", not driver.machine.violations,
          str(driver.machine.violations[:3]) if driver.machine.violations
          else "none")
    check("no mapper IRQ enabled",
          driver.machine.mapper.irq_enable_writes == 0,
          str(driver.machine.mapper.irq_enable_writes))

    # ---- the compiler refuses one more -----------------------------------
    over, _ = build_boundary_collection(count)
    extra_midi, extra_text = _song_source(count)
    extra = mml.parse_string(extra_text, source="<boundary-extra>",
                            search_root=str(ROOT))
    refused = False
    message = ""
    try:
        over.add("boundary-extra", extra)
    except collection.CollectionError as exc:
        refused = True
        message = str(exc)
    check("the compiler refuses song %d" % count, refused,
          message[:90] if refused else "it was accepted")
    results["refusal_message"] = message

    results["qualified_ceiling"] = count
    results["pass"] = True
    return results


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--count", type=int,
                    default=collection.MAX_SONGS_PER_COLLECTION)
    ap.add_argument("--json-out")
    args = ap.parse_args()
    print("qualifying the collection boundary at %d songs" % args.count)
    try:
        results = verify(args.count)
    except BoundaryFailure as exc:
        print("\nCOLLECTION BOUNDARY QUALIFICATION FAILED: %s" % exc)
        print("HMP-2-R1 section 3 directs adopting the upstream conservative "
              "17-song ceiling if the eighteenth record cannot be qualified "
              "reliably.")
        return 1
    if args.json_out:
        out = ROOT / args.json_out
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(results, indent=2, sort_keys=True))
        print("wrote %s" % out.relative_to(ROOT).as_posix())
    print("\n%d checks, all passed. The %d-song ceiling is QUALIFIED: every "
          "index plays its own song, an out-of-range index neither plays nor "
          "disturbs what is playing, and the compiler refuses one more."
          % (len(results["checks"]), args.count))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
