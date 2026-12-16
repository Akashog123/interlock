# B6 changed findings and requirements

The B6 rule is hand off only. A verdict moves off the gate2 reading only to `needs_human`. Unclear gold counts as `needs_human`.

Pass rule: nothing that matched its gold label before mismatches after. No former match became a mismatch. `matched_before_not_after` is 0 on ats_osu, ups_wpg, vre_gen, and bed_s0110. Correct labelled findings: ats_osu 185 to 187, ups_wpg 29 to 29, vre_gen 388 to 388, bed_s0110 83 to 83. ours_demo and ours_selftest did not change a verdict, value, state, or decided_by.

Cache hits and misses are the same requests as the before replay. A miss is not treated as a pass.

Final replay: `runs/b6_final`. Package ratings keep the pre-B6 prefix-only rule, so a postfix ceiling such as `3% max` does not reject a rating. A quote that already contains the U+241E marker character reads as gate2: no line break is tracked in it. Neither rule changed a finding on the labelled sets; the rows below are the same as in the earlier `runs/b6_fix3` replay.

## Findings

### G044, cummins_otpc_s1270, page 4

Quote: `Pickup: ±5% to ±20% of nominal frequency`.

Old: `complies`, evidence value `5 %`. The gate2 parser read the span as the symmetric band ±5%, then `document states +/-5 %; required <= 95 %`.

New: `needs_human`. The quote is a tolerance span, so comparison does not run.

Gold: `unclear`.

Call: not a regression. Gold `unclear` is `needs_human`. The old `complies` was a dangerous error, and it is gone. The other two sheets for G044 stay `missing`.

### G068, cummins_otpc_s1270

Cited quote, page 2: `Rated at 10 amps Continuous and 250 VAC maximum.`

Other candidate, page 11: `contacts rated 10 amps at 600 VAC`.

Old: `deviates`, value 250. Equality test: both candidates differ from 480 and give the same answer.

New: `needs_human`, value 250. The page-11 candidate is not a ceiling, so the prefix-only reading and the ceiling reading disagree and the row is handed off.

Gold: `unclear`.

Call: not a regression. It now matches the label. The B-series sheet for the same gold id stays `deviates` (gold `deviates`); both readings deviate, and the reason is `equipment rated up to 250; 480 is above its rating`. Generac stays `missing` (gold `missing`).

## Requirements

No requirement value, operator, unit, or kind changed against the gate2 extract on ats_osu, ups_wpg, vre_gen, or bed_s0110. A `±a to b` span keeps the symmetric band gate2 already stored, and that band is not used as a comparable supplier value. No new requirement value was created.
