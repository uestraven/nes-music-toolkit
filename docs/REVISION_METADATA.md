# Revision metadata

HMP-5.6 WP G. Two documents, kept apart on purpose: what the **composer** says
they changed, and what the **Executive** decided about it.

---

## 1. The rule that shapes both

> A composer-authored explanation is evidence of intention. It is not proof
> that the intended musical change was successfully implemented. — §G.1

So a note is never merged into the detected differences, never used to suppress
one, and never treated as a finding. It is shown beside them, and where the two
disagree the disagreement is reported.

Neither document is a musical source. Both are optional: **a revision with no
metadata at all is compared exactly as one with it.**

---

## 2. `.nmtreview.json` — composer revision notes

Written by the Music Composition Agent, placed beside the composition it
describes (`music/x.nmt` → `music/x.nmtreview.json`), and imported through NMT
Studio like any other file.

```json
{
  "schema_version": 1,
  "group_id": "MUS-001-01",
  "title": "The Watermill Village — Period I",
  "revision_id": "restoration-c",
  "parent_revision": "restoration-a",
  "status": "candidate",
  "asset_id": "mus-001-01-intro-fixed",
  "source_sha256": "2e51329a…",
  "changes": [
    {
      "bar": 3,
      "channel": "triangle",
      "description": "Lower the second bass note to F2.",
      "intent": "Strengthen the harmonic foundation."
    }
  ]
}
```

### Fields

| Field | Required | Meaning |
|---|---|---|
| `schema_version` | **yes** | integer, currently `1` |
| `revision_id` | **yes** | how a note is matched to a candidate |
| `group_id`, `title`, `parent_revision` | no | which comparison group, and what this was derived from |
| `asset_id` | no | checked against the composition's `#ASSET_ID`; a mismatch is reported, not ignored |
| `source_sha256` | no | the digest of the exact source these notes describe — what makes staleness *checkable* |
| `status` | no | `draft`, `candidate`, `proposed`, `approved`, `superseded`, `withdrawn`; defaults to `candidate` |
| `changes[]` | no | `{bar, channel?, description, intent?}` |

`approved` is the Executive's word. **Nothing in this toolkit sets it on their
behalf.**

Every `change` needs a **bar**: a note with no position cannot be shown beside
the music it is about. `channel` is optional — omit it for a change that is not
about one voice — and must be one of `pulse1`, `pulse2`, `triangle`, `noise`.

### Freshness

Three states, reported with every comparison:

| State | When | What it means |
|---|---|---|
| `current` | the recorded digest matches the source | the notes describe this exact version |
| `outdated` | it does not | the music has moved on; a described change may no longer be present |
| `unverifiable` | no digest was recorded | add `source_sha256` to make it checkable |

Notes naming **another work** are reported loudly: *"THESE NOTES NAME ANOTHER
WORK: they declare asset X and this composition declares Y."* Notes applied to
the wrong candidate explain changes that are not there.

### Reconciliation

Each comparison lines the notes up against the detected differences and
produces three buckets. The names are chosen carefully:

| Bucket | Meaning |
|---|---|
| **corroborated** | the composer described a change where the comparison found one. The note *explains* the finding; it does not replace it |
| **undetected** | described, not found. **Either** the change was not implemented, **or** it is of a kind this comparison does not detect. Neither is asserted |
| **unexplained** | found, not described. Often innocent — one edit inside a reused pattern is heard in several bars and a composer will reasonably describe it once |

Nothing is suppressed in either direction. Control RC-22 holds this: a fixture
describes one change that exists and one that does not, and the control
requires the first corroborated, the second reported as undetected, and the
undescribed occurrence still reported.

### Import

Validated **before** it is written, so a malformed note file never lands beside
a composition claiming to explain it. Refusals name the field:

```
rc23_malformed.nmtreview.json: status: 'excellent' is not one of the
permitted values. Use one of: draft, candidate, proposed, approved,
superseded, withdrawn. An approval is the Executive's word, and nothing in
this toolkit sets it on their behalf.
```

An **outdated** note file is accepted and marked, not refused: the notes are
not wrong, they are about an earlier version.

---

## 3. The Executive review record

The other direction. Recorded in the Compare tab and exported as JSON or as
text for return to the Music Composition Agent.

| Recorded | |
|---|---|
| decision | `prefer_a`, `prefer_b`, `no_preference`, `needs_another_pass`, `accept`, `reject`, `undecided` |
| preferred revision | which source, by path and asset id |
| preferred passages | bar, side, and what was heard |
| observations | free text, at a bar or in general |
| requested refinements | what the composer is being asked for |
| undecided findings | explicitly available, because a review that forces a verdict collects bad ones |

It also carries the alignment the review was made against and how many audible
differences existed at the time, so a record read later can be placed.

**It carries no consequence.** Nothing in this toolkit reads a review record
back and acts on it. §G.2 and §9 forbid the application combining selected
passages or generating a consolidated composition, and it does neither:
realising a musical decision is the composer's work.

The record is also explicit that it is **not an objective quality score** (§H.3).

---

## 4. Where the code is

| | |
|---|---|
| `nmt/review.py` | the schema, validation, freshness, reconciliation, the record |
| `nmt/studio.py` → `_revision_notes()` | notes attached to each comparison |
| `nmt/studio.py` → `_review_row()` | what an imported note file reports |
| the Compare tab | the notes panel and the review-record panel |

---

## 5. Limitations

1. **A note cannot prove an implementation.** The reconciliation says where
   the two agree and where they do not; which one is wrong is a person's call.
2. **Reconciliation matches by bar and channel.** A described change whose bar
   is a bar out will read as undetected.
3. **`source_sha256` is optional**, and without it staleness is
   `unverifiable` rather than known.
4. **The record is a document, not a workflow.** There is no state machine, no
   approval gate and no automatic consolidation.
