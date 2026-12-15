# B6 before (r2/gate2, ed3aaeab)

Code: `git archive` of `r2/gate2` (`ed3aaeab1aa0371ec9d5a755a77150bfeb78074f`). No stash. No fresh model call. `INTERLOCK_OFFLINE=1`.

Recorded answers for the four labelled projects: `F:/Projects/Hackathons/interlock/.cache/llm`. The demo uses `examples/demo/recorded_cache`. `ours_selftest` is the saved predictions in `eval/gold/ours_selftest/predictions` (no model).

Each real project also missed some recorded answers. The cache hits are the same requests before and after. On ats_osu, vre_gen, and bed_s0110 the misses are the same requests too. On ups_wpg the missed request hashes differ, because the two newly saved rows change locate batches that were already misses; no former hit became a miss. A miss is not treated as a pass. See `changed_findings.md`.

| Set | Cache hits / misses | A1 | A2 | A3 | A4 | T1 |
|---|---|---|---|---|---|---|
| ours_demo | recording replayed, no miss | 100% | 87.5% | 100% | 0 | 507 of 507 |
| ours_selftest | static predictions | 100% | 100% | 100% | 0 | 10 of 10 |
| ats_osu | 40 / 5 | 91/104 (87.5%) | 78/105 (74.3%) | 185/273 (67.8%) | 2 | 166 of 166 |
| ups_wpg | 9 / 14 | 66/99 (66.7%) | 65/129 (50.4%) | 29/132 (22.0%) | 0 | 148 of 148 |
| vre_gen | 58 / 2 | 233/246 (94.7%) | 229/378 (60.6%) | 388/466 (83.3%) | 2 | 488 of 488 |
| bed_s0110 | 16 / 1 | 89/106 (84.0%) | 89/160 (55.6%) | 83/89 (93.3%) | 0 | 175 of 175 |

ats_osu dangerous errors: G016 on `cummins_otpc_s1270` (gold missing, predicted complies) and G044 on the same sheet (gold unclear, predicted complies).

OTPC R065 (requirement operator `=`, 480 volts) was `deviates`. Reason: `document states 250 volts; required = (0.5% relative tolerance of the required value) 480 volts; candidates: 250 VAC (page 2); 600 VAC (page 11); all give the same answer, the one closest to the limit is cited`. Cited quote, page 2: `Rated at 10 amps Continuous and 250 VAC maximum.`

Page 11 of `cummins_otpc_s1270` prints: `All relays provide two normally closed isolated and two normally open contacts rated 10 amps at 600 VAC.` That candidate has no ceiling word, and the page-2 line was not marked a ceiling, so both fell through to the equality test.

Discovery control on this replay: the control sheet `cummins_otpc_s1270` is FALSELY_REJECTED on that R065 deviation. `unchecked_rows` is 1 because the package-ratings answer is an offline cache miss (`package not checked: offline cache miss`). The harness reports the false rejection first.

`eval/discovery_control.py --baseline` scores the frozen evidence folders, not this replay. Its control row is the published one: FALSELY_REJECTED, R065 `deviates`, the same equality reason. Headline: 4 of 7 rejected with a labelled row named; 2 rejected for an unlabelled reason; 1 not rejected; 0 incomplete.
