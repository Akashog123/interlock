<div align="center">

<img alt="Interlock: packages pass alone, Interlock checks them together. A transformer and a switchboard from two suppliers, joined by a cable arcing at the fault duty of 67.8 kA into a 65 kA board." src="docs/img/00-cover.jpg" width="100%">

# Interlock

**Evidence-bound procurement agents for Amber.**
Interlock checks every supplier package against the spec, then checks the packages *against each other*, and names the approved design assumption a new submittal breaks. Every value carries its document, page and exact quote.

[![CI](https://github.com/Akashog123/interlock/actions/workflows/ci.yml/badge.svg)](https://github.com/Akashog123/interlock/actions/workflows/ci.yml)
![Python 3.12](https://img.shields.io/badge/python-3.12-3776AB)
![MCP: 12 tools](https://img.shields.io/badge/MCP-12%20tools-111111)
![Tests: 4,400](https://img.shields.io/badge/tests-4%2C400-2ea44f)
[![License: Apache 2.0](https://img.shields.io/badge/license-Apache%202.0-lightgrey)](LICENSE)

</div>

> **Each package is checked only against its own section of the spec. Here is the one that breaks the design between them, the page it's on, and the study that now needs updating.**

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/04-interfaces-fault-dark.png">
  <img alt="Interfaces screen: the substitute transformer's fault duty is 67.8 kA against the switchboard's 65 kA rating, flagged Investigate, with every input quoted from its page, the arithmetic shown, and a drafted study-update request." src="docs/img/04-interfaces-fault-light.png">
</picture>

<sub>The bundled demo, replayed with no model or key. Each input links to the page it was quoted from.</sub>

## Interlock in 30 seconds

| | |
|---|---|
| **The gap** | The transformer and the switchboard are bought from different suppliers and reviewed by section. Nobody owns the interface between them. |
| **What it catches** | A substitute transformer that meets its impedance requirement but pushes 67.8 kA into a 65 kA switchboard. |
| **How it decides** | The model reads the documents and proposes values. **Code makes every numeric decision**, and an independent check re-finds every quote on its page. |
| **When it doubts** | It stops and refers the item to a person: who acts (supplier, engineer or buyer), what evidence settles it, and what it holds up. It never guesses a number. |
| **Proof** | On a blind UPS set whose labels were committed before Interlock first ran on it, our 7 December code found **68.7%** of requirements (strict matching) against 58.6% for our Round 1 code, run back to back. It made **1 real dangerous error** (an item not met or unclear marked "complies") against 2, and verdicts matched the labels 73.9% of the time: it still errs toward asking a person. Every number is re-gradable from [`eval/evidence/`](eval/evidence/JUDGE_CARD.md). Demo: 640 of 640 quotes re-found, interface arithmetic 100% against hand calculation. |
| **Try it** | `uv sync && uv run python scripts/replay_demo.py`. No API key; the replay takes about 10 s after `uv sync`. |

## The problem

On a data center job, the transformer and the switchboard often come from different suppliers. A public RFQ says so outright: the two bids "will be considered and awarded separately" (EBMUD RFQ 2406, p. 3). Each submittal is checked against its own section of the spec. **Nothing in either section (26 12 19, 26 24 13) assigns anyone to check the interface between them.**

The bundled demo shows the failure. The spec asks for a 3,000 kVA, 480 V transformer with at least 5.75% impedance, feeding a 65 kA switchboard. After a supply problem, the supplier substitutes a unit at 5.75% nominal. Checked against its own section, its impedance passes. Its submittal commits to natural ester insulating fluid, so the unit is liquid-filled, and IEEE C57.12.00's −7.5% impedance tolerance applies. The fault current at the switchboard can then reach:

```
3,608 A ÷ 5.319 % = 67.8 kA   >   65 kA switchboard rating
```

Interlock flags this as **INVESTIGATE**. It quotes both values with their pages, shows the arithmetic, and drafts the request to update the fault study. Construction is a fixed phrase, so code reads it from the submittal itself instead of trusting the model to point at it. When the pages state it two ways, a person decides. When a submittal does not state its construction, the screen uses the wider −10% of UL 1561 dry-type units.

The demo then checks the transformer's dates. The schedule needs it on site by 20 Sep 2027 to energise MSB-1, and at 30 to 38 weeks it is at risk. The buyer holds two supplier offers. The supplier's substitute, SAMPLE ALT-B, would arrive in time (24 to 26 weeks) and meets all 38 transformer requirements, but at 5.75% nominal it gives the same 67.8 kA, so its fault-duty screen is INVESTIGATE and the plan does not use it. The recovery plan picks the USD 24,000 expedite (28 to 34 weeks) against liquidated damages of up to USD 37,500: USD 2,500 a day, quoted from the purchase order, for the up to 15 days late it avoids; a person confirms the clause has no cap, condition or tier, because code does not read the rest of the contract. The plan goes to a person: it holds the expedite until the engineer clears R014 (aluminum windings) and the fault-duty screen. The equivalents step then checks the SAMPLE library and finds ALT-A: its guaranteed minimum impedance of 6.475% gives 55.7 kA, a PASS. It is a candidate for an engineer, not an approval, and no offer prices it. On the same link the ground-fault screen passes, because MSB-1 states ground-fault protection on its main breaker. One of MSB-1's 26 findings (R046) goes to a person: it is not found on the readable pages, and page 3 of the submittal has no text layer. The run ends with 11 open items, each with an owner.

**Interlock screens. A person decides.**

## Quick start

Needs Python 3.12 and [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/Akashog123/interlock && cd interlock
uv sync
```

### 1. See it work: no model, no key (about 10 s)

```bash
uv run python scripts/replay_demo.py
```

This replays the bundled demo from recorded model answers (the model is named in `examples/demo/recorded_cache/RECORDING.json`), then scores the run against hand-checked labels. The output is labelled as a replay. New documents need a model.

The recording holds 34 answers, which serve the replay's 38 model calls. The first recording cost USD 0.152 on 7 Dec. Two fills re-asked only the requests that changed: 6 answers on 15 Dec (USD 0.023) and 12 on 16 Dec (USD 0.060). The recording has cost USD 0.235 in all, including answers later replaced.

### 2. Run it on your own documents

Copy `.env.example` to `.env` and choose a provider:

```bash
INTERLOCK_PROVIDER=openai        # openai | anthropic | gemini
INTERLOCK_MODEL=gpt-6.1-terra
INTERLOCK_API_KEY=...
INTERLOCK_BASE_URL=              # optional: any OpenAI-compatible endpoint (proxy, OpenRouter, vLLM, Ollama)
```

```bash
uv run interlock run examples/demo/project.json --out runs/demo     # a whole project from a manifest
uv run interlock extract data/raw/your_spec.pdf --pages 85-93       # one spec section
```

Or use the review UI with no JSON at all: build it once (`cd ui && npm ci && npm run build`), run `uv run interlock ui`, open http://127.0.0.1:8770 and choose **New project**. Upload the spec, add one package per piece of equipment bought on its own, connect which feeds which, optionally add bids, a revised spec and a schedule CSV (the Schedule screen then shows the dates; a recovery plan needs offers, which only a manifest can name), and press **Run project**.

### 3. Connect Amber, Claude Desktop or any MCP client

```json
{"mcpServers": {"interlock": {"command": "uv", "args": ["--directory", "/path/to/interlock", "run", "interlock", "serve"]}}}
```

Over HTTP: `uv run interlock serve --http` (binds 127.0.0.1:8765, endpoint `/mcp`). In Claude Desktop, a buyer can name a folder of PDFs and ask in plain words: *"The supplier sent their data sheet as an alternative. Can I accept it?"* The client calls `list_documents` and `check_documents`, then answers with pages from both documents. To read your own folder, add it to `INTERLOCK_ALLOWED_DIRS` in the server's `env`.

`uv run python mock_amber.py examples/demo/project.json` plays Amber: it starts the server, lists the tools, calls them in order over MCP, and narrates the result. With no model key set, it replays the shipped recording offline. Because each finding crosses MCP with a single cite, the server re-decides it; a bid whose page prints two impedance values goes to a person, so the mock's award can wait where the in-process project would not.

### With Docker (no Python or Node on the host)

```bash
docker compose --profile demo run --build --rm demo    # replays the demo into runs/demo_replay, then scores it
docker compose up --build ui                           # review UI on http://localhost:8770
```

Measured on our machine (Docker 29.4, 18 Nov): the first build takes 139 s with no cache; the replay then takes about 30 s. CI runs this exact path on every push.

## How it works

```mermaid
flowchart LR
    S[Spec PDF] --> E[extract_requirements<br/>every text unit classified]
    P[Supplier submittals] --> C[check_submittal<br/>one finding per requirement]
    P --> B[build_package<br/>cited ratings only]
    E --> C
    B --> I[check_interfaces<br/>7 cross-package screens]
    R[Revised / substitute docs] --> X[check_changes<br/>re-run only what moved]
    C --> L[level_bids<br/>award or open items]
    C --> D[date_consequence<br/>order-by dates]
    E --> Q[find_equivalents<br/>library sheets, same checks]
    I & X & L & D --> O[Results + Excel report]
    Q --> J[equivalents.json<br/>candidates for an engineer]
    O & J --> V{{Independent re-check<br/>every quote re-found on its page}}
    V --> H[Needs a person<br/>named decisions]
```

### Design principles

1. **The model proposes. Code decides the numbers.** The model reads the documents and proposes values and quotes. Code makes every numeric comparison, every interface calculation, every date and the award rule. The model is never asked whether a number complies or whether two packages fit. A requirement written in words ("furnish lifting lugs") is judged by the model, from a quote that code has found on the page. Those findings carry lower confidence and `decided_by: "model"`, so a reviewer can filter for them (153 of 216 findings in the demo).
2. **No value without its quote.** A quote must be on its cited page as whole tokens. "5.75 %" cut out of "15.75 %" is not on the page. It must also contain the value after unit conversion. A bare number in a table takes only the unit tied to it, so "Weight (kg) 75" is never 75 mm. A range such as "25 to 65 kA" never becomes one package rating. Anything else is rejected and counted. The service re-checks every quote at the tool boundary and never trusts a "verified" flag it receives. After each run, a separate check re-finds every quote. It has its own matching code but, since 16 Dec, shares the boundary check's reader of printed numbers (`units.occurrences`), so a number that reader misreads can pass both.
3. **Coverage is counted, not estimated.** Every sentence, list item and table row in the page range gets an id, and the model must classify each one. The output reports "N of N text units accounted for".
4. **Doubt goes to a person.** These all come back as `needs_human` or `INDETERMINATE`, each with what to check:
   - a missing value, an unknown unit, or a page with no text layer;
   - anything read from a scanned page by OCR: the reading is shown as a suggestion, with the quote to find on the page image;
   - candidate values that disagree (nominal 5.75% and tested 5.50%);
   - a value negated in its own sentence ("is not rated 65 kA");
   - a standard denied after its name ("UL 891 certification is not provided");
   - a "shall" sentence the model did not extract;
   - an instruction-style addendum.

   Every item that needs a person names who acts on it (the supplier for a missing value, the engineer for a deviation or an interface screen, the buyer for a date or an award), and most also name the evidence that settles it and what it holds up ("blocks release of t1→msb1", "blocks submittal approval for t1", "award held" in the demo).
5. **Every output states its confidence, measured against checked labels.** Confidence is 0.95 when code computed the value from verified inputs and 0.70 for words read by the model. A hand-off states 0.15 and gives no verdict, so treat 0.15 as a marker, not a probability. When the labels are compared with what Interlock would have said, hand-offs turn out right at very different rates by set: 53% on the transfer-switch set and 26% on the generator set with the final code (`eval/evidence/README.md`). For the other values, each number is meant as the chance that the stated verdict is right, not a grade of the equipment: a held award or an INDETERMINATE screen states 0.95 because code is sure a person must look, not because anything passed. Calibration is measured on supplier findings only. On the live practice run, findings stated around 0.80 were right 86% of the time; on the blind transfer-switch set, 66%; on the blind UPS set, findings stated 0.90 or more were right 12 of 15 times. Calibration does not yet carry across equipment types.
6. **Every decision has a name.** A person accepts or overrides a finding (an override needs a reason) or resolves an open item. Each decision is saved in `reviews.jsonl` with the time and the reviewer's name. The server refuses a decision without one.
7. **Cost is never shown as free by mistake.** When no price is configured for the model, the run reports the cost as unknown, not $0.
8. **A model "complies" must name the property.** When the model reads a requirement in words as met, the quote must restate the requirement or name its property, not just its topic. "LCD ALARM INDICATION" does not show a low-battery alarm, so that finding goes to a person. A feature the quote itself marks as an option ("PMG available as an option") is not read as standard, and the model never decides a number. An option shown only by a section heading is handed off too: the governing heading above the quoted line is read, so Generac's "Paralleling Capability" under Configurable Options goes to a person. A quote with the exclusion wording we check for ("factory witness testing is excluded", "by others") does not support "complies", and a value labelled as another rating of the same unit (a breaker's frame size for its continuous current) goes to a person.

<table>
<tr>
<td width="50%"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/img/06-compliance-dev-dark.png"><img alt="Compliance screen: one finding per requirement, with the supplier's quote and page" src="docs/img/06-compliance-dev-light.png"></picture><br><sub>Compliance: one finding per requirement, each quoted.</sub></td>
<td width="50%"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/img/01-overview-dark.png"><img alt="Overview screen of a project run" src="docs/img/01-overview-light.png"></picture><br><sub>Overview: what needs a person, first.</sub></td>
</tr>
</table>

## The tools

All 12 tools return pydantic models with JSON schemas (`src/interlock/schema.py`), so one tool's output feeds the next tool's input.

| Tool | Takes | Returns |
|---|---|---|
| `extract_requirements` | A spec PDF and page range | Every requirement with its quote and page. Numeric ones get operator, value and unit. Coverage: "N of N text units accounted for" |
| `check_submittal` | Requirements, a supplier document, the package | One finding per requirement: complies, deviates, missing or needs_human, with the supplier's quote and page |
| `build_package` | A document and package type | Only the ratings whose quotes were verified on the page |
| `check_interfaces` | Package ratings and which package feeds which | Seven cross-package screens (fault_duty, voltage_match, secondary_protection, ups_bypass, chiller_feeder, generator_ats, ground_fault), each PASS, INVESTIGATE or INDETERMINATE, with both quotes, the arithmetic, the assumptions, and a drafted study-update request. A link no rule covers comes back as not_screened (INDETERMINATE) for an engineer to check |
| `find_equivalents` | A package's requirements, a library folder with a `library.json` index (allowed folders only), the connected packages and links, and the package's own documents to exclude (required: without them no sheet is `supported`) | Each sheet of the same type, checked alone as `check_submittal` and `check_interfaces` would check it. A sheet is `supported` only when every requirement complies with a verified quote and every screen on the package's links is PASS; otherwise it `falls_short` (with the deviation or screen named) or goes to a person with its blockers. Sample sheets are marked. A supported sheet is a candidate for an engineer, not an approval |
| `check_changes` | Two versions of a document, earlier findings and screens | What changed, which findings went stale, and a re-run of only the screens a changed value touches, also across manufacturers |
| `level_bids` | Requirements, bids with cited prices and lead times, findings per bidder | A requirement × bidder table and a delivery row, then either a recommended award with cited reasons or the open items that block one. If any part of the spec went unchecked, or a spec revision changed or added requirements after the bids were checked, the award waits for a person. A commercial ledger adds back scope a bid excludes: an amount counts only when its quote is on the bid (firm) or a named person approved it on a date (estimate). An unpriced add-back on the lowest bid holds the award with a break-even line (for example, "B stays lowest while factory witness testing total at most USD 13500") and a drafted supplier question. Before recommending, code tests whether the lowest bid stays lowest with its approved estimates doubled and every other bid's estimates and unpriced lines at zero; if it might not, the award waits with the threshold (for example, "A stays lowest while its estimate for start-up is at most USD 30") and a question asking for a firm price. Landed-cost lines (freight, duty, installation, start-up) are add-backs under the same firm/estimate rule. Prices in another currency are converted only at a cited or approved rate dated near the decision |
| `date_consequence` | Required-on-site date, cited lead time, review period, open findings | Submit-by and approve-by dates and spare days, with a status of on_track, at_risk or past_order_by. Open findings add `resubmittal_cycles` revise-and-resubmit rounds (default 1: they are resolved together in one resubmittal). With offers the buyer already holds (expedite, substitute, resequence, air freight), it picks the lowest quoted or approved premiums that bring every late item back on time. Each offer needs a quoted lead time, and a substitute must comply with the findings and pass the interface screens it names. An unpriced offer that would work, or a premium that is only an estimate, sends the plan to a person. A quoted pick for an item with open findings is held for a person until those findings clear, because the dates assume that many resubmittal rounds. With a liquidated-damages clause (`ld_per_day`) whose quote is one plain line on its cited page ("Liquidated damages: USD 2,500 per day", with no other period, cap, limit or second amount), each quoted pick gets a premium-against-damages line that asks a person to confirm the clause has no cap, condition or tier: code does not read the rest of the contract. Otherwise the plan says why it made no comparison. A quoted premium counts only as one labelled payment on its own line ("Expedite premium: USD 24,000"). Code does not read the rest of the offer, where a "per transformer" or "per week" can sit, so a plan that costs money is never firm: it waits for whoever made the offer to confirm the whole price, or first for an engineer to clear the open findings. On-track items are never bought out. |
| `estimate_lead_time` | A cited package, optionally a supplier's lead-time quote, stock or custom supply, a required-on-site date and review days | The lead time in weeks: from a verified supplier quote, or estimated from matching published sources up to 365 days old. Only a verified supplier quote is firm, and an estimate cannot qualify a recovery offer. With a required-on-site date it also returns the item for `date_consequence`. Published estimates cover transformers, switchboards and switchgear only, and need the source PDFs in `data/leadtime/` (kept local, not in the repository); otherwise the result is `unknown` with the reason |
| `run_project` | A JSON project manifest (and an optional `offset` for the next page of open items, with `run` naming the saved run to page instead of running again) | Every step the manifest names (all the tools above except `estimate_lead_time`), saved as JSON plus an Excel report. The reply carries `results`, so a client with no file access can answer from it; each open item carries its owner, the evidence needed and its latest review decision. `results` holds the dates; the recovery plan is in `dates.json`, and its holds reach `results` as open items. Equivalents are in `equivalents.json` only. The Excel report has none of the three |
| `list_documents` | A folder (allowed folders only) | The PDFs in it: pages, pages with no text layer, and the first line of each |
| `check_documents` | A spec, packages with their submittals, and the links | The same reply as `run_project` (extraction, submittals and screens; no bids, changes, dates or equivalents), with no manifest to write. Links are never guessed |

<details>
<summary><b>Project manifest format</b> (the UI writes this for you)</summary>

```json
{"project": "Building A electrical room",
 "spec": {"doc": "spec.pdf", "first_page": 85, "last_page": 103},
 "packages": [{"name": "t1", "type": "transformer", "spec_section": "transformer", "submittal": "t1_data_sheet.pdf"},
              {"name": "msb1", "type": "switchboard", "spec_section": "switchboard", "submittal": "msb1_submittal.pdf"}],
 "links": [{"from": "t1", "to": "msb1"}],
 "changes": [{"old": "t1_data_sheet.pdf", "new": "t1_substitution.pdf", "package": "t1"}],
 "bids": {"package": "t1", "bids": [{"bidder": "A", "doc": "bid_a.pdf", "price": 412000, "currency": "USD",
          "price_page": 1, "price_quote": "Total Bid Price: USD 412,000",
          "lead_time_weeks_min": 30, "lead_time_weeks_max": 38, "lead_time_page": 1,
          "lead_time_quote": "Lead time: 30 to 38 weeks after approved submittals", "lead_time_basis": "approval"}]},
 "dates": [{"item": "t1", "required_on_site": "2027-09-20", "lead_time_weeks_min": 30, "lead_time_weeks_max": 38,
            "review_days": 21}]}
```

Only `spec` is required. Document names are relative to the manifest's folder. Package types: transformer, switchboard, switchgear, panelboard, ups, chiller, feeder, generator, utility, ats, other. `spec_section` is a word from the package's heading in the spec. A requirement goes to a package by the nearest heading that contains that word. Requirements before any matching heading are reported as not checked. Quoted prices and lead times are verified on their page before use. A bid may also list `adjustments` (add-backs and allowances, each quoted from that bid's own pages; see `src/interlock/service.py`). `examples/demo/project.json` is a complete example. A manifest may also name a `schedule` CSV, `offers` the buyer holds, a quoted `ld_per_day` and an `equivalents` library (local and MCP manifests only; the UI refuses it); see `examples/demo/project.json`.

</details>

### Interface screens and their engineering basis

Every screen states its assumptions. The utility is treated as unlimited unless its fault level is given. Motor contribution is not included. Results are symmetrical only and not valid for arc flash or ground faults. A phase count the documents do not quote is screened both ways; if the single- and three-phase results disagree, the screen is INDETERMINATE and asks for it. PASS needs a 10% margin below the rating. The margin is our choice: at 4 × motor full-load current and 5.75% impedance, it covers running motors up to about half the transformer rating. Beyond that, the fault study decides.

| Screen | Check | Basis |
|---|---|---|
| Fault duty | Available fault current at the transformer secondary vs the switchboard's short-circuit rating (NEC 110.9, 110.10) | FLA ÷ Zmin. Tolerance comes from the stated construction: liquid-immersed, IEEE C57.12.00 (−7.5% above 2.5% Z, else −10%); dry-type, UL 1561 (−10%); not stated, −10%. A guaranteed minimum %Z replaces the tolerance |
| Voltage match | Source vs load voltage, phases, frequency | ANSI C84.1 / NEMA MG-1 utilization voltages. A board's voltage rating is a maximum |
| Secondary protection | Main breaker vs 125% of transformer secondary current | NEC Table 450.3(A)/(B) chosen from the quoted primary voltage; next standard size per NEC 240.6(A) |
| UPS bypass | Source within the UPS bypass voltage and frequency range; wire count | UPS data sheet values |
| Chiller feeder | Conductor ampacity ≥ MCA; breaker ≤ MOCP | Chiller data sheet values |
| Generator to transfer switch | Voltage, phases, frequency; continuous and fault current within ratings | FLA ÷ (X″d less 10%), rebased to the generator's kVA when stated; UL 1008 withstand and closing rating |
| Ground-fault protection | Mains ≥ 1000 A, > 150 V to ground, ≤ 1000 V phase-to-phase | NEC 230.95, 215.10, 240.13 (2023 and 2026 thresholds) |

## Evidence

### Bundled demo: the pipeline works as designed

The demo uses 13 sample PDFs that we wrote, with every page marked as a sample. The labels come from the same data and were checked by hand. Scored by `eval/scorecard.py`; re-run on 16 Dec with `scripts/replay_demo.py`. The scorecard does not grade the equivalents step or the recovery plan:

| Outcome | Result | Target |
|---|---|---|
| Requirements found (recall) | 100% | ≥ 95% |
| Requirements not invented (precision) | 87.5% | ≥ 90% |
| Verdict accuracy | 100% | ≥ 90% |
| **Deviations marked "complies"** | **0** | 0 |
| Interface screens vs hand calculation (8 synthetic cases across 4 of the 7 rules) | 100% | 100% |
| Changes found (precision / recall) | 100% / 100% | ≥ 90% |
| Findings a revision makes stale, flagged | 3 of 3 | all |
| Award state and bidder | 100% | 100% |
| **Quotes re-found on their page** | **640 of 640** | all |
| Adversarial inputs (prompt injection in a bid, blank page) | 100% handled | 100% |
| Confidence reliability | not scored: findings stated at 0.70 were right 100% of the time | within 10 points, on real labels only |

Precision is below target because extraction now gives one requirement per listed item, and the demo labels keep two of those lists as one row. These numbers show that the pipeline works as designed on documents we wrote. They are not accuracy on real documents. For that, see the next section. Calibration is scored only on real labels: documents we wrote are clean by construction, so their reliability table says nothing about real data sheets.

**Corrupted evidence, no model in the loop.** `uv run python eval/corruption.py` takes the 262 correct cited facts in the two synthetic sets, corrupts each on purpose and runs every case through both quote checks: the independent re-check and the service boundary check. Both kept 262 of 262 correct facts. Both stopped every fabricated quote (262 of 262), every quote saved against the wrong page (262 of 262), every quote swapped for another clause on the same page (19 of 19), every swapped unit (12 of 12) and every value taken from outside its quote (16 of 16). The gap: a value with one digit changed was stopped 17 of 19 times by the re-check and 16 of 19 by the boundary check. Both pass "3 phase" changed to 4, because 4 is printed in the same quote ("4 wire"). The boundary check also passes the range "5 to 6 %" saved as 6 to 6; the re-check stops it. `tests/test_corruption.py` pins these counts in CI.

### Real public documents

Every number in this section can be re-graded from a clone: the saved runs are in [`eval/evidence/`](eval/evidence/README.md), with the exact command for each, and [`JUDGE_CARD.md`](eval/evidence/JUDGE_CARD.md) sets each set's first run beside the final code.

The labels were drafted from the PDFs before any Interlock run and checked by our team on 24 Nov. The check was tool-assisted: a script found every quote on its page and scanned the supplier PDFs for contradictions, and a person decided every disputed row (27 practice, 10 blind). On 28 Nov a written rule settled what a silent data sheet means: if it says nothing about the property, the verdict is `missing` (`eval/LABELS.md`, applied from each label's own reason, never from Interlock's output). `DATA.md` records both steps.

**Blind: City of Winnipeg Bid 209-2011, Section 26 33 53 static UPS, against the named Liebert NX and a substitute Liebert APM2.** One AI agent drafted the labels from the PDFs, a second checked them independently, and a person decided the 19 rows where they disagreed. Neither agent saw any Interlock output, and the labels were committed before Interlock first ran on these documents (`eval/gold/ups_wpg/set.json`). Our Round 1 code (`round1-submitted`) and our 7 December code then ran once each, back to back on one answer cache, for USD 0.42 in all:

| | Round 1 code | 7 December code |
|---|---|---|
| Requirements found, strict (default) | 58.6% (62.6%) | **68.7% (69.7%)** |
| Precision against the labels | 57.4% | 52.3% |
| Verdict accuracy | 75.0% | 73.9% |
| **Dangerous errors**, as scored (real) | 2 (2) | 3 (**1**) |
| Compliant rows cleared without a person | 19 of 37 | 16 of 38 |
| Items for a reviewer | 193 | 248 |
| Quotes confirmed by the independent check, as scored (today) | 149 of 164 (158) | 186 of 200 (195) |

- **Recall** rose by 10 points. Extraction now gives one requirement per listed item and keeps a number written as a word ("three phase", "within 90 percent") numeric. Precision against the labels fell for the same reason: the labels keep many lists as one row. The reviewer list grew with the rows.
- **Dangerous errors.** One is real, in both runs: the spec says noise "shall not exceed 54 dBA", but the extracted quote begins at "exceed 54 dBA", so the code compared with "=" and cleared the NX sheet's "Less than 54 dBA typical", which the labels call unclear (since 8 Dec that quote goes to a person; see [What it does not do](#what-it-does-not-do)). The Round 1 code also cleared the APM2 sheet's "3-phase 3-wire + N + PE" against "3-wire plus ground". The 7 December code sends that wire count to a person; its two other scored errors are a grading artefact, where a correct "three phase" row was credited to the label for the whole clause.
- **Quotes.** Every quote is on its page. As scored, the independent check refused the value inside 14 of them. In 10, the spec prints a tolerance such as "±5%", saved as −5 to 5, and the check read only the 5. 4 supplier values ("120/208VAC" with no space, twice; "Less than 4%"; "Less than 54 dBA") failed its stricter parse. Round 1 shows the same pattern (15 of 164). Since 16 Dec the re-check shares one reader of printed numbers with the boundary check. It reads "±5%" as −5 to 5 and "±a to b" as a span, so today it refuses 5 of 200 (Round 1: 6 of 164): the same 4 supplier values, and the spec's "±0.5 to 5.0 Hz" saved as −0.5 to 0.5 Hz, which it should refuse.
- Neither run was changed after it was scored; the table shows the saved 7 Dec runs. Later code was found on or checked against this set (the 8 Dec negation fix; on 16 Dec the re-check and the hand-off rules), so it is no longer blind for any later run.

**Earlier sets, first run and final code.** Graded with today's scorer, so three older figures differ from what we first published (see the note under the table).

| Set | Run | Requirements found, strict (default) | Precision | Verdicts | Dangerous errors, as scored (real) | Quotes re-found |
|---|---|---|---|---|---|---|
| Oregon State University Section 26 36 00 Transfer Switches vs Cummins B-Series, Generac Power Series and Cummins OTPC | Blind, scored once, 29 Nov | 63.5% (79.8%) | 81.5% | 59.0% | 0 (0) | 139 of 140 |
| | Final code, 7 Dec; no longer blind | 75.0% (87.5%) | 74.3% | 68.1% | 1 (0) | 166 of 166 |
| Virginia Railway Express 60 kW generator vs Generac MDG75DF4 and Atlas Copco QAS 70 (practice) | Live, 28 Nov | 89.0% (93.5%) | 80.5% | 79.1% | 2 (2) | 339 of 339 |
| | Final code, 7 Dec | 93.9% (95.5%) | 61.1% | 83.2% | 2 (0) | 491 of 491 |
| | Review fixes, 8 Dec | 93.1% (94.7%) | 60.6% | 83.3% | 2 (0) | 490 of 490 |
| Burlington Electric S0110 pad-mounted transformer vs CWS 750 kVA (practice) | Model answers from 27 Nov | 77.4% (81.1%) | 67.2% | 89.5% | 0 (0) | 142 of 142 |
| | Final code, 7 Dec | 84.0% (84.0%) | 55.6% | 93.3% | 0 (0) | 181 of 181 |

A dangerous error now also counts an item the labels call unclear that Interlock marks "complies". That gives the generator set's live run 2, both real ("Run Time" on a controller display read as a run time meter; paralleling offered only as a configurable option), where we first published 0. A bare `in` in a label now means inches, which moves the transformer set's recall from 78.3% to 81.1%. On 8 Dec a strict comparison such as "less than 70 degrees F" stopped being read as "=" and now goes to a person; the generator labels keep two of those as "= 70", so its recall moved from 95.5% to 94.7%. Since 16 Dec a printed "VAC" satisfies a claimed V, so the blind transfer-switch run re-finds 139 of 140 quotes, where we first published 138 (see below). The final-code errors scored on the transfer-switch and generator sets are the grading artefact above; each is listed in [`eval/evidence/README.md`](eval/evidence/README.md).

**The first blind set** (29 Nov) is a different kind of equipment, chosen after the code was frozen. Interlock had never run on these four documents. The labels were drafted from the PDFs before any run, every row was reviewed against the PDFs with AI assistance, and Riddhi Kumari confirmed the review (`DATA.md`). It was scored once, at commit `f7747de` (pinned in `eval/gold/ats_osu/set.json`); its first row in the table above gives those numbers, unchanged except for the strict figure beside them and the quote count.

- **What held:** 0 dangerous errors on 249 labelled findings. Nothing the labels say is unmet was marked "complies".
- **Verdicts, 59.0% (147 of 249):** the errors lean cautious. Of 48 findings the labels say comply, 26 went to a person, 16 were called missing and 5 were cleared, so a buyer still reviews most compliant items by hand. 41 items the labels call `unclear`, mostly a feature offered only as a catalogue option, were called `missing`.
- **Quotes, 138 of 140 as scored, 139 of 140 today:** one bug, caught by the independent re-check. Generac's "Up to 600 VAC" was read as a 600 V rating and marked `deviates` against the 480 V requirement; it is a maximum, so 480 V complies. Both cites of that value failed the re-check when scored. Today's re-check accepts a printed VAC as V, so the package rating's cite (600 V) now passes; the finding's cite, saved with the value "Up to 600", still fails.
- **Confidence did not carry over** from the generator set. Hand-offs were right 39% of the time where they state 15%. Answers stated at about 0.80 were right 66% of the time.
- **Strict matching, reported beside the frozen numbers.** The default grader can credit one long prediction for gold rows on an adjacent page or in another assembly. With `eval/scorecard.py --strict` (same page, conflicting section context rejected, no prediction credited twice), the blind run's recall is 63.5% (66 of 104) instead of 79.8%, and verdicts are 60.6% of 198 matched findings; on the practice run, recall is 89.0% (219 of 246) and verdicts 81.1% of 438. The table above keeps the default matcher, as scored.

We report these as scored. Fixes made after this point are reported beside them, never in their place.

**After fixes (29 Nov, the same recorded model answers; the set is no longer blind):** verdicts **62.7%**, 0 dangerous errors, **142 of 142** quotes re-found. Five general rules, each checked first on the practice sets, where none changed a result: a property offered only as an option goes to a person instead of being called missing; a value deferred to the drawings goes to a person; "up to 600 VAC" is a maximum rating; a 50/60 Hz rating meets 60 Hz; an adjustable range that covers the required range complies. 9 blind findings now match the labels and none stopped matching. Most of the remaining gap is items a careful reviewer called `unclear` that Interlock calls `missing` ("TCP/IP communications" for an Ethernet requirement): a buyer asks the supplier either way.

A dangerous error is a requirement the labels say is not met that Interlock marks "complies". Before the 28 Nov changes there were 2 on the practice set and 1 on the blind set. The practice errors were model readings of a related property ("LCD ALARM INDICATION" read as a low-battery alarm), which the property rule above now refers to a person. The blind error was a scoring mistake: our grader had paired the label "self-cooled" with Interlock's correct "mineral oil" finding from the same sentence. The trade-off is measured: on the live run, 9 findings that were right now go to a person instead.

The transformer set was the first blind set; it has been scored more than once, so it is now a second practice set. **On real specs, recall and precision are below target.** Most of the remaining misses are a property stated in other words ("Paper Element Air Filter" for a dry-type air cleaner). A second look at those lines found 8 of 27, but the property rule correctly would not accept a one-word match, so we kept dangerous errors at 0 and did not ship it.

Since 16 Dec, when a supplier's quote is compared with a requirement, a "±a to b" tolerance span goes to a person instead of being decided, and so does a ceiling written after the number ("250 VAC maximum") when reading it as a ceiling would change the verdict (and in a few mixed cases, such as two candidates where one is a ceiling, even when it would not); otherwise the verdict stands. Spec requirements and the package ratings used by interface screens are read as before. In a replay of all six labelled sets from cached answers (some answers were missing on the real sets, so only the findings that replayed are compared), this removed one dangerous error on ats_osu, where the rule was found (that set is no longer blind), and no finding that matched its label stopped matching (`eval/evidence/b6_regression/`). The tables above are the saved runs, not this replay.

**Live, through the UI, as a judge would run it.** We ran the EBMUD RFQ 2406 transformer and switchboard specs (pp. 85–103) against a public Xenerpower 1,500 kVA data sheet on the New project page. The whole project cost USD 0.258 and took 237 s. It accounted for 401 of 401 text units, returned 312 requirements (63 numeric) and referred 19 to a person with reasons. It also rejected 7 model quotes that were not on their page. That run found two gaps in our code, both fixed with tests the same day, and left fault duty indeterminate. Re-run on the same recorded answers, fault duty came out at 1,804.2 A ÷ 5.175% = 34.9 kA against the RFQ's 65 kA minimum, a PASS, with 369 of 369 quotes re-found. With the final code and fresh model answers (7 Dec, USD 0.33, 272 s): 440 requirements from the same 401 text units, 508 of 508 quotes re-found, and the same 34.9 kA PASS.

**Beyond electrical.** The document agents do not depend on equipment type. Only the interface rules know about transformers.

| Document | Text units | Requirements (numeric) | Quotes re-found | Referred to a person | Cost, time |
|---|---|---|---|---|---|
| EBMUD RFQ 2406 pp. 48–84: seismic, epoxy-bonded rebar, anchoring | 769 of 769 | 393 (21) | 393 of 393 | 52 | $0.255, 190 s |
| City of Winnipeg 45-2012, Section 23 21 23 Hydronic Pumps (metric + imperial, pump schedule) | 226 of 226 | 167 (14) | 167 of 167 | 59 | $0.098, 141 s |

**Against a real engineer's study.** The Rockford Public Schools bid set gives 28.71 kA for its 1,500 kVA, 480 V transformer (pp. 24, 26). The set prints no impedance, so we assumed the common 5.75% and a liquid-filled unit (IEEE C57.12.00 −7.5% tolerance; a dry-type unit would use −10%). Our screen gives 31.4 kA at nominal impedance and 33.9 kA at the tolerance limit, above the engineer's figure: the direction a screen should err. This is one comparison, and the screen leaves out motor contribution, so it does not show that the screen always comes out high.

## Operations and security

- **Tracing.** Every tool call gets an id, and every model call made under it carries that id, worker threads included. The Runs page shows each run as a timeline: tool, output file, seconds, model calls, tokens and cost. Traces hold ids, hashes, tokens, time, cost and errors only. They never hold prompts or document text, and API keys are redacted.
- **MCP contract tests** (`tests/test_server.py`, run in CI). An official MCP client connects in memory, over stdio and over streamable HTTP. It lists the 12 tools, checks that each publishes an output schema, calls each one, and validates the reply against `schema.py`. A failing tool returns a structured error, and the session continues. The config JSON in this README is launched exactly as written. HTTP keeps the SDK's DNS-rebinding protection.
- **File boundaries.** Over MCP the server reads documents and manifests only from the data folder and the folders listed in `INTERLOCK_ALLOWED_DIRS`; a manifest outside them is refused before it is opened, and a manifest's labelled-set folder must sit beside it, in `eval/gold`, or in those roots. Keep allowed folders on local drives: the server does not check the setting itself, but a UNC path to a document is refused even inside an allowed folder. A UNC path (`\\host\share`), a device path (`\\?\`) or a drive-relative path (`C:x`) is refused on its spelling, before anything opens it, because on Windows opening a UNC path can send the account's NTLM hash to that host. The same check covers documents, folders, manifests, output folders, libraries and the UI's file route. The local CLI trusts the manifest path you give it. The UI writes the project manifest itself and accepts only files uploaded to that project. Each upload is checked as it arrives. Removed files go to `data/trash/`, never straight to deletion.
- **Scanned pages.** An image-only page is read by OCR (PyMuPDF with Tesseract, English; installed in the Docker image; up to `INTERLOCK_OCR_MAX_PAGES` pages per document, `INTERLOCK_OCR=0` turns it off). Code never clears a finding from an OCR'd page: it goes to a person with the suggested verdict and the quote highlighted on the page image. A value not found on such a page is never called missing either: that goes to a person too.
- **Supply chain.** CI actions are pinned to commit SHAs. CI runs ruff, mypy, the test suite (about 4,400 tests; a few skip without local source PDFs), the offline demo replay with its scorecard, the Docker path, and the UI checks and build, on every push, with no secrets.

## Models, cost and speed

Measured with `gpt-6.1-terra` through an OpenAI-compatible endpoint at $1.00 / $5.00 per million input / output tokens:

| Run | Cost | Time |
|---|---|---|
| Whole demo project as first recorded, live, 7 Dec (8 documents, 30 pages, 216 findings) | $0.152 | 174 s |
| Whole demo project, replayed (the project step; `replay_demo.py` with its scorecard takes about 10 s) | $0 | 4 to 9 s (8.3 s on 16 Dec, with the equivalents and recovery steps) |
| New project in the UI: EBMUD pp. 85–103 + one data sheet, live | $0.258 | 237 s |
| The same project with the final code, live | $0.33 | 272 s |
| Blind UPS set with the final code, live: spec pp. 2–5 + two data sheets | $0.22 | 146 s |
| Practice set, live: VRE spec pp. 1–10 + two data sheets (544 findings emitted, 460 scored against labels) | $0.58 | 245 s |
| Blind set, live: OSU spec pp. 1–4 + three data sheets (312 labelled rows; 243 findings emitted, 249 scored) | $0.41 | 146 s |
| `extract_requirements`, 19 pages / 401 text units | $0.171 | 149 s |
| `check_submittal`, one supplier document | about $0.020 | about 56 s |
| `build_package`, one document | about $0.004 | about 13 s |
| Interfaces, changes, leveling, dates | $0 (code only) | under 1 s |

Model calls run in parallel (`INTERLOCK_CONCURRENCY`, default 4). Answers are cached by request, so re-running unchanged documents costs nothing. Native clients for OpenAI, Anthropic and Gemini are included. Only the OpenAI-compatible path has been measured, both in the cloud and with a local model.

<details>
<summary><b>Private deployment: an open-weight model, with no data leaving the machine</b></summary>

Interlock runs against any OpenAI-compatible server, so a local [Ollama](https://github.com/ollama/ollama) works with no code change. Set `INTERLOCK_PRIVATE=1` and Interlock refuses any model endpoint that is not on this machine or a private network, with no fallback to a cloud provider; `GET /api/config` reports the mode. `docker compose --profile private up --build private` starts the UI and Ollama on an internal network with this set. `scripts/local_llm.py` keeps Ollama's binary, models, keys, temp files and log inside `.local-llm/` (gitignored), and the server binds to 127.0.0.1 only.

```bash
# once: unzip the Ollama build into .local-llm/ollama/, then
uv run python scripts/local_llm.py serve                     # leave running
uv run python scripts/local_llm.py pull qwen3.5:9b-q4_K_M    # 6.6 GB, Apache 2.0
```

```bash
INTERLOCK_PROVIDER=openai
INTERLOCK_BASE_URL=http://127.0.0.1:11434/v1
INTERLOCK_MODEL=qwen3.5:9b-q4_K_M
INTERLOCK_API_KEY=ollama                 # Ollama ignores it; the client needs a value
INTERLOCK_REASONING_EFFORT=none          # without it the model "thinks" ~14k tokens per call
```

Measured on 25 Nov, before that day's fixes, on an RTX 5060 Ti 16 GB with `qwen3.5:9b-q4_K_M`, using the same manifests and scorecard:

| Set | Recall | Precision | Verdicts | Dangerous errors | Quotes re-found | Time |
|---|---|---|---|---|---|---|
| Demo | 73.2% | 95.3% | 97.9% | 0 | 334 of 334 | 354 s |
| Practice | 57.7% | 85.4% | 61.3% | 1 | 170 of 170 | 973 s |
| Blind | 54.7% | 60.7% | 77.6% | 0 | 95 of 95 | 361 s |

The local model finds roughly 20–35 points fewer requirements than the cloud model. The parts that code owns do not change. Every quote is still re-found on its page, and code does not fill in what the model misses: it is reported missing or goes to a person. On the demo, it missed the switchboard's 65 kA rating, so fault duty came back INDETERMINATE instead of PASS, and the award went to a person. Use it where documents cannot leave the building, and expect a longer "needs a person" list.

</details>

## What it does not do

- It does not replace a fault study, an arc-flash study or an engineer's review. Interface results are screens with stated assumptions.
- It reads scanned pages by OCR but never clears a finding from them: a person confirms each one on the page image.
- It does not read one-line diagrams. Links between packages come from the caller or from quoted spec text.
- It does not apply addenda written as instructions ("change 5.75% to 5.5%"). It flags them.
- It does not forecast lead times. `estimate_lead_time` checks a supplier quote or reports weeks from published sources up to 365 days old, and only a verified supplier quote counts as firm. It finds alternative products only in a library of data sheets you supply, and a match is a candidate for an engineer, not an approval.
- It does not convert Fahrenheit. Those comparisons go to a person. Bids in different currencies go to a person unless the caller passes exchange rates and a base currency to `level_bids`. A rate counts only with a quote that prints it on a document or a named approver and date (an approved rate is an estimate: confidence 0.75 and a ±5% range in the sensitivity test). It must be dated within 7 days of the decision date. A web address alone does not count, and no rate is ever fetched. Every converted total shows its calculation, for example "EUR 100,000 × 1.0832 (rate 2026-12-07, rates.pdf p1) = USD 108,320.00".
- A strict comparison ("less than 6 %", "exceeds 40 C") has no operator in the contract, so it goes to a person. Since 8 Dec this includes a quote that starts after a negation ("exceed 54 dBA" from "shall not exceed 54 dBA"), found on the blind UPS set; the dated blind runs predate the fix and still show that error.
- On real specs, recall and precision are below target. A property stated in other words is still often reported missing. One row per listed item means more rows for a reviewer.
- Confidence is not calibrated across equipment types: hand-offs and model readings on transfer switches and UPS units were right at different rates than on generators.
- The rules have been checked against public sources only. No engineer has reviewed them.
- Known ways a wrong "complies" can still get through, found by adversarial tests on 16 Dec and not yet fixed (none is known to fire on the demo or the labelled sets): a ceiling written before the number on a test or clamping voltage ("Clamping voltage: maximum 1200 V") is read as the equipment's rating; a model quote cut short before the word "max" hides the ceiling; one end of a range ("480-600 V max") is accepted against an exact requirement; a unit the parser does not know at the end of a range ("5000 mHz") is dropped; and "Maximum 1.001 kV" read in volts is not seen as a maximum. The dangerous errors Interlock has made on the labelled sets are counted above; it does not claim it cannot make one.

## Repository

```
src/interlock/   transports: server (MCP + CLI), api (HTTP for the UI)
                 orchestration: service · run storage: runs · manifests: manifest
                 specialists: extract, submittal, interfaces, changes, leveling, dates,
                 lead_time, discovery, recovery
                 shared core: schema (data contract), config, paths, docs, units, evidence,
                 reverify, inputs, plain, llm + providers, trace, review, export
ui/src/          React + TypeScript review UI
eval/            scorecard.py, judge_card.py, reverify.py, corruption.py, discovery_control.py,
                 LABELS.md, gold/, evidence/
examples/demo/   sample documents (ours), project.json, schedule CSV, offers/, contract/,
                 library/ (SAMPLE sheets), recorded model answers
scripts/         fetch_data.py, record_demo.py, replay_demo.py, refresh_fixture.py, local_llm.py
tests/           about 4,400 tests, one file per module
```

- [ARCHITECTURE.md](ARCHITECTURE.md): how the pieces fit, where state lives, how errors travel, and every setting and HTTP route.
- [DATA.md](DATA.md): data sources. `scripts/fetch_data.py` fetches the public test PDFs and checks them against recorded SHA-256 hashes.

## License

Apache License 2.0. See [LICENSE](LICENSE). The public documents in `data/` keep their owners' terms (see `DATA.md`). The hackathon IP terms have not been published yet.
