#!/usr/bin/env python3
"""FamiStudio Text -> NMT-IR v2. The import half of the interoperability path.

HMP-4 §7. The exporter in `nmt/emit_fstext.py` is the other half; this reads the
same documented interchange format back and produces a validated canonical
representation.

QUALIFICATION STATUS: **FORMAT-VERIFIED, NOT APPLICATION-VERIFIED.**

Every rule below was read out of the authoritative upstream reader,
`FamiStudio/Source/IO/FamistudioTextFile.cs` at revision
`5695ff65d22acbc40f862c5142a643e5ccb8c9bc`. The actual FamiStudio application
could not be executed in the engineering environment -- see
`docs/evidence/hmp4/WP_A_BLOCKED.json` -- so **no file has been produced by, or
fed to, the real application.** That gap is not closed by reading its source,
and nothing here may be reported as application-level qualification
(HMP-4 §5, §22; HMP-4-R1 §3).

THE GRAMMAR, from the reader's own regexes
==========================================

    NameRegex       ^\\s*([^"=\\s]+)\\s*(.*)\\s*$
    AttributeRegex  ([^"=\\s]+)\\s*=\\s*"((?:""|[^"])+)"

A line is `Type Key="Value" ...`. Everything after the type must look like an
attribute or the reader rejects the line outright. `""` inside a value is an
escaped quote. Indentation carries no meaning to the reader; nesting is
established by ORDER -- an `Envelope` belongs to the `Instrument` above it, a
`Note` to the `Pattern` above it.

TWO UNITS THAT DO NOT MATCH, which is the trap in this format
==============================================================

From the writer (line 244 and line 285 of the upstream file):

  * `PatternLength` and `BeatLength` are written **divided by NoteLength**, so
    they are in ROWS;
  * `Note Time` is written as the raw internal index, which is in **frames** at
    `NoteLength` resolution.

An importer that treats both as rows, or both as frames, silently retimes every
note. A test asserts the distinction on a fixture with `NoteLength > 1`.

The reader also enforces `min(Groove) == NoteLength` and rejects a song whose
`PatternLength * NoteLength` reaches `Pattern.MaxLength`; both are reproduced
here so this importer refuses what the application would refuse.

STRICT BY DEFAULT
=================

HMP-4 §7 forbids silent feature removal and requires the production import mode
to be strict. An unsupported feature raises `ImportRefused` naming the source
line, the song, the channel, the pattern, the feature, the reason and a
corrective action. `lossy=True` downgrades refusals to recorded losses and must
be requested deliberately; the CLI spells it `--allow-lossy` and the report
names every loss.
"""
import dataclasses
import pathlib
import re
import typing

from . import ir

# Qualification categories, HMP-4-R1 §4. Carried in every report this module
# produces so that a format-level result can never be read as an
# application-level one.
FORMAT_VERIFIED = "FORMAT-VERIFIED"
APPLICATION_VERIFIED = "APPLICATION-VERIFIED"
UNSUPPORTED = "UNSUPPORTED"
BLOCKED = "BLOCKED"

NAME_RE = re.compile(r'^\s*([^"=\s]+)\s*(.*?)\s*$')
ATTR_RE = re.compile(r'([^"=\s]+)\s*=\s*"((?:""|[^"])+)"')

NOTE_NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
NOTE_RE = re.compile(r"^([A-G]#?)(-?\d)$")

# FamiStudio channel type -> NMT-IR channel. Anything absent is expansion audio
# or DPCM and is refused.
CHANNEL_FROM_TYPE = {
    "Square1": "pulse1",
    "Square2": "pulse2",
    "Triangle": "triangle",
    "Noise": "noise",
}
EXPANSION_CHANNELS = (
    "DPCM", "VRC6Square1", "VRC6Square2", "VRC6Saw", "VRC7Fm1", "VRC7Fm2",
    "VRC7Fm3", "VRC7Fm4", "VRC7Fm5", "VRC7Fm6", "FdsWave", "Mmc5Square1",
    "Mmc5Square2", "Mmc5Dpcm", "N163Wave1", "N163Wave2", "N163Wave3",
    "N163Wave4", "N163Wave5", "N163Wave6", "N163Wave7", "N163Wave8",
    "S5BSquare1", "S5BSquare2", "S5BSquare3", "EPSMSquare1", "EPSMSquare2",
)

# Note attributes this importer understands. Anything else present on a Note is
# refused by name rather than ignored.
SUPPORTED_NOTE_ATTRS = frozenset((
    "Time", "Value", "Duration", "Release", "Instrument", "Arpeggio",
    "SlideTarget", "Attack", "Volume", "VolumeSlideTarget", "VibratoSpeed",
    "VibratoDepth", "DutyCycle",
))
# Present in the format, meaningful to FamiStudio, and NOT representable by
# this toolkit. Each carries the reason given to the author.
UNSUPPORTED_NOTE_ATTRS = {
    "Speed": "FamiTracker tempo speed; this toolkit compiles in FamiStudio "
             "tempo mode only",
    "FinePitch": "the fine-pitch effect has no NMT-IR event",
    "NoteDelay": "note delay is a FamiTracker-tempo row effect",
    "CutDelay": "cut delay is a FamiTracker-tempo row effect",
    "DeltaCounter": "DPCM delta counter; DPCM is not authorised",
    "PhaseReset": "phase reset is disabled in the qualified runtime "
                  "configuration (FAMISTUDIO_USE_PHASE_RESET = 0)",
    "EnvelopePeriod": "expansion-audio envelope period",
    "FdsModSpeed": "FDS expansion audio is not authorised",
    "FdsModDepth": "FDS expansion audio is not authorised",
}

# FamiStudio envelope type names -> NMT-INST fields.
ENVELOPE_FIELDS = {
    "Volume": "volume",
    "DutyCycle": "duty",
    "Arpeggio": "arpeggio",
    "Pitch": "pitch",
}
UNSUPPORTED_ENVELOPES = {
    "FdsWaveform": "FDS expansion audio",
    "FdsModulation": "FDS expansion audio",
    "N163Waveform": "N163 expansion audio",
    "WaveformRepeat": "expansion audio waveform repeat",
    "YMMixerSettings": "EPSM expansion audio",
    "YMNoiseFreq": "EPSM expansion audio",
}


class ImportError_(Exception):
    """The file is not valid FamiStudio Text."""


class ImportRefused(Exception):
    """A feature the toolkit cannot represent, refused rather than dropped."""

    def __init__(self, diagnostic):
        self.diagnostic = diagnostic
        super().__init__(str(diagnostic))


@dataclasses.dataclass
class Diagnostic:
    """Where a refusal happened and what to do about it (HMP-4 §7)."""
    line: int
    feature: str
    reason: str
    corrective_action: str
    song: str = ""
    channel: str = ""
    pattern: str = ""
    classification: str = UNSUPPORTED

    def __str__(self):
        where = "line %d" % self.line
        for label, value in (("song", self.song), ("channel", self.channel),
                             ("pattern", self.pattern)):
            if value:
                where += ", %s %r" % (label, value)
        return ("%s [%s]: %s -- %s. %s"
                % (where, self.classification, self.feature, self.reason,
                   self.corrective_action))

    def to_json(self):
        return dataclasses.asdict(self)


def parse_note_name(name):
    """`C4` -> MIDI 60. FamiStudio and NMT-IR agree on octave numbering.

    The upstream reader computes `octave * 12 + note + 1`, which is 49 for C4;
    adding its 11-semitone offset to MIDI gives 60, and parsing the name
    directly as `(octave + 1) * 12 + semitone` gives the same 60. The direct
    form is used here because it needs no magic constant.
    """
    match = NOTE_RE.match(name)
    if not match:
        return None
    letter, octave = match.group(1), int(match.group(2))
    return (octave + 1) * 12 + NOTE_NAMES.index(letter)


def split_line(text):
    """The reader's own line grammar. Returns `(type, {key: value})` or None."""
    match = NAME_RE.match(text)
    if not match:
        return None
    type_name, attributes = match.group(1), match.group(2)
    # "Ensure that everything following the type looks like an attribute" --
    # the reader rejects the whole line otherwise, and so does this.
    if ATTR_RE.sub("", attributes).strip():
        return None
    params = {}
    for attr in ATTR_RE.finditer(attributes):
        params[attr.group(1)] = attr.group(2).replace('""', '"')
    return type_name, params


class Groove:
    """A FamiStudio groove: how many frames each successive row occupies.

    The reader requires `min(groove) == NoteLength`, so a groove is NoteLength
    frames per row plus zero or more padding frames distributed across the
    cycle. A groove whose entries are all equal is UNIFORM, and only then does
    an internal note index equal an absolute frame.
    """

    def __init__(self, values, note_length, padding_mode="Middle"):
        self.values = list(values)
        self.note_length = note_length
        self.padding_mode = padding_mode

    @property
    def uniform(self):
        return len(set(self.values)) == 1

    @property
    def rows_per_cycle(self):
        return len(self.values)

    def frames_for_rows(self, rows):
        """Absolute frames occupied by the first `rows` rows."""
        total = 0
        for r in range(rows):
            total += self.values[r % len(self.values)]
        return total

    def frame_of_index(self, index):
        """Absolute frame of an internal note index.

        An internal index counts in units of `NoteLength`, so `index //
        note_length` is the row and the remainder is a sub-row offset. With a
        UNIFORM groove this is exactly the frame. With an uneven groove the
        sub-row offset is carried through unchanged and the padding frames fall
        at row boundaries, which is deterministic and is what
        `timing_error_frames` measures.
        """
        row, sub = divmod(index, self.note_length)
        return self.frames_for_rows(row) + sub

    def timing_error_frames(self, index):
        """How far `frame_of_index` departs from an even division of the row.

        Zero for a uniform groove. For an uneven one it is the padding already
        accumulated, which is the honest figure to report: the note is placed
        on a real frame, but not on the frame an even grid would have given it.
        """
        if self.uniform:
            return 0
        row, _sub = divmod(index, self.note_length)
        even = row * self.note_length
        return self.frames_for_rows(row) - even


@dataclasses.dataclass
class ImportResult:
    score: ir.Score
    classification: str = FORMAT_VERIFIED
    diagnostics: typing.List[Diagnostic] = dataclasses.field(
        default_factory=list)
    losses: typing.List[Diagnostic] = dataclasses.field(default_factory=list)
    stats: dict = dataclasses.field(default_factory=dict)
    # Set when the input is known to have come back from an external run of the
    # real application. It changes what may honestly be said about the SOURCE
    # of the file; it never changes what is said about this conversion.
    application_source: typing.Optional[str] = None

    def report(self):
        if self.application_source:
            qualification = (
                "The INPUT was produced by the FamiStudio application "
                "(%s), returned from an external qualification run, so the "
                "file's provenance is application-generated. The CONVERSION "
                "reported here is still this toolkit's own work and is "
                "FORMAT-VERIFIED. Playback equivalence requires comparing "
                "register traffic from two built ROMs and is not claimed "
                "here." % self.application_source)
        else:
            qualification = (
                "BLOCKED -- the FamiStudio application was not executed for "
                "this file. See docs/evidence/hmp4/WP_A_BLOCKED.json. This "
                "result is FORMAT-VERIFIED against the upstream reader's own "
                "grammar and is NOT evidence that the application accepts or "
                "produces this material.")
        return {
            "classification": self.classification,
            "application_verified": False,
            "application_source": self.application_source,
            "application_qualification": qualification,
            "diagnostics": [d.to_json() for d in self.diagnostics],
            "losses": [d.to_json() for d in self.losses],
            "stats": self.stats,
        }


# Formats that are plausibly mistaken for FamiStudio Text, each with the exact
# remedy. Saying "the reader requires Type Key=\"Value\"" is true and useless:
# it describes the grammar when what went wrong was the menu item. This has
# happened twice now -- once with a returned qualification file in HMP-4 and
# once with a composition delivery -- so it is recognised by name.
MISTAKEN_FORMATS = (
    ("# FamiTracker text export",
     "a FamiTracker text export",
     "FamiTracker's text format is a different format with a different "
     "grammar, and this toolkit does not read it. If the piece is already "
     "open in FamiStudio, use File > Export > FamiStudio Text. If it is a "
     "FamiTracker file, open it in FamiStudio first -- FamiStudio imports "
     "FamiTracker text -- and then export it as FamiStudio Text."),
    ("# Dn-FamiTracker", "a Dn-FamiTracker text export",
     "Open it in FamiStudio and use File > Export > FamiStudio Text."),
    ("[Module]", "a FamiTracker module description",
     "Export the module as FamiStudio Text from FamiStudio."),
    ("MThd", "a MIDI file",
     "This toolkit does not read MIDI. Compose in NMT-MML, or in FamiStudio "
     "and export as FamiStudio Text."),
    ("NESM", "an NSF, which is a compiled output",
     "An NSF cannot be imported: it is 6502 code and engine-specific data "
     "with no route back to a source. Export the composition instead."),
    ("#FORMAT", "an NMT-MML composition",
     "This is already a toolkit source. Import it as a .nmt rather than as "
     "FamiStudio Text."),
)


def identify_mistaken_format(text):
    """Name the format a file actually is, when it is a known near-miss."""
    head = text.lstrip()[:400]
    for signature, what, remedy in MISTAKEN_FORMATS:
        if head.startswith(signature) or signature in head.splitlines()[0:1]:
            return what, remedy
    return None, None


class Importer:
    def __init__(self, text, source="<string>", lossy=False,
                 max_timing_error_frames=0):
        self.lines = text.splitlines()
        # Kept so a rejection can say what the file actually IS.
        self.text = text
        self.source = str(source)
        self.lossy = lossy
        self.max_timing_error_frames = max_timing_error_frames
        self.diagnostics = []
        self.losses = []
        self.stats = {"songs": 0, "instruments": 0, "patterns": 0,
                      "notes": 0, "pattern_instances": 0,
                      "max_timing_error_frames": 0}

    # ------------------------------------------------------------ refusal
    def _refuse(self, line, feature, reason, action, **where):
        diag = Diagnostic(line=line, feature=feature, reason=reason,
                          corrective_action=action,
                          classification=UNSUPPORTED, **where)
        if self.lossy:
            self.losses.append(diag)
            return
        self.diagnostics.append(diag)
        raise ImportRefused(diag)

    # ------------------------------------------------------------- parse
    def parse(self):
        project = None
        instruments = {}
        envelopes_for = {}
        arpeggios = {}
        songs = []
        current_instrument = None
        current_song = None
        current_channel = None
        current_pattern = None

        for n, raw in enumerate(self.lines, start=1):
            if not raw.strip():
                continue
            parsed = split_line(raw)
            if parsed is None:
                # Before explaining the grammar, say what the file IS when
                # that is recognisable. "The reader requires Type Key=Value"
                # answers a question nobody asked.
                what, remedy = identify_mistaken_format(self.text)
                if what:
                    raise ImportError_(
                        "%s is %s, not FamiStudio Text. %s"
                        % (self.source, what, remedy))
                raise ImportError_(
                    "%s:%d: not a FamiStudio Text line: %r. The reader "
                    "requires `Type Key=\"Value\"` and rejects anything else"
                    % (self.source, n, raw.strip()[:60]))
            kind, params = parsed

            if kind == "Project":
                project = params
                expansion = params.get("Expansion", "")
                if expansion and expansion not in ("", "None"):
                    self._refuse(
                        n, "expansion audio %r" % expansion,
                        "the qualified runtime configuration is 2A03 only; no "
                        "expansion audio is authorised",
                        "re-export the project with expansion audio disabled, "
                        "or keep it outside this toolkit")
                if params.get("TempoMode", "FamiStudio") == "FamiTracker":
                    self._refuse(
                        n, "FamiTracker tempo mode",
                        "this toolkit compiles in FamiStudio tempo mode only; "
                        "FamiTracker tempo uses a speed/tempo row model the "
                        "canonical representation has no equivalent for",
                        "switch the project to FamiStudio tempo mode in the "
                        "application and re-export")
            elif kind == "DPCMSample":
                self._refuse(
                    n, "DPCM sample %r" % params.get("Name", "?"),
                    "DPCM is not authorised in this project",
                    "remove the sample, or keep the project outside this "
                    "toolkit")
            elif kind == "Instrument":
                name = params.get("Name")
                if not name:
                    raise ImportError_("%s:%d: Instrument without a Name"
                                       % (self.source, n))
                expansion = params.get("Expansion", "")
                if expansion and expansion not in ("", "None"):
                    self._refuse(
                        n, "expansion instrument %r" % name,
                        "instrument targets expansion audio %r" % expansion,
                        "replace it with a 2A03 instrument")
                current_instrument = name
                instruments[name] = {"name": name, "line": n}
                envelopes_for[name] = {}
            elif kind == "Envelope":
                if current_instrument is None:
                    raise ImportError_(
                        "%s:%d: Envelope outside an Instrument" % (self.source, n))
                self._envelope(n, params, current_instrument, envelopes_for)
            elif kind == "DPCMMapping":
                self._refuse(
                    n, "DPCM mapping", "DPCM is not authorised",
                    "remove the mapping")
            elif kind == "Arpeggio":
                arpeggios[params.get("Name", "")] = self._arpeggio(n, params)
            elif kind == "Song":
                current_song = self._song(n, params)
                songs.append(current_song)
                current_channel = None
                current_pattern = None
            elif kind == "PatternCustomSettings":
                if current_song is None:
                    raise ImportError_("%s:%d: PatternCustomSettings outside a "
                                       "Song" % (self.source, n))
                self._refuse(
                    n, "per-pattern custom tempo settings",
                    "a pattern with its own note length, groove or beat length "
                    "makes the song's timing piecewise, and the canonical "
                    "representation carries one frame clock per score",
                    "flatten the custom settings onto the song, or split the "
                    "song at the boundary",
                    song=current_song["name"])
            elif kind == "Channel":
                if current_song is None:
                    raise ImportError_("%s:%d: Channel outside a Song"
                                       % (self.source, n))
                current_channel = self._channel(n, params, current_song)
                current_pattern = None
            elif kind == "Pattern":
                if current_channel is None:
                    raise ImportError_("%s:%d: Pattern outside a Channel"
                                       % (self.source, n))
                current_pattern = params.get("Name", "")
                current_channel["patterns"][current_pattern] = []
                self.stats["patterns"] += 1
            elif kind == "Note":
                if current_pattern is None:
                    raise ImportError_("%s:%d: Note outside a Pattern"
                                       % (self.source, n))
                note = self._note(n, params, current_song, current_channel,
                                  current_pattern, instruments, arpeggios)
                if note is not None:
                    current_channel["patterns"][current_pattern].append(note)
                    self.stats["notes"] += 1
            elif kind == "PatternInstance":
                if current_channel is None:
                    raise ImportError_("%s:%d: PatternInstance outside a "
                                       "Channel" % (self.source, n))
                current_channel["instances"].append(
                    (int(params["Time"]), params.get("Pattern", ""), n))
                self.stats["pattern_instances"] += 1
            else:
                what, remedy = identify_mistaken_format(self.text)
                if what:
                    raise ImportError_(
                        "%s is %s, not FamiStudio Text. %s"
                        % (self.source, what, remedy))
                raise ImportError_(
                    "%s:%d: unknown command %r. The reader's commands are "
                    "Project, DPCMSample, Instrument, Envelope, DPCMMapping, "
                    "Arpeggio, Song, PatternCustomSettings, Channel, Pattern, "
                    "Note and PatternInstance" % (self.source, n, kind))

        if project is None:
            what, remedy = identify_mistaken_format(self.text)
            if what:
                raise ImportError_("%s is %s, not FamiStudio Text. %s"
                                   % (self.source, what, remedy))
            raise ImportError_("%s: no Project line; this is not a FamiStudio "
                               "Text file" % self.source)
        if not songs:
            raise ImportError_("%s: the project contains no Song" % self.source)
        for song in songs:
            self._check_expansion_channels(song)
        return self._build(project, instruments, envelopes_for, songs)

    # --------------------------------------------------------- components
    def _envelope(self, line, params, instrument, envelopes_for):
        kind = params.get("Type", "")
        if kind in UNSUPPORTED_ENVELOPES:
            self._refuse(line, "%s envelope" % kind,
                         UNSUPPORTED_ENVELOPES[kind] + " is not authorised",
                         "remove the envelope or use a 2A03 instrument")
            return
        field = ENVELOPE_FIELDS.get(kind)
        if field is None:
            self._refuse(line, "envelope type %r" % kind,
                         "this toolkit has no equivalent envelope",
                         "remove it, or raise it as a toolkit feature request")
            return
        raw = params.get("Values", "")
        try:
            values = [int(v) for v in raw.split(",") if v != ""]
        except ValueError:
            raise ImportError_("%s:%d: envelope values are not integers: %r"
                               % (self.source, line, raw[:40]))
        env = {"values": values, "line": line}
        for marker, key in (("loop", "Loop"), ("release", "Release")):
            if key in params:
                env[marker] = int(params[key])
        envelopes_for[instrument][field] = env

    def _arpeggio(self, line, params):
        raw = params.get("Values", "")
        try:
            return {"values": [int(v) for v in raw.split(",") if v != ""],
                    "line": line}
        except ValueError:
            raise ImportError_("%s:%d: arpeggio values are not integers"
                               % (self.source, line))

    def _song(self, line, params):
        name = params.get("Name", "")
        for key in ("PatternLength", "NoteLength", "Groove"):
            if key not in params:
                raise ImportError_(
                    "%s:%d: Song %r has no %s. A FamiStudio-tempo song carries "
                    "PatternLength, BeatLength, NoteLength, Groove and "
                    "GroovePaddingMode" % (self.source, line, name, key))
        note_length = int(params["NoteLength"])
        try:
            groove_values = [int(v) for v in params["Groove"].split("-")]
        except ValueError:
            raise ImportError_("%s:%d: Groove is not a '-' separated list of "
                               "integers: %r"
                               % (self.source, line, params["Groove"]))
        # The reader's own validation, reproduced so this importer refuses what
        # the application would refuse.
        if not groove_values or min(groove_values) != note_length:
            raise ImportError_(
                "%s:%d: Song %r has Groove %s and NoteLength %d; the reader "
                "requires min(Groove) == NoteLength and reports 'Invalid "
                "tempo settings' otherwise"
                % (self.source, line, name, groove_values, note_length))
        groove = Groove(groove_values, note_length,
                        params.get("GroovePaddingMode", "Middle"))
        self.stats["songs"] += 1
        return {
            "name": name, "line": line, "groove": groove,
            "pattern_rows": int(params["PatternLength"]),
            "beat_rows": int(params.get("BeatLength", 4)),
            "length_patterns": int(params.get("Length", 0)),
            "loop_pattern": int(params.get("LoopPoint", 0)),
            "channels": [],
        }

    def _channel(self, line, params, song):
        kind = params.get("Type", "")
        if kind in EXPANSION_CHANNELS:
            # DELIBERATELY DEFERRED, and this is the whole point of the fix.
            #
            # FamiStudio writes EVERY channel of the project's configuration,
            # empty or not -- `foreach (var channel in song.Channels)` in
            # FamistudioTextFile.cs, with no emptiness test. A plain 2A03
            # project therefore always ends with a bare `Channel Type="DPCM"`
            # line carrying nothing at all.
            #
            # Refusing on sight made this importer unable to read ANY genuine
            # FamiStudio export, which is how it shipped: every fixture was
            # our own output, and our exporter writes four channels and omits
            # DPCM. An empty DPCM channel is not DPCM usage, so the refusal is
            # deferred to _check_expansion_channels(), which fires only when
            # the channel actually carries music.
            channel = {"type": kind, "channel": None, "patterns": {},
                       "instances": [], "line": line, "expansion": kind}
            song["channels"].append(channel)
            return channel
        mapped = CHANNEL_FROM_TYPE.get(kind)
        if mapped is None:
            raise ImportError_("%s:%d: unknown channel type %r"
                               % (self.source, line, kind))
        channel = {"type": kind, "channel": mapped, "patterns": {},
                   "instances": [], "line": line}
        song["channels"].append(channel)
        return channel

    def _note(self, line, params, song, channel, pattern, instruments,
              arpeggios):
        where = {"song": song["name"], "channel": channel["type"],
                 "pattern": pattern}
        for attr, reason in UNSUPPORTED_NOTE_ATTRS.items():
            if attr in params:
                self._refuse(line, "note effect %s" % attr, reason,
                             "remove the effect from this note in the "
                             "application and re-export", **where)
        unknown = set(params) - SUPPORTED_NOTE_ATTRS \
            - set(UNSUPPORTED_NOTE_ATTRS)
        if unknown:
            self._refuse(line, "note attribute(s) %s"
                         % ", ".join(sorted(unknown)),
                         "not present in the reader's note grammar as this "
                         "toolkit understands it",
                         "check the attribute name, or raise it as a toolkit "
                         "feature request", **where)
        if channel["channel"] is None:
            return None            # a refused channel in lossy mode
        if "Time" not in params:
            raise ImportError_("%s:%d: Note without a Time" % (self.source, line))
        note = {"time": int(params["Time"]), "line": line, "raw": dict(params)}
        value = params.get("Value", "")
        if value == "Stop":
            note["kind"] = "stop"
        elif value == "Release":
            note["kind"] = "release"
        elif value == "":
            note["kind"] = "effect"
        else:
            midi = parse_note_name(value)
            if midi is None:
                raise ImportError_("%s:%d: unparseable note value %r"
                                   % (self.source, line, value))
            note["kind"] = "note"
            note["midi"] = midi
        if "Instrument" in params and params["Instrument"] not in instruments:
            raise ImportError_(
                "%s:%d: note references instrument %r, which the project does "
                "not define" % (self.source, line, params["Instrument"]))
        if "Arpeggio" in params and params["Arpeggio"] not in arpeggios:
            raise ImportError_(
                "%s:%d: note references arpeggio %r, which the project does "
                "not define" % (self.source, line, params["Arpeggio"]))
        if "Attack" in params and params["Attack"].lower() == "false":
            self._refuse(line, "Attack=\"false\"",
                         "a note without an attack continues the previous "
                         "note's envelope, and NMT-IR has no equivalent",
                         "give the note an attack, or tie it to the previous "
                         "note in the composition source", **where)
        return note

    # --------------------------------------------------------------- build
    def _check_expansion_channels(self, song):
        """Refuse an expansion channel that carries music; note an empty one.

        Called once per song, after its channels are fully parsed, so the
        decision is made on content rather than on the channel's existence.
        """
        for channel in song["channels"]:
            kind = channel.get("expansion")
            if not kind:
                continue
            notes = sum(len(pat) for pat in channel["patterns"].values())
            if notes or channel["instances"]:
                self._refuse(
                    channel["line"], "channel %r" % kind,
                    "DPCM and expansion audio are not authorised; the "
                    "qualified configuration is 2A03 pulse, triangle and "
                    "noise only, and this channel carries %d note(s) across "
                    "%d pattern instance(s)"
                    % (notes, len(channel["instances"])),
                    "remove the channel's content in the application and "
                    "re-export",
                    song=song["name"])
            else:
                self.diagnostics.append(Diagnostic(
                    line=channel["line"],
                    feature="empty channel %r" % kind,
                    reason="FamiStudio writes every channel of the project "
                           "configuration whether or not it holds anything; "
                           "this one is empty and carries no music",
                    corrective_action="none required -- the channel is "
                                      "ignored",
                    classification=FORMAT_VERIFIED,
                    song=song["name"]))

    def _build(self, project, instruments, envelopes_for, songs):
        if len(songs) > 1:
            # Several songs in one project is a COLLECTION, which the toolkit
            # models separately. Importing the first and silently dropping the
            # rest would be exactly the silent removal §7 forbids.
            self._refuse(
                songs[1]["line"], "a project with %d songs" % len(songs),
                "this importer produces one canonical score; a multi-song "
                "project maps onto a toolkit COLLECTION, which is built from "
                "separate sources",
                "import each song separately with --song, then assemble a "
                "collection with tools/make_collection.py")
        song = songs[0]
        groove = song["groove"]
        score = ir.Score(
            title=project.get("Name", "") or song["name"],
            author=project.get("Author", ""),
            ticks_per_beat=48,
            notes=["Imported from FamiStudio Text by nmt/import_fstext.py. "
                   "FORMAT-VERIFIED against the upstream reader's grammar; "
                   "NOT application-verified (see "
                   "docs/evidence/hmp4/WP_A_BLOCKED.json)."],
        )

        # Instruments, in first-reference order so the table is deterministic.
        used = []
        for channel in song["channels"]:
            for notes in channel["patterns"].values():
                for note in notes:
                    name = note["raw"].get("Instrument")
                    if name and name not in used:
                        used.append(name)
        # An instrument's WAVE is not stated in this format: FamiStudio infers
        # it from the channel the instrument is played on, and so must this.
        # Defaulting every instrument to `pulse` made a triangle bass and a
        # noise drum import as pulse instruments -- which the IR validator
        # accepts, and which changes what every one of them sounds like. The
        # semantic comparison caught it; a note-count check could not.
        wave_for_channel = {"pulse1": "pulse", "pulse2": "pulse",
                            "triangle": "triangle", "noise": "noise"}
        #
        # A FamiStudio instrument is NOT bound to a channel: one instrument can
        # play on any of them. An NMT instrument is wave-typed. So when a
        # returned project used a single instrument on all four channels, the
        # inference below -- which took whichever channel it met first --
        # silently gave that instrument one wave and mis-typed it everywhere
        # else. Section 7 forbids silent loss, so a conflict is now refused.
        #
        # It is refused rather than split per wave, because the SAME envelopes
        # mean different things on different channels: HMP-2 established that
        # triangle volume is a gate rather than an amplitude, that duty is
        # inert on triangle, that noise duty is the mode bit, that pitch
        # envelopes are inert on noise, and that the noise arpeggio sign is
        # inverted. Splitting would therefore manufacture several instruments
        # that sound unlike each other from one the composer heard as one
        # sound, which is a worse outcome than saying so.
        waves_of = {}
        for channel in song["channels"]:
            if channel["channel"] is None:
                continue
            wave = wave_for_channel[channel["channel"]]
            for notes in channel["patterns"].values():
                for note in notes:
                    name = note["raw"].get("Instrument")
                    if name:
                        waves_of.setdefault(name, {}).setdefault(
                            wave, set()).add(channel["channel"])
        wave_of = {}
        for name, waves in waves_of.items():
            if len(waves) > 1:
                channels = sorted(c for chans in waves.values() for c in chans)
                # AN INSTRUMENT WITH NO ENVELOPES CAN BE SPLIT SAFELY, and the
                # distinction matters more than it looks. The objection to
                # splitting is that the same envelopes mean different things on
                # different waves. An instrument that defines none has nothing
                # whose meaning could change, so splitting it yields one
                # identical bare instrument per wave and cannot alter a sound.
                #
                # This is not a corner case: a blank FamiStudio project starts
                # with exactly such an instrument, and a composer sketching on
                # all four channels will use it on all four. Refusing that
                # would make the most ordinary FamiStudio-first workflow
                # impossible for no benefit.
                if not envelopes_for.get(name):
                    chosen = max(waves, key=lambda w: len(waves[w]))
                    self.diagnostics.append(Diagnostic(
                        line=instruments.get(name, {}).get("line", 0),
                        feature="instrument %r used across waves %s"
                                % (name, ", ".join(sorted(waves))),
                        reason="it is played on %s, which an NMT instrument "
                               "cannot span, but it defines NO envelopes -- so "
                               "there is nothing whose meaning could differ "
                               "between waves, and it is kept as a single "
                               "instrument typed %r. The engine takes envelope "
                               "values from the instrument and interprets them "
                               "per channel, so a bare instrument behaves the "
                               "same on all four."
                               % (", ".join(channels), chosen),
                        corrective_action="none required. Give it envelopes "
                                          "and this becomes a refusal, "
                                          "because then the meaning does "
                                          "differ per wave",
                        classification=FORMAT_VERIFIED,
                        song=song["name"]))
                    wave_of[name] = chosen
                    continue
                self._refuse(
                    instruments.get(name, {}).get("line", 0),
                    "instrument %r on channels of different wave types" % name,
                    "this instrument is played on %s, which need %s "
                    "respectively, and it defines %s. An NMT instrument has "
                    "one wave, and these envelopes do not mean the same thing "
                    "on different waves -- triangle volume is a gate, noise "
                    "duty is the mode bit, a pitch envelope is inert on noise "
                    "and the noise arpeggio sign is inverted, so one copy per "
                    "wave would not be one sound"
                    % (", ".join(channels), ", ".join(sorted(waves)),
                       ", ".join(sorted(envelopes_for.get(name, {}))) or
                       "envelopes"),
                    "in the application, duplicate the instrument so each "
                    "wave has its own, then re-export",
                    song=song["name"])
                # Lossy mode records the refusal and continues; pick the wave
                # of the channel carrying the most of its notes, and say so.
                wave_of[name] = max(waves, key=lambda w: len(waves[w]))
            else:
                wave_of[name] = next(iter(waves))
        for name in used:
            score.instruments.append(
                self._instrument(name, envelopes_for.get(name, {}),
                                 instruments[name]["line"],
                                 wave_of.get(name, "pulse")))

        rows = song["pattern_rows"]
        frames_per_pattern = groove.frames_for_rows(rows)
        max_error = 0

        for channel in song["channels"]:
            if channel["channel"] is None:
                continue
            # Absolute frames for EVERY note on the channel first. A rest's
            # duration is the gap to the next event anywhere on the channel;
            # computing it within one pattern clamped a 24-frame rest that
            # spanned a pattern boundary to the 16 frames left in its own.
            placed = []
            for time, pattern_name, line in sorted(channel["instances"]):
                if pattern_name not in channel["patterns"]:
                    raise ImportError_(
                        "%s:%d: PatternInstance names pattern %r, which this "
                        "channel does not define"
                        % (self.source, line, pattern_name))
                base = time * frames_per_pattern
                for note in channel["patterns"][pattern_name]:
                    frame = base + groove.frame_of_index(note["time"])
                    max_error = max(
                        max_error,
                        abs(groove.timing_error_frames(note["time"])))
                    placed.append((frame, note))
            placed.sort(key=lambda x: x[0])
            # The LAST event runs to the end of the last pattern instance, not
            # for one frame: a trailing rest closes the channel and giving it a
            # single frame left the song reporting 39 frames of music it did
            # not have.
            channel_end = frames_per_pattern * (
                max((time for time, _p, _l in channel["instances"]),
                    default=0) + 1)
            events = []
            for n, (frame, note) in enumerate(placed):
                nxt = placed[n + 1][0] if n + 1 < len(placed) else channel_end
                events.extend(self._events(note, frame, channel,
                                           gap=max(1, nxt - frame)))
            if events:
                events.sort(key=lambda e: e.frame)
                extent = max(e.frame + e.duration for e in events)
                score.channels[channel["channel"]] = [
                    ir.Item(kind="events", length_frames=extent,
                            events=events)]

        self.stats["max_timing_error_frames"] = max_error
        if max_error > self.max_timing_error_frames:
            self._refuse(
                song["line"], "groove timing error of %d frame(s)" % max_error,
                "the song's groove %s is uneven, so a note's internal index "
                "does not land on the frame an even grid would give it; the "
                "qualified policy allows %d frame(s)"
                % (groove.values, self.max_timing_error_frames),
                "re-export with a uniform groove, or raise the policy with "
                "--max-timing-error after agreeing it",
                song=song["name"])

        score.length_frames = max(
            (sum(i.length_frames for i in items)
             for items in score.channels.values()), default=0)
        if song["length_patterns"] and song["loop_pattern"] >= 0:
            score.loop_frame = song["loop_pattern"] * frames_per_pattern
            if score.loop_frame > score.length_frames:
                score.loop_frame = None
        self.stats["instruments"] = len(score.instruments)
        self.stats["groove"] = groove.values
        self.stats["groove_uniform"] = groove.uniform
        self.stats["note_length"] = groove.note_length
        self.stats["frames_per_pattern"] = frames_per_pattern
        try:
            return score.validate()
        except ir.IRError as exc:
            # The canonical representation's own validation is the last gate.
            # Letting an IRError escape would hand the caller an internal error
            # instead of a diagnostic, so it is wrapped with the context an
            # author needs: which file, and that the imported material is at
            # fault rather than the toolkit.
            raise ImportError_(
                "%s: the imported material does not form a valid canonical "
                "score: %s" % (self.source, exc))

    def _instrument(self, name, envelopes, line, wave="pulse"):
        inst = ir.Instrument(name=name, wave=wave)
        for field, env in envelopes.items():
            values = env["values"]
            if not values:
                continue
            envelope = ir.Envelope(values=list(values),
                                   loop=env.get("loop"),
                                   release=env.get("release"))
            if envelope.release is not None and envelope.loop is None:
                self._refuse(
                    env["line"], "%s envelope release without a loop" % field,
                    "the engine's model is [attack][sustain loop][release "
                    "tail]; a release point with no loop before it cannot be "
                    "encoded",
                    "add a loop point before the release in the application")
                envelope.release = None
            setattr(inst, field, envelope)
        return inst

    def _events(self, note, frame, channel, gap=1):
        out = []
        raw = note["raw"]
        chan = channel["channel"]
        instrument = raw.get("Instrument")
        # Only on a CHANGE. This format names the instrument on every note; the
        # canonical representation carries a selection event where the
        # selection changes, and emitting one per note produced hundreds of
        # redundant events the semantic comparison correctly called material
        # differences.
        if instrument and channel.get("_last_instrument") != instrument:
            out.append(ir.Event(frame=frame, kind="instrument",
                                instrument=instrument))
            channel["_last_instrument"] = instrument
        if "Volume" in raw and chan != "triangle":
            # A volume slide, when present, replaces the plain volume event:
            # FamiStudio carries the START in Volume and the TARGET in
            # VolumeSlideTarget, and the canonical representation carries the
            # target on a `volume_slide` whose duration is explicit.
            #
            # The attribute was recognised by the importer and then never
            # consumed, so every imported slide became a flat volume change --
            # a silent loss, and the mirror of the export side writing the
            # attribute nowhere at all.
            target = raw.get("VolumeSlideTarget")
            if target is not None and chan in ("pulse1", "pulse2", "noise"):
                # FamiStudio derives the slide's duration from the distance to
                # the next note (Channel.GetVolumeSlideDuration /
                # FindNextNoteForVolumeSlide); the canonical representation
                # states it. `gap` is already that distance, computed over the
                # whole channel rather than within one pattern.
                # Only the slide. The START volume is already in force from
                # whatever `volume` event preceded it -- the exporter writes
                # that same running value -- so emitting one here too produced
                # a redundant event the comparison correctly called material.
                out.append(ir.Event(frame=frame, kind="volume_slide",
                                    value=int(target),
                                    duration=max(1, gap)))
            else:
                out.append(ir.Event(frame=frame, kind="volume",
                                    value=int(raw["Volume"])))
        if "DutyCycle" in raw and chan in ("pulse1", "pulse2"):
            out.append(ir.Event(frame=frame, kind="duty",
                                value=int(raw["DutyCycle"])))
        if "VibratoDepth" in raw or "VibratoSpeed" in raw:
            if chan != "noise":
                out.append(ir.Event(
                    frame=frame, kind="vibrato",
                    depth=int(raw.get("VibratoDepth", 0)),
                    speed=int(raw.get("VibratoSpeed", 0))))
        if note["kind"] == "note":
            midi = note["midi"]
            duration = int(raw.get("Duration", 1))
            if chan == "noise":
                # A noise "note" in NMT-IR is the APU period index 0..15. The
                # exporter maps index to a pitch by the inverse rule, so the
                # import applies that inverse exactly: see emit_fstext.
                # The exporter writes `friendly_name(24 + (index & 0x0F))`, so
                # the exact inverse is `midi - 24`. `midi % 16` was wrong and
                # turned index 2 into 10 -- caught by the semantic comparison
                # and invisible to a note count.
                midi = max(0, min(15, midi - 24))
            if "SlideTarget" in raw and chan != "noise":
                target = parse_note_name(raw["SlideTarget"])
                out.append(ir.Event(frame=frame, kind="note", note=midi,
                                    duration=max(1, duration),
                                    instrument=instrument))
                out.append(ir.Event(frame=frame, kind="slide", note=target,
                                    duration=max(1, duration)))
            else:
                event = ir.Event(frame=frame, kind="note", note=midi,
                                 duration=max(1, duration),
                                 instrument=instrument)
                if "Release" in raw:
                    event.release_at = max(1, min(int(raw["Release"]),
                                                 max(1, duration)))
                out.append(event)
        elif note["kind"] == "stop":
            out.append(ir.Event(frame=frame, kind="rest", duration=gap))
        elif note["kind"] == "release":
            out.append(ir.Event(frame=frame, kind="release"))
        elif note["kind"] == "effect" and "SlideTarget" in raw \
                and chan != "noise":
            # A Note line carrying a slide target and no value: the exporter
            # keys its attributes by frame, so a slide at a frame of its own
            # becomes a valueless line. Dropping it lost the slide entirely.
            target = parse_note_name(raw["SlideTarget"])
            if target is not None:
                out.append(ir.Event(frame=frame, kind="slide", note=target,
                                    duration=max(1, gap)))
        return out


def import_text(text, source="<string>", lossy=False,
                max_timing_error_frames=0, application_source=None):
    importer = Importer(text, source=source, lossy=lossy,
                        max_timing_error_frames=max_timing_error_frames)
    score = importer.parse()
    return ImportResult(score=score, classification=FORMAT_VERIFIED,
                        diagnostics=importer.diagnostics,
                        losses=importer.losses, stats=importer.stats,
                        application_source=application_source)


def import_file(path, **kwargs):
    path = pathlib.Path(path)
    return import_text(path.read_text(), source=str(path), **kwargs)
