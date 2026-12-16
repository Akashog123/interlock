# Evidence: saved real-document runs

The real-document scores in the main README come from these saved runs. They are copied here so anyone can re-grade
them from a clone, without a model key and without trusting our numbers. Each folder holds the step outputs
Interlock wrote for that run (extraction, supplier findings, interface screens, the independent quote re-check,
the run summary). Machine paths were rewritten to repository-relative paths; nothing else was edited.

Fetch the public PDFs once (`python scripts/fetch_data.py`; every file is checked against its recorded SHA-256),
then grade a folder against its labels. Until the PDFs are fetched, the quote row (T1) reads "0 of N" and fails,
because the grader re-finds every quote on its page and has no page to read:

```
uv run python eval/scorecard.py --gold eval/gold/<set> --pred eval/evidence/<folder> [--blind] [--strict]
```

| Folder | What it is | Labels | Flag | Model cost, time | Reproduces |
|---|---|---|---|---|---|
| `ats_osu_blind` | Blind set, first and only scored exposure, 29 Nov, fresh model answers | `ats_osu` | `--blind` | USD 0.41, 146 s | recall 79.8%, precision 81.5%, verdicts 59.0%, 0 dangerous errors, 139 of 140 quotes today (138 as scored, see below) |
| `ats_osu_after_fixes` | The same recorded answers after five general fixes found by the blind set | `ats_osu` | `--blind` | replay, no new model calls | verdicts 62.7%, 0 dangerous errors, 142 of 142 quotes |
| `ats_osu_final` | Fresh model answers with the final code, 7 Dec. Not blind: the set was first seen on 29 Nov | `ats_osu` | `--blind` | USD 0.50, 187 s | recall 87.5% (strict 75.0%), precision 74.3%, verdicts 68.1%, 1 dangerous error (see below), 166 of 166 quotes |
| `vre_gen_live` | Practice set, live 28 Nov, fresh model answers | `vre_gen` | | USD 0.58, 245 s | recall 93.5%, precision 80.5%, verdicts 79.1%, 2 dangerous errors under today's scorer (0 as published, see below), 339 of 339; over-confident (hand-offs stated 0.30) |
| `vre_gen_after_fixes` | The same answers with later code | `vre_gen` | | replay | as above; confidence calibrated |
| `vre_gen_final` | Final code, 7 Dec; extraction answers fresh from the new extraction prompt | `vre_gen` | | USD 0.58, 163 s (answers recorded in a 7 Dec run; this folder replayed them) | recall 95.5% (strict 93.9%), precision 61.1%, verdicts 83.2%, 2 dangerous errors (see below), 491 of 491 quotes |
| `vre_gen_review_fixes` | Review fixes, 8 Dec (`fix/review-batch-a`); extraction answers replayed, supplier findings fresh where the prompt changed | `vre_gen` | `--blind` | USD 0.21, 163 s | recall 94.7% (strict 93.1%), precision 60.6%, verdicts 83.3%, 2 dangerous errors (the same two, see below), 490 of 490 quotes |
| `bed_s0110` | Second practice set, model answers from 27 Nov | `bed_s0110` | `--blind` | USD 0.12, 120 s | recall 81.1% under today's scorer (78.3% as published, see below), precision 67.2%, verdicts 89.5%, 0 dangerous errors, 142 of 142 |
| `bed_s0110_final` | Final code, 7 Dec; extraction answers fresh from the new extraction prompt | `bed_s0110` | `--blind` | USD 0.07, 65 s (answers recorded in a 7 Dec run; this folder replayed them) | recall 84.0% (strict 84.0%), precision 55.6%, verdicts 93.3%, 0 dangerous errors, 181 of 181 quotes |
| `ebmud_live` | EBMUD RFQ 2406 pp. 85-103 and a public 1,500 kVA data sheet, run through New project, 27 Nov | none | | USD 0.258, 237 s | 401 of 401 text units, 312 requirements, 359 of 363 quotes; fault duty INDETERMINATE |
| `ebmud_after_fixes` | The same recorded answers after the two fixes that run found | none | | replay | 369 of 369 quotes; fault duty 34.9 kA against 65 kA, PASS |
| `ebmud_final` | Final code, 7 Dec, fresh model answers | none | | USD 0.33, 272 s | 401 of 401 text units, 440 requirements, 508 of 508 quotes; fault duty 34.9 kA against 65 kA, PASS |
| `ups_wpg_blind_round1` | Blind set, first exposure, 7 Dec: the code as submitted in Round 1 (`round1-submitted`, bccb9d1), fresh model answers | `ups_wpg` | `--blind` | USD 0.19, 136 s | recall 62.6% (strict 58.6%), precision 57.4%, verdicts 75.0%, 2 dangerous errors, 158 of 164 quotes today (149 as scored, see below) |
| `ups_wpg_blind_final` | The same blind set, run straight after on the same answer cache with the final code | `ups_wpg` | `--blind` | USD 0.22, 146 s | recall 69.7% (strict 68.7%), precision 52.3%, verdicts 73.9%, 3 dangerous errors (1 real, see below), 195 of 200 quotes today (186 as scored, see below) |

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

**Review fixes (8 Dec).** A strict comparison ("less than 70 degrees F") is no longer read as "=": it goes to a person. The labels keep both "Low engine water temperature (less than 70 degrees F)" alarm rows (G176, G198) as an "= 70" setpoint, so those two no longer match and recall falls from 95.5% to 94.7%, just under the 95% target. Everything else in the extraction is the same as `vre_gen_final`. The blind `ups_wpg` folders are left as run on 7 Dec: the same change turns 4 of their requirement rows from "=" into a hand-off, which those dated runs do not show.

**Scorer changes since the earlier numbers were published.** A dangerous error now also counts a label of unclear or
deviates (not only missing) that Interlock marked complies, which turns `vre_gen_live` from 0 into 2. A bare `in` in
a label now means inches, which moves `bed_s0110` recall from 78.3% to 81.1%. Both are grader changes, not model
changes; the folders themselves are unchanged.

**Blind set `ups_wpg`.** The labels were committed before Interlock first ran on these documents (see
`eval/gold/ups_wpg/set.json` for who drafted and checked them). Both runs happened once each, round 1 first, and
no code was changed after seeing them.

| | Round 1 | Final code |
|---|---|---|
| Recall (strict) | 62.6% (58.6%) | 69.7% (68.7%) |
| Precision | 57.4% | 52.3% |
| Verdict accuracy | 75.0% | 73.9% |
| Dangerous errors as scored (real) | 2 (2) | 3 (1) |
| Quotes re-found by the independent check, as scored (today) | 149 of 164 (158) | 186 of 200 (195) |
| Reviewer items | 193 | 248 |

Dangerous errors:
- **G065, noise at most 54 dBA, Liebert NX: a real error in both runs.** The extracted quote begins at "exceed 54 dBA"
  and leaves out "shall not", so the code compared with "=" instead of "at most", and cleared "Less than 54 dBA
  typical", which the label calls unclear because it is a typical figure. Not fixed: this run is blind.
- **G027, "three-phase, 3-wire plus ground", both data sheets.** Round 1 cleared the APM2 sheet ("3-phase 3-wire +
  N + PE"), a real error. The final code splits the clause: its phases row complies on both sheets (correctly), and
  its wires row goes to a person on both. The two final-code errors are the matching artefact described above:
  the phases row was credited to the label for the whole clause.

The three findings behind these errors are also the three wrong answers in the final run's 0.9 to 1 confidence band
(12 of 15 right), which is why calibration reads over-confident there.

Quotes the independent check did not confirm as scored (15 in round 1, 14 final) fail the same way in both runs. Each
quote is found on its page; the value inside it is what the check refused. The spec prints tolerances such as "±5%",
saved as -5 to 5, and the check as scored read only the 5 (11 in round 1, 10 final). Four supplier values
("120/208VAC" with no space, "Less than 4%") failed its stricter value parse.

Since 16 Dec the re-check shares one reader of printed numbers with the boundary check. It reads "±5%" as -5 to 5,
"±a to b" as a span and a printed VAC as V. Today it refuses 6 of 164 (round 1) and 5 of 200 (final): the same four
supplier values, and the spec's "±0.5 to 5.0 Hz" saved as -0.5 to 0.5 Hz (twice in round 1), which it should refuse.
On `ats_osu_blind` it refuses 1 of 140: the Generac finding saved with the value "Up to 600".
