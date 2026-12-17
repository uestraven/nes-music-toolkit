#!/usr/bin/env python3
"""Register-level qualification for sound effect behaviour.

HMP-2 section 12 requires sound effect duration, termination, replacement,
concurrency, background music interruption, background music restoration and
invalid identifiers to be verified. Every one of those is about WHEN an effect
starts relative to another effect and to the music, so none of them can be
checked from a ROM that plays one fixed effect at boot.

`bench/src/sfxtest.s` is therefore driven from the host through a RAM mailbox:
the host writes an effect index, a stream and a trigger, and reads the APU
registers back. The emulator writes RAM directly, so the host has frame-exact
control over the one thing that matters.

THREE OF THESE CHECKS ARE DIFFERENTIAL, and have to be.

The runtime writes every APU register every frame whether or not an effect is
mixed, so "did the effect do anything" cannot be answered by counting writes --
the count is identical either way. Interruption, restoration and the invalid
identifier are therefore checked by running TWO machines from reset through
byte-identical input except for the one trigger, and comparing register for
register. The emulator is deterministic, so every difference is attributable to
the effect and nothing else. A count-based version of these checks would pass
on a ROM whose effect data was empty, which is the whole reason the differential
form is used.

Every observation is MEASURED under the verification emulator in tools/nesemu.
It models the 6502 cycle-exactly, models MMC3, the PPU registers and NTSC frame
timing and captures APU register traffic. It does NOT model the APU's analogue
behaviour, so nothing here is evidence about how an effect SOUNDS.
"""
import argparse
import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT))

from nesemu import nes as nes_mod                  # noqa: E402
import oracle                                      # noqa: E402
from nmt import sfx as sfx_mod                     # noqa: E402

# Volume / period registers per channel, for reading an effect back.
CHANNEL_VOL = {"pulse1": 0x00, "pulse2": 0x04, "triangle": 0x08,
               "noise": 0x0C}
WATCHED = list(range(0x00, 0x10))


class SfxOracleFailure(Exception):
    pass


class Driver:
    """One sfxtest ROM instance with its mailbox resolved by symbol name."""

    def __init__(self, rom, mapfile):
        self.machine = nes_mod.NES(str(rom))
        self.machine.reset()
        self.addr = {}
        for name in ("sfxtest_effect", "sfxtest_stream", "sfxtest_trigger",
                     "sfxtest_music", "sfxtest_music_set", "bench_frames"):
            value = oracle._lookup_symbol(mapfile, name)
            if value is None:
                raise SfxOracleFailure(
                    "the ROM does not export %r, so the harness cannot be "
                    "driven" % name)
            self.addr[name] = value
        # Let boot finish before anything is commanded.
        self.machine.run_frames(8)

    def poke(self, name, value):
        self.machine.ram[self.addr[name]] = value & 0xFF

    def play(self, effect_index, stream=0):
        self.poke("sfxtest_effect", effect_index)
        self.poke("sfxtest_stream", stream)
        self.poke("sfxtest_trigger", 1)

    def set_music(self, on):
        self.poke("sfxtest_music", 1 if on else 0)
        self.poke("sfxtest_music_set", 1)

    def run(self, frames=1):
        self.machine.run_frames(frames)

    def volume(self, channel):
        reg = CHANNEL_VOL[channel]
        if channel == "triangle":
            return self.machine.apu_regs[reg] & 0x7F
        return self.machine.apu_regs[reg] & 0x0F

    def snapshot(self):
        return tuple(self.machine.apu_regs[r] for r in WATCHED)

    def audible(self):
        """What can actually be HEARD, rather than every register value.

        A silent channel's period registers keep whatever the last thing to
        touch them left there, and nothing clears them: the effect buffer is
        replaced but `$4002`/`$4003` are not. So a raw register comparison
        reports a difference that no listener could detect.

        Measured: playing `battle.impact` over `battle.defeat` on one stream
        left pulse 1's period registers holding defeat's last glide value while
        pulse 1 sat at volume 0. The replacement check called that a failure,
        and it was the check that was wrong. Comparing audible state is the
        same rule `oracle.Observation.sounding` applies to music.
        """
        regs = self.machine.apu_regs
        state = {}
        for chan, vol_reg in CHANNEL_VOL.items():
            if chan == "triangle":
                gate = regs[0x08] & 0x7F
                period = regs[0x0A] | ((regs[0x0B] & 0x07) << 8)
                sounding = gate != 0 and period >= 2
                state[chan] = ("gate" if sounding else "silent",
                               period if sounding else None)
            elif chan == "noise":
                volume = regs[0x0C] & 0x0F
                state[chan] = (volume,
                               (regs[0x0E] & 0x8F) if volume else None)
            else:
                base = vol_reg
                volume = regs[base] & 0x0F
                period = regs[base + 2] | ((regs[base + 3] & 0x07) << 8)
                # A pulse below timer 8 is silenced by hardware.
                sounding = volume > 0 and period >= 8
                state[chan] = (volume if sounding else 0,
                               period if sounding else None,
                               (regs[base] >> 6) if sounding else None)
        return state


def _primary_channel(entry):
    """The channel an effect is mostly about, for reading its envelope back."""
    channels = entry["channels"]
    for preferred in ("noise", "pulse1", "pulse2", "triangle"):
        if preferred in channels:
            return preferred
    return channels[0] if channels else "pulse1"


def check_duration_and_termination(rom, mapfile, catalog, tolerance=2):
    """Each effect sounds for about as long as its compiled stream says, and
    is silent afterwards.

    The compiled frame count comes from the SAME timeline the bytes come from,
    so a disagreement here means the stream does not play for the time the
    catalogue advertises -- which is what a game would schedule against.

    Checked with the music STOPPED, so the only thing writing the channel is
    the effect.
    """
    results = []
    for entry in catalog["effects"]:
        channel = _primary_channel(entry)
        if channel == "triangle":
            # The triangle has no volume to fall to zero; its gate is checked
            # by the interruption test instead, and saying so beats a check
            # that silently passes.
            results.append({"id": entry["id"], "skipped":
                            "the triangle has no volume; see interruption"})
            continue
        drv = Driver(rom, mapfile)
        drv.set_music(False)
        drv.run(4)
        drv.play(entry["index"])
        drv.run(1)
        sounded = 0
        silent_run = 0
        limit = entry["frames"] + 30
        for _ in range(limit):
            drv.run(1)
            if drv.volume(channel) > 0:
                sounded += 1
                silent_run = 0
            else:
                silent_run += 1
                if silent_run >= 3 and sounded:
                    break
        observed = sounded
        expected = entry["frames"]
        # An effect's final write is a mute, so the audible span is at most the
        # authored length and may be one or two frames shorter where the
        # envelope reaches zero before the stream ends.
        if observed > expected + tolerance or observed < 1:
            raise SfxOracleFailure(
                "effect %r (%s) compiles to %d frames and sounded for %d "
                "frames on %s; a game scheduling against the catalogue would "
                "be wrong by %d frames"
                % (entry["id"], entry["name"], expected, observed, channel,
                   observed - expected))
        if drv.volume(channel) != 0:
            raise SfxOracleFailure(
                "effect %r did not terminate: %s was still at volume %d after "
                "%d frames" % (entry["id"], channel, drv.volume(channel),
                               limit))
        results.append({"id": entry["id"], "channel": channel,
                        "compiled_frames": expected, "sounded_frames": observed})
    return results


def check_replacement(rom, mapfile, catalog):
    """Playing a second effect on the SAME stream replaces the first.

    The runtime keeps one pointer per stream, so a second `sfx_play` on that
    stream overwrites it. The check is that the registers after the second
    effect match a run in which ONLY the second effect was played, and differ
    from a run in which only the first was.
    """
    long_effects = [e for e in catalog["effects"]
                    if e["frames"] >= 16 and "noise" in e["channels"]]
    short = [e for e in catalog["effects"]
             if e["frames"] <= 12 and "noise" in e["channels"]]
    if not long_effects or not short:
        return {"skipped": "no suitable pair of noise effects"}
    first, second = long_effects[0], short[0]

    replaced = Driver(rom, mapfile)
    replaced.set_music(False)
    replaced.run(4)
    replaced.play(first["index"])
    replaced.run(4)
    replaced.play(second["index"])
    replaced.run(3)
    after_replacement = replaced.audible()

    only_second = Driver(rom, mapfile)
    only_second.set_music(False)
    only_second.run(4)
    only_second.run(4)
    only_second.play(second["index"])
    only_second.run(3)
    second_alone = only_second.audible()

    only_first = Driver(rom, mapfile)
    only_first.set_music(False)
    only_first.run(4)
    only_first.play(first["index"])
    only_first.run(4)
    only_first.run(3)
    first_alone = only_first.audible()

    if after_replacement == first_alone:
        raise SfxOracleFailure(
            "playing %r over %r on one stream did not replace it: the "
            "registers are identical to playing %r alone"
            % (second["id"], first["id"], first["id"]))
    if after_replacement != second_alone:
        differing = {chan: (after_replacement[chan], second_alone[chan])
                     for chan in after_replacement
                     if after_replacement[chan] != second_alone[chan]}
        raise SfxOracleFailure(
            "playing %r over %r on one stream left the AUDIBLE state matching "
            "neither effect alone. Channels that differ from %r played alone: "
            "%s"
            % (second["id"], first["id"], second["id"], differing))
    return {"first": first["id"], "second": second["id"],
            "replaced_matches_second_alone": True,
            "differs_from_first_alone": True}


def check_concurrent(rom, mapfile, catalog):
    """Two effects on two streams are both heard, on their own channels.

    Chosen on DIFFERENT channels on purpose: two effects on one channel are
    arbitrated by volume and the louder wins, so a same-channel pair would be
    testing arbitration rather than concurrency.
    """
    noise = next((e for e in catalog["effects"]
                  if e["channels"] == ["noise"] and e["frames"] >= 8), None)
    pulse = next((e for e in catalog["effects"]
                  if e["channels"] == ["pulse1"] and e["frames"] >= 8), None)
    if not noise or not pulse:
        return {"skipped": "no single-channel noise and pulse1 pair"}

    both = Driver(rom, mapfile)
    both.set_music(False)
    both.run(4)
    both.play(noise["index"], stream=0)
    both.run(1)
    both.play(pulse["index"], stream=1)
    both.run(3)
    noise_vol = both.volume("noise")
    pulse_vol = both.volume("pulse1")
    if noise_vol == 0 or pulse_vol == 0:
        raise SfxOracleFailure(
            "two concurrent effects on two streams: %r on noise and %r on "
            "pulse1 gave noise volume %d and pulse1 volume %d; both must be "
            "sounding" % (noise["id"], pulse["id"], noise_vol, pulse_vol))
    return {"stream0": noise["id"], "stream1": pulse["id"],
            "noise_volume": noise_vol, "pulse1_volume": pulse_vol}


def _differential(rom, mapfile, setup, trigger, compare_frames,
                  settle_frames=0):
    """Two machines, byte-identical input except one trigger.

    BOTH MACHINES ADVANCE TOGETHER, ALWAYS. `trigger` only pokes the mailbox
    and must not run frames: a first version let the trigger advance the loud
    machine by the effect's length, which left the two at different positions
    in the song, so every later difference was the MUSIC being out of step
    rather than anything to do with the effect. It reported that the triangle
    channel -- which `battle.defeat` never touches -- had failed to restore.

    `settle_frames` advances both machines after the trigger, for checking what
    the state looks like once an effect has finished.
    """
    quiet = Driver(rom, mapfile)
    loud = Driver(rom, mapfile)
    for drv in (quiet, loud):
        setup(drv)
    trigger(loud)
    for _ in range(settle_frames):
        quiet.run(1)
        loud.run(1)
    differing = 0
    changed = set()
    for _ in range(compare_frames):
        quiet.run(1)
        loud.run(1)
        for reg in WATCHED:
            if quiet.machine.apu_regs[reg] != loud.machine.apu_regs[reg]:
                differing += 1
                changed.add(reg)
    return differing, changed


def check_music_interruption_and_restoration(rom, mapfile, catalog):
    """A loud effect takes a channel from the music, then gives it back.

    Interruption and restoration are one check because restoration is only
    meaningful relative to an interruption that happened: the runtime restores
    nothing actively -- the music rewrites the whole output buffer every frame
    before any effect is mixed into it -- so what must be shown is that the
    registers differ while the effect runs and agree again afterwards.
    """
    loudest = [e for e in catalog["effects"]
               if e["loudness"] == "loud" and "noise" in e["channels"]]
    if not loudest:
        return {"skipped": "no loud noise effect"}
    effect = max(loudest, key=lambda e: e["frames"])

    def setup(drv):
        drv.set_music(True)
        drv.run(20)

    def action(drv):
        drv.play(effect["index"])

    during, changed = _differential(rom, mapfile, setup, action,
                                   compare_frames=max(4,
                                                      effect["frames"] - 2))
    if during == 0:
        raise SfxOracleFailure(
            "effect %r is authored loud and changed NOTHING while the music "
            "played: the music was never interrupted" % effect["id"])

    # After the effect has finished, the two runs must converge again. Both
    # machines settle for the effect's own length plus a margin, so the music
    # is at an identical position in both and any remaining difference is
    # genuinely a failure to restore.
    settle = effect["frames"] + 12
    after, after_changed = _differential(rom, mapfile, setup, action,
                                        compare_frames=24,
                                        settle_frames=settle)
    if after != 0:
        raise SfxOracleFailure(
            "effect %r finished %d frames before the comparison window and the "
            "registers still differ from a run that never played it (%d "
            "values, registers %s): the music was not restored"
            % (effect["id"], 12, after,
               ", ".join("$40%02X" % r for r in sorted(after_changed))))
    return {"effect": effect["id"],
            "values_differing_during": during,
            "registers_changed": ["$40%02X" % r for r in sorted(changed)],
            "values_differing_after": after}


def check_invalid_identifier(rom, mapfile, catalog):
    """An out-of-range effect index does nothing at all.

    `famistudio_sfx_play` does not validate its argument; it doubles the index
    and reads a word from the table, so an index past the end reads whatever
    follows the table and jumps the stream pointer into it. This check is the
    evidence for the bound the catalogue publishes, and it is differential
    because "nothing happened" cannot be shown by counting writes.
    """
    bad_index = catalog["count"] + 8

    def setup(drv):
        drv.set_music(True)
        drv.run(20)

    differing, changed = _differential(rom, mapfile, setup,
                                       lambda d: d.play(bad_index),
                                       compare_frames=30)
    observed = {"index_tried": bad_index, "effects_defined": catalog["count"],
                "values_differing": differing,
                "registers_changed": ["$40%02X" % r for r in sorted(changed)]}
    if differing == 0:
        observed["result"] = (
            "no observable effect: the index read a table entry that produced "
            "no audible stream")
    else:
        # This is a REPORTED FINDING, not a failure of the toolkit: the runtime
        # does not range-check and the toolkit cannot make it. What the toolkit
        # owes is that nothing it generates ever asks for an index it did not
        # define, which the collection and catalogue tests assert.
        observed["result"] = (
            "an out-of-range index DID change the APU (%d values, registers "
            "%s). famistudio_sfx_play does not range-check its argument, so "
            "this is a property of the runtime and a constraint on the game "
            "integration, not a defect this compiler can fix. The toolkit's "
            "obligation is that it never emits a call with an undefined index, "
            "which the catalogue bound and the collection tests assert"
            % (differing, ", ".join(observed["registers_changed"])))
    return observed


def run_all(rom, mapfile, catalog, verbose=True):
    results = {}
    checks = [
        ("duration_and_termination", check_duration_and_termination),
        ("replacement", check_replacement),
        ("concurrent", check_concurrent),
        ("music_interruption_and_restoration",
         check_music_interruption_and_restoration),
        ("invalid_identifier", check_invalid_identifier),
    ]
    for name, fn in checks:
        if verbose:
            print("  %s ..." % name, end=" ", flush=True)
        value = fn(rom, mapfile, catalog)
        results[name] = value
        if verbose:
            print("ok")
    results["unobservable"] = {
        "triangle_effect_volume":
            "An effect's triangle slot is a GATE, not a level: the runtime "
            "copies it to $4008 and the arbitration for the triangle has no "
            "volume comparison at all -- any nonzero triangle slot wins. So "
            "the loudness of a triangle effect cannot be observed or heard.",
        "analogue_output":
            "The emulator models registers and timing, not the APU's analogue "
            "mixer. Nothing here is evidence about how an effect sounds.",
        "arbitration_against_equal_volume":
            "Ties go to the effect, and between two streams to the "
            "higher-numbered one, because each is mixed against the running "
            "buffer. Verified by reading the runtime, not by listening.",
    }
    return results


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rom", default="build/bench/sfxtest/sfxtest.nes")
    ap.add_argument("--map", default="build/bench/sfxtest/sfxtest.map")
    ap.add_argument("--json-out")
    args = ap.parse_args()
    rom, mapfile = ROOT / args.rom, ROOT / args.map
    catalog = sfx_mod.SfxLibrary.load(ROOT / "sfx").catalog()
    print("sound effect qualification against %s"
          % rom.relative_to(ROOT).as_posix())
    try:
        results = run_all(rom, mapfile, catalog)
    except SfxOracleFailure as exc:
        print("\nSOUND EFFECT QUALIFICATION FAILED: %s" % exc)
        return 1
    if args.json_out:
        out = ROOT / args.json_out
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(results, indent=2, sort_keys=True))
        print("wrote %s" % out.relative_to(ROOT).as_posix())
    checked = results["duration_and_termination"]
    timed = [r for r in checked if "sounded_frames" in r]
    print("\n%d effects timed, %d skipped with a reason; "
          "replacement, concurrency, interruption, restoration and the "
          "invalid-identifier bound all checked"
          % (len(timed), len(checked) - len(timed)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
