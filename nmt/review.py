#!/usr/bin/env python3
"""Composer revision notes, and the Executive's review record.

HMP-5.6 WP G. Two kinds of document, kept apart on purpose.

A **revision note** is the composer saying what they changed and why. The
delegation puts the limit on it plainly: *"A composer-authored explanation is
evidence of intention. It is not proof that the intended musical change was
successfully implemented."* So a note is never merged into the detected
differences, never used to suppress one, and never treated as a finding. It is
shown beside them, and where a note claims a change at a bar the comparison
found nothing at, that disagreement is itself reported -- quietly, as
information, because either the note or the implementation is wrong and only a
person can say which.

An **Executive review record** is the other direction: a preference, an
observation, a requested refinement, an acceptance or a rejection, written by
the Executive and exportable for return to the Music Composition Agent. It
carries no automatic consequence. §G.2 forbids the application combining
selected passages or generating a consolidated composition, and nothing here
does either.

NEITHER DOCUMENT IS A MUSICAL SOURCE. Both live beside the music, both are
optional, and a revision with no metadata at all is fully comparable (§G.1).
"""
import dataclasses
import hashlib
import json
import pathlib
import re
import time

SCHEMA_VERSION = 1

# What a revision's status may say. `candidate` is the default a composer
# offers; `approved` is the Executive's word and nothing in this toolkit sets
# it on their behalf.
STATUSES = ("draft", "candidate", "proposed", "approved", "superseded",
            "withdrawn")

# What an Executive decision may be. "undecided" is a real answer and is
# deliberately available: a review that forces a verdict collects bad ones.
DECISIONS = ("prefer_a", "prefer_b", "no_preference", "needs_another_pass",
             "accept", "reject", "undecided")

CHANNELS = ("pulse1", "pulse2", "triangle", "noise")

SUFFIX = ".nmtreview.json"


class ReviewError(Exception):
    """A malformed document, with the field named and a remedy stated."""


def _fail(path, where, problem, remedy):
    raise ReviewError("%s: %s: %s. %s" % (path, where, problem, remedy))


def _require(path, where, value, kind, remedy):
    if not isinstance(value, kind) or isinstance(value, bool) and \
            kind is not bool:
        names = (kind.__name__ if isinstance(kind, type)
                 else " or ".join(k.__name__ for k in kind))
        _fail(path, where, "must be %s, found %s" % (names,
                                                     type(value).__name__),
              remedy)
    return value


# --------------------------------------------------------------- notes
@dataclasses.dataclass
class RevisionNotes:
    """What a composer says they changed, and what they were after."""

    data: dict
    path: str = "<memory>"

    @property
    def schema_version(self):
        return self.data.get("schema_version")

    @property
    def group_id(self):
        return self.data.get("group_id") or ""

    @property
    def revision_id(self):
        return self.data.get("revision_id") or ""

    @property
    def parent_revision(self):
        return self.data.get("parent_revision")

    @property
    def status(self):
        return self.data.get("status") or "candidate"

    @property
    def asset_id(self):
        return self.data.get("asset_id") or ""

    @property
    def source_sha256(self):
        return self.data.get("source_sha256")

    @property
    def changes(self):
        return self.data.get("changes") or []

    @property
    def title(self):
        return self.data.get("title") or ""

    def bars(self):
        return sorted({c["bar"] for c in self.changes if c.get("bar")})

    def for_bar(self, bar, channel=None):
        return [c for c in self.changes
                if c.get("bar") == bar
                and (channel is None or not c.get("channel")
                     or c.get("channel") == channel)]

    def to_dict(self):
        return {
            "path": self.path,
            "schema_version": self.schema_version,
            "group_id": self.group_id,
            "revision_id": self.revision_id,
            "parent_revision": self.parent_revision,
            "status": self.status,
            "asset_id": self.asset_id,
            "source_sha256": self.source_sha256,
            "title": self.title,
            "changes": list(self.changes),
            "bars": self.bars(),
            "note": ("A composer's explanation is evidence of INTENTION. It "
                     "is not proof that the intended change was implemented, "
                     "and it is never merged into the detected differences."),
        }


def validate(data, path="<memory>"):
    """Check a revision-notes document. Returns `RevisionNotes` or raises."""
    if not isinstance(data, dict):
        _fail(path, "document", "the top level must be a JSON object, found "
                                "%s" % type(data).__name__,
              'Wrap it in { } with a "schema_version".')
    version = data.get("schema_version")
    if version is None:
        _fail(path, "schema_version", "missing",
              'Add "schema_version": %d.' % SCHEMA_VERSION)
    _require(path, "schema_version", version, int,
             "Use an integer, for example %d." % SCHEMA_VERSION)
    if version > SCHEMA_VERSION:
        _fail(path, "schema_version",
              "the file declares version %d and this toolkit implements %d"
              % (version, SCHEMA_VERSION),
              "Upgrade the toolkit, or author against version %d."
              % SCHEMA_VERSION)
    if not data.get("revision_id"):
        _fail(path, "revision_id", "missing",
              'Name the revision, for example "restoration-c". It is how a '
              "note is matched to a candidate.")
    _require(path, "revision_id", data["revision_id"], str,
             "Use a short identifier.")
    for field in ("group_id", "title", "parent_revision", "asset_id",
                  "source_sha256"):
        if data.get(field) is not None:
            _require(path, field, data[field], str, "Use a string.")
    if data.get("status") is not None:
        if data["status"] not in STATUSES:
            _fail(path, "status", "%r is not one of the permitted values"
                  % data["status"],
                  "Use one of: %s. An approval is the Executive's word, and "
                  "nothing in this toolkit sets it on their behalf."
                  % ", ".join(STATUSES))
    if data.get("source_sha256") is not None:
        if not re.fullmatch(r"[0-9a-f]{64}", data["source_sha256"]):
            _fail(path, "source_sha256", "is not a SHA-256 digest",
                  "Use the 64-character lowercase hex digest of the .nmt "
                  "source these notes describe, or omit the field.")
    changes = data.get("changes")
    if changes is not None:
        _require(path, "changes", changes, list,
                 'Use a list of {"bar": 3, "description": "..."} objects.')
        seen = set()
        for index, change in enumerate(changes):
            where = "changes[%d]" % index
            _require(path, where, change, dict,
                     'Use {"bar": 3, "channel": "triangle", '
                     '"description": "...", "intent": "..."}.')
            if "bar" not in change:
                _fail(path, where, "a change needs a bar",
                      'Add "bar", counting from 1. A note with no position '
                      "cannot be shown beside the music it is about.")
            bar = _require(path, "%s.bar" % where, change["bar"], int,
                           "Use a one-based bar number.")
            if bar < 1:
                _fail(path, "%s.bar" % where, "bars are numbered from 1",
                      "Use 1 or greater.")
            if change.get("channel") is not None:
                if change["channel"] not in CHANNELS:
                    _fail(path, "%s.channel" % where,
                          "%r is not a channel" % change["channel"],
                          "Use one of: %s, or omit it for a change that is "
                          "not about one voice." % ", ".join(CHANNELS))
            if not change.get("description"):
                _fail(path, "%s.description" % where, "missing",
                      "Say what was changed, in a sentence a reader can "
                      "check against the music.")
            for field in ("description", "intent"):
                if change.get(field) is not None:
                    _require(path, "%s.%s" % (where, field), change[field],
                             str, "Use a sentence.")
            key = (bar, change.get("channel"), change.get("description"))
            if key in seen:
                _fail(path, where, "this change is declared twice",
                      "Remove the duplicate; two identical notes at one bar "
                      "say nothing the first did not.")
            seen.add(key)
    return RevisionNotes(data=data, path=str(path))


def load(path):
    """Read and validate a revision-notes file."""
    path = pathlib.Path(path)
    if not path.exists():
        raise ReviewError("%s: no such revision-notes file" % path)
    try:
        raw = path.read_text()
    except OSError as exc:
        raise ReviewError("%s: cannot be read: %s" % (path, exc))
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise ReviewError(
            "%s: is not valid JSON: %s. A revision-notes file is a JSON "
            "object; check for a trailing comma or an unquoted key."
            % (path, exc))
    return validate(data, path=path.as_posix())


def companion_path(composition):
    """`music/x.nmt` -> `music/x.nmtreview.json`."""
    path = pathlib.Path(composition)
    return path.with_name(path.stem + SUFFIX)


def load_for(composition):
    """The notes beside a composition, if any. Returns (notes, how)."""
    companion = companion_path(composition)
    if companion.exists():
        return load(companion), "companion"
    return None, "absent"


def freshness(notes, composition):
    """Whether these notes still describe the composition they name (§G.1).

    A note file records the asset id and, optionally, the SHA-256 of the source
    it was written for. If the source has moved on, the notes are OUTDATED and
    say so: an explanation of a change that is no longer in the music is worse
    than no explanation, because a reader will go looking for it.
    """
    path = pathlib.Path(composition)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    from . import mml
    score = mml.parse_file(path)
    identity_matches = (not notes.asset_id
                        or notes.asset_id == (score.asset_id or ""))
    recorded = notes.source_sha256
    if recorded is None:
        state = "unverifiable"
        because = ("the notes record no source digest, so whether they "
                   "describe this exact version cannot be established. Add "
                   '"source_sha256" to make that checkable.')
    elif recorded == digest:
        state = "current"
        because = "the notes record the digest of this exact source"
    else:
        state = "outdated"
        because = ("the notes were written for a source with digest %s and "
                   "this one is %s. The music has changed since the notes "
                   "were written, so a described change may no longer be "
                   "present." % (recorded[:16], digest[:16]))
    return {
        "state": state,
        "because": because,
        "source_sha256": digest,
        "recorded_sha256": recorded,
        "asset_id": score.asset_id or "",
        "declares_asset_id": notes.asset_id,
        "identity_matches": identity_matches,
        "identity_note": (
            "" if identity_matches else
            "THESE NOTES NAME ANOTHER WORK: they declare asset %r and this "
            "composition declares %r. Notes applied to the wrong candidate "
            "explain changes that are not there."
            % (notes.asset_id, score.asset_id or "")),
    }


def reconcile(notes, differences, side="b"):
    """Line the composer's explanations up against what was detected.

    This is the heart of §G.1's last sentence. Three buckets, and the names
    matter:

      * `corroborated` -- the composer described a change at a bar where the
        comparison found one. The note explains the finding; it does not
        replace it.
      * `undetected` -- the composer described a change the comparison did not
        find. EITHER the change was not implemented, or it is of a kind this
        comparison does not detect. Both are worth a person's attention and
        neither is asserted here.
      * `unexplained` -- the comparison found a change the composer did not
        mention. Often innocent: one edit inside a reused pattern is heard in
        several bars and a composer will reasonably describe it once.

    Nothing is suppressed in either direction.
    """
    by_bar = {}
    for difference in differences:
        bar = getattr(difference, "bar_" + side, None)
        if bar is None:
            bar = getattr(difference, "bar_a" if side == "b" else "bar_b",
                          None)
        if bar is None or not getattr(difference, "audible", True):
            continue
        by_bar.setdefault(bar, []).append(difference)

    corroborated, undetected = [], []
    for change in notes.changes:
        bar = change.get("bar")
        channel = change.get("channel")
        matches = [d for d in by_bar.get(bar, [])
                   if not channel or not d.channel or d.channel == channel]
        entry = {
            "bar": bar,
            "channel": channel,
            "description": change.get("description"),
            "intent": change.get("intent"),
            "detected": [d.to_dict() for d in matches],
        }
        (corroborated if matches else undetected).append(entry)

    explained = {(c.get("bar"), c.get("channel")) for c in notes.changes}
    unexplained = []
    for bar, found in sorted(by_bar.items()):
        for difference in found:
            if (bar, difference.channel) in explained or \
                    (bar, None) in explained:
                continue
            unexplained.append(difference.to_dict())

    return {
        "corroborated": corroborated,
        "undetected": undetected,
        "unexplained": unexplained,
        "totals": {"corroborated": len(corroborated),
                   "undetected": len(undetected),
                   "unexplained": len(unexplained)},
        "note": (
            "A composer's explanation is evidence of intention, not proof of "
            "implementation. A described change the comparison did not find "
            "was either not implemented or is of a kind this comparison does "
            "not detect -- neither is asserted here. A detected change the "
            "composer did not describe is often one edit heard in several "
            "bars. Nothing is suppressed in either direction."),
    }


# ------------------------------------------------- the Executive's record
def review_record(group_id, entries, revisions=(), decision="undecided",
                  preferred=None, observations=(), refinements=(),
                  undecided=(), reviewer="Executive"):
    """An exportable record of an artistic review (§G.2).

    It records a judgement and carries no consequence: nothing in this toolkit
    reads it back and acts on it, nothing combines the passages it prefers, and
    no composition is generated from it. It exists to be returned to the Music
    Composition Agent.
    """
    if decision not in DECISIONS:
        raise ReviewError(
            "%r is not a review decision. Use one of: %s. \"undecided\" is a "
            "real answer and is deliberately available."
            % (decision, ", ".join(DECISIONS)))
    return {
        "schema_version": SCHEMA_VERSION,
        "kind": "executive_review_record",
        "group_id": group_id,
        "recorded": time.strftime("%Y-%m-%d"),
        "reviewer": reviewer,
        "decision": decision,
        "preferred_revision": preferred,
        "revisions": list(revisions),
        "preferred_passages": [e for e in entries
                               if e.get("kind") == "preferred_passage"],
        "observations": list(observations),
        "requested_refinements": list(refinements),
        "undecided": list(undecided),
        "entries": list(entries),
        "note": (
            "An artistic judgement, recorded for return to the Music "
            "Composition Agent. It is NOT an objective quality score, and "
            "nothing in this toolkit combines preferred passages or generates "
            "a consolidated arrangement from it: realising a musical decision "
            "is the composer's work (§G.2, §9)."),
    }


def record_to_text(record, width=78):
    """The same record, as something a person can read in an email."""
    lines = ["EXECUTIVE REVIEW RECORD", "=" * min(width, 40),
             "Group:    %s" % record.get("group_id", ""),
             "Recorded: %s" % record.get("recorded", ""),
             "Reviewer: %s" % record.get("reviewer", ""),
             "Decision: %s" % record.get("decision", ""),
             "Preferred revision: %s" % (record.get("preferred_revision")
                                         or "none stated"),
             ""]
    if record.get("revisions"):
        lines.append("CANDIDATES")
        for revision in record["revisions"]:
            lines.append("  %-14s %s" % (revision.get("label", ""),
                                         revision.get("source", "")))
        lines.append("")
    for title, key in (("PREFERRED PASSAGES", "preferred_passages"),
                       ("OBSERVATIONS", "observations"),
                       ("REQUESTED REFINEMENTS", "requested_refinements"),
                       ("UNDECIDED", "undecided")):
        items = record.get(key) or []
        if not items:
            continue
        lines.append(title)
        lines.append("-" * min(width, 40))
        for item in items:
            if isinstance(item, dict):
                where = item.get("where") or (
                    "bar %s" % item.get("bar") if item.get("bar") else "")
                side = item.get("side")
                lines.append("  %-18s %s%s"
                             % (where,
                                ("[%s] " % side.upper()) if side else "",
                                item.get("text", "")))
            else:
                lines.append("  %s" % item)
        lines.append("")
    lines.append(record.get("note", ""))
    return "\n".join(lines)
