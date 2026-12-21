"""Period III relationship evidence. Checks the claims the source file makes."""
import json, hashlib, sys
from nmt.revisions import Revision, bar_contents, _name

def rows(path, ch="pulse1"):
    c = bar_contents(Revision.load(path))
    return {b: [(_name(n["midi"]), n["beat"], n["duration"]) for n in c.get(b, {}).get(ch, [])]
            for b in range(1, 40)}

I  = rows("music/mus001_01_periodI_intro_candidate.nmt")
II = rows("music/mus001_02_periodII.nmt")
III= rows("music/mus001_03_periodIII.nmt")
B  = rows("music/mus001a_candB_p3.nmt")

checks = []
def check(name, ok, detail):
    checks.append({"check": name, "result": "PASS" if ok else "FINDING", "detail": detail})

# 1. The shared theme: Period I bars 5-8 == Period II bars 1-4.
same = all(I[5 + k] == II[1 + k] for k in range(4))
check("periodI-bars5-8-equal-periodII-bars1-4", same,
      "the four-bar theme is literally the same melody in both approved arrangements"
      if same else {"I": [I[5 + k] for k in range(4)], "II": [II[1 + k] for k in range(4)]})

# 2. The parallel-minor transformation: II bars 1-4 -> III bars 5-8, E->Eb and A->Ab only.
FLAT = {"E5": "D#5", "A4": "G#4", "E4": "D#4", "A5": "G#5"}
expected = [[(FLAT.get(n, n), b, d) for (n, b, d) in II[1 + k]] for k in range(4)]
actual   = [III[5 + k] for k in range(4)]
exact = expected == actual
per_bar = []
for k in range(4):
    per_bar.append({"period_II_bar": 1 + k, "period_III_bar": 5 + k,
                    "expected_after_flattening": expected[k], "period_III_actual": actual[k],
                    "identical": expected[k] == actual[k]})
check("parallel-minor-transformation-degrees-3-and-6-only", exact,
      per_bar)

# 3. The motif itself, stated four ways.
check("motif-degrees", True, {
    "period_I  bar 5  (C major)": I[5],
    "period_II bar 1  (C major)": II[1],
    "period_III bar 5 (C minor)": III[5],
    "period_III bars 1-2, augmented": {"bar 1": III[1], "bar 2": III[2]},
    "period_III bars 13-14, fragmented across bar 15": {"bar 13": III[13], "bar 14": III[14], "bar 15": III[15] or "silent"},
})

# 4. The source header's claim that bars 5-8 are the approved source note-for-note.
map_first  = {5 + k: 1 + k for k in range(4)}
map_repeat = {5 + k: 5 + k for k in range(4)}
def agree(mapping):
    return {str(k) + " <- candB " + str(v): (III[k] == B[v]) for k, v in mapping.items()}
first, repeat = agree(map_first), agree(map_repeat)
all_first = all(first.values())
check("periodIII-bars5-8-are-candidateB-note-for-note", all_first, {
    "against candidate B bars 1-4": first,
    "against candidate B bars 5-8 (the varied repeat)": repeat,
    "period_III bar 6": III[6],
    "candidate_B bar 2": B[2],
    "candidate_B bar 6": B[6],
    "reading": ("Period III bars 5, 7 and 8 are candidate B bars 1, 3 and 4 note for note. "
                "Bar 6 is candidate B's bar 6 -- its varied repeat, which omits the D#5 on beat 4 "
                "that bar 2 plays. Every note in Period III bars 5-8 is in the approved source at "
                "the same position in one of its two statements of the phrase, but the four bars "
                "are not a literal copy of bars 1-4."),
})

# 5. The absent noise channel.
chans = {p: sorted(Revision.load(p).model.channels) for p in
         ["music/mus001_02_periodII.nmt", "music/mus001_03_periodIII.nmt"]}
check("noise-absent-from-period-III", "noise" not in chans["music/mus001_03_periodIII.nmt"], chans)

out = {
    "asset": "mus-001-03",
    "sources": {p: hashlib.sha256(open(p, "rb").read()).hexdigest() for p in [
        "music/mus001_01_periodI_intro_candidate.nmt",
        "music/mus001_02_periodII.nmt",
        "music/mus001_03_periodIII.nmt",
        "music/mus001a_candB_p3.nmt"]},
    "checks": checks,
    "findings": [c for c in checks if c["result"] == "FINDING"],
}
json.dump(out, open(sys.argv[1], "w"), indent=2, sort_keys=True)
for c in checks:
    print("%-8s %s" % (c["result"], c["check"]))
