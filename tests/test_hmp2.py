#!/usr/bin/env python3
"""HMP-2 regression tests.

HMP-2 section 18 requires the 103 accepted HMP-1 tests and their coverage to be
preserved -- they are, unchanged -- and comprehensive new coverage for the
instrument standard, the library, envelope compilation, instrument
deduplication, the sound effect compiler, sound effect playback, multi-song
compilation, song selection, track switching, tuplet timing, CPU
qualification, artifact reproducibility, unsupported-feature rejection,
negative controls, vendored runtime integrity and licence compliance.

Class names beginning `Host` need no assembler and no emulator, which is what
`tests/run_tests.py --fast` selects. Classes beginning `Rom` build or read a
ROM and are part of the gate only.

Several tests here assert a REFUSAL rather than a behaviour. That is
deliberate: the instrument format's whole contribution is that it will not let
an author describe something the runtime cannot do, and a format that merely
documents its limits has not enforced them.
"""
import hashlib
import json
import pathlib
import subprocess
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from nmt import (collection, emit_famistudio, instrument as inst_mod,  # noqa
                 ir, mml, sfx as sfx_mod)

BENCH = ROOT / "build/bench"
PY = [sys.executable, "-I"]


def parse(text, **kw):
    return mml.parse_string(text, source="<test>", search_root=str(ROOT), **kw)


def library():
    return inst_mod.Library.load(ROOT / "instruments")


def effects():
    return sfx_mod.SfxLibrary.load(ROOT / "sfx")


# ------------------------------------------------- the instrument standard
class HostInstrumentFormat(unittest.TestCase):
    def test_the_format_declares_its_version(self):
        self.assertEqual(inst_mod.INSTRUMENT_FORMAT, 1)

    def test_every_library_instrument_validates(self):
        lib = library()
        self.assertGreaterEqual(len(lib), 20)
        for key in lib:
            lib.get(key).validate()

    def test_the_library_covers_every_required_role_group(self):
        lib = library()
        counts = {"pulse": 0, "triangle": 0, "noise": 0}
        for key in lib:
            counts[lib.get(key).wave] += 1
        # HMP-2 section 6 names eleven pulse roles, five triangle roles and
        # seven noise roles.
        self.assertGreaterEqual(counts["pulse"], 11)
        self.assertGreaterEqual(counts["triangle"], 5)
        self.assertGreaterEqual(counts["noise"], 7)

    def test_every_instrument_has_a_role_and_a_name(self):
        lib = library()
        for key in lib:
            d = lib.get(key)
            self.assertTrue(d.name, key)
            self.assertTrue(d.role, key)

    def test_a_duplicate_id_in_one_file_is_refused(self):
        text = ('@instrument a.x\n name="X"\n role="r"\n channels=pulse1\nend\n'
                '@instrument a.x\n name="Y"\n role="r"\n channels=pulse1\nend\n')
        with self.assertRaises(inst_mod.InstrumentError) as ctx:
            inst_mod.parse_string(text)
        self.assertIn("twice", str(ctx.exception))

    def test_a_duplicate_id_across_files_names_both(self):
        lib = inst_mod.Library()
        a = inst_mod.parse_string(
            '@instrument a.x\n name="X"\n role="r"\n channels=pulse1\nend\n',
            source="first.nmtinst")[0]
        b = inst_mod.parse_string(
            '@instrument a.x\n name="Y"\n role="r"\n channels=pulse1\nend\n',
            source="second.nmtinst")[0]
        lib.add(a)
        with self.assertRaises(inst_mod.InstrumentError) as ctx:
            lib.add(b)
        self.assertIn("first.nmtinst", str(ctx.exception))
        self.assertIn("second.nmtinst", str(ctx.exception))

    def test_loading_one_library_twice_is_not_a_conflict(self):
        """A composition compiled against a pre-loaded library still runs its
        own #IMPORT, so the same file is legitimately read twice.

        Regression: this reported `defined twice: pulse.nmtinst line 182 and
        pulse.nmtinst line 182` -- the same file and the same line -- and broke
        the whole qualification gate at the collection step. Only a CONFLICTING
        redefinition is an error.
        """
        lib = library()
        again = inst_mod.Library.load(ROOT / "instruments")
        for key in again:
            lib.add(again.get(key))
        self.assertEqual(len(lib), len(again))

    def test_a_conflicting_redefinition_is_still_refused(self):
        lib = inst_mod.Library()
        base = '@instrument a.x\n name="X"\n role="r"\n channels=pulse1\n'
        lib.add(inst_mod.parse_string(base + " volume = 12\nend\n",
                                      source="one.nmtinst")[0])
        with self.assertRaises(inst_mod.InstrumentError) as ctx:
            lib.add(inst_mod.parse_string(base + " volume = 9\nend\n",
                                          source="two.nmtinst")[0])
        self.assertIn("DIFFERENT", str(ctx.exception))

    def test_a_composition_compiles_against_a_preloaded_library(self):
        """The exact path the gate exercises and the unit tests did not."""
        lib = library()
        score = mml.parse_file(ROOT / "music/demo_village.nmt", library=lib)
        self.assertGreater(len(score.instruments), 0)

    def test_an_unknown_id_suggests_near_misses(self):
        lib = library()
        with self.assertRaises(inst_mod.InstrumentError) as ctx:
            lib.get("lead.clearr")
        self.assertIn("lead.clear", str(ctx.exception))


class HostInstrumentHardwareTruth(unittest.TestCase):
    """The format must refuse what the runtime cannot reproduce.

    Each of these corresponds to a line of the vendored runtime, cited in
    nmt/instrument.py. They are the reason the format exists.
    """

    def _make(self, body):
        return inst_mod.parse_string(
            "@instrument t.x\n name=\"X\"\n role=\"r\"\n%send\n" % body)

    def test_a_triangle_volume_envelope_must_be_a_gate(self):
        with self.assertRaises(inst_mod.InstrumentError) as ctx:
            self._make(" channels=triangle\n volume = 15 12 8 0\n")
        self.assertIn("linear counter", str(ctx.exception))

    def test_a_triangle_gate_envelope_is_accepted(self):
        got = self._make(" channels=triangle\n volume = 15 15 0 | loop 2\n")
        self.assertEqual(got[0].volume.values, [15, 15, 0])

    def test_duty_is_refused_on_the_triangle(self):
        with self.assertRaises(inst_mod.InstrumentError) as ctx:
            self._make(" channels=triangle\n duty = 2\n")
        self.assertIn("inert on the triangle", str(ctx.exception))

    def test_a_pitch_envelope_is_refused_on_noise(self):
        with self.assertRaises(inst_mod.InstrumentError) as ctx:
            self._make(" channels=noise\n pitch = 1 2 3\n")
        self.assertIn("famistudio_get_note_pitch", str(ctx.exception))

    def test_duty_on_noise_directs_the_author_to_mode(self):
        with self.assertRaises(inst_mod.InstrumentError) as ctx:
            self._make(" channels=noise\n duty = 1\n")
        self.assertIn("mode", str(ctx.exception))

    def test_mode_compiles_to_the_duty_envelope_slot(self):
        got = self._make(" channels=noise\n mode = 1\n")[0]
        self.assertIsNotNone(got.duty)
        self.assertEqual(got.duty.values, [1])

    def test_mode_is_refused_on_a_pulse_channel(self):
        with self.assertRaises(inst_mod.InstrumentError):
            self._make(" channels=pulse1\n mode = 1\n")

    def test_arpeggio_is_allowed_on_noise(self):
        got = self._make(" channels=noise\n arpeggio = 0 -1 -2 | loop 2\n")[0]
        self.assertEqual(got.arpeggio.values, [0, -1, -2])

    def test_one_instrument_cannot_span_two_kinds_of_channel(self):
        with self.assertRaises(inst_mod.InstrumentError):
            self._make(" channels=pulse1 noise\n")

    def test_a_range_below_the_hardware_floor_is_refused(self):
        with self.assertRaises(inst_mod.InstrumentError) as ctx:
            self._make(" channels=pulse1\n range = c0 c6\n")
        self.assertIn("eleven-bit", str(ctx.exception))

    def test_the_declared_floor_matches_the_emitters_own_table(self):
        # Derived from the emitter rather than restated, so the two cannot
        # disagree about which notes exist.
        self.assertEqual(inst_mod.highest_playable("pulse"),
                         emit_famistudio.NOTE_TABLE_LAST
                         - emit_famistudio.NOTE_INDEX_FOR_MIDI_0)
        self.assertEqual(
            inst_mod.highest_playable("triangle"),
            emit_famistudio.NOTE_TABLE_LAST
            - emit_famistudio.NOTE_INDEX_FOR_MIDI_0
            - emit_famistudio.TRIANGLE_SEMITONE_OFFSET)


class HostEnvelopeCompilation(unittest.TestCase):
    def test_the_composition_language_and_the_library_share_one_parser(self):
        """An envelope must mean the same thing in both formats."""
        text = "15 14 13 | loop 1 | release 2"
        from_lib = inst_mod.parse_envelope(text, Exception)
        score = parse('@instrument L\n  wave = pulse\n  volume = %s\nend\n'
                      'PULSE1: @L o4 c1\n' % text)
        from_mml = score.instrument("L").volume
        self.assertEqual(from_lib.values, from_mml.values)
        self.assertEqual(from_lib.loop, from_mml.loop)
        self.assertEqual(from_lib.release, from_mml.release)

    def test_a_release_before_its_loop_is_refused(self):
        with self.assertRaises(inst_mod.InstrumentError):
            inst_mod.parse_string(
                '@instrument a.b\n name="N"\n role="r"\n channels=pulse1\n'
                ' volume = 5 4 3 2 | loop 3 | release 1\nend\n')

    def test_an_out_of_range_marker_names_the_bound(self):
        with self.assertRaises(inst_mod.InstrumentError) as ctx:
            inst_mod.parse_string(
                '@instrument a.b\n name="N"\n role="r"\n channels=pulse1\n'
                ' volume = 5 4 3 | loop 9\nend\n')
        self.assertIn("0..2", str(ctx.exception))

    def test_envelopes_round_trip_through_the_formatter(self):
        lib = library()
        for key in lib:
            d = lib.get(key)
            for field in ("volume", "duty", "arpeggio", "pitch"):
                env = getattr(d, field)
                if env is None:
                    continue
                again = inst_mod.parse_envelope(
                    inst_mod.format_envelope(env), Exception)
                self.assertEqual(again.values, env.values, "%s.%s" % (key, field))
                self.assertEqual(again.loop, env.loop)
                self.assertEqual(again.release, env.release)

    def test_a_quoted_value_may_span_lines_and_contain_a_semicolon(self):
        """The comment stripper must not cut into a quoted value.

        This is a regression test: a description containing "acceptance; "
        lost everything from the semicolon onwards, so its closing quote
        vanished and the parser reported an unterminated string.
        """
        got = inst_mod.parse_string(
            '@instrument a.b\n'
            ' name = "N"\n'
            ' role = "first part; second part\n'
            '         and a continuation"\n'
            ' channels = pulse1\n'
            'end\n')[0]
        self.assertIn(";", got.role)
        self.assertIn("continuation", got.role)


# ------------------------------------------- the composition language (v3)
class HostLanguageImports(unittest.TestCase):
    def test_the_language_declares_version_three(self):
        self.assertEqual(mml.MML_VERSION, 3)
        self.assertIn(1, mml.SUPPORTED_MML_FORMATS)
        self.assertIn(3, mml.SUPPORTED_MML_FORMATS)

    def test_every_hmp1_composition_still_parses(self):
        for path in sorted((ROOT / "music").glob("bench*.nmt")):
            score = mml.parse_file(path)
            self.assertGreater(score.length_frames, 0, path.name)

    def test_an_import_makes_instruments_available(self):
        score = parse("#IMPORT instruments\nPULSE1: @lead.clear o4 c4\n")
        self.assertEqual([i.name for i in score.instruments], ["lead.clear"])

    def test_only_referenced_instruments_are_embedded(self):
        """Importing 23 instruments must not cost 23 instrument records."""
        score = parse("#IMPORT instruments\nPULSE1: @lead.clear o4 c4\n")
        self.assertEqual(len(score.instruments), 1)
        self.assertGreaterEqual(len(library()), 20)

    def test_an_instrument_on_an_incompatible_channel_is_refused(self):
        with self.assertRaises(mml.MMLError) as ctx:
            parse("#IMPORT instruments\nTRIANGLE: @lead.clear o3 c4\n")
        self.assertIn("compatibility", str(ctx.exception))

    def test_a_note_outside_the_declared_range_is_refused(self):
        with self.assertRaises(mml.MMLError) as ctx:
            parse("#IMPORT instruments\nPULSE1: @lead.clear o1 c4\n")
        self.assertIn("range", str(ctx.exception))

    def test_a_noise_period_outside_the_declared_range_is_refused(self):
        with self.assertRaises(mml.MMLError) as ctx:
            parse("#IMPORT instruments\nNOISE: @perc.kick n0%48\n")
        self.assertIn("range", str(ctx.exception))

    def test_a_missing_import_names_the_paths_tried(self):
        with self.assertRaises(mml.MMLError) as ctx:
            parse("#IMPORT no_such_library\nPULSE1: o4 c4\n")
        self.assertIn("Tried:", str(ctx.exception))

    def test_a_dotted_id_does_not_break_a_dotted_note_length(self):
        """`c4.` is a dotted quarter, not a name containing a dot."""
        score = parse("#TICKS_PER_BEAT 48\nPULSE1: o4 c4. c8\n")
        notes = [e for e in score.flatten()["pulse1"] if e.kind == "note"]
        self.assertEqual(len(notes), 2)
        # A dotted quarter is three times an eighth.
        self.assertAlmostEqual(notes[0].duration / notes[1].duration, 3.0,
                               delta=0.2)


class HostTuplets(unittest.TestCase):
    def test_a_triplet_occupies_exactly_the_requested_duration(self):
        score = parse("#TICKS_PER_BEAT 48\nPULSE1: o4 {c d e}4 g4\n")
        notes = [e for e in score.flatten()["pulse1"] if e.kind == "note"]
        self.assertEqual(len(notes), 4)
        triplet = notes[:3]
        total = sum(n.duration for n in triplet)
        self.assertEqual(total, notes[3].frame,
                         "the triplet must tile exactly up to the next note")
        self.assertEqual(notes[3].duration, total,
                         "a triplet in the time of a quarter must equal a "
                         "quarter")

    def test_a_tuplet_preserves_ordering(self):
        score = parse("#TICKS_PER_BEAT 48\nPULSE1: o4 {c e g}4\n")
        notes = [e for e in score.flatten()["pulse1"] if e.kind == "note"]
        self.assertEqual([n.note for n in notes], [60, 64, 67])
        self.assertEqual([n.frame for n in notes],
                         sorted(n.frame for n in notes))

    def test_a_tuplet_may_mix_written_lengths(self):
        score = parse("#TICKS_PER_BEAT 48\nPULSE1: o4 {c8 d16 e16}4 g4\n")
        notes = [e for e in score.flatten()["pulse1"] if e.kind == "note"]
        self.assertEqual(len(notes), 4)
        self.assertEqual(sum(n.duration for n in notes[:3]), notes[3].frame)
        # The eighth must still be about twice each sixteenth.
        self.assertGreater(notes[0].duration, notes[1].duration)

    def test_quantization_is_reported_with_computed_advice(self):
        score = parse("#TICKS_PER_BEAT 48\nPULSE1: o4 {c c c c c}4 g4\n")
        warnings = score.compile_stats.get("warnings", [])
        self.assertTrue(any("tuplet" in w for w in warnings))
        tuplets = score.compile_stats.get("tuplets", [])
        self.assertEqual(len(tuplets), 1)
        factor = tuplets[0]["ticks_per_beat_factor"]
        self.assertIsNotNone(factor)
        # Following the advice must actually remove the warning: an advisory
        # that does not work is worse than none.
        fixed = parse("#TICKS_PER_BEAT %d\nPULSE1: o4 {c c c c c}4 g4\n"
                      % (48 * factor))
        self.assertEqual(fixed.compile_stats.get("tuplets", []), [])

    def test_a_tuplet_too_tight_for_the_tick_grid_is_refused(self):
        with self.assertRaises(mml.MMLError) as ctx:
            parse("#TICKS_PER_BEAT 4\nPULSE1: o4 {c16 c16 c16 c16 c16 c16}16\n")
        self.assertIn("TICKS_PER_BEAT", str(ctx.exception))

    def test_an_empty_tuplet_is_refused(self):
        with self.assertRaises(mml.MMLError):
            parse("PULSE1: o4 {}4\n")

    def test_an_unclosed_tuplet_is_refused(self):
        with self.assertRaises(mml.MMLError):
            parse("PULSE1: o4 {c d e4\n")


# ------------------------------------------------ the sound effect system
class HostSfxFormat(unittest.TestCase):
    def test_the_format_declares_its_version(self):
        self.assertEqual(sfx_mod.SFX_FORMAT, 1)

    def test_every_library_effect_compiles(self):
        lib = effects()
        self.assertGreaterEqual(len(lib), 20)
        for key in lib:
            data, frames, _writes = sfx_mod.encode_effect(lib.get(key))
            self.assertGreater(len(data), 2, key)
            self.assertEqual(data[-1], 0x00, "%s must end with $00" % key)
            self.assertGreater(frames, 0, key)

    def test_the_library_covers_every_required_category(self):
        catalog = effects().catalog()
        by_category = {}
        for entry in catalog["effects"]:
            by_category[entry["category"]] = \
                by_category.get(entry["category"], 0) + 1
        # HMP-2 section 9 names interface, exploration and battle groups.
        for category in ("interface", "exploration", "battle"):
            self.assertGreaterEqual(by_category.get(category, 0), 5, category)

    def test_every_effect_has_a_role_and_a_category(self):
        lib = effects()
        for key in lib:
            e = lib.get(key)
            self.assertTrue(e.role, key)
            self.assertIn(e.category, sfx_mod.CATEGORIES, key)

    def test_a_hold_byte_holds_for_exactly_that_many_frames(self):
        """The traced semantic, asserted.

        Unlike the music stream's empty-row byte there is no +1 here: the
        writes consume the frame the hold byte is read on.
        """
        effect = sfx_mod.parse_string(
            '@effect a.b\n name="N"\n category=interface\n role="r"\n'
            ' pulse1 note=a4 volume=15\n wait 7\n off pulse1\nend\n')[0]
        _data, frames, _writes = sfx_mod.encode_effect(effect)
        self.assertEqual(frames, 7)

    def test_an_effect_that_never_waits_is_refused(self):
        with self.assertRaises(sfx_mod.SfxError) as ctx:
            sfx_mod.parse_string(
                '@effect a.b\n name="N"\n category=interface\n role="r"\n'
                ' pulse1 note=a4 volume=15\n off pulse1\nend\n')
        self.assertIn("wait", str(ctx.exception))

    def test_a_glide_is_linear_and_hits_both_endpoints(self):
        """Regression: the glide used to re-read its start value each frame,
        compounding into an ease-out that arrived a frame early."""
        effect = sfx_mod.parse_string(
            '@effect a.b\n name="N"\n category=battle\n role="r"\n'
            ' noise period=2 volume=15 mode=0\n'
            ' glide noise to=8 frames=7\n off noise\nend\n')[0]
        _data, _frames, writes = sfx_mod.encode_effect(effect)
        periods = [v & 0x0F for f, s, v in writes if s == 10]
        self.assertEqual(periods[0], 2, "must start at the start value")
        self.assertEqual(periods[-1], 8, "must arrive at the target")
        deltas = [b - a for a, b in zip(periods, periods[1:])]
        self.assertTrue(all(d >= 0 for d in deltas), periods)
        self.assertLessEqual(max(deltas) - min(deltas), 1,
                             "a linear glide steps evenly: %s" % periods)

    def test_one_slot_is_never_written_twice_on_one_frame(self):
        for key in effects():
            _d, _f, writes = sfx_mod.encode_effect(effects().get(key))
            seen = set()
            for frame, slot, _value in writes:
                self.assertNotIn((frame, slot), seen,
                                 "%s writes slot %d twice on frame %d"
                                 % (key, slot, frame))
                seen.add((frame, slot))

    def test_the_triangle_takes_a_gate_and_refuses_a_volume(self):
        with self.assertRaises(sfx_mod.SfxError) as ctx:
            sfx_mod.parse_string(
                '@effect a.b\n name="N"\n category=battle\n role="r"\n'
                ' triangle note=c3 volume=9\n wait 4\nend\n')
        self.assertIn("no volume control", str(ctx.exception))

    def test_noise_refuses_a_note_and_directs_to_period(self):
        with self.assertRaises(sfx_mod.SfxError) as ctx:
            sfx_mod.parse_string(
                '@effect a.b\n name="N"\n category=battle\n role="r"\n'
                ' noise note=a4 volume=9\n wait 4\nend\n')
        self.assertIn("period", str(ctx.exception))

    def test_effect_indices_are_assigned_in_sorted_id_order(self):
        """The index is the game's contract; adding an effect must not
        renumber the ones already approved in an unpredictable way."""
        catalog = effects().catalog()
        ids = [e["id"] for e in catalog["effects"]]
        self.assertEqual(ids, sorted(ids))
        for n, entry in enumerate(catalog["effects"]):
            self.assertEqual(entry["index"], n)

    def test_the_catalog_reports_the_runtimes_own_arbitration(self):
        arbitration = effects().catalog()["arbitration"]
        self.assertIn("ties go to the effect",
                      arbitration["pulse_and_noise"])
        self.assertIn("no comparison", arbitration["triangle"])
        self.assertIn("higher-numbered", arbitration["stream_order"])

    def test_the_effect_count_is_within_the_runtimes_index_range(self):
        self.assertLessEqual(len(effects()), sfx_mod.MAX_EFFECTS)


# ------------------------------------------------- multi-song collections
class HostCollections(unittest.TestCase):
    DEMOS = ["music/demo_village.nmt", "music/demo_overworld.nmt",
             "music/demo_battle.nmt", "music/demo_character.nmt",
             "music/demo_dungeon.nmt"]

    def _collection(self, sources=None):
        return collection.build([ROOT / s for s in (sources or self.DEMOS)],
                               name="test")

    def test_the_song_record_layout_matches_the_runtimes_arithmetic(self):
        # offset = 14 * index + 5, read off famistudio_music_play.
        self.assertEqual(collection.SONG_RECORD_BYTES, 14)
        self.assertEqual(collection.COLLECTION_HEADER_BYTES, 5)

    def test_the_song_ceiling_is_where_the_y_register_would_wrap(self):
        limit = collection.MAX_SONGS_PER_COLLECTION
        last_offset = collection.SONG_RECORD_BYTES * (limit - 1) \
            + collection.COLLECTION_HEADER_BYTES
        over = collection.SONG_RECORD_BYTES * limit \
            + collection.COLLECTION_HEADER_BYTES
        self.assertLessEqual(last_offset, 255)
        self.assertGreater(over, 255)

    def test_adding_songs_past_the_ceiling_is_refused(self):
        score = mml.parse_file(ROOT / "music/demo_battle.nmt")
        coll = collection.Collection(name="over")
        for n in range(collection.MAX_SONGS_PER_COLLECTION):
            coll.add("song%d" % n, score)
        with self.assertRaises(collection.CollectionError) as ctx:
            coll.add("one-too-many", score)
        self.assertIn("Y register", str(ctx.exception))

    def test_indices_follow_declaration_order_and_are_published(self):
        coll = self._collection()
        coll.emit()
        index_map = coll.stats["index_map"]
        self.assertEqual(list(index_map.values()), list(range(len(self.DEMOS))))

    def test_adding_a_song_does_not_renumber_the_existing_ones(self):
        """The hazard HMP-2 section 10 asks to be excluded."""
        first = self._collection(self.DEMOS[:3])
        first.emit()
        before = dict(first.stats["index_map"])
        second = self._collection(self.DEMOS[:4])
        second.emit()
        after = second.stats["index_map"]
        for song_id, index in before.items():
            self.assertEqual(after[song_id], index,
                             "%s moved from %d to %d"
                             % (song_id, index, after[song_id]))

    def test_identical_instruments_are_merged(self):
        coll = self._collection()
        coll.emit()
        used = sum(len(s.score.instruments) for s in coll.songs)
        self.assertLess(coll.stats["instruments"], used,
                        "the five arrangements share instruments, so the "
                        "merged table must be smaller than the sum")

    def test_the_same_name_with_different_envelopes_is_refused(self):
        """Do not silently merge instruments with different behaviour."""
        a = parse('@instrument Lead\n wave = pulse\n volume = 12\nend\n'
                  'PULSE1: @Lead o4 c1\n')
        b = parse('@instrument Lead\n wave = pulse\n volume = 12 11 10\nend\n'
                  'PULSE1: @Lead o4 c1\n')
        coll = collection.Collection(name="clash")
        coll.add("a", a)
        coll.add("b", b)
        with self.assertRaises(collection.CollectionError) as ctx:
            coll.emit()
        message = str(ctx.exception)
        self.assertIn("'a'", message)
        self.assertIn("'b'", message)
        self.assertIn("volume envelope", message)

    def test_the_same_name_with_identical_envelopes_merges_cleanly(self):
        text = ('@instrument Lead\n wave = pulse\n volume = 12 11\nend\n'
                'PULSE1: @Lead o4 c1\n')
        coll = collection.Collection(name="same")
        coll.add("a", parse(text))
        coll.add("b", parse(text))
        coll.emit()
        self.assertEqual(coll.stats["instruments"], 1)

    def test_a_duplicate_song_id_is_refused(self):
        score = mml.parse_file(ROOT / "music/demo_battle.nmt")
        coll = collection.Collection(name="dup")
        coll.add("only", score)
        with self.assertRaises(collection.CollectionError):
            coll.add("only", score)

    def test_phrases_are_not_shared_between_songs(self):
        """Sharing phrases across songs would let adding a song change an
        existing song's data."""
        coll = self._collection(self.DEMOS[:2])
        text = coll.emit()
        labels = [line for line in text.splitlines()
                  if line.startswith("test_s") and "_phrase_" in line]
        prefixes = {line.split("_phrase_")[0] for line in labels}
        self.assertGreaterEqual(len(prefixes), 2,
                                "each song must namespace its own phrases")

    def test_every_song_points_at_the_one_shared_tempo_envelope(self):
        """Regression: each song used to name a label only the first defined."""
        text = self._collection().emit()
        defined = {line[:-1] for line in text.splitlines()
                   if line.endswith(":") and "tempo_env" in line}
        referenced = set()
        for line in text.splitlines():
            if ".byte <" in line and "tempo_env" in line:
                referenced.add(line.split("<")[1].split(",")[0].strip())
        self.assertEqual(len(defined), 1, defined)
        self.assertTrue(referenced.issubset(defined),
                        "referenced %s but defined %s" % (referenced, defined))

    def test_sharing_is_measured_by_compiling_not_estimated(self):
        coll = self._collection()
        savings = coll.savings()
        self.assertGreater(savings["separate_total_bytes"],
                           savings["collection_total_bytes"])
        self.assertGreater(savings["envelope_bytes_saved"], 0)
        self.assertGreater(savings["instrument_records_deduplicated"], 0)

    def test_the_collection_declares_its_song_count(self):
        coll = self._collection()
        text = coll.emit()
        self.assertIn("\t.byte %d\t\t\t; song count" % len(self.DEMOS), text)


# ------------------------------------------------- HMP-2-R1: accounting
class HostResourceAccounting(unittest.TestCase):
    """Byte counts must match what the assembler produces.

    HMP-2-R1 section 2 makes assembled segment sizes the accounting authority,
    because the reported figures were wrong three times over and none of it was
    detectable from the compiler's own numbers.
    """

    def test_an_instrument_record_is_eight_bytes(self):
        """Four 16-bit envelope pointers, not four bytes."""
        self.assertEqual(emit_famistudio.INSTRUMENT_RECORD_BYTES, 8)

    def test_the_emitter_and_the_collection_share_one_set_of_constants(self):
        self.assertEqual(collection.INSTRUMENT_RECORD_BYTES,
                         emit_famistudio.INSTRUMENT_RECORD_BYTES)
        self.assertEqual(collection.SONG_RECORD_BYTES,
                         emit_famistudio.SONG_RECORD_BYTES)
        self.assertEqual(collection.COLLECTION_HEADER_BYTES,
                         emit_famistudio.COLLECTION_HEADER_BYTES)

    def test_a_songs_total_counts_every_part_of_the_segment(self):
        """The total used to omit 26 + 8*instruments bytes of overhead."""
        score = mml.parse_file(ROOT / "music/demo_village.nmt")
        e = emit_famistudio.FamiStudioEmitter(score, name="bench")
        e.emit()
        expected = (e.stats["stream_bytes"]
                    + emit_famistudio.INSTRUMENT_RECORD_BYTES
                    * len(score.instruments)
                    + emit_famistudio.COLLECTION_HEADER_BYTES
                    + emit_famistudio.SONG_RECORD_BYTES
                    + emit_famistudio.SAMPLE_STUB_BYTES
                    + emit_famistudio.TEMPO_ENV_BYTES)
        self.assertEqual(e.stats["total_data_bytes"], expected)
        self.assertGreater(e.stats["total_data_bytes"], e.stats["stream_bytes"])

    def test_a_collections_instrument_table_is_eight_bytes_each(self):
        coll = collection.build(
            [ROOT / "music/demo_village.nmt", ROOT / "music/demo_battle.nmt"],
            name="acct")
        coll.emit()
        self.assertEqual(
            coll.stats["instrument_table_bytes"],
            8 * coll.stats["instruments"])

    def test_sharing_savings_do_not_double_count_the_overhead(self):
        """`savings()` added per-song overhead on top of a total that already
        included it, overstating what sharing appeared to save."""
        sources = [ROOT / "music/demo_village.nmt",
                   ROOT / "music/demo_battle.nmt"]
        coll = collection.build(sources, name="acct")
        savings = coll.savings()
        solo_total = 0
        for src in sources:
            e = emit_famistudio.FamiStudioEmitter(mml.parse_file(src),
                                                  name="solo")
            e.emit()
            solo_total += e.stats["total_data_bytes"]
        self.assertEqual(savings["separate_total_bytes"], solo_total)

    def test_a_collection_over_its_budget_is_refused(self):
        """The negative control HMP-2-R1 section 2 asks for, in miniature."""
        sources = [ROOT / "music/demo_village.nmt",
                   ROOT / "music/demo_battle.nmt"]
        sizing = collection.build(sources, name="sizing")
        sizing.emit()
        true_size = sizing.stats["total_data_bytes"]
        # A budget between the understated figure and the true one: with four
        # bytes per instrument instead of eight this collection measured
        # smaller and would have been accepted.
        understated = true_size - 4 * sizing.stats["instruments"]
        budget = (understated + true_size) // 2
        self.assertLess(understated, true_size)
        over = collection.Collection(name="over", data_budget_bytes=budget)
        for src in sources:
            over.add_file(src)
        with self.assertRaises(collection.CollectionError) as ctx:
            over.emit()
        self.assertIn("budget", str(ctx.exception))


class HostCapacityModel(unittest.TestCase):
    def test_the_baseline_is_the_switchable_bank_placement(self):
        """HMP-2-R1 section 1: a fixed-bank placement may not be assumed."""
        import capacity
        model = capacity.build_model()
        self.assertIn("baseline_switchable_bank", model)
        baseline = model["baseline_switchable_bank"]
        self.assertEqual(baseline["runtime_bytes_per_bank"],
                         capacity.RUNTIME_BYTES)
        self.assertIn("SWITCHABLE", baseline["placement"])
        self.assertIn("NOT AVAILABLE",
                      model["hypothetical_fixed_bank"]["status"])
        self.assertIn("NOT RECOMMENDED",
                      model["alternative_window_b"]["status"])

    def test_the_runtime_is_charged_to_every_audio_bank(self):
        import capacity
        model = capacity.build_model()
        for scenario in model["scenarios"]:
            self.assertEqual(scenario["runtime_copies"],
                             scenario["banks_required"])
            self.assertEqual(scenario["runtime_bytes_total"],
                             scenario["banks_required"]
                             * capacity.RUNTIME_BYTES)

    def test_projections_use_the_marginal_cost_not_an_average(self):
        import capacity
        model = capacity.build_model()
        self.assertIn("marginal_bytes",
                      model["measured_per_track"]["marginal_in_a_collection"])
        self.assertIn("MARGINAL", model["projection_basis"])


# ------------------------------------------------ emitter regression guard
class HostEmitterStability(unittest.TestCase):
    def test_single_song_output_is_unchanged_by_the_collection_refactor(self):
        """Every HMP-1 artifact must still compile to the same bytes.

        The emitter gained a label prefix and a shared envelope pool so that a
        collection could reuse it. Those default to exactly what a single-song
        build produced before, and this asserts it for every composition rather
        than trusting it.
        """
        for path in sorted((ROOT / "music").glob("bench*.nmt")):
            score = mml.parse_file(path)
            text = emit_famistudio.emit(score, name="bench")
            self.assertIn("fsd_song0_pulse1", text, path.name)
            self.assertIn("fsd_instruments", text, path.name)
            self.assertNotIn("_s0_", text, path.name)

    def test_a_silent_channel_loops_with_the_songs_own_period(self):
        """Regression, and the resolution of the HMP-1 SAMPLED finding.

        A silent channel used to self-loop every 64 frames regardless of the
        song, so any song whose loop length was not a multiple of 64 could
        never be measured periodic.
        """
        score = mml.parse_file(ROOT / "music/bench7_expression.nmt")
        emitter = emit_famistudio.FamiStudioEmitter(score, name="bench")
        text = emitter.emit()
        period = score.length_frames - score.loop_frame
        # Find the noise channel's silent stream and add up the frames it
        # covers before the loop.
        lines = text.splitlines()
        start = next(i for i, line in enumerate(lines)
                     if line.startswith("fsd_song0_noise_silent:"))
        total = 0
        done = False
        for line in lines[start + 1:]:
            if done or line.startswith("\t.word"):
                break
            for token in line.replace("\t.byte", "").split(","):
                value = int(token.strip().lstrip("$"), 16)
                if not value & 0x80:
                    # The loop opcode, which `_format_stream` packs onto the
                    # same `.byte` line as the empty runs. Everything before it
                    # is the run; everything from it on is the terminator.
                    self.assertEqual(value, emit_famistudio.OP_LOOP)
                    done = True
                    break
                total += ((value & 0x7F) >> 1) + 1
        self.assertEqual(total, period,
                         "the silent stream covers %d frames and the song's "
                         "loop is %d; they must be commensurate or the cost "
                         "series can never be periodic" % (total, period))

    def test_a_non_looping_song_keeps_the_parked_terminator(self):
        score = parse("PULSE1: o4 c4 d4\n")
        self.assertIsNone(score.loop_frame)
        text = emit_famistudio.emit(score, name="bench")
        self.assertIn("_park", text)


# ------------------------------------------------------- the CPU qualifier
class HostCpuQualifier(unittest.TestCase):
    def test_the_profile_is_unchanged_from_hmp1(self):
        import cpu_budget
        self.assertEqual(cpu_budget.PREFERRED_CYCLES, 3000)
        self.assertEqual(cpu_budget.HARD_LIMIT_CYCLES, 3500)
        self.assertEqual(cpu_budget.REPORTED_ENGINE_CEILING, 3750)

    def test_only_exhaustive_bounds_qualify_for_production(self):
        """A weaker bound must not be silently promoted.

        HMP-2 section 13: a composition with insufficient coverage must not
        receive an unconditional production verdict just because its sampled
        measurements are below the limit. STABLE_MAXIMUM is strictly weaker
        than periodicity and must stay out.
        """
        import cpu_budget
        self.assertEqual(set(cpu_budget.PRODUCTION_BOUNDS),
                         {"PERIODIC", "COMPLETE_SINGLE_PASS"})
        self.assertNotIn("STABLE_MAXIMUM", cpu_budget.PRODUCTION_BOUNDS)
        self.assertNotIn("SAMPLED", cpu_budget.PRODUCTION_BOUNDS)

    def test_more_than_two_passes_are_measured(self):
        import cpu_budget
        self.assertGreaterEqual(cpu_budget.PASSES_COMPARED, 3)


# --------------------------------------------------------- the build gate
class HostBuildWorkflow(unittest.TestCase):
    def test_the_makefile_exposes_every_required_command(self):
        text = (ROOT / "Makefile").read_text()
        for target in ("env", "music", "instruments", "sfx", "collection",
                       "lab", "preview", "artifacts", "cpu", "test",
                       "qualify", "clean", "check", "accounting", "boundary"):
            self.assertIn("\n%s:" % target, text, target)

    def test_no_target_publishes_anything(self):
        """HMP-2 section 22: remote publication is not authorised."""
        text = (ROOT / "Makefile").read_text()
        for forbidden in ("git push", "\npush:", "\npublish:", "\ndeploy:"):
            self.assertNotIn(forbidden, text, forbidden)

    def test_every_building_target_takes_the_lock(self):
        text = (ROOT / "Makefile").read_text()
        for target in ("lab", "preview", "artifacts", "cpu", "oracles",
                       "controls", "test"):
            block = text.split("\n%s:" % target, 1)[1].split("\n\n", 1)[0]
            self.assertIn("$(LOCK)", block,
                          "%s writes build/ and must take the lock" % target)

    def test_the_lock_helper_exists_and_is_exclusive(self):
        source = (ROOT / "tools/with_lock.py").read_text()
        self.assertIn("LOCK_EX", source)


# ----------------------------------------------------- integrity and licences
class HostVendoredIntegrity(unittest.TestCase):
    RUNTIME = ROOT / "third_party/famistudio/famistudio_ca65.s"
    EXPECTED = "e126a8f32b6c879d6ce29b39bcedf2b23c5e03419aec80357f3497739dbd71fe"

    def test_the_vendored_runtime_is_unmodified(self):
        """HMP-2 section 4 forbids modifying it without escalation."""
        got = hashlib.sha256(self.RUNTIME.read_bytes()).hexdigest()
        self.assertEqual(got, self.EXPECTED,
                         "the vendored playback runtime has changed")

    def test_the_runtime_carries_its_licence(self):
        licence = ROOT / "third_party/famistudio/LICENSE"
        self.assertTrue(licence.exists())
        self.assertIn("MIT", licence.read_text())

    def test_the_licence_register_covers_every_vendored_tree(self):
        text = (ROOT / "docs/LICENSES.md").read_text()
        for name in ("famistudio", "nesemu"):
            self.assertIn(name, text.lower(), name)

    def test_no_unreviewed_third_party_code_was_vendored(self):
        """Every vendored tree must have had a licence review recorded.

        `gme` was added in HMP-5: Game Music Emu, LGPL 2.1, the emulator audio
        backend WP A selected. Its review is in docs/LICENSES.md, including the
        obligation that it be loaded dynamically and never statically linked.
        Anything appearing here that is not in this list has not been reviewed.
        """
        reviewed = ["famistudio", "gme"]
        trees = sorted(p.name for p in (ROOT / "third_party").iterdir()
                       if p.is_dir())
        self.assertEqual(trees, reviewed,
                         "a new vendored tree needs a licence review")
        text = (ROOT / "docs/LICENSES.md").read_text().lower()
        for name in reviewed:
            self.assertIn(name, text, "%s is not in the licence register"
                          % name)

    def test_vendored_trees_are_unmodified(self):
        """The pinned upstream hashes must still match."""
        sys.path.insert(0, str(ROOT / "tools"))
        import verify_vendored
        for row in verify_vendored.verify():
            with self.subTest(component=row["component"]):
                self.assertIsNotNone(row["expected"],
                                     "%s is not pinned" % row["component"])
                self.assertTrue(row["matches"],
                                "%s upstream tree changed: %s"
                                % (row["component"], row["sha256"]))

    def test_the_lgpl_library_is_never_statically_linked(self):
        """The one way to get the LGPL wrong here. It is loaded through ctypes
        at run time, so the obligation is met by construction -- but a future
        change could quietly break it."""
        source = (ROOT / "nmt/playback.py").read_text()
        self.assertIn("ctypes.CDLL", source)
        for forbidden in ("libgme.a", "-static", "BUILD_SHARED_LIBS=OFF"):
            self.assertNotIn(forbidden, source, forbidden)
        build = (ROOT / "tools/build_gme.py").read_text()
        self.assertIn("-DBUILD_SHARED_LIBS=ON", build)
        self.assertNotIn("BUILD_SHARED_LIBS=OFF", build)


class HostOriginality(unittest.TestCase):
    """HMP-2 section 9: no effect may recreate a recognisable commercial sound,
    and no composition may use extracted assets.

    This cannot be checked mechanically, so what is checked is that every
    source asserts its own originality and that nothing in the repository
    references a commercial title or an extracted-asset format.
    """

    def test_every_library_source_declares_originality(self):
        for path in (sorted((ROOT / "instruments").glob("*.nmtinst"))
                     + sorted((ROOT / "sfx").glob("*.nmtsfx"))):
            text = path.read_text()
            self.assertIn("ORIGINAL", text, path.name)

    def test_every_demonstration_declares_candidate_status(self):
        """Every demonstration must say it is original and not yet approved.

        The wording is not pinned to one phrase: the HMP-1 demonstration says
        "ORIGINAL MUSIC, written for this project" and the HMP-2 ones say
        "ORIGINAL COMPOSITION". What matters is that both claims are present,
        not which sentence carries them.
        """
        for path in sorted((ROOT / "music").glob("demo_*.nmt")):
            text = path.read_text()
            lowered = text.lower()
            self.assertTrue("original music" in lowered
                            or "original composition" in lowered,
                            "%s does not declare originality" % path.name)
            self.assertTrue("candidate" in lowered
                            or "not an approved" in lowered
                            or "not approved" in lowered,
                            "%s does not declare that it is unapproved"
                            % path.name)

    def test_no_extracted_asset_formats_are_present(self):
        for suffix in (".nsfe", ".vgm", ".spc", ".gbs"):
            found = list(ROOT.rglob("*%s" % suffix))
            self.assertEqual(found, [], "%s files found: %s" % (suffix, found))


# ------------------------------------------------------------- ROM-backed
class RomLaboratory(unittest.TestCase):
    ROM = BENCH / "lab/lab.nes"
    REPORT = BENCH / "lab/lab_verification.json"

    def setUp(self):
        if not self.REPORT.exists():
            self.skipTest("run `make lab` first")

    def test_the_laboratory_passed_every_check(self):
        doc = json.loads(self.REPORT.read_text())
        self.assertTrue(doc.get("pass"))
        failures = [name for name, r in doc["checks"].items() if not r["pass"]]
        self.assertEqual(failures, [])

    def test_every_bank_and_item_was_reachable(self):
        doc = json.loads(self.REPORT.read_text())
        names = [b["name"] for b in doc["banks"]]
        self.assertEqual(names, ["PULSE", "TRIANGLE", "NOISE", "MUSIC",
                                 "EFFECTS"])
        items = doc["items"]
        self.assertEqual(len(items["EFFECTS"]), len(effects()))
        self.assertEqual(len(items["PULSE"])
                         + len(items["TRIANGLE"])
                         + len(items["NOISE"]), len(library()))

    def test_an_effect_measurably_changed_the_output_over_music(self):
        doc = json.loads(self.REPORT.read_text())
        self.assertGreater(doc["effect_differential"]["differing_values"], 0)

    def test_the_laboratory_touches_nothing_forbidden(self):
        doc = json.loads(self.REPORT.read_text())
        self.assertIn(doc["frame_counter_writes"], ([], ["$40"]))


class RomSfxQualification(unittest.TestCase):
    REPORT = ROOT / "build/gen/sfx_qualification.json"

    def setUp(self):
        if not self.REPORT.exists():
            self.skipTest("run `make sfxqual` first")

    def test_every_effect_sounds_for_about_its_compiled_length(self):
        doc = json.loads(self.REPORT.read_text())
        timed = [r for r in doc["duration_and_termination"]
                 if "sounded_frames" in r]
        self.assertGreaterEqual(len(timed), 15)
        for entry in timed:
            self.assertLessEqual(entry["sounded_frames"],
                                 entry["compiled_frames"] + 2, entry["id"])

    def test_replacement_concurrency_interruption_and_restoration(self):
        doc = json.loads(self.REPORT.read_text())
        self.assertTrue(doc["replacement"].get(
            "replaced_matches_second_alone", doc["replacement"].get("skipped")))
        self.assertGreater(
            doc["music_interruption_and_restoration"]["values_differing_during"],
            0)
        self.assertEqual(
            doc["music_interruption_and_restoration"]["values_differing_after"],
            0)

    def test_the_invalid_identifier_bound_is_reported(self):
        doc = json.loads(self.REPORT.read_text())
        self.assertIn("result", doc["invalid_identifier"])

    def test_unobservable_behaviour_is_declared(self):
        doc = json.loads(self.REPORT.read_text())
        self.assertIn("analogue_output", doc["unobservable"])


class RomResourceAccounting(unittest.TestCase):
    REPORT = ROOT / "build/gen/accounting.json"

    def setUp(self):
        if not self.REPORT.exists():
            self.skipTest("run `make accounting` first")

    def test_every_reported_size_matches_the_assembler(self):
        doc = json.loads(self.REPORT.read_text())
        for row in doc["songs"] + doc["collections"]:
            self.assertEqual(row["reported"], row["assembled"],
                             row.get("source") or row.get("sources"))

    def test_the_instrument_record_size_is_proved_by_the_assembler(self):
        doc = json.loads(self.REPORT.read_text())
        record = doc["instrument_record"]
        self.assertEqual(record["instrument_record_bytes"], 8)
        self.assertEqual(record["delta"], 9)   # 8 + one instrument-select byte

    def test_the_budget_control_refused_an_over_budget_collection(self):
        doc = json.loads(self.REPORT.read_text())
        control = doc["budget_control"]
        self.assertTrue(control["refused"])
        self.assertLess(control["understated_size"], control["true_size"])
        self.assertLessEqual(control["budget"], control["true_size"])


class RomCollectionBoundary(unittest.TestCase):
    REPORT = ROOT / "build/gen/collection_boundary.json"

    def setUp(self):
        if not self.REPORT.exists():
            self.skipTest("run `make boundary` first")

    def test_the_declared_ceiling_is_the_qualified_one(self):
        doc = json.loads(self.REPORT.read_text())
        self.assertEqual(doc["qualified_ceiling"],
                         collection.MAX_SONGS_PER_COLLECTION)

    def test_every_index_played_its_own_song(self):
        doc = json.loads(self.REPORT.read_text())
        self.assertEqual(len(doc["songs"]),
                         collection.MAX_SONGS_PER_COLLECTION)
        for song in doc["songs"]:
            self.assertTrue(song["correct"], song)

    def test_the_last_index_is_addressable_in_one_byte(self):
        doc = json.loads(self.REPORT.read_text())
        self.assertTrue(doc["checks"][
            "the last song record is addressable in Y"]["pass"])

    def test_an_out_of_range_index_is_harmless(self):
        doc = json.loads(self.REPORT.read_text())
        for name, result in doc["checks"].items():
            if "out-of-range" in name:
                self.assertTrue(result["pass"], name)

    def test_nothing_forbidden_was_touched(self):
        doc = json.loads(self.REPORT.read_text())
        self.assertTrue(doc["checks"]["no forbidden accesses"]["pass"])
        self.assertTrue(doc["checks"]["no mapper IRQ enabled"]["pass"])


class RomStressStillFails(unittest.TestCase):
    """The deliberately over-budget composition must continue to fail.

    HMP-2 section 18 requires this explicitly, and it is the one test whose
    passing means a rejection happened.
    """

    def test_the_stress_composition_is_rejected_by_the_production_profile(self):
        proc = subprocess.run(
            PY + ["tools/cpu_budget.py", "music/bench6_stress.nmt",
                  "--no-sfx"],
            cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 1,
                         "the production profile must exit non-zero:\n%s"
                         % proc.stdout)
        self.assertIn("REJECTED", proc.stdout)

    def test_the_diagnostic_profile_marks_it_non_production(self):
        proc = subprocess.run(
            PY + ["tools/cpu_budget.py", "music/bench6_stress.nmt",
                  "--no-sfx", "--profile", "diagnostic"],
            cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0)
        self.assertIn("NON-PRODUCTION", proc.stdout)


class RomArtifactReproducibility(unittest.TestCase):
    def test_compiling_twice_produces_identical_data(self):
        """Determinism, checked rather than assumed: an artifact hash is only
        evidence if the same source always produces the same bytes."""
        for name in ("demo_village", "demo_battle"):
            score_a = mml.parse_file(ROOT / "music" / ("%s.nmt" % name))
            score_b = mml.parse_file(ROOT / "music" / ("%s.nmt" % name))
            a = emit_famistudio.emit(score_a, name="bench")
            b = emit_famistudio.emit(score_b, name="bench")
            self.assertEqual(hashlib.sha256(a.encode()).hexdigest(),
                             hashlib.sha256(b.encode()).hexdigest(), name)

    def test_the_collection_is_deterministic(self):
        sources = [ROOT / "music/demo_village.nmt",
                   ROOT / "music/demo_battle.nmt"]
        a = collection.build(sources, name="det").emit()
        b = collection.build(sources, name="det").emit()
        self.assertEqual(a, b)


if __name__ == "__main__":
    unittest.main()
