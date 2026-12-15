# B6 after

Same recorded answers and the same offline setting as `before.md`. The B6 rule is hand off only. A screening verdict moves off the gate2 reading only to `needs_human`. A gate2 `needs_human` stays `needs_human`. Prefix ceilings still follow the gate2 path. Prompts, response models, gold labels, and `_compare` were not edited.

Found on a practice set (ats_osu), fixed as a general parsing rule, re-scored on all six labelled sets; not evidence of unseen accuracy. There is no slide deck in this checkout. A shorter form of this is in the README.

Replay: `runs/b6_final`, on the final code. Per-gold rows are the JSON files in this folder. `matched_before_not_after` is 0 on all four labelled projects. No requirement value, operator, or unit differs from the gate2 extract.

Two rules in the final code. Package ratings (`rating_value`) keep the pre-B6 prefix-only rule: only a ceiling word before the value rejects a rating, and a postfix such as `3% max` does not. A quote that already contains the U+241E marker character reads as gate2: no line break is tracked in it, so the marker is not taken for a break. Neither rule changed a row: every finding, verdict, value, and per-gold row in `runs/b6_final` equals the earlier `runs/b6_fix3` replay, and the scorecard headlines below are the same.

| Set | A1 | A2 | A3 | A4 | T1 |
|---|---|---|---|---|---|
| ours_demo | 100% | 87.5% | 100% | 0 | 507 of 507 |
| ours_selftest | 100% | 100% | 100% | 0 | 10 of 10 |
| ats_osu | 91/104 (87.5%) | 78/105 (74.3%) | 187/273 (68.5%) | 1 | 166 of 166 |
| ups_wpg | 66/99 (66.7%) | 65/129 (50.4%) | 29/132 (22.0%) | 0 | 148 of 148 |
| vre_gen | 233/246 (94.7%) | 229/378 (60.6%) | 388/466 (83.3%) | 2 | 488 of 488 |
| bed_s0110 | 89/106 (84.0%) | 89/160 (55.6%) | 83/89 (93.3%) | 0 | 175 of 175 |

Cache hits and misses match the before replay: ats_osu 40/5, ups_wpg 9/14, vre_gen 58/2, bed_s0110 16/1. No former hit became a miss.

ours_demo, ours_selftest, vre_gen, and bed_s0110 are unchanged on A1, A2, A3, A4, and T1. ats_osu A3 is 185/273 to 187/273. The two new matches are G044 and G068 on `cummins_otpc_s1270`, both `needs_human` against an unclear label. A4 drops from 2 to 1 because G044 is no longer a complies against that label. G016 is unchanged. T1 stays 166 of 166. ups_wpg matches the before row on every headline; the span is not saved as a new 0.5–5 Hz requirement.

## Hand off only

Compared with gate2, a postfix ceiling changes a verdict only by handing the row to a person. That happens when the prefix-only reading and the ceiling reading disagree, when the cited value carries both a prefix and a postfix, or when a frequency set would comply while a postfix is also cited. When those two readings already agree, the verdict stands. A ceiling above the required value still deviates. A limit the plain reading already meets still complies. `479 V max` against `= 480 V` hands off: the 0.5% equality band would comply, and the ceiling would not.

A tolerance span (`±a to b`, including a rejected or signed form) is flagged and is not a comparable value. The quote hands off before comparison. A plain `±x`, and `±1% to IEC 60076-1` or `±5% per ANSI C84.1`, stay on the gate2 path. The round-2 rescan that split a rejected span into two comparable numbers is gone.

## What R065 becomes

On `cummins_otpc_s1270` the candidates are page 2, `Rated at 10 amps Continuous and 250 VAC maximum.`, and page 11, `All relays provide two normally closed isolated and two normally open contacts rated 10 amps at 600 VAC.` Only the page-2 line is a ceiling. The two readings disagree, so R065 is `needs_human`. Gold G068 on this sheet is `unclear`.

On `cummins_nas6613_bseries_bypass` the only candidate is page 5, `Rated at 10 A continuous and 250 Vac maximum.` Both readings deviate, so the verdict stays `deviates`: `equipment rated up to 250; 480 is above its rating`. Gold G068 on this sheet is `deviates`. Generac stays `missing`.

## Discovery control, this replay

Reject-sheet headline: 4 of 7 rejected with a labelled row named; 0 rejected for an unlabelled reason; 0 not rejected; 3 incomplete. Fresh model calls: 0. Cache hits 123, failed calls 22, the same misses as the before replay.

Control (`cummins_otpc_s1270`): INCOMPLETE, not FALSELY_REJECTED. R065 is no longer a deciding deviation. The B-series sheet is still HIT on R065, `equipment rated up to 250; 480 is above its rating`.

`eval/discovery_control.py --baseline` is unchanged. It scores the frozen evidence: control FALSELY_REJECTED on R065, headline 4 of 7 rejected with a labelled row named; 2 rejected for an unlabelled reason; 1 not rejected; 0 incomplete.

## Demo

`INTERLOCK_OFFLINE=1 uv run python scripts/replay_demo.py` exited 0. `runs/demo_replay` matches `ui/fixtures/demo_run` on every verdict, value, state, and decided_by in the 18 shared JSON files. The fixture also has `open_items.json` and `owners.json`. Scorecard B2 seconds differ because they are this run's timings.
