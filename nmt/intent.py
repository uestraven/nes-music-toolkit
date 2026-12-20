"""The musical intent specification: `.nmtanalysis.json`.

WHAT THIS IS FOR. The toolkit can already say whether a composition compiles,
plays and fits the hardware. It cannot say whether the composition is the one
the composer meant to write. An intent specification is how a composer states
that intention in a form a machine can check: the key, the chord chart, which
channel carries which role, which harmonic vocabulary is in bounds, which
suspensions must resolve and where.

THE COMPOSITION REMAINS AUTHORITATIVE for what is performed. This file states
what was INTENDED. When they disagree the analyzer reports the discrepancy and
changes neither -- §A.3, and §2.3: analysis never silently modifies musical
content.

EVERYTHING IS OPTIONAL. A composition with no specification is analysed for
everything that can be established from the music alone, and the checks that
needed a declaration are reported NOT APPLICABLE by name, never silently
skipped. A specification that declares only a key enables only the checks a key
supports. This is §A.2's "support partial specifications", and it is the
difference between a tool composers use and a tool composers route around.

DECLARED IS NOT INFERRED. Every value here is something a human wrote down. The
analyzer also derives properties from the music; those are inferences and carry
confidence. The two are never mixed, because a finding that cites a declaration
is a different kind of claim from one that cites a guess -- §2.6.

PROSE IS NOT A RULE. `#NOTE` comments and the `notes` field here carry context
for human review. They are never parsed into mandatory musical rules: §A.2
forbids silently converting ambiguous prose into requirements, and a composer
who discovers their prose became a gate will stop writing prose.
"""
import json
import pathlib

SCHEMA_VERSION = 1

MODES = ("major", "minor", "dorian", "phrygian", "lydian", "mixolydian",
         "aeolian", "locrian", "harmonic_minor", "melodic_minor")

TONICS = ("C", "C#", "Db", "D", "D#", "Eb", "E", "F", "F#", "Gb", "G", "G#",
          "Ab", "A", "A#", "Bb", "B")

CHANNEL_ROLES = ("melody", "countermelody", "harmony", "bass", "percussion",
                 "pad", "arpeggio", "effect", "unused")

CHANNELS = ("pulse1", "pulse2", "triangle", "noise")

CONTOURS = ("ascending", "descending", "arch", "inverted_arch", "static",
            "mixed")

# Severities, from HMP-5.5 section 4. Held here because the intent loader is
# the first thing that can produce one.
ERROR = "ERROR"
INTENT_VIOLATION = "INTENT VIOLATION"
WARNING = "WARNING"
ADVISORY = "ADVISORY"
INCONCLUSIVE = "INCONCLUSIVE"
PASS = "PASS"
NOT_APPLICABLE = "NOT APPLICABLE"

SEVERITIES = (ERROR, INTENT_VIOLATION, WARNING, ADVISORY, INCONCLUSIVE, PASS,
              NOT_APPLICABLE)


class IntentError(Exception):
    """A specification that cannot be read at all.

    Raised rather than reported, because an unreadable specification is not a
    musical finding -- there is nothing to analyse against. The message names
    the file, the field and what would be valid, because §A.2 requires
    actionable diagnostics and "invalid value" is not actionable.
    """


def _fail(path, where, problem, remedy):
    raise IntentError("%s: %s: %s. %s" % (path, where, problem, remedy))


def _require_type(path, where, value, types, remedy):
    if not isinstance(value, types) or isinstance(value, bool) and \
            bool not in (types if isinstance(types, tuple) else (types,)):
        names = ", ".join(t.__name__ for t in
                          (types if isinstance(types, tuple) else (types,)))
        _fail(path, where, "expected %s, found %s" % (names,
                                                      type(value).__name__),
              remedy)
    return value


def _require_in(path, where, value, allowed, remedy=None):
    if value not in allowed:
        _fail(path, where, "%r is not one of the permitted values" % (value,),
              remedy or "Permitted: %s." % ", ".join(map(str, allowed)))
    return value


class Intent:
    """A loaded specification, plus exactly which fields were declared.

    `declared(...)` is the question every check asks first. A check that cannot
    tell a declared value from a default will eventually report a default as an
    intent violation.
    """

    def __init__(self, data, path="<memory>"):
        self.path = str(path)
        self.data = data
        self.contradictions = []

    # --------------------------------------------------------- declarations
    def declared(self, *keys):
        """True when every key in the dotted path chain was declared."""
        node = self.data
        for key in keys:
            if not isinstance(node, dict) or key not in node:
                return False
            node = node[key]
        return node is not None

    def get(self, *keys, default=None):
        node = self.data
        for key in keys:
            if not isinstance(node, dict) or key not in node:
                return default
            node = node[key]
        return default if node is None else node

    # ------------------------------------------------------------ shortcuts
    @property
    def schema_version(self):
        return self.data.get("schema_version")

    @property
    def asset_id(self):
        return self.data.get("asset_id")

    # HMP-5.5-R1 WP E. WHETHER THESE INTENTIONS ARE CONFIRMED. Three of the
    # four specifications in this repository were derived by the engineering
    # agent from a composition's own header comments and are marked PROPOSED,
    # NOT APPROVED in prose -- which no interface can read. A declaration the
    # composer has not confirmed must not be presented as the composer's
    # intention, and the difference belongs in a field, not in a note.
    @property
    def status(self):
        return self.data.get("status") or "unstated"

    @property
    def proposed(self):
        return self.status == "proposed"

    @property
    def confirmed(self):
        return self.status == "approved"

    def status_note(self):
        if self.status == "approved":
            return ("The intentions in this specification are APPROVED. A "
                    "finding against one is a finding against a confirmed "
                    "musical intention.")
        if self.status == "proposed":
            return ("The intentions in this specification are PROPOSED and "
                    "NOT APPROVED. They were offered for confirmation, so a "
                    "finding against one may mean the music is wrong or that "
                    "the proposal is. Neither reading is assumed here.")
        return ("This specification does not state whether its intentions are "
                "approved. They are treated as DECLARED but unconfirmed: a "
                'finding against one is reported, and "status": "approved" is '
                "what would make it a finding against confirmed intent.")

    @property
    def key(self):
        return self.data.get("key") or {}

    @property
    def tonic(self):
        return self.key.get("tonic")

    @property
    def mode(self):
        return self.key.get("mode")

    @property
    def meter(self):
        m = self.data.get("meter") or {}
        if "numerator" in m and "denominator" in m:
            return m["numerator"], m["denominator"]
        return None

    @property
    def tempo(self):
        return self.data.get("tempo")

    @property
    def form(self):
        return self.data.get("form") or {}

    @property
    def sections(self):
        return self.form.get("sections") or []

    @property
    def channel_roles(self):
        return self.data.get("channels") or {}

    @property
    def harmony(self):
        return self.data.get("harmony") or {}

    @property
    def progressions(self):
        return self.data.get("progressions") or []

    @property
    def motifs(self):
        return self.data.get("motifs") or []

    @property
    def chord_chart(self):
        return self.data.get("chord_chart") or []

    @property
    def suspensions(self):
        return self.data.get("suspensions") or []

    @property
    def registers(self):
        return self.data.get("registers") or {}

    @property
    def transitions(self):
        return self.data.get("transitions") or []

    @property
    def exceptions(self):
        return self.data.get("exceptions") or []

    @property
    def relationships(self):
        return self.data.get("relationships") or []

    def exception_for(self, rule, bar=None, channel=None):
        """The documented exception covering a rule here, if any.

        §4.2: an exception names the rule, bounds its scope, explains itself,
        and stays visible in the report. A blanket suppression is refused at
        load time, so anything returned here is scoped.
        """
        for exc in self.exceptions:
            if exc.get("rule") not in (rule, "*"):
                continue
            scope = exc.get("scope") or {}
            scoped = scope.get("channel")
            if channel and scoped is not None and scoped != channel:
                # A scope naming one voice covers a finding about a pair that
                # voice belongs to; a scope naming the pair covers only it.
                members = set(str(channel).split("+"))
                if not (len(str(scoped).split("+")) == 1
                        and scoped in members):
                    continue
            if bar is not None:
                lo, hi = scope.get("from_bar"), scope.get("to_bar")
                if lo is not None and bar < lo:
                    continue
                if hi is not None and bar > hi:
                    continue
            return exc
        return None

    def to_dict(self):
        return {"path": self.path, "schema_version": self.schema_version,
                "asset_id": self.asset_id,
                "status": self.status,
                "status_note": self.status_note(),
                "declared_fields": sorted(k for k in self.data
                                          if k != "schema_version"),
                "contradictions": list(self.contradictions)}


# --------------------------------------------------------------- validation
def validate(data, path="<memory>"):
    """Check structure and value domains. Returns an `Intent`.

    Structural faults raise: there is nothing to analyse against a file that
    cannot be read. CONTRADICTIONS -- declarations that are individually legal
    and jointly impossible -- are collected onto the Intent instead, because
    they are findings about the specification and belong in the report beside
    findings about the music.
    """
    if not isinstance(data, dict):
        _fail(path, "document", "the top level must be a JSON object, found %s"
              % type(data).__name__,
              "Wrap the specification in { } with a schema_version field.")

    version = data.get("schema_version")
    if version is None:
        _fail(path, "schema_version", "missing",
              "Add \"schema_version\": %d." % SCHEMA_VERSION)
    _require_type(path, "schema_version", version, int,
                  "Use an integer, for example %d." % SCHEMA_VERSION)
    if version > SCHEMA_VERSION:
        _fail(path, "schema_version",
              "the file declares version %d and this toolkit implements %d"
              % (version, SCHEMA_VERSION),
              "Upgrade the toolkit, or author against version %d."
              % SCHEMA_VERSION)
    if version < 1:
        _fail(path, "schema_version", "versions below 1 do not exist",
              "Use \"schema_version\": %d." % SCHEMA_VERSION)

    intent = Intent(data, path)
    _validate_status(data, path)
    _validate_key(data, path)
    _validate_meter(data, path)
    _validate_tempo(data, path)
    _validate_form(data, path)
    _validate_channels(data, path)
    _validate_harmony(data, path)
    _validate_progressions(data, path)
    _validate_motifs(data, path)
    _validate_chord_chart(data, path)
    _validate_suspensions(data, path)
    _validate_registers(data, path)
    _validate_exceptions(data, path)
    intent.contradictions = _contradictions(intent)
    return intent


SPECIFICATION_STATUS = ("proposed", "approved")


def _validate_status(data, path):
    """Approved, proposed, or silent -- and nothing else (WP E)."""
    if "status" not in data or data["status"] is None:
        return
    _require_in(path, "status", data["status"], SPECIFICATION_STATUS,
                'Use "proposed" for intentions offered for confirmation and '
                '"approved" for intentions the Executive has accepted. Omit '
                "the field if neither is true yet; it will be reported as "
                "unstated rather than guessed.")


def _validate_key(data, path):
    if "key" not in data or data["key"] is None:
        return
    key = _require_type(path, "key", data["key"], dict,
                        'Use {"tonic": "C", "mode": "major"}.')
    if "tonic" in key:
        _require_in(path, "key.tonic", key["tonic"], TONICS,
                    "Use a note name such as C, F# or Bb. Spelling is kept: "
                    "F# and Gb are not interchanged, because the spelling "
                    "carries functional meaning.")
    if "mode" in key:
        _require_in(path, "key.mode", key["mode"], MODES)


def _validate_meter(data, path):
    if "meter" not in data or data["meter"] is None:
        return
    meter = _require_type(path, "meter", data["meter"], dict,
                          'Use {"numerator": 4, "denominator": 4}.')
    for field in ("numerator", "denominator"):
        if field in meter:
            value = _require_type(path, "meter.%s" % field, meter[field], int,
                                  "Use a positive integer.")
            if value < 1:
                _fail(path, "meter.%s" % field, "must be positive",
                      "Use a positive integer.")
    den = meter.get("denominator")
    if den is not None and den not in (1, 2, 4, 8, 16, 32):
        _fail(path, "meter.denominator",
              "%r is not a note value" % den,
              "Use 1, 2, 4, 8, 16 or 32.")


def _validate_tempo(data, path):
    if "tempo" not in data or data["tempo"] is None:
        return
    tempo = _require_type(path, "tempo", data["tempo"], (int, float),
                          "Use beats per minute, for example 100.")
    if not 1 <= tempo <= 1000:
        _fail(path, "tempo", "%r is outside 1..1000 BPM" % tempo,
              "Use a plausible tempo in beats per minute.")


def _validate_form(data, path):
    if "form" not in data or data["form"] is None:
        return
    form = _require_type(path, "form", data["form"], dict,
                         'Use {"intro_bars": 4, "loop_bars": 28}.')
    for field in ("intro_bars", "loop_bars", "total_bars"):
        if field in form and form[field] is not None:
            value = _require_type(path, "form.%s" % field, form[field], int,
                                  "Use a whole number of bars.")
            if value < 0:
                _fail(path, "form.%s" % field, "cannot be negative",
                      "Use zero or more bars.")
    for i, section in enumerate(form.get("sections") or []):
        where = "form.sections[%d]" % i
        _require_type(path, where, section, dict,
                      'Use {"name": "A", "from_bar": 1, "to_bar": 8}.')
        if "name" not in section:
            _fail(path, where, "a section must be named",
                  'Add "name", for example "A" or "bridge".')
        for field in ("from_bar", "to_bar"):
            if field in section and section[field] is not None:
                v = _require_type(path, "%s.%s" % (where, field),
                                  section[field], int,
                                  "Use a one-based bar number.")
                if v < 1:
                    _fail(path, "%s.%s" % (where, field),
                          "bars are numbered from 1", "Use 1 or greater.")
        lo, hi = section.get("from_bar"), section.get("to_bar")
        if lo is not None and hi is not None and hi < lo:
            _fail(path, where, "to_bar %d is before from_bar %d" % (hi, lo),
                  "Sections run forwards.")


def _validate_channels(data, path):
    if "channels" not in data or data["channels"] is None:
        return
    chans = _require_type(path, "channels", data["channels"], dict,
                          'Use {"pulse1": "melody", "triangle": "bass"}.')
    for name, role in chans.items():
        if name not in CHANNELS:
            _fail(path, "channels.%s" % name,
                  "%r is not a channel this toolkit targets" % name,
                  "Use one of: %s. DPCM is not analysed."
                  % ", ".join(CHANNELS))
        _require_in(path, "channels.%s" % name, role, CHANNEL_ROLES)


def _validate_harmony(data, path):
    if "harmony" not in data or data["harmony"] is None:
        return
    harmony = _require_type(path, "harmony", data["harmony"], dict,
                            'Use {"triadic_style": true}.')
    flags = ("triadic_style", "allow_seventh_chords",
             "allow_secondary_dominants", "allow_borrowed_chords",
             "allow_passing_tones", "allow_suspensions",
             "allow_parallel_fifths", "allow_parallel_octaves")
    for name, value in harmony.items():
        if name in flags:
            _require_type(path, "harmony.%s" % name, value, bool,
                          "Use true or false.")
        elif name == "allowed_exceptions":
            _require_type(path, "harmony.allowed_exceptions", value, list,
                          "Use a list of chord or degree names.")
        else:
            _fail(path, "harmony.%s" % name, "unknown harmony field",
                  "Known fields: %s, allowed_exceptions."
                  % ", ".join(flags))


def _validate_progressions(data, path):
    for i, prog in enumerate(data.get("progressions") or []):
        where = "progressions[%d]" % i
        _require_type(path, where, prog, dict,
                      'Use {"name": "Royal Road", '
                      '"degrees": ["IV", "V", "iii", "vi"]}.')
        if "degrees" not in prog:
            _fail(path, where, "a progression must list its degrees",
                  'Add "degrees", for example ["IV", "V", "iii", "vi"].')
        degrees = _require_type(path, "%s.degrees" % where, prog["degrees"],
                                list, "Use a list of roman numerals.")
        if len(degrees) < 2:
            _fail(path, "%s.degrees" % where,
                  "a progression needs at least two chords",
                  "List the chords in order.")
        for d in degrees:
            _require_type(path, "%s.degrees" % where, d, str,
                          "Use roman numerals such as IV, V, iii, vi.")


def _validate_motifs(data, path):
    seen = set()
    for i, motif in enumerate(data.get("motifs") or []):
        where = "motifs[%d]" % i
        _require_type(path, where, motif, dict,
                      'Use {"id": "NAME", "intervals": [-2, -2, -3]}.')
        mid = motif.get("id")
        if not mid:
            _fail(path, where, "a motif must have an id",
                  'Add "id", for example "WATERMILL_MAIN".')
        if mid in seen:
            _fail(path, where, "motif id %r is declared twice" % mid,
                  "Motif ids must be unique within a specification.")
        seen.add(mid)
        if "contour" in motif and motif["contour"] is not None:
            _require_in(path, "%s.contour" % where, motif["contour"], CONTOURS)
        for field in ("intervals", "rhythm", "notes_midi"):
            if field in motif and motif[field] is not None:
                _require_type(path, "%s.%s" % (where, field), motif[field],
                              list, "Use a list of numbers.")
        if "notes" in motif and motif["notes"] is not None:
            _require_type(path, "%s.notes" % where, motif["notes"], int,
                          "Use the number of notes in the motif.")
        for field in ("transformations",):
            if field in motif and motif[field] is not None:
                _require_type(path, "%s.%s" % (where, field), motif[field],
                              list, "Use a list of permitted transformations.")
                _validate_transformations(motif[field], where, path)
        if "constraints" in motif and motif["constraints"] is not None:
            _require_type(path, "%s.constraints" % where, motif["constraints"],
                          dict, 'Use {"max_rest_beats": 4.0}.')
            _validate_constraints(motif["constraints"], where, path)


def _validate_transformations(declared, where, path):
    """A misspelled transformation would silently permit nothing (WP A).

    The relaxed forms are opt-in by name, so a specification that asks for
    "fragmentation across silence" instead of "fragmentation" would get no
    relaxed matching at all and no explanation of why. That is a diagnostic
    the composer must see, not a silent default.
    """
    from . import motifs as _motifs
    unknown = [t for t in declared if t not in _motifs.TRANSFORMATIONS]
    if unknown:
        _fail(path, "%s.transformations" % where,
              "unknown transformation(s): %s" % ", ".join(map(str, unknown)),
              "Known transformations are: %s."
              % ", ".join(_motifs.TRANSFORMATIONS))


def _validate_constraints(declared, where, path):
    """Matching constraints must be named and numeric (WP A)."""
    from . import motifs as _motifs
    known = _motifs.Constraints().to_dict()
    for name, value in declared.items():
        if name not in known:
            _fail(path, "%s.constraints.%s" % (where, name),
                  "unknown matching constraint %r" % name,
                  "Known constraints are: %s." % ", ".join(sorted(known)))
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            _fail(path, "%s.constraints.%s" % (where, name),
                  "a matching constraint must be a number, not %s"
                  % type(value).__name__,
                  "For example %r: %r." % (name, known[name]))
        if value <= 0:
            _fail(path, "%s.constraints.%s" % (where, name),
                  "a matching constraint must be positive",
                  "A constraint of zero or less would admit nothing, or "
                  "everything. Use a positive bound such as %r." % known[name])


def _validate_chord_chart(data, path):
    for i, entry in enumerate(data.get("chord_chart") or []):
        where = "chord_chart[%d]" % i
        _require_type(path, where, entry, dict,
                      'Use {"bar": 1, "chord": "C"} or '
                      '{"bar": 1, "beat": 3, "chord": "F/C"}.')
        if "bar" not in entry:
            _fail(path, where, "a chord needs a bar",
                  'Add "bar", counting from 1.')
        bar = _require_type(path, "%s.bar" % where, entry["bar"], int,
                            "Use a one-based bar number.")
        if bar < 1:
            _fail(path, "%s.bar" % where, "bars are numbered from 1",
                  "Use 1 or greater.")
        if "beat" in entry and entry["beat"] is not None:
            beat = _require_type(path, "%s.beat" % where, entry["beat"],
                                 (int, float), "Use a one-based beat.")
            if beat < 1:
                _fail(path, "%s.beat" % where, "beats are numbered from 1",
                      "Use 1 or greater; 2.5 is the second half of beat 2.")
        if "chord" not in entry:
            _fail(path, where, "a chord chart entry needs a chord",
                  'Add "chord", for example "Am" or "G7/B".')
        _require_type(path, "%s.chord" % where, entry["chord"], str,
                      'Use a chord symbol such as "C", "Am", "G7" or "F/C".')


def _validate_suspensions(data, path):
    for i, susp in enumerate(data.get("suspensions") or []):
        where = "suspensions[%d]" % i
        _require_type(path, where, susp, dict,
                      'Use {"bar": 11, "channel": "pulse2", '
                      '"suspended": "C5", "resolves_to": "B4", '
                      '"resolution_bar": 12, "resolution_beat": 1}.')
        for field in ("bar", "suspended", "resolves_to"):
            if field not in susp:
                _fail(path, where, "a declared suspension needs %r" % field,
                      "State the bar, the suspended note and its resolution.")
        if "channel" in susp and susp["channel"] is not None:
            _require_in(path, "%s.channel" % where, susp["channel"], CHANNELS)


def _validate_registers(data, path):
    regs = data.get("registers")
    if not regs:
        return
    _require_type(path, "registers", regs, dict,
                  'Use {"triangle": {"low": "C2", "high": "C4"}}.')
    for name, span in regs.items():
        if name not in CHANNELS:
            _fail(path, "registers.%s" % name, "not a targeted channel",
                  "Use one of: %s." % ", ".join(CHANNELS))
        _require_type(path, "registers.%s" % name, span, dict,
                      'Use {"low": "C2", "high": "C4"}.')


def _validate_exceptions(data, path):
    for i, exc in enumerate(data.get("exceptions") or []):
        where = "exceptions[%d]" % i
        _require_type(path, where, exc, dict,
                      'Use {"rule": "VOICE-LEADING-PARALLEL-FIFTHS", '
                      '"scope": {"from_bar": 17, "to_bar": 20}, '
                      '"reason": "..."}.')
        if not exc.get("rule"):
            _fail(path, where, "an exception must name the rule it covers",
                  "Add \"rule\". A blanket exception is not accepted.")
        if exc.get("rule") == "*" and not (exc.get("scope") or {}):
            _fail(path, where,
                  "a wildcard rule with no scope would suppress every finding",
                  "Bound the exception with a scope, or name the rule it "
                  "covers. Section 4.2 forbids blanket suppression.")
        if not exc.get("reason"):
            _fail(path, where, "an exception must explain itself",
                  "Add \"reason\". An unexplained exception is indistinguishable "
                  "from an oversight.")
        scope = exc.get("scope")
        if scope is not None:
            _require_type(path, "%s.scope" % where, scope, dict,
                          'Use {"from_bar": 1, "to_bar": 8, '
                          '"channel": "pulse2"}.')
            if scope.get("channel") is not None:
                # A finding about two voices carries a PAIR as its channel --
                # "pulse1+pulse2" -- because that is what it is about, so an
                # exception must be able to name one. Validated by members so a
                # typo in either half is still caught.
                parts = str(scope["channel"]).split("+")
                for part in parts:
                    _require_in(path, "%s.scope.channel" % where, part,
                                CHANNELS,
                                "Use a channel, or a pair joined with + such "
                                "as pulse1+pulse2 for a finding about two "
                                "voices. Permitted: %s."
                                % ", ".join(CHANNELS))


def _contradictions(intent):
    """Declarations that are individually legal and jointly impossible.

    Reported, not raised: they are findings about the specification, and the
    composer should see them next to the findings about the music.
    """
    out = []
    harmony = intent.harmony
    if harmony.get("triadic_style") and harmony.get("allow_seventh_chords"):
        out.append({
            "fields": ["harmony.triadic_style", "harmony.allow_seventh_chords"],
            "problem": "a triadic style that also permits seventh chords",
            "effect": "seventh-chord findings cannot be classified: the "
                      "specification both forbids and permits them",
            "remedy": "decide which is intended. A triadic style with named "
                      "exceptions is expressed with allowed_exceptions."})

    form = intent.form
    intro, loop, total = (form.get("intro_bars"), form.get("loop_bars"),
                          form.get("total_bars"))
    if None not in (intro, loop, total) and intro + loop != total:
        out.append({
            "fields": ["form.intro_bars", "form.loop_bars", "form.total_bars"],
            "problem": "%d intro bars plus %d loop bars is %d, not the %d "
                       "declared" % (intro, loop, intro + loop, total),
            "effect": "the loop point cannot be placed from the declaration",
            "remedy": "correct whichever figure is wrong."})

    for i, section in enumerate(intent.sections):
        lo, hi = section.get("from_bar"), section.get("to_bar")
        if total and hi and hi > total:
            out.append({
                "fields": ["form.sections[%d].to_bar" % i],
                "problem": "section %r ends at bar %d, past the declared %d"
                           % (section.get("name"), hi, total),
                "effect": "findings in that section cannot be located",
                "remedy": "correct the section bounds or total_bars."})

    declared_chart_bars = {e["bar"] for e in intent.chord_chart if "bar" in e}
    if total and declared_chart_bars and max(declared_chart_bars) > total:
        out.append({
            "fields": ["chord_chart"],
            "problem": "the chart names bar %d, past the declared total of %d"
                       % (max(declared_chart_bars), total),
            "effect": "those chords cannot be matched to any music",
            "remedy": "correct the chart or total_bars."})

    roles = intent.channel_roles
    melodies = [c for c, r in roles.items() if r == "melody"]
    if len(melodies) > 1:
        out.append({
            "fields": ["channels"],
            "problem": "%d channels are declared as melody: %s"
                       % (len(melodies), ", ".join(sorted(melodies))),
            "effect": "melody and accompaniment separation cannot be measured",
            "remedy": "one melody; use countermelody for the others."})

    if intent.declared("key", "mode") and not intent.declared("key", "tonic"):
        out.append({
            "fields": ["key.tonic"],
            "problem": "a mode is declared without a tonic",
            "effect": "no degree can be named, so no progression or chord "
                      "chart check can run",
            "remedy": "declare the tonic as well."})
    return out


# ------------------------------------------------------------------- loading
def load(path):
    """Read and validate a specification file."""
    path = pathlib.Path(path)
    if not path.exists():
        raise IntentError("%s: no such analysis specification" % path)
    try:
        raw = path.read_text()
    except OSError as exc:
        raise IntentError("%s: cannot be read: %s" % (path, exc))
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise IntentError(
            "%s: is not valid JSON: %s. An analysis specification is a JSON "
            "object; check for a trailing comma or an unquoted key."
            % (path, exc))
    return validate(data, path=path.as_posix())


def companion_path(composition):
    """The conventional specification beside a composition.

    `music/MUS-001-01.nmt` -> `music/MUS-001-01.nmtanalysis.json`.
    """
    p = pathlib.Path(composition)
    return p.with_suffix(".nmtanalysis.json")


def load_for(composition, explicit=None):
    """Load the specification for a composition, if there is one.

    Returns (intent or None, how) where `how` says which path was used, so a
    report can state whether intent-dependent checks ran and why not.
    """
    if explicit:
        return load(explicit), "explicit"
    companion = companion_path(composition)
    if companion.exists():
        return load(companion), "companion"
    return None, "absent"


def check_identity(intent, score):
    """Does this specification describe this composition?

    §A.2 requires mismatched asset identities to be detected. A specification
    applied to the wrong composition would report every bar as wrong, and the
    composer would believe the music was at fault.
    """
    findings = []
    if intent.asset_id and score.asset_id and \
            intent.asset_id.lower() != score.asset_id.lower():
        findings.append({
            "finding_id": "INTENT-IDENTITY-001",
            "severity": ERROR,
            "reason": "the specification declares asset_id %r and the "
                      "composition declares %r. One of them is the wrong file."
                      % (intent.asset_id, score.asset_id),
            "confidence": "high",
            "observed": score.asset_id,
            "expected": intent.asset_id,
        })
    elif intent.asset_id and not score.asset_id:
        findings.append({
            "finding_id": "INTENT-IDENTITY-002",
            "severity": WARNING,
            "reason": "the specification declares asset_id %r and the "
                      "composition declares none, so the pairing cannot be "
                      "confirmed" % intent.asset_id,
            "confidence": "high",
        })
    return findings
