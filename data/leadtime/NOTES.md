# Lead-time table: source notes (L1, 15 Dec 2026)

`table.csv` follows K1_CONTRACTS.md section 2.1 as patched by the rev 3.2 delta (R1-R4). Every quote
and band quote was cut from the page text that `interlock.docs.load` returns, with whitespace
collapsed. Every row passes `check_table.py`, which also runs the real `inputs.number_cite` on each
row against the resolved, hashed PDF path (contract 2.2 step 2). The PDFs stay local
(`.gitignore`: `data/leadtime/*.pdf`). The table has 18 rows: 13 transformer, 3 switchgear and
2 switchboard. B1 added the U-46 Graybar row (`sg-u46-graybar`) in the same change that widens
`inputs.SPAN` to tie a hyphenated "18-week" to weeks (contract R2); `check_table.py` passes 18/18
(15 Dec 2026).

Run the checker from the repo root: `uv run python data/leadtime/check_table.py [--today YYYY-MM-DD]`.
It must run from the repo root: `number_cite` resolves the PDF through `paths.resolve_doc`, which
accepts only paths under `INTERLOCK_DATA` (default `data`) or another allowed folder.

## Rev 3.2 changes (15 Dec 2026)

- **New columns** `band_quote,band_page`, appended after `sha256` (contract R2 header). `na,na` when
  unused. A band quote is a second quote from the same PDF that supports a band the lead-time quote
  does not print; the checker re-finds it on `band_page`.
- **Family `switchboard`** (R3). `sg-u46-memo` is relabelled `switchboard`: the memo says
  "switchgear", but its p7 band quote shows a UL 891 208Y/120V board. Switchgear and switchboard
  rows both carry `kva` `na,na` and construction `na`.
- **Low voltage `kv 0..1` now needs printed evidence about the item** (R2) in `quote` or
  `band_quote`: "low voltage", a printed system voltage of 1,000 V or less, or "UL 891".
  - 9 Schneider transformer rows: `band_quote` "Low Voltage Transformers", `band_page` 3.
  - `sg-u46-memo`: `band_quote` "System Voltage - 208Y/120V 3Ph 4W 60Hz", `band_page` 7.
- **Dropped, R2 (no low-voltage evidence about the item):**
  - `sg-se-swbd` (Schneider p4 Switchboards, 18 to 34 weeks) and `sg-se-lvdo` (p4 LVDO, 45 to 50
    weeks). p4 prints no voltage. "Low Voltage" appears only on p3 (the transformer heading) and
    p6 (an ATS column), which describe other products. Not kept as `0..inf` either: an 18 to 34
    week switchboard row would then answer for 15 kV gear.
  - `sg-giga-std-swbd` (Giga p5, "standard switchboards near 52 weeks"). The only qualifying words,
    "UL891 Low Voltage Switchboards", are in the p13 site menu, which is navigation text, not a
    description of the item. The checker cannot tell navigation from content (shown by test), so
    this exclusion is a human decision.
- **Dropped, R4 (f) (the quote sets a condition the table has no driver for):**
  `tr-se-resin-special` ("Resin Special Enclosure (304SS, 316SS, Type 4X)", 9 weeks),
  `tr-se-ex-special` ("DOE2016 - EX Units (SS/S6/Special Enclosures)", 9 weeks) and
  `tr-se-mpu-special` ("MPU and MPUB (SS/S6/Special Enclosures)", 9 weeks). As `0..inf` they would
  answer for any low-voltage transformer, including a 500 kVA unit from a line the page shows only
  up to 30 kVA; as `0..30` the edge is not in the row's quote. The engine has no enclosure
  driver, so these rows are not in the table. The rev 3.1 `kva_max` 30 -> `inf` change on two of
  them is moot.
- **Voltage edges are classes** (R1). Finite nonzero kV edges must be one of 1/5/15/27/38. The three
  Terrapin switchgear rows already store `5..15`, `15..27` and `38..38`, each edge printed with
  "kV" in the row's own quote. No edge changed.
- **Schneider p3 check for the EX and MPU rows (kept).** Page text and layout agree that every
  kept EX, EXN and MPU row sits under the p3 "Low Voltage Transformers" heading:
  - Text order (docs.load p3): "Low Voltage Transformers" header, then 9070, Resin x3, EXN,
    EX x4, MPU x4, then the next header "Commerical / Industrial Breakers".
  - Layout (PyMuPDF, p3, 612 x 792 pt, one single-column table): section headers are white bold
    10 pt text on a full-width green band (x 54.1 to 557.1). The "Low Voltage Transformers" band
    spans y 220.8 to 234.7. The 13 product rows follow at a fixed 13.8 pt pitch, y 237.1 (9070) to
    402.7 (MPU special), with zebra fills from y 234.6 to 414.2 and no other header band between.
    The next green band ("Commerical / Industrial Breakers") starts at y 423.3. EX rows sit at
    y 306.1 to 347.5 and MPU rows at y 361.3 to 402.7, all inside the LV transformer section.
- No week figure, kVA or kV band, date, clock or supply changed on a kept row.

## Conventions B1 must know (decisions, not source facts)

1. **`inf` has two uses, and only two** (contract 2.1, enforced by `check_table.py`).
   - **Open upper bound:** `inf` above a minimum > 0, accepted only when the quote prints an
     open-bound phrase (`and above`, `and up`, `or greater`, `over`, `above`, `>`, `+`). One row:
     tr-se-ex-300up, "300kVA and above".
   - **Wildcard `0`..`inf`:** the source does not state that driver. kVA wildcard: tr-se-exn.
     kV wildcards: the four tr-tcg-* transformer rows (Terrapin prints no primary voltage). Each
     wildcard must reach `drivers` as "<driver>: not stated by the source". R4 (a): a wildcard is
     rejected when the quote or band quote prints a number in that driver's unit (kVA or MVA for
     kva; kV or V for kv).
   - Every other finite nonzero edge is printed tied to its unit (R4 (b)): a number, or a span
     "A to B" / "A- B", directly followed by kVA, MVA (x 1,000) or kV, in the quote or band quote.
     "6 Weeks" supports no kVA edge. The checker rejects `nan`, negatives, reversed bands,
     spellings of infinity other than the literal `inf`, and an edge not printed with its unit.
2. **Shared edges are inclusive.** Bands are inclusive at both ends (contract 2.1 "Shared
   edge"). Schneider prints "<9kVA" and "<150kVA"; the table stores `kva_max` 9 and 150 and does
   not invent 8.999. A value on an edge shared by two rows matches both, and the envelope is the
   wider, safer range. Shared edges in this table: 9 kVA (Resin <9 / 9 to 30; MPU <9 / 9 to 25),
   150 kVA (EX <150 / 150 to 225), 5,000 and 25,000 kVA (Terrapin pad-mount / substation bands),
   15 kV class (Terrapin 5/15 kV and 15/27 kV switchgear, envelope 52 to 80). Gaps the sources
   leave: EX 225 to 300 kVA and MPU 25 to 30 kVA, and MPU above 30 kVA. A unit in a gap meets
   only the wildcard rows; there is no interpolation and no nearest band.
3. **Low voltage: kv 0 to 1** (R2). The 1 kV edge is the low-voltage class limit (up to
   1,000 V), the first step of the class ladder; no source prints it. A row may store `0..1` only
   when its quote or band quote prints "low voltage", a system voltage of 1,000 V or less, or
   "UL 891" (the switchboard standard, treated as low-voltage equipment by convention; the driver
   line must say so). The word "switchboard" alone does not qualify. 11 rows use it: 9 Schneider
   transformer rows ("Low Voltage Transformers", p3), sg-u46-memo and sg-u46-graybar (both
   "208Y/120V", p7; p7 also prints "UL 891"). The checker cannot tell whether a band quote describes the item or is a
   site menu, footer or another product's heading; that is a human check.
4. **Transformer `construction` = `any`** means the source does not say liquid or dry
   (contract 2.1). An `any` row meets `liquid`, `dry` and an unknown `dry_type`. `na` is for
   switchgear and switchboard only, and the checker rejects `na` on a transformer row. Only
   Schneider "Resin" (resin-encapsulated) and Terrapin "Dry-type" are `dry`. No row is `liquid`:
   no source says "liquid" or "oil" for a figure we could use.
5. **Voltage class ladder** (R1, a convention, not printed by the sources). A row matches when
   `kv_min <= kv_class(system kV) <= kv_max`, with `kv_class` the smallest of 1/5/15/27/38 kV
   at or above the system voltage, or the row is the `0..inf` wildcard. Terrapin "5 kV / 15 kV"
   is stored as kv 5 to 15, "15 kV / 27 kV" as 15 to 27, and "38 kV" as 38 to 38. Results:
   4.16 kV -> class 5 -> sg-tcg-5-15kv; 13.8 kV -> class 15 -> sg-tcg-5-15kv and sg-tcg-15-27kv,
   envelope 52 to 80 weeks (Terrapin p2 prints the same summary); 24.9 kV -> class 27; 34.5 kV
   -> class 38 -> sg-tcg-38kv; above 38 kV -> unknown; 480 V -> class 1 -> low-voltage rows
   only. Every estimate that uses the ladder adds the driver "<v> kV is counted in the <c> kV
   class (class ladder 1/5/15/27/38 kV, a convention; not reviewed by an engineer)". The open
   item from rev 3.1 (missing lower edges 1, 5 and 27) is closed by this rule: no lower edge is
   needed, so nothing unprinted is stored.
6. **Dates carried at month precision.** Terrapin prints "UPDATED NOVEMBER 2026" with no day.
   The table stores 2026-11-01, the earliest day, so the row ages out first.
7. **One row for several sizes or classes is not used any more.** The Schneider switchboard and
   LVDO rows that bundled classes A4 to F were dropped under R2 (see above).

## Per source

### schneider_lead_times_guide_dec2026.pdf (Schneider Electric / Square D Lead Time Guide)
- **Date:** "Published 12/04/26 For December 2026", stored as 2026-12-04.
- **Clock:** `approval`. Page 1 says "Lead times are based on release to manufacturing". The
  `LeadTime` docstring (schema.py:220-225) maps release to manufacture to `approval`.
- **Supply:** `custom`. The figures are in the "Made to Order - Avg LT" column. Page 1 says
  made-to-order products are custom built per order. The Made-to-Stock column says "In Stock"
  with no number, so there is no `stock` row.
- **Used (p3, under the "Low Voltage Transformers" heading; band quote that heading, p3):**
  - Resin <9 kVA: 6 weeks.
  - Resin 9 to 30 kVA: 6 to 8 weeks.
  - DOE2016 EXN: 5 weeks. No kVA printed: kVA wildcard 0 to inf. Construction `any`.
  - EX <150 kVA: 6 weeks.
  - EX 150 to 225 kVA: 8 weeks.
  - EX 300 kVA and above: 8 weeks. The only open upper bound (`and above`).
  - MPU/MPUB <9 kVA: 4 weeks.
  - MPU/MPUB 9 to 25 kVA: 5 weeks.
  - MPU/MPUB 30 kVA: 6 weeks.
  - These are 9 rows. EX, EXN and MPU are construction `any` (the page does not say dry or
    liquid); Resin is `dry`.
- **Skipped:**
  - Resin, EX and MPU special-enclosure variants (9 weeks each): the quote sets an enclosure
    condition and the table has no enclosure driver (R4 (f); dropped in rev 3.2).
  - Switchboards A4 to F (18 to 34 weeks) and LVDO (45 to 50 weeks) on p4: no voltage printed
    for these items (R2; dropped in rev 3.2).
  - 9070 Type T/TF control-power transformers (7 weeks). These are not distribution or power
    transformers and print no kVA band. A widest band would let them match distribution
    packages.
  - Medium Voltage System on p5 (HVL, HVLCC 15 to 25 weeks; PREMSET 28; CBGS0 40; GHA 77;
    MCLD >55; SURESET 20 to 99). This is MV switchgear with no kV class printed, so it cannot
    map to a kV band.
  - Transfer switches on p6. They are not switchgear for this table, and the extracted text
    scrambles the column order, so a figure cannot be tied to its frame.
  - Panelboards, busway, MCC, breakers and residential products. These are outside the
    families.

### terrapin_lead_times_2026.pdf (Terrapin Construction Group, 2026 lead-time report)
- **Date:** "UPDATED NOVEMBER 2026", stored as 2026-11-01 (see convention 6).
- **Clock:** `order`. Page 3 says "bars show the low to high range in weeks from order". This
  applies to the chart rows on p3 and p4.
- **Used (p3, p4):**
  - Transformers:
    - Dry-type 0 to 2 MVA: 20 to 32 weeks (kva 0 to 2000, `dry`).
    - Pad-mount 0 to 5 MVA: 40 to 65 weeks (0 to 5000, `any`).
    - Substation 5 to 25 MVA: 65 to 95 weeks (`any`).
    - Substation 25 to 50 MVA: 85 to 110 weeks (`any`).
    - The quotes print the en dash ("40–65 wk"). `docs.norm` maps U+2010 to U+2015 and U+2212
      to `-` (docs.py:53), so `inputs.number_cite` ties both numbers to weeks, and the checker
      ties both MVA numbers of "0– 5 MVA" to MVA; checked on every row (15 Dec 2026).
  - Switchgear:
    - 5 kV / 15 kV metal-enclosed: 52 to 72 weeks (kv 5 to 15).
    - 15 kV / 27 kV metal-clad: 60 to 80 weeks (kv 15 to 27).
    - 38 kV: 78 to 104 weeks (kv 38 to 38).
  - The PDF prints no primary voltage for any transformer row, so kv is the wildcard 0 to inf
    (voltage not stated by the source). The scout's "480 to 208 V" and "15/12.5 kV to 480 V" are
    not in this PDF.
- **Skipped:**
  - GSU 50 to 150 MVA "100–150+ wk". The upper end is open, and `number_cite` cannot tie
    "150+" to weeks.
  - Pad-mount loop switches 32 to 50 weeks. No kV or kVA band is printed; this is MV utility
    gear.
  - Page 2 summary figures (MV switchgear 52 to 80, pad-mount 40 to 65, substation 75 to 110)
    and page 14 "52 to 80 weeks". These are blends or duplicates of the banded chart rows.
  - Page 14 "Customized or 38 kV / 69 kV applications can stretch to 96 to 120 weeks". It is a
    tail ("can stretch to"), the band mixes "customized" (any voltage) with 38/69 kV, and 69 kV
    is not a class on the ladder.
  - Page 12 "24 to 36 weeks". The source quotes it as a stale pre-pandemic norm.
  - Generators, UPS and ATS. These are outside the families.

### u46_fox_meadow_switchboard_proposal.pdf (School District U-46, Elgin IL)
- **Date:** memo "March 2, 2026", stored as 2026-03-02 (288 days before 2026-12-15; the row ages
  out of the 365-day window after 2027-03-02). The quote inside is dated 01/27/2026, bid date
  Jan 28, 2026.
- **Used (p2):** "Switchgear currently has lead times of approximately 12 to 16 weeks."
  - Family `switchboard` (R3), kv 0 to 1, supply `any`.
  - Band quote p7: "System Voltage - 208Y/120V 3Ph 4W 60Hz". Same proposal, same board: p7 is the
    supplier quote for "Designation : SWBD-HVAC", "Square D Standard Swbd Series 2", "Designed and
    Tested in accordance with: UL 891/NATIONAL ELECTRIC CODE/NEMA PB-2"; p2 describes the
    replacement of the school's one electrical switchboard.
  - Clock `unknown`: the memo does not say when the clock starts.
  - **Caution:** this is district staff paraphrasing. The supplier's own figure in the same PDF
    is longer (see below).
- **Used (p3, added by B1):** Graybar "Switchboard is an 18-week lead time from the release of the
  order." (`sg-u46-graybar`).
  - 18 to 18 weeks, family `switchboard`, kv 0 to 1, supply `any`, same p7 band quote as the memo.
  - Date: the Graybar bid date "Jan 28, 2026" on p3, stored as 2026-01-28 (321 days before
    2026-12-15). The row ages out of the 365-day window after 2027-01-28, five weeks before the
    memo row.
  - Clock `approval`. "From the release of the order" is read as release to manufacture, which the
    `LeadTime` docstring (schema.py:220-225) maps to `approval`; it is also the later event, so the
    safer reading. An earlier draft of this note said `order`; the committed row and
    `test_graybar_clock_is_approval` say `approval`.
  - `inputs.number_cite` ties "18-week" to weeks only with the widened `inputs.SPAN` (a trailing
    hyphen after the number); `lead_time._SPAN` mirrors it (`test_mirrors`).
  - This is the supplier's own figure, longer than the memo's paraphrase. It is still a published
    estimate: the U-46 proposal is a table source, so under contract R8 no cite on any of its pages
    (or on a copy carrying a row quote) can serve as a firm supplier quote, a recovery-offer lead
    time or a `code_calc` `DateItem`.

### giga_energy_lead_time_delays.pdf (Giga Energy blog, Richard Driver III)
- **Date:** "8.13.2026", stored as 2026-08-13.
- **Skipped entirely in rev 3.2.**
  - p5 "standard switchboards near 52 weeks" (was sg-giga-std-swbd): no low-voltage evidence
    about the item; "UL891 Low Voltage Switchboards" is p13 site navigation (R2).
  - Power transformers 128 weeks, GSU 144 weeks, distribution "about 30 weeks", and
    switchgear "44 weeks". Giga re-cites these from the Wood Mackenzie survey that the scout
    marks stale (Q2 2025 data, Oct 2025). They also print no kVA or kV band.
  - Three-phase padmount "40+ weeks" or "40-plus weeks", and "52 to 84+ weeks". The ranges
    are open, and `number_cite` cannot tie "40+" or "84+" to weeks.
  - "12-week commodity purchase". This is a historical figure.

### guc_bid_tab_26-54.pdf (Greenville Utilities Commission bid tab, opened Sep 1, 2026)
- **Skipped entirely.** Each delivery time is a bare number in a column headed
  "DELIVERY TIME (WKS)". Examples: Kllen 16; Howard 8 on the 150 to 500 kVA pad-mounts; JST 30.
  The quote never prints the number with a weeks unit next to it, so `number_cite` rejects it.
  A per-kVA range would also be our own min and max across vendors, which is a computation and
  not a printed figure.
- The data is otherwise strong: liquid pad-mount, kVA per item, an agency record dated within
  the window. B1 could use it if the contract accepts a column-header unit.

### pompano_legistar_26-423.pdf (City of Pompano Beach)
- **Skipped.** The stored PDF is an "Access Denied" error page (222 characters), not the
  legislation. It has no figure. The MGM Transformer "36-week" figure in the scout notes cannot
  be verified from this file.

### linesight_cmi_2026_june_supply_chain.pdf (Linesight Construction Market Insights)
- **Skipped.** The switchgear figure is "trending towards the low-30-week to 40-week range",
  with "some categories ... low-20-week".
  - "low-30" is not a number, and `number_cite` ties none of these phrasings to weeks.
  - The figure blends LV and MV switchgear with UPS, STS and PDUs.
  - The electrical range "28 weeks ... more than 100 weeks" covers all electrical equipment.
  - The extracted text carries no publication date.
  - Transformers appear only in cost trends.

## Clock basis differs across rows
- `approval` (release to manufacturing): all 9 Schneider rows and sg-u46-graybar.
- `order`: all 7 Terrapin rows.
- `unknown`: sg-u46-memo.

When several rows match, the envelope mixes clocks and reports `clock = unknown` (counted from
approval, the later event, per schema.py:220-222); each source keeps its own clock. The demo board
matches sg-u46-memo (unknown) and sg-u46-graybar (approval): 12 to 18 weeks, `clock = unknown`.

## Demo estimates on this table (patched 2.3; scratch computation, 15 Dec 2026)
- **Transformer** (3,000 kVA, 13.8 kV -> class 15, liquid, supply unknown): matches only
  tr-tcg-pad-0-5mva. Estimate 40 to 65 weeks, clock `order`, one source (Terrapin p3, dated
  2026-11-01). Drivers not stated by the source: voltage, construction, supply. The 9 Schneider
  rows fail on kVA or on class 15 outside 0..1; the other Terrapin rows fail on kVA. With
  required-on-site 2027-09-20, 21 review days and as-of 2026-12-01: order-by 2026-06-01 to
  2026-11-23, spare days -183 to -8. At exactly 5,000 kVA it also meets tr-tcg-sub-5-25mva
  (shared edge): 40 to 95 weeks.
- **Switchboard** (480 V -> class 1, supply unknown): matches sg-u46-memo and sg-u46-graybar.
  Estimate 12 to 18 weeks, clock `unknown` (mixed clocks: unknown and approval), two sources (U-46
  p2 dated 2026-03-02 and p3 dated 2026-01-28, both with band quote p7). Printed by
  `tests/test_lead_time.py::test_demo` as of 2026-12-01. After 2027-01-28 the Graybar row ages out
  and the estimate falls back to 12 to 16 weeks from the memo alone, with a `needs` line naming the aged
  row; after 2027-03-02 it is `unknown`.
- **Switchgear** (13.8 kV -> class 15): sg-tcg-5-15kv and sg-tcg-15-27kv, 52 to 80 weeks, clock
  `order`. 480 V switchgear: `unknown` (no low-voltage switchgear row).

## Open items for the orchestrator
- Transformer coverage is LV transformers (Schneider, at most 8 weeks) plus Terrapin's wide
  MVA bands with no voltage. No liquid pad-mount row carries a kVA and kV band that a quote
  ties to weeks.
- Low-voltage switchboard coverage is one proposal: the district paraphrase (U-46 memo, aging out
  after 2027-03-02) and Graybar's own figure (aging out after 2027-01-28). No low-voltage
  switchgear row remains.
- H2 should spot-check that each band quote describes the item (the checker cannot).

## Deviations
- **`sg-u46-graybar` clock is `approval`; contract R2 (the new-row line of its table) says `order`.**
  Reason: the quote counts "from the release of the order". Release is the hand-off to manufacture,
  which the `LeadTime` docstring (schema.py:219-224) maps to `approval`, not the purchase order. It
  is also the later event, so the order-by date it gives is the earlier, safer one. Proved by
  `tests/test_lead_time.py::test_graybar_clock_is_approval`.
- **The demo board's clock is `unknown` either way.** The board matches `sg-u46-memo` (clock
  `unknown`) and `sg-u46-graybar`. With `approval` or with `order` the two clocks differ, so the
  envelope reports `clock = unknown` and counts from approval; the 12 to 18 week figures do not
  change. After 2027-01-28 the Graybar row ages out and the memo alone is `unknown` too.
