# Handoff archive

## `HMP4-External-Qualification.zip`

| | |
|---|---|
| SHA-256 | `c8cebf18becdc812047fd7c8011b68f57bcafe5925e6ead9819f196e73544703` |
| Size | 30,740 bytes |
| Contents | 18 files: `README.md`, `MANIFEST.json`, `CHECKSUMS.md`, 6 interchange files, 6 compositions, 3 instrument definitions, `tools/verify_returned.sh`, plus an empty `return/` |
| Built by | `make handoff` (`tools/make_external_package.py`, then `zip`) |
| Source revision | the commit that adds this file |

**What it is for.** The FamiStudio application has never been executed here —
the Linux build needs GLIBC 2.33/2.34 against a host at 2.26 and the .NET 8
runtime is absent, with installation requiring root
(`docs/evidence/hmp4/WP_A_BLOCKED.json`). This archive is what closes that gap.
Its `README.md` is a thirty-minute checklist requiring **no source reading and
no hexadecimal comparison**.

**Verifying it.** After extracting, from the package root:

```sh
grep -E '^[0-9a-f]{64}  ' CHECKSUMS.md | sha256sum -c -
```

All 18 entries verify, including `README.md` and `MANIFEST.json` themselves —
checked from an extraction of this archive, not from the directory it was built
from.

**The two steps that were added at Headquarters' direction**, and why each
matters:

- **Step 4, an unmodified export, before any editing.** Opening a file and
  exporting it untouched isolates what the application does on its own. Without
  that baseline an edited export cannot be attributed: a difference could come
  from the edit or from the application, with no way to tell which.
- **Step 7, a short FamiStudio-authored composition, now required.** Every file
  in `interchange/` was written by this toolkit, so round-tripping one proves
  only that the toolkit can read its own output back. Until one genuinely
  FamiStudio-authored piece comes back, the reverse authoring direction is
  recorded as **UNQUALIFIED** in `docs/FAMISTUDIO_COMPATIBILITY.md` §4b — not
  assumed to work.

**Rebuilding it.** `make handoff` regenerates the package and the archive. The
zip is **not byte-reproducible** — it records file modification times — so a
rebuild will have a different SHA-256 while the 18 member files keep the
hashes in `CHECKSUMS.md`. The hash above identifies the archive supplied to the
Executive; verify members, not the container.
