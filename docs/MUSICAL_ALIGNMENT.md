# Musical alignment

HMP-5.6 WP C. How two arrangements that differ structurally are made
comparable, what evidence each mode rests on, and where alignment refuses to
answer.

---

## 1. The problem, in one pair

An original arrangement loops from its beginning. A restoration candidate adds
four introductory measures and loops from bar 5. Compared by elapsed time, the
two agree for four bars and then disagree about everything — not because the
music changed, but because it moved.

§C.2 states the requirement directly:

> The relocation of an introductory passage should not automatically cause
> every subsequent measure to be classified as musically rewritten.

```
Original      [ A1 ][ A2 ][ A1 ][ A3 ][ B1 ][ B2 ][ A4 ][ Transition ]
Restoration   [ Intro ][ A1 ][ A2 ][ A1 ][ A3 ][ B1 ][ B2 ][ A4 ]
```

---

## 2. The five modes

| Mode | What pairs bar *n* of A with | Use it when |
|---|---|---|
| **Absolute time** | bar *n* of B, with no search | the two are known to share a structure |
| **Musical position** | bar *n + k*, where *k* is found by matching bar content | the default; an introduction has been added or removed |
| **Loop-relative** | bar *n + (loop B − loop A)* | comparing equivalent positions inside the repeating section |
| **Section-relative** | the shift that most shared declared section names agree on | both candidates declare a form |
| **Manual** | whatever the user's anchor says | the evidence is not good enough, or the user knows better |

---

## 3. How musical position decides

For every shift from −8 to +8 bars, count the bars of A whose content matches
the bar of B it would pair with. A bar matches when **every pitched voice
carries the same notes, at the same offsets within the bar, for the same
durations**. Offsets are measured *within the bar*, which is the whole trick:
it is what lets bar 7 of one arrangement be compared with bar 11 of another.

±8 bars is two phrases at the length this repertoire is written in. A shift
larger than that is not an inserted introduction; it is a different piece of
music, and widening the window would only make a coincidence easier to find.

### The claim thresholds

A shift is **claimed** only when it explains at least **55%** of A's bars and
beats the runner-up by at least **20 percentage points**. Both figures are
reported either way, so a close decision can be seen rather than trusted.

On the real pair:

```
shift +4: 28 of 32 bars identical   (88%)
shift  0:  6 of 32 bars identical   (19%)
```

An 88% reading with a 69-point margin. Confidence is reported as **high** when
agreement is ≥ 80% with a margin ≥ 40 points, **medium** otherwise.

### When it refuses

Below either threshold the mode is reported as **INCONCLUSIVE**, no
correspondence is asserted, and the evidence says so in terms:

> THAT IS NOT ENOUGH. Agreement of 31% with a margin of 6% is below the
> thresholds this alignment claims at (55% and 20%), so no correspondence is
> asserted and manual anchors are the honest next step.

§C.3 requires exactly this: *never silently claim synchronization between
unrelated passages.*

---

## 4. The evidence an alignment reports

Every alignment carries, in the interface and in the JSON:

- the shift, in bars;
- how many of A's bars agree at it, over the total;
- how many agree at the runner-up shift;
- what "agree" means, stated;
- which bars are paired, and which exist on one side only;
- for manual mode, the anchor, and that **no search was performed**;
- for loop-relative, the two loop targets the shift came from;
- for section-relative, how many shared section names agreed, and which.

Section §C.3 lists the information available to an alignment — authored ticks,
canonical events, measure boundaries, phrase identities, section metadata,
motif occurrences, declared introductory structure, explicit anchors. Bar
content and measure boundaries do the work in musical mode; declared sections
do it in section-relative mode; loop targets in loop-relative. Motif
occurrences are available from HMP-5.5 and are reported beside the alignment
rather than folded into the shift decision, because a motif can legitimately
recur at an unrelated position and would weaken a decision it is not needed
for.

---

## 5. Bars with no counterpart

An unpaired bar is reported as **a passage present on one side**, not as a
passage rewritten. On the real pair:

| | |
|---|---|
| only in B | bars 1–4 — the introduction, before its loop target, so it is heard once |
| only in A | bars 29–32 — A's own tail, which B's 32 bars do not reach |

The finding states that the notes in those bars were **not compared against
anything, because there was nothing to compare them with**.

---

## 6. Different tempos and meters

§C.4. Two candidates at different tempos are compared by musical position:
bars and beats map, seconds do not. **Nothing is time-stretched and nothing is
pitch-shifted** — each candidate plays exactly as written, at its own tempo, and
the tempo difference is itself reported as a difference.

Where continuous synchronisation would require altering the music, it is not
attempted: the two are synchronised at the chosen musical entry point and the
subsequent divergence is explained rather than hidden. A changed meter is
reported with the note that a bar of A and a bar of B are then not the same
amount of music.

---

## 7. Limitations

1. **±8 bars.** A larger structural displacement is not searched for; manual
   anchors cover it.
2. **A bar matches exactly or not at all.** A bar where one note moved counts
   as disagreeing for the purpose of choosing the shift, which makes the shift
   decision conservative — it is chosen on identical bars only.
3. **One shift for the whole piece.** Two passages displaced by different
   amounts cannot both be aligned automatically; the mode will report what it
   can explain, and manual anchors are the route to the rest.
4. **Section-relative needs declared sections on both sides.** An absent
   specification is an absent statement, not a statement of absence.
5. **Alignment is not equivalence.** Two bars paired by this module are
   *comparable*, not *the same*: what differs between them is exactly what the
   difference report lists.
