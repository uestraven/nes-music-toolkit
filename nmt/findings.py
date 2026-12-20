"""The common reporting vocabulary every analyzer speaks.

HMP-5.5 §4. One finding structure, one severity ladder, one place where a
documented exception is applied -- because an analyzer whose parts each invent
their own shape cannot be filtered, sorted, compared across revisions, or
trusted to mean the same thing twice.

THREE RULES THIS FILE ENFORCES RATHER THAN DOCUMENTS.

  * A FINDING MUST BE LOCATABLE. A musical complaint that cannot name a bar, a
    channel and ideally a source line is a complaint the composer cannot act
    on. `Finding.where()` exists so that no reporter has to assemble that
    string itself and get it subtly different.

  * A REMEDY IS NOT A FINDING. §J.2 requires suggested remedies to be displayed
    separately, and the reason is substantive: a finding is an observation and
    a remedy is an opinion about composition. Mixing them invites the reader to
    treat the opinion as measured.

  * AN EXCEPTION IS VISIBLE. §4.2 requires a documented exception to remain in
    the report. So an excepted finding is not deleted -- its severity becomes
    `NOT APPLICABLE`, it keeps its evidence, and it carries the exception that
    covered it. A suppressed finding nobody can see is how a specification
    quietly stops describing the music.

THE TOTALS ARE DELIBERATELY AWKWARD. §4 excludes NOT APPLICABLE from applicable
totals, and §J.3 forbids a revision being judged better merely for producing
fewer warnings. So `Report.totals()` reports counts per severity and never a
score, and comparison is by identity rather than by arithmetic.
"""
import dataclasses

# §4, in descending order of demand on the reader.
ERROR = "ERROR"
INTENT_VIOLATION = "INTENT VIOLATION"
WARNING = "WARNING"
ADVISORY = "ADVISORY"
INCONCLUSIVE = "INCONCLUSIVE"
PASS = "PASS"
NOT_APPLICABLE = "NOT APPLICABLE"

SEVERITIES = (ERROR, INTENT_VIOLATION, WARNING, ADVISORY, INCONCLUSIVE, PASS,
              NOT_APPLICABLE)

# Which severities count towards "is there anything to look at".
ACTIONABLE = (ERROR, INTENT_VIOLATION, WARNING)

# Excluded from applicable totals by §4.
EXCLUDED_FROM_TOTALS = (NOT_APPLICABLE,)

SEVERITY_ORDER = {s: i for i, s in enumerate(SEVERITIES)}

CONFIDENCES = ("high", "medium", "low")

# The analysis categories, which are also the dashboard's sections (§J.1).
CATEGORIES = ("summary", "harmony", "voice_leading", "register",
              "transitions", "motifs", "progressions", "arrangement",
              "metadata", "specification")


class FindingError(Exception):
    pass


@dataclasses.dataclass
class Finding:
    """One musical observation, with where it is and what it rests on."""
    finding_id: str
    severity: str
    reason: str
    category: str = "summary"
    confidence: str = "high"
    asset_id: str = ""
    section: str | None = None
    bar: int | None = None
    beat: float | None = None
    tick: int | None = None
    frame: int | None = None
    channel: str | None = None
    observed: str | None = None
    expected: str | None = None
    evidence: list = dataclasses.field(default_factory=list)
    source_location: dict | None = None
    # For a reused phrase: the one place to EDIT, and the several places it is
    # HEARD. §4.1 requires they be distinguished, because a composer who is
    # shown four findings for one written bar will not trust the fourth.
    occurrences: list = dataclasses.field(default_factory=list)
    remedy: str | None = None
    exception: dict | None = None

    def __post_init__(self):
        if self.severity not in SEVERITIES:
            raise FindingError(
                "%s: %r is not a severity. Use one of: %s"
                % (self.finding_id, self.severity, ", ".join(SEVERITIES)))
        if self.confidence not in CONFIDENCES:
            raise FindingError(
                "%s: %r is not a confidence. Use one of: %s"
                % (self.finding_id, self.confidence, ", ".join(CONFIDENCES)))
        if self.category not in CATEGORIES:
            raise FindingError(
                "%s: %r is not an analysis category. Use one of: %s"
                % (self.finding_id, self.category, ", ".join(CATEGORIES)))
        if self.severity in ACTIONABLE and not self.evidence:
            raise FindingError(
                "%s is %s and carries no evidence. §2.5 requires every finding "
                "to identify its musical evidence, and an actionable finding "
                "without any is an accusation."
                % (self.finding_id, self.severity))

    @property
    def actionable(self):
        return self.severity in ACTIONABLE

    def where(self):
        """A musician's coordinate for this finding."""
        parts = []
        if self.bar is not None:
            if self.beat is not None:
                beat = ("%g" % self.beat)
                parts.append("bar %d beat %s" % (self.bar, beat))
            else:
                parts.append("bar %d" % self.bar)
        if self.channel:
            parts.append(self.channel)
        if self.section:
            parts.append("section %s" % self.section)
        if not parts:
            return "whole composition"
        return ", ".join(parts)

    def edited_at(self):
        """Where the author would go to change it."""
        if not self.source_location:
            return None
        loc = self.source_location
        text = "line %s" % loc.get("line") if loc.get("line") else "unlocated"
        if loc.get("pattern"):
            text += " in pattern %s" % loc["pattern"]
        return text

    def excepted_by(self, exception):
        """Return a copy neutralised by a documented exception, still visible."""
        return dataclasses.replace(
            self, severity=NOT_APPLICABLE, exception=dict(exception),
            evidence=list(self.evidence) + [
                "covered by a documented exception to %s: %s"
                % (exception.get("rule"), exception.get("reason"))])

    def to_dict(self):
        out = {"finding_id": self.finding_id, "severity": self.severity,
               "category": self.category, "reason": self.reason,
               "confidence": self.confidence, "where": self.where()}
        for field in ("asset_id", "section", "bar", "beat", "tick", "frame",
                      "channel", "observed", "expected", "remedy"):
            value = getattr(self, field)
            if value not in (None, ""):
                out[field] = value
        if self.evidence:
            out["evidence"] = list(self.evidence)
        if self.source_location:
            out["source_location"] = dict(self.source_location)
        if self.occurrences:
            out["occurrences"] = list(self.occurrences)
        if self.exception:
            out["exception"] = dict(self.exception)
        return out


def from_moment(moment, finding_id, severity, reason, **kw):
    """Build a finding located at an analysis `Moment`.

    Keeps bar, beat, tick, channel and source location consistent across every
    reporter, so two analyzers cannot describe the same place differently.
    """
    kw.setdefault("channel", moment.channel)
    kw.setdefault("bar", moment.bar)
    kw.setdefault("beat", float(moment.beat))
    kw.setdefault("tick", moment.tick)
    if moment.frame is not None:
        kw.setdefault("frame", moment.frame)
    kw.setdefault("source_location", moment.site.to_dict())
    return Finding(finding_id=finding_id, severity=severity, reason=reason,
                   **kw)


class Report:
    """Every finding for one composition, grouped and totalled."""

    def __init__(self, asset_id="", source="", source_revision="",
                 analyzer_version=1):
        self.asset_id = asset_id
        self.source = source
        self.source_revision = source_revision
        self.analyzer_version = analyzer_version
        self.findings = []
        self.not_applicable = []        # checks that could not run, by name
        self.limitations = []

    def add(self, finding):
        if finding.asset_id == "":
            finding.asset_id = self.asset_id
        self.findings.append(finding)
        return finding

    def extend(self, findings):
        for f in findings:
            self.add(f)

    def unavailable(self, check, because):
        """Record a check that did not run, by name. §5: never silent."""
        self.not_applicable.append({"check": check, "because": because})

    def apply_exceptions(self, intent):
        """Neutralise findings a documented exception covers, visibly."""
        if intent is None:
            return 0
        applied = 0
        for i, finding in enumerate(self.findings):
            if finding.severity in (PASS, NOT_APPLICABLE):
                continue
            exc = intent.exception_for(finding.finding_id, bar=finding.bar,
                                       channel=finding.channel)
            if exc is not None:
                self.findings[i] = finding.excepted_by(exc)
                applied += 1
        return applied

    def totals(self):
        """Counts per severity. Never a score.

        §J.3 forbids a revision scoring better merely for producing fewer
        warnings, so nothing here collapses the picture into one number.
        """
        counts = {s: 0 for s in SEVERITIES}
        for f in self.findings:
            counts[f.severity] += 1
        applicable = sum(v for s, v in counts.items()
                         if s not in EXCLUDED_FROM_TOTALS)
        return {"by_severity": counts, "applicable": applicable,
                "actionable": sum(counts[s] for s in ACTIONABLE)}

    def by_category(self):
        out = {}
        for f in self.findings:
            out.setdefault(f.category, []).append(f)
        for group in out.values():
            group.sort(key=lambda f: (SEVERITY_ORDER[f.severity],
                                      f.bar or 0, f.channel or ""))
        return out

    def ordered(self):
        return sorted(self.findings,
                      key=lambda f: (SEVERITY_ORDER[f.severity], f.bar or 0,
                                     f.channel or "", f.finding_id))

    @property
    def verdict(self):
        """What the analysis found. NOT an artistic judgement.

        §2.10: the absence of detected problems is not artistic approval, so
        the clean verdict is named for what it is.
        """
        counts = self.totals()["by_severity"]
        if counts[ERROR]:
            return "STRUCTURAL ERRORS"
        if counts[INTENT_VIOLATION]:
            return "INTENT VIOLATIONS"
        if counts[WARNING]:
            return "REVIEW RECOMMENDED"
        if counts[ADVISORY] or counts[INCONCLUSIVE]:
            return "NO PROBLEMS DETECTED, REFINEMENTS NOTED"
        return "NO PROBLEMS DETECTED"

    def to_dict(self):
        return {
            "asset_id": self.asset_id,
            "source": self.source,
            "source_revision": self.source_revision,
            "analyzer_version": self.analyzer_version,
            "verdict": self.verdict,
            "verdict_meaning": ("what the analysis found. This is not artistic "
                                "approval: section 2.10 is explicit that the "
                                "absence of detected problems does not "
                                "constitute it, and section 2.8 keeps final "
                                "artistic authority with the Executive."),
            "totals": self.totals(),
            "findings": [f.to_dict() for f in self.ordered()],
            "checks_not_applicable": list(self.not_applicable),
            "limitations": list(self.limitations),
        }

    def to_text(self, width=78):
        """A human-readable summary for review."""
        lines = []
        head = "MUSICAL ANALYSIS — %s" % (self.asset_id or self.source)
        lines.append(head)
        lines.append("=" * min(width, max(len(head), 40)))
        lines.append("Verdict: %s" % self.verdict)
        lines.append("This is not artistic approval.")
        lines.append("")
        totals = self.totals()
        counts = totals["by_severity"]
        lines.append("  " + "  ".join(
            "%s %d" % (s.lower().replace(" ", "-"), counts[s])
            for s in SEVERITIES if counts[s]))
        lines.append("")
        for category, group in sorted(self.by_category().items()):
            shown = [f for f in group if f.severity != PASS]
            if not shown:
                continue
            lines.append("%s" % category.replace("_", " ").upper())
            lines.append("-" * min(width, 40))
            for f in shown:
                lines.append("  %-16s %-28s %s"
                             % (f.severity, f.where(), f.finding_id))
                lines.append("      %s" % f.reason)
                for e in f.evidence[:4]:
                    lines.append("        - %s" % e)
                if f.edited_at():
                    lines.append("      written at %s" % f.edited_at())
                if f.remedy:
                    lines.append("      SUGGESTION (not a finding): %s"
                                 % f.remedy)
            lines.append("")
        if self.not_applicable:
            lines.append("CHECKS THAT DID NOT RUN")
            lines.append("-" * min(width, 40))
            for item in self.not_applicable:
                lines.append("  %-44s %s" % (item["check"], item["because"]))
            lines.append("")
        if self.limitations:
            lines.append("LIMITATIONS")
            lines.append("-" * min(width, 40))
            for item in self.limitations:
                lines.append("  - %s" % item)
        return "\n".join(lines)


def compare(before, after):
    """What changed between two analyses of the same composition.

    §J.3. Findings are matched by identity -- rule, bar, channel -- and not
    counted, because a revision must not be judged better merely for producing
    fewer warnings. The caller is told what was resolved, what is new and what
    persists, and is left to decide what that means.
    """
    def key(f):
        return (f.finding_id, f.bar, f.channel)

    old = {key(f): f for f in before.findings if f.severity != PASS}
    new = {key(f): f for f in after.findings if f.severity != PASS}
    resolved = [old[k].to_dict() for k in sorted(old.keys() - new.keys(),
                                                 key=lambda t: (t[0], t[1] or 0,
                                                                t[2] or ""))]
    introduced = [new[k].to_dict() for k in sorted(new.keys() - old.keys(),
                                                   key=lambda t: (t[0],
                                                                  t[1] or 0,
                                                                  t[2] or ""))]
    unchanged = [new[k].to_dict() for k in sorted(old.keys() & new.keys(),
                                                  key=lambda t: (t[0],
                                                                 t[1] or 0,
                                                                 t[2] or ""))]
    return {
        "resolved": resolved,
        "introduced": introduced,
        "unchanged": unchanged,
        "note": ("Findings are matched by rule, bar and channel, not counted. "
                 "Section J.3 forbids a revision being assessed as better "
                 "merely because it produces fewer warnings: a revision that "
                 "resolves two findings and introduces one is a different "
                 "composition, not a better score."),
    }
