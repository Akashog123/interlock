# Evidence: saved real-document runs

The real-document scores in the main README come from these saved runs. They are copied here so anyone can re-grade
them from a clone, without a model key and without trusting our numbers. Each folder holds the step outputs
Interlock wrote for that run (extraction, supplier findings, interface screens, the independent quote re-check,
the run summary). Machine paths were rewritten to repository-relative paths; nothing else was edited.

Fetch the public PDFs once (`python scripts/fetch_data.py`; every file is checked against its recorded SHA-256),
then grade a folder against its labels:

```
uv run python eval/scorecard.py --gold eval/gold/<set> --pred eval/evidence/<folder> [--blind] [--strict]
```

| Folder | What it is | Labels | Flag | Model cost, time | Reproduces |
|---|---|---|---|---|---|
| `ats_osu_blind` | Blind set, first and only scored exposure, 29 Nov, fresh model answers | `ats_osu` | `--blind` | USD 0.41, 146 s | recall 79.8%, precision 81.5%, verdicts 59.0%, 0 dangerous errors, 138 of 140 quotes |
| `ats_osu_after_fixes` | The same recorded answers after five general fixes found by the blind set | `ats_osu` | `--blind` | replay, no new model calls | verdicts 62.7%, 0 dangerous errors, 142 of 142 quotes |
| `ats_osu_final` | Fresh model answers with the final code, 7 Dec. Not blind: the set was first seen on 29 Nov | `ats_osu` | `--blind` | USD 0.50, 187 s | recall 87.5% (strict 75.0%), precision 74.3%, verdicts 68.1%, 1 dangerous error (see below), 166 of 166 quotes |
| `vre_gen_live` | Practice set, live 28 Nov, fresh model answers | `vre_gen` | | USD 0.58, 245 s | recall 93.5%, precision 80.5%, verdicts 79.1%, 2 dangerous errors under today's scorer (0 as published, see below), 339 of 339; over-confident (hand-offs stated 0.30) |
| `vre_gen_after_fixes` | The same answers with later code | `vre_gen` | | replay | as above; confidence calibrated |
| `vre_gen_final` | Final code, 7 Dec; extraction answers fresh from the new extraction prompt | `vre_gen` | | USD 0.58, 163 s (answers recorded in a 7 Dec run; this folder replayed them) | recall 95.5% (strict 93.9%), precision 61.1%, verdicts 83.2%, 2 dangerous errors (see below), 491 of 491 quotes |
| `bed_s0110` | Second practice set, model answers from 27 Nov | `bed_s0110` | `--blind` | USD 0.12, 120 s | recall 81.1% under today's scorer (78.3% as published, see below), precision 67.2%, verdicts 89.5%, 0 dangerous errors, 142 of 142 |
| `bed_s0110_final` | Final code, 7 Dec; extraction answers fresh from the new extraction prompt | `bed_s0110` | `--blind` | USD 0.07, 65 s (answers recorded in a 7 Dec run; this folder replayed them) | recall 84.0% (strict 84.0%), precision 55.6%, verdicts 93.3%, 0 dangerous errors, 181 of 181 quotes |
| `ebmud_live` | EBMUD RFQ 2406 pp. 85-103 and a public 1,500 kVA data sheet, run through New project, 27 Nov | none | | USD 0.258, 237 s | 401 of 401 text units, 312 requirements, 359 of 363 quotes; fault duty INDETERMINATE |
| `ebmud_after_fixes` | The same recorded answers after the two fixes that run found | none | | replay | 369 of 369 quotes; fault duty 34.9 kA against 65 kA, PASS |
| `ebmud_final` | Final code, 7 Dec, fresh model answers | none | | USD 0.33, 272 s | 401 of 401 text units, 440 requirements, 508 of 508 quotes; fault duty 34.9 kA against 65 kA, PASS |

Add `--strict` to see the stricter matcher (same page, no prediction credited twice) beside the default one; the
default numbers above are the ones published, as scored. The EBMUD runs have no labels; their figures are in each
folder's `summary.json` and `reverify.json`.

**Final runs.** The `_final` folders are the code as submitted. Each requirement list is now split one row per listed
item and keeps numbers written as words numeric, so recall rises and precision against the labels falls: the labels
keep many lists as one row. Reviewer items rise with the row count (ATS 237 to 305, vre 593 to 763, bed 139 to 177).
Calibration (T2): the hand-off band, stated at 0.15, is right more often than stated (ATS 53%, vre 26%): under-confident,
the safe direction.

**Dangerous errors in the final runs** (label missing or unclear, Interlock complies). All three are the same
matching artefact. One clause in the spec became several rows, and the matcher credited a row that truly complies to
a label for the whole clause. The property the label calls missing is a separate row that Interlock does not clear:

| Set | Label | Row credited (complies, correctly) | The missing property, as Interlock reported it |
|---|---|---|---|
| ats_osu | G016 contactor type (Cummins OTPC) | "electrically operated" | "mechanically held contactor type": needs a person |
| vre_gen | G047 direct-connected engine (Atlas Copco) | "Diesel engine" | "direct-connected": missing |
| vre_gen | G128 brushless, 4-pole, drip-proof (Atlas Copco) | "Class H" insulation | "drip-proof revolving field type": missing |

**Scorer changes since the earlier numbers were published.** A dangerous error now also counts a label of unclear or
deviates (not only missing) that Interlock marked complies, which turns `vre_gen_live` from 0 into 2. A bare `in` in
a label now means inches, which moves `bed_s0110` recall from 78.3% to 81.1%. Both are grader changes, not model
changes; the folders themselves are unchanged.
