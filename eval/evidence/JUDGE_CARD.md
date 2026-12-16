# Judge card: first run against the final code

Each table compares two saved runs on one labelled set, graded by today's `eval/scorecard.py`. "First run" is
the set's first scored run; "Post-fix" is the final code. Regenerate any table from a clone:

```
uv run python eval/judge_card.py --gold eval/gold/<set> --first eval/evidence/<first> --after eval/evidence/<final> [--blind]
```

- `ups_wpg` is the blind set: labels committed before any Interlock run; both runs once each, round-1 code first,
  on one answer cache. The fairest measure of the change.
- `ats_osu`: the first run was blind (29 Nov); the final run is not, since the set had been seen.
- `vre_gen`: practice set, seen during development.

Dangerous errors in the post-fix columns include matching artefacts: one spec clause became several rows, and the
grader credited a row that truly complies to the label for the whole clause. Real errors: ups_wpg 2 then 1, ats_osu
0 then 0, vre_gen 2 then 0. Each row is listed in [README.md](README.md). Seconds add up each tool's time, so they
exceed the wall-clock times in that table. The vre_gen final folder replayed answers recorded the same day (USD 0.58),
so it shows USD 0.

Quote counts use today's re-check. Since 16 Dec it reads "±5%" as -5 to 5 and a printed VAC as V, so three counts are above those first published:
ups_wpg 149 and 186 became 158 and 195, ats_osu 138 became 139. It also reads "±a to b" as a span, which it refuses.
The quotes it still refuses are listed in [README.md](README.md).

## ups_wpg (blind)

| Measure | First run | Post-fix |
|---|---|---|
| Text units accounted | 146/146 | 146/146 |
| Requirement recall (strict) | 58.6% | 68.7% |
| Requirement precision (strict) | 57.4% | 52.3% |
| Verdict accuracy (default / strict) | 75.0% / 76.7% | 73.9% / 74.3% |
| Dangerous errors (cleared when not met or unclear) | 2 | 3 |
| Compliant rows cleared | 19/37 (51.4%) | 16/38 (42.1%) |
| Reviewer items | 193 | 248 |
| Quotes re-found | 158 of 164 quotes re-found | 195 of 200 quotes re-found |
| USD | 0.194 | 0.221 |
| Seconds | 195.8 | 211.1 |

First run strict recall by scope: equipment 51.2%; execution 100.0%

Post-fix strict recall by scope: equipment 63.1%; execution 100.0%

## ats_osu (blind)

| Measure | First run | Post-fix |
|---|---|---|
| Text units accounted | 109/109 | 109/109 |
| Requirement recall (strict) | 63.5% | 75.0% |
| Requirement precision (strict) | 81.5% | 74.3% |
| Verdict accuracy (default / strict) | 59.0% / 60.6% | 68.1% / 70.1% |
| Dangerous errors (cleared when not met or unclear) | 0 | 1 |
| Compliant rows cleared | 5/48 (10.4%) | 14/47 (29.8%) |
| Reviewer items | 241 | 305 |
| Quotes re-found | 139 of 140 quotes re-found | 166 of 166 quotes re-found |
| USD | 0.409 | 0.496 |
| Seconds | 279.8 | 343.8 |

First run strict recall by scope: equipment 66.3%; submittal 0.0%; execution 78.6%; admin 0.0%

Post-fix strict recall by scope: equipment 80.7%; submittal 0.0%; execution 78.6%; admin 0.0%

## vre_gen

| Measure | First run | Post-fix |
|---|---|---|
| Text units accounted | 277/277 | 277/277 |
| Requirement recall (strict) | 89.0% | 93.9% |
| Requirement precision (strict) | 80.5% | 61.1% |
| Verdict accuracy (default / strict) | 79.1% / 81.1% | 83.2% / 83.1% |
| Dangerous errors (cleared when not met or unclear) | 2 | 2 |
| Compliant rows cleared | 12/68 (17.6%) | 21/68 (30.9%) |
| Reviewer items | 593 | 763 |
| Quotes re-found | 339 of 339 quotes re-found | 491 of 491 quotes re-found |
| USD | 0.581 | 0.000 |
| Seconds | 356.1 | 44.4 |

First run strict recall by scope: equipment 87.2%; execution 95.1%; admin 83.3%

Post-fix strict recall by scope: equipment 93.9%; execution 95.1%; admin 83.3%

