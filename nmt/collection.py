#!/usr/bin/env python3
"""Multi-song production collections for the FamiStudio Sound Engine.

HMP-2 section 10 asks for several compositions in one data blob with shared
instruments, shared envelopes, a song pointer table, track selection, and
proof that adding a song or an instrument cannot silently redirect an existing
song to the wrong data. This module is that, and the proof obligations are
implemented as refusals rather than left as advice.

THE RUNTIME'S SONG TABLE, read rather than inferred
===================================================

`famistudio_music_play` (vendored runtime, read 2026-12-16) validates the index
and then computes a byte offset into the blob:

    cmp (song_list_ptr),y      ; y = 0, i.e. the song COUNT
    bcc @valid_song
    rts                        ; an out-of-range index plays NOTHING, silently

    asl / sta tmp / asl / tax / asl / adc tmp / stx tmp / adc tmp / adc #5

which is `offset = 14 * index + 5`, left in Y. So the blob is

    +0      song count
    +1..2   instrument table pointer
    +3..4   sample list pointer
    +5      song 0: five channel pointers (10 bytes) then
            <tempo_env, >tempo_env, 0, 0  (4 bytes)
    +19     song 1 ...

**AT MOST 18 SONGS.** With `FAMISTUDIO_NUM_CHANNELS = 5` -- which is what a
2A03-only build is -- the offset is computed in the Y register ALONE. The
runtime's own comment says "we basically assume we have 17 songs or less (17
songs * 14 bytes per song + 5 bytes header < 256)". Index 17 lands at Y = 243;
index 18 would need 257, which wraps to 1 and reads the instrument pointer as
a channel pointer. `MAX_SONGS_PER_COLLECTION` enforces that, and the capacity
model in `docs/SOUNDTRACK_CAPACITY.md` is built on it rather than on an
assumption that a blob can hold any number of tracks.

**AN INVALID INDEX IS SILENT.** The runtime returns without playing and
without any indication. A game that asks for song 7 of a six-song collection
gets silence, not an error, so the collection publishes its index map and the
test suite asserts that the map and the compiled table agree.

WHAT "SHARED" MEANS HERE
========================

  * **Envelopes** are interned across the whole collection by their encoded
    bytes. Two instruments in two different songs with the same volume shape
    point at one envelope. This is where most of the saving is.
  * **Instruments** are merged by NAME, and merging requires the definitions to
    be IDENTICAL. Two songs that use `lead.clear` get one instrument record.
    Two songs that use the name `lead` for different envelopes are an ERROR
    naming both songs -- silently merging them would change what one of the
    songs sounds like, and silently keeping both under one name is impossible
    because the name is the key. HMP-2 section 10: "Do not silently merge
    instruments with different musical behavior."
  * **Phrases** are NOT shared between songs. Each song's phrase labels are
    namespaced by its own prefix, because two songs' phrases can collide by
    name while differing in content, and a cross-song phrase pool would make
    adding a song change an existing song's data -- exactly the hazard section
    10 asks to be excluded.
"""
import dataclasses
import pathlib
import typing

from . import ir, mml, emit_famistudio as fs

# Derived in the module docstring from the runtime's own offset arithmetic.
# Imported from the emitter rather than restated so the two cannot disagree.
SONG_RECORD_BYTES = fs.SONG_RECORD_BYTES
COLLECTION_HEADER_BYTES = fs.COLLECTION_HEADER_BYTES
INSTRUMENT_RECORD_BYTES = fs.INSTRUMENT_RECORD_BYTES
MAX_SONGS_PER_COLLECTION = 18


class CollectionError(Exception):
    pass


@dataclasses.dataclass
class Song:
    """One track in a collection, with the identifier the game will use."""
    song_id: str
    score: ir.Score
    source: str = ""

    @property
    def title(self):
        return self.score.title or self.song_id


class Collection:
    """Several songs compiled into one blob behind one instrument table."""

    def __init__(self, name="collection", data_budget_bytes=None):
        self.name = name
        self.data_budget_bytes = data_budget_bytes
        self.songs = []
        self._ids = set()

    # ------------------------------------------------------------- build
    def add(self, song_id, score, source=""):
        if song_id in self._ids:
            raise CollectionError(
                "song id %r is already in collection %r. The id is the game's "
                "handle on the track and two tracks cannot share one"
                % (song_id, self.name))
        if len(self.songs) >= MAX_SONGS_PER_COLLECTION:
            raise CollectionError(
                "collection %r already holds %d songs, which is the most one "
                "blob can hold. famistudio_music_play computes the song offset "
                "as 14*index+5 in the Y register alone for a five-channel "
                "build, so index %d would need offset %d and Y would wrap. "
                "Split the soundtrack across several collections -- see "
                "docs/SOUNDTRACK_CAPACITY.md"
                % (self.name, MAX_SONGS_PER_COLLECTION,
                   MAX_SONGS_PER_COLLECTION,
                   SONG_RECORD_BYTES * MAX_SONGS_PER_COLLECTION
                   + COLLECTION_HEADER_BYTES))
        self._ids.add(song_id)
        self.songs.append(Song(song_id=song_id, score=score.validate(),
                               source=source))
        return self

    def add_file(self, path, song_id=None, library=None):
        path = pathlib.Path(path)
        score = mml.parse_file(path, library=library)
        return self.add(song_id or path.stem.replace("_", "-"), score,
                        source=path.as_posix())

    # ------------------------------------------------- instrument merging
    def merged_instruments(self):
        """One instrument list for the whole collection.

        Merging is by name and requires identical definitions. The failure
        message names BOTH songs and the field that differs, because "duplicate
        instrument" without them is a message nobody can act on.
        """
        merged = []
        index = {}
        owner = {}
        for song in self.songs:
            for inst in song.score.instruments:
                prior = index.get(inst.name)
                if prior is None:
                    index[inst.name] = len(merged)
                    merged.append(inst)
                    owner[inst.name] = song.song_id
                    continue
                existing = merged[prior]
                difference = _first_difference(existing, inst)
                if difference is not None:
                    raise CollectionError(
                        "songs %r and %r both define an instrument named %r "
                        "and their definitions differ: %s. Merging them would "
                        "silently change what one of the two songs sounds "
                        "like. Either make the definitions identical -- which "
                        "is what importing one shared library does -- or give "
                        "them different names"
                        % (owner[inst.name], song.song_id, inst.name,
                           difference))
        if len(merged) > fs.MAX_INSTRUMENTS:
            raise CollectionError(
                "collection %r needs %d instruments across its %d songs and "
                "this build allows %d"
                % (self.name, len(merged), len(self.songs),
                   fs.MAX_INSTRUMENTS))
        return merged, index

    def _rebased(self, song, merged):
        """A copy of one song whose instrument list is the MERGED list.

        The compiled instrument byte is `$80 | index << 1`, so an index is only
        meaningful against a particular table. Giving every song the same table
        is what makes the indices global, and it is done by rebasing a COPY so
        that the song's own score -- which a caller may still be holding -- is
        untouched.
        """
        clone = dataclasses.replace(song.score, instruments=list(merged))
        return clone.validate()

    # -------------------------------------------------------------- emit
    def emit(self):
        if not self.songs:
            raise CollectionError("collection %r has no songs" % self.name)
        merged, index = self.merged_instruments()

        # One shared envelope pool, interned across every song.
        pool = ([], {})
        emitters = []
        for n, song in enumerate(self.songs):
            emitter = fs.FamiStudioEmitter(
                self._rebased(song, merged), name=self.name,
                prefix="%s_s%d" % (_asm(self.name), n),
                envelope_pool=pool, song_index=n)
            emitter.check_instrument_count()
            emitters.append(emitter)

        # The instrument table is interned ONCE, from the merged list, using
        # the first emitter. Doing it per song would intern the same envelopes
        # repeatedly -- harmless, because interning is by content -- but would
        # also make the table's envelope indices depend on which song was
        # encoded first, which is the kind of thing that changes an artifact
        # hash for no musical reason.
        inst_envs = emitters[0].instrument_table()

        bodies = []
        per_song = {}
        for n, (song, emitter) in enumerate(zip(self.songs, emitters)):
            bodies.extend(["; ---- song %d: %s (%s) ----"
                           % (n, song.song_id, song.title)])
            bodies.extend(emitter.song_body())
            per_song[song.song_id] = {
                "index": n,
                "title": song.title,
                "asset_id": song.score.asset_id,
                "source": song.source,
                "length_frames": song.score.length_frames,
                "loop_frame": song.score.loop_frame,
                "seconds": round(song.score.length_frames / ir.NTSC_FRAME_HZ,
                                 2),
                "phrases": len(song.score.phrases),
                "references": emitter.stats["references"],
                "phrase_bytes": emitter.stats["phrase_bytes"],
                "channel_bytes": emitter.stats["channel_bytes"],
                "instruments": sorted({i.name
                                       for i in song.score.instruments}),
            }

        prefix = _asm(self.name)
        lines = []
        add = lines.append
        add("; Generated by the NES Music Toolkit from NMT-IR v%d. "
            "Do not edit." % ir.IR_VERSION)
        add("; Target: FamiStudio Sound Engine, ca65, NTSC, 2A03 only.")
        add("; MULTI-SONG COLLECTION %r: %d song(s), %d shared instrument(s)."
            % (self.name, len(self.songs), len(merged)))
        add(";")
        add("; Song indices are the game's contract and are assigned in "
            "DECLARATION ORDER.")
        add("; An out-of-range index plays nothing at all and reports nothing: "
            "the runtime")
        add("; does `cmp (song_list),y / bcc / rts`. Call "
            "famistudio_music_play with:")
        for song in self.songs:
            add(";   %3d  %-24s %s" % (per_song[song.song_id]["index"],
                                       song.song_id, song.title))
        add("")
        add('.segment "MUSICDATA"')
        add("")
        add(".export music_data_%s" % prefix)
        for song in self.songs:
            add(".export %s_song_%s = %d"
                % (prefix, _asm(song.song_id), per_song[song.song_id]["index"]))
        add("music_data_%s:" % prefix)
        add("\t.byte %d\t\t\t; song count" % len(self.songs))
        add("\t.word %s_instruments" % prefix)
        add("\t.word %s_samples-4" % prefix)
        shared_tempo_env = emitters[0]._label("tempo_env")
        for song, emitter in zip(self.songs, emitters):
            add("\t; song %d: %s" % (per_song[song.song_id]["index"],
                                     song.song_id))
            for row in emitter.song_pointer_row(
                    tempo_env_label=shared_tempo_env):
                add(row)
        add("")
        add("%s_instruments:" % prefix)
        env_label = emitters[0]._label("env")
        for inst, (v, a, d, p) in zip(merged, inst_envs):
            add("\t.word %s%d, %s%d, %s%d, %s%d\t; %s"
                % (env_label, v, env_label, a, env_label, d, env_label, p,
                   inst.name))
        add("")
        add("%s_samples:" % prefix)
        add("\t.byte 0, 0, 0, 0\t; no DPCM samples; the list must still exist")
        add("")
        add("%s:" % emitters[0]._label("tempo_env"))
        add("\t.byte $00, $01, $80")
        add("")
        for line in emitters[0].envelope_lines():
            add(line)
        add("")
        lines.extend(bodies)

        envelope_bytes = sum(len(e) for e in pool[0])
        phrase_bytes = sum(v["phrase_bytes"] for v in per_song.values())
        channel_bytes = sum(v["channel_bytes"] for v in per_song.values())
        table_bytes = (COLLECTION_HEADER_BYTES
                       + SONG_RECORD_BYTES * len(self.songs))
        instrument_table_bytes = INSTRUMENT_RECORD_BYTES * len(merged)
        total = (phrase_bytes + channel_bytes + envelope_bytes + table_bytes
                 + instrument_table_bytes
                 + fs.SAMPLE_STUB_BYTES + fs.TEMPO_ENV_BYTES)
        self.stats = {
            "name": self.name,
            "songs": len(self.songs),
            "instruments": len(merged),
            "instrument_names": [i.name for i in merged],
            "envelopes": len(pool[0]),
            "envelope_bytes": envelope_bytes,
            "phrase_bytes": phrase_bytes,
            "channel_bytes": channel_bytes,
            "song_table_bytes": table_bytes,
            "instrument_table_bytes": instrument_table_bytes,
            "total_data_bytes": total,
            "max_songs_per_collection": MAX_SONGS_PER_COLLECTION,
            "per_song": per_song,
            "index_map": {s.song_id: per_song[s.song_id]["index"]
                          for s in self.songs},
        }
        if self.data_budget_bytes is not None \
                and total > self.data_budget_bytes:
            raise CollectionError(
                "collection %r compiles to %d bytes and the budget is %d"
                % (self.name, total, self.data_budget_bytes))
        return "\n".join(lines) + "\n"

    # ------------------------------------------------------- measurement
    def savings(self):
        """What sharing actually bought, measured against separate builds.

        Every figure is produced by COMPILING, never estimated: each song is
        emitted on its own with its own envelope pool, and the totals are
        compared with the collection's. HMP-2 section 10 requires actual
        compiled artifacts rather than theoretical compression estimates.
        """
        self.emit()
        separate_env = 0
        separate_inst = 0
        separate_total = 0
        per_song = {}
        for song in self.songs:
            solo = fs.FamiStudioEmitter(song.score, name="solo")
            solo.emit()
            separate_env += solo.stats["envelope_bytes"]
            separate_inst += INSTRUMENT_RECORD_BYTES \
                * len(song.score.instruments)
            # The emitter's own total already includes the header, the song
            # record, the instrument table, the sample stub and the tempo
            # envelope -- it did not before HMP-2-R1, and this added them a
            # second time, double-counting the overhead of every standalone
            # build and overstating what sharing appeared to save.
            solo_total = solo.stats["total_data_bytes"]
            separate_total += solo_total
            per_song[song.song_id] = {
                "standalone_total_bytes": solo_total,
                "standalone_envelope_bytes": solo.stats["envelope_bytes"],
                "standalone_envelopes": len(solo._envelopes),
            }
        combined = self.stats["total_data_bytes"]
        return {
            "songs": len(self.songs),
            "separate_total_bytes": separate_total,
            "collection_total_bytes": combined,
            "saved_bytes": separate_total - combined,
            "saved_percent": (round(100.0 * (separate_total - combined)
                                    / separate_total, 1)
                              if separate_total else 0.0),
            "envelope_bytes_separate": separate_env,
            "envelope_bytes_shared": self.stats["envelope_bytes"],
            "envelope_bytes_saved": separate_env
            - self.stats["envelope_bytes"],
            "instrument_table_bytes_separate": separate_inst,
            "instrument_table_bytes_shared":
                self.stats["instrument_table_bytes"],
            "instrument_records_deduplicated":
                sum(len(s.score.instruments) for s in self.songs)
                - self.stats["instruments"],
            "song_table_bytes": self.stats["song_table_bytes"],
            "per_song": per_song,
        }


def _first_difference(a, b):
    """Name the first field in which two instrument definitions differ."""
    if a.wave != b.wave:
        return "wave %r against %r" % (a.wave, b.wave)
    if a.pitch_relative != b.pitch_relative:
        return "pitch_mode %s against %s" % (
            "relative" if a.pitch_relative else "absolute",
            "relative" if b.pitch_relative else "absolute")
    for field in ("volume", "duty", "arpeggio", "pitch"):
        ea, eb = getattr(a, field), getattr(b, field)
        if (ea is None) != (eb is None):
            return "one sets a %s envelope and the other does not" % field
        if ea is None:
            continue
        if ea.values != eb.values:
            return "%s envelope %s against %s" % (field, ea.values, eb.values)
        if ea.loop != eb.loop:
            return "%s envelope loop %r against %r" % (field, ea.loop, eb.loop)
        if ea.release != eb.release:
            return "%s envelope release %r against %r" % (field, ea.release,
                                                          eb.release)
    return None


def _asm(text):
    out = "".join(ch if ch.isalnum() else "_" for ch in text)
    return out.strip("_").lower() or "collection"


def build(sources, name="collection", library=None, ids=None):
    """Compile several composition sources into one collection."""
    coll = Collection(name=name)
    for n, src in enumerate(sources):
        song_id = ids[n] if ids else None
        coll.add_file(src, song_id=song_id, library=library)
    return coll
