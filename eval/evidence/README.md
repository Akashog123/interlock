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
| `vre_gen_live` | Practice set, live 28 Nov, fresh model answers | `vre_gen` | | USD 0.58, 245 s | recall 93.5%, precision 80.5%, verdicts 79.1%, 0 dangerous errors, 339 of 339; over-confident (hand-offs stated 0.30) |
| `vre_gen_after_fixes` | The same answers with the current code | `vre_gen` | | replay | as above; confidence calibrated |
| `bed_s0110` | Second practice set, model answers from 27 Nov, current code and labels | `bed_s0110` | `--blind` | USD 0.12, 120 s | recall 78.3%, precision 64.8%, verdicts 89.2%, 0 dangerous errors, 142 of 142 |
| `ebmud_live` | EBMUD RFQ 2406 pp. 85-103 and a public 1,500 kVA data sheet, run through New project, 27 Nov | none | | USD 0.258, 237 s | 401 of 401 text units, 312 requirements, 359 of 363 quotes; fault duty INDETERMINATE |
| `ebmud_after_fixes` | The same recorded answers after the two fixes that run found | none | | replay | 369 of 369 quotes; fault duty 34.9 kA against 65 kA, PASS |

Add `--strict` to see the stricter matcher (same page, no prediction credited twice) beside the default one; the
default numbers above are the ones published, as scored. The EBMUD runs have no labels; their figures are in each
folder's `summary.json` and `reverify.json`.
