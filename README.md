<div align="center">

<img alt="Interlock: packages pass alone, Interlock checks them together. A transformer and a switchboard from two suppliers, joined by a cable arcing at the fault duty of 67.8 kA into a 65 kA board." src="docs/img/00-cover.jpg" width="100%">

# Interlock

**Evidence-bound procurement agents for Amber.**
Interlock checks every supplier package against the spec, then checks the packages *against each other*, and names the approved design assumption a new submittal breaks. Every value carries its document, page and exact quote.

[![CI](https://github.com/Akashog123/interlock/actions/workflows/ci.yml/badge.svg)](https://github.com/Akashog123/interlock/actions/workflows/ci.yml)
![Python 3.12](https://img.shields.io/badge/python-3.12-3776AB)
![MCP: 10 tools](https://img.shields.io/badge/MCP-10%20tools-111111)
![Tests: 2,585](https://img.shields.io/badge/tests-2%2C585-2ea44f)
[![License: Apache 2.0](https://img.shields.io/badge/license-Apache%202.0-lightgrey)](LICENSE)

Kaya AI Grand Challenge, Edition 2 · Track 03 (Vertical Agents) · Students division
Akash O G, Riddhi Kumari, Kashmira Matale (IIT Madras)

</div>

> **Every package passed its own check. Here is the one that breaks the design, the page it's on, and the study that now needs updating.**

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
| **When it doubts** | It stops and refers the item to a person, with what to check. It never guesses a number. |
| **Proof** | On a blind set Interlock had never seen (a transfer-switch spec and three supplier data sheets, scored once): **0 dangerous errors** (no deviation or missing item marked "complies") in 249 labelled findings and 138 of 140 quotes re-found, but only 59% of verdicts match the labels: it errs toward asking a person. On the practice set: 0 dangerous errors, 339 of 339 quotes, 79.1% of verdicts. Demo: 496 of 496 quotes, interface arithmetic 100% against hand calculation. |
| **Try it** | `uv sync && uv run python scripts/replay_demo.py`. No API key, about 30 s. |

## The problem

On a data center job, the transformer and the switchboard often come from different suppliers. A public RFQ says so outright: the two bids "will be considered and awarded separately" (EBMUD RFQ 2406, p. 3). Each submittal is checked against its own section of the spec. **The interface between them has no owner.**

The bundled demo shows the failure. The spec asks for a 3,000 kVA, 480 V transformer with at least 5.75% impedance, feeding a 65 kA switchboard. After a supply problem, the supplier substitutes a unit at 5.75% nominal. On its own, the unit complies. Its submittal commits to natural ester insulating fluid, so the unit is liquid-filled, and IEEE C57.12.00's −7.5% impedance tolerance applies. The fault current at the switchboard can then reach:

```
3,608 A ÷ 5.319 % = 67.8 kA   >   65 kA switchboard rating
```

Interlock flags this as **INVESTIGATE**. It quotes both values with their pages, shows the arithmetic, and drafts the request to update the fault study. Construction is a fixed phrase, so code reads it from the submittal itself instead of trusting the model to point at it. When the pages state it two ways, a person decides. When a submittal does not state its construction, the screen uses the wider −10% of UL 1561 dry-type units.

**Interlock screens. A person decides.**

## Quick start

Needs Python 3.12 and [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/Akashog123/interlock && cd interlock
uv sync
```

### 1. See it work: no model, no key (about 30 s)

```bash
uv run python scripts/replay_demo.py
```

This replays the bundled demo from recorded model answers (the model is named in `examples/demo/recorded_cache/RECORDING.json`), then scores the run against hand-checked labels. The output is labelled as a replay. New documents need a model.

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

Or use the review UI with no JSON at all: build it once (`cd ui && npm ci && npm run build`), run `uv run interlock ui`, open http://127.0.0.1:8770 and choose **New project**. Upload the spec, add one package per piece of equipment bought on its own, connect which feeds which, and press **Run project**.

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
    I & X & L & D --> O[Results + Excel report]
    O --> V{{Independent re-check<br/>every quote re-found on its page}}
    V --> H[Needs a person<br/>named decisions]
```

### Design principles

1. **The model proposes. Code decides the numbers.** The model reads the documents and proposes values and quotes. Code makes every numeric comparison, every interface calculation, every date and the award rule. The model is never asked whether a number complies or whether two packages fit. A requirement written in words ("furnish lifting lugs") is judged by the model, from a quote that code has found on the page. Those findings carry lower confidence and `decided_by: "model"`, so a reviewer can filter for them (148 of 210 findings in the demo).
2. **No value without its quote.** A quote must be on its cited page as whole tokens. "5.75 %" cut out of "15.75 %" is not on the page. It must also contain the value after unit conversion. A bare number in a table takes only the unit tied to it, so "Weight (kg) 75" is never 75 mm. A range such as "25 to 65 kA" never becomes one rating. Anything else is rejected and counted. The service re-checks every quote at the tool boundary and never trusts a "verified" flag it receives. After each run, a separate check that shares no matcher code re-finds every quote.
3. **Coverage is counted, not estimated.** Every sentence, list item and table row in the page range gets an id, and the model must classify each one. The output reports "N of N text units accounted for".
4. **Doubt goes to a person.** These all come back as `needs_human` or `INDETERMINATE`, each with what to check:
   - a missing value, an unknown unit, or a page with no text layer;
   - candidate values that disagree (nominal 5.75% and tested 5.50%);
   - a value negated in its own sentence ("is not rated 65 kA");
   - a standard denied after its name ("UL 891 certification is not provided");
   - a "shall" sentence the model did not extract;
   - an instruction-style addendum.
5. **Every output states its confidence, measured against checked labels.** Confidence is 0.95 when code computed the value from verified inputs and 0.70 for words read by the model. A hand-off states 0.15: it gives no answer, and on our labelled sets a careful reader also could not decide 13% of the items Interlock hands off (13 of 98). Each number is the chance that the stated verdict is right, not a grade of the equipment: a held award or an INDETERMINATE screen states 0.95 because code is sure a person must look, not because anything passed. Calibration is measured on supplier findings only. On the live practice run, findings stated around 0.80 were right 86% of the time; on the blind transfer-switch set, 66%, so calibration does not yet carry across equipment types.
6. **Every decision has a name.** A person accepts or overrides a finding (an override needs a reason) or resolves an open item. Each decision is saved in `reviews.jsonl` with the time and the reviewer's name. The server refuses a decision without one.
7. **Cost is never shown as free by mistake.** When no price is configured for the model, the run reports the cost as unknown, not $0.
8. **A model "complies" must name the property.** When the model reads a requirement in words as met, the quote must restate the requirement or name its property, not just its topic. "LCD ALARM INDICATION" does not show a low-battery alarm, so that finding goes to a person. A feature the quote itself marks as an option ("PMG available as an option") is not read as standard, and the model never decides a number. An option shown only by a section heading is handed off too: the governing heading above the quoted line is read, so Generac's "Paralleling Capability" under Configurable Options goes to a person. A quote that excludes the property ("factory witness testing is excluded", "by others") never supports "complies", and a value labelled as another rating of the same unit (a breaker's frame size for its continuous current) goes to a person.

<table>
<tr>
<td width="50%"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/img/06-compliance-dev-dark.png"><img alt="Compliance screen: one finding per requirement, with the supplier's quote and page" src="docs/img/06-compliance-dev-light.png"></picture><br><sub>Compliance: one finding per requirement, each quoted.</sub></td>
<td width="50%"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/img/01-overview-dark.png"><img alt="Overview screen of a project run" src="docs/img/01-overview-light.png"></picture><br><sub>Overview: what needs a person, first.</sub></td>
</tr>
</table>

## The tools

All 10 tools return pydantic models with JSON schemas (`src/interlock/schema.py`), so one tool's output feeds the next tool's input.

| Tool | Takes | Returns |
|---|---|---|
| `extract_requirements` | A spec PDF and page range | Every requirement with its quote and page. Numeric ones get operator, value and unit. Coverage: "N of N text units accounted for" |
| `check_submittal` | Requirements, a supplier document, the package | One finding per requirement: complies, deviates, missing or needs_human, with the supplier's quote and page |
| `build_package` | A document and package type | Only the ratings whose quotes were verified on the page |
| `check_interfaces` | Package ratings and which package feeds which | Seven cross-package screens (PASS, INVESTIGATE or INDETERMINATE) with both quotes, the arithmetic, the assumptions, and a drafted study-update request |
| `check_changes` | Two versions of a document, earlier findings and screens | What changed, which findings went stale, and a re-run of only the screens a changed value touches, also across manufacturers |
| `level_bids` | Requirements, bids with cited prices and lead times, findings per bidder | A requirement × bidder table and a delivery row, then either a recommended award with cited reasons or the open items that block one. If any part of the spec went unchecked, or a spec revision changed or added requirements after the bids were checked, the award waits for a person |
| `date_consequence` | Required-on-site date, cited lead time, review period, open findings | Submit-by and approve-by dates and spare days, with a status of on_track, at_risk or past_order_by. Open findings add `resubmittal_cycles` revise-and-resubmit rounds (default 1: they are resolved together in one resubmittal) |
| `run_project` | A JSON project manifest (and an optional `offset` for the next page of open items) | All of the above, saved as JSON plus an Excel report. The reply carries `results`, so a client with no file access can answer from it |
| `list_documents` | A folder (allowed folders only) | The PDFs in it: pages, pages with no text layer, and the first line of each |
| `check_documents` | A spec, packages with their submittals, and the links | The same as `run_project`, with no manifest to write. Links are never guessed |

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

Only `spec` is required. Document names are relative to the manifest's folder. Package types: transformer, switchboard, switchgear, panelboard, ups, chiller, feeder, generator, utility, ats, other. `spec_section` is a word from the package's heading in the spec. A requirement goes to a package by the nearest heading that contains that word. Requirements before any matching heading are reported as not checked. Quoted prices and lead times are verified on their page before use. `examples/demo/project.json` is a complete example.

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

The demo uses eight sample PDFs that we wrote, with every page marked as a sample. The labels come from the same data and were checked by hand. Scored by `eval/scorecard.py`; re-run on 28 Nov with `scripts/replay_demo.py`:

| Outcome | Result | Target |
|---|---|---|
| Requirements found (recall) | 100% | ≥ 95% |
| Requirements not invented (precision) | 90.3% | ≥ 90% |
| Verdict accuracy | 100% | ≥ 90% |
| **Deviations marked "complies"** | **0** | 0 |
| Interface screens vs hand calculation (6 synthetic cases across 3 of the 7 rules) | 100% | 100% |
| Changes found (precision / recall) | 100% / 100% | ≥ 90% |
| Findings a revision makes stale, flagged | 3 of 3 | all |
| Award state and bidder | 100% | 100% |
| **Quotes re-found on their page** | **496 of 496** | all |
| Adversarial inputs (prompt injection in a bid, blank page) | 100% handled | 100% |
| Confidence reliability | not scored: findings stated at 0.70 were right 100% of the time | within 10 points, on real labels only |

These numbers show that the pipeline works as designed on documents we wrote. They are not accuracy on real documents. For that, see the next section. Calibration is scored only on real labels: documents we wrote are clean by construction, so their reliability table says nothing about real data sheets.

### Real public documents

Every number in this section can be re-graded from a clone: the saved runs are in [`eval/evidence/`](eval/evidence/README.md), with the exact command for each.

The labels were drafted from the PDFs before any Interlock run and checked by our team on 24 Nov. The check was tool-assisted: a script found every quote on its page and scanned the supplier PDFs for contradictions, and a person decided every disputed row (27 practice, 10 blind). On 28 Nov a written rule settled what a silent data sheet means: if it says nothing about the property, the verdict is `missing` (`eval/LABELS.md`, applied from each label's own reason, never from Interlock's output). `DATA.md` records both steps.

| Set | Recall | Precision | Verdicts | **Dangerous errors** | Quotes re-found | Confidence |
|---|---|---|---|---|---|---|
| **Blind**: Oregon State University Section 26 36 00 Transfer Switches vs Cummins B-Series, Generac Power Series and Cummins OTPC data sheets. Scored once, 29 Nov, fresh model answers: USD 0.41, 146 s | 79.8% | 81.5% | **59.0%** | **0** | 138 of 140 | **not calibrated** |
| Practice: Virginia Railway Express 60 kW generator spec vs Generac MDG75DF4 and Atlas Copco QAS 70. Live run, 28 Nov, fresh model answers, graded with the current labels: USD 0.58, 245 s | 93.5% | 80.5% | 79.1% | **0** | 339 of 339 | over-confident live (hand-offs stated 0.30, right 15%); calibrated on the same answers after hand-offs moved to 0.15 |
| Second practice set: Burlington Electric S0110 pad-mounted transformer vs CWS 750 kVA. Model answers from 27 Nov, checked with the current code and labels | 78.3% | 64.8% | 89.2% | **0** | 142 of 142 | 83 findings: too few to call |

**The blind set** is a different kind of equipment, chosen after the code was frozen. Interlock had never run on these four documents. The labels were drafted from the PDFs before any run, every row was reviewed against the PDFs with AI assistance, and Riddhi Kumari confirmed the review (`DATA.md`). It was scored once, at commit `f7747de` (pinned in `eval/gold/ats_osu/set.json`), and these are those numbers, unchanged.

- **What held:** 0 dangerous errors on 249 labelled findings. Nothing the labels say is unmet was marked "complies".
- **Verdicts, 59.0% (147 of 249):** the errors lean cautious. Of 48 findings the labels say comply, 26 went to a person, 16 were called missing and 5 were cleared, so a buyer still reviews most compliant items by hand. 41 items the labels call `unclear`, mostly a feature offered only as a catalogue option, were called `missing`.
- **Quotes, 138 of 140:** one bug, caught by the independent re-check. Generac's "Up to 600 VAC" was read as a 600 V rating and marked `deviates` against the 480 V requirement; it is a maximum, so 480 V complies. Both cites of that value failed the re-check, as they should.
- **Confidence did not carry over** from the generator set. Hand-offs were right 39% of the time where they state 15%. Answers stated at about 0.80 were right 66% of the time.
- **Strict matching, reported beside the frozen numbers.** The default grader can credit one long prediction for gold rows on an adjacent page or in another assembly. With `eval/scorecard.py --strict` (same page, conflicting section context rejected, no prediction credited twice), the blind run's recall is 63.5% (66 of 104) instead of 79.8%, and verdicts are 60.6% of 198 matched findings; on the practice run, recall is 89.0% (219 of 246) and verdicts 81.1% of 438. The table above keeps the default matcher, as scored.

We report these as scored. Fixes made after this point are reported beside them, never in their place.

**After fixes (29 Nov, the same recorded model answers; the set is no longer blind):** verdicts **62.7%**, 0 dangerous errors, **142 of 142** quotes re-found. Five general rules, each checked first on the practice sets, where none changed a result: a property offered only as an option goes to a person instead of being called missing; a value deferred to the drawings goes to a person; "up to 600 VAC" is a maximum rating; a 50/60 Hz rating meets 60 Hz; an adjustable range that covers the required range complies. 9 blind findings now match the labels and none stopped matching. Most of the remaining gap is items a careful reviewer called `unclear` that Interlock calls `missing` ("TCP/IP communications" for an Ethernet requirement): a buyer asks the supplier either way.

A dangerous error is a requirement the labels say is not met that Interlock marks "complies". Before the 28 Nov changes there were 2 on the practice set and 1 on the blind set. The practice errors were model readings of a related property ("LCD ALARM INDICATION" read as a low-battery alarm), which the property rule above now refers to a person. The blind error was a scoring mistake: our grader had paired the label "self-cooled" with Interlock's correct "mineral oil" finding from the same sentence. The trade-off is measured: on the live run, 9 findings that were right now go to a person instead.

The transformer set was the first blind set; it has been scored more than once, so it is now a second practice set. **On real specs, recall and precision are below target.** Most of the remaining misses are a property stated in other words ("Paper Element Air Filter" for a dry-type air cleaner). A second look at those lines found 8 of 27, but the property rule correctly would not accept a one-word match, so we kept dangerous errors at 0 and did not ship it.

**Live, through the UI, as a judge would run it.** We ran the EBMUD RFQ 2406 transformer and switchboard specs (pp. 85–103) against a public Xenerpower 1,500 kVA data sheet on the New project page. The whole project cost USD 0.258 and took 237 s. It accounted for 401 of 401 text units, returned 312 requirements (63 numeric) and referred 19 to a person with reasons. It also rejected 7 model quotes that were not on their page. That run found two gaps in our code, both fixed with tests the same day, and left fault duty indeterminate. Re-run on the same recorded answers, fault duty came out at 1,804.2 A ÷ 5.175% = 34.9 kA against the RFQ's 65 kA minimum, a PASS, with 369 of 369 quotes re-found.

**Beyond electrical.** The document agents do not depend on equipment type. Only the interface rules know about transformers.

| Document | Text units | Requirements (numeric) | Quotes re-found | Referred to a person | Cost, time |
|---|---|---|---|---|---|
| EBMUD RFQ 2406 pp. 48–84: seismic, epoxy-bonded rebar, anchoring | 769 of 769 | 393 (21) | 393 of 393 | 52 | $0.255, 190 s |
| City of Winnipeg 45-2012, Section 23 21 23 Hydronic Pumps (metric + imperial, pump schedule) | 226 of 226 | 167 (14) | 167 of 167 | 59 | $0.098, 141 s |

**Against a real engineer's study.** The Rockford Public Schools bid set gives 28.71 kA for its 1,500 kVA, 480 V transformer (pp. 24, 26). The set prints no impedance, so we assumed the common 5.75% and a liquid-filled unit (IEEE C57.12.00 −7.5% tolerance; a dry-type unit would use −10%). Our screen gives 31.4 kA at nominal impedance and 33.9 kA at the tolerance limit, above the engineer's figure: the direction a screen should err. This is one comparison, and the screen leaves out motor contribution, so it does not show that the screen always comes out high.

## Operations and security

- **Tracing.** Every tool call gets an id, and every model call made under it carries that id, worker threads included. The Runs page shows each run as a timeline: tool, output file, seconds, model calls, tokens and cost. Traces hold ids, hashes, tokens, time, cost and errors only. They never hold prompts or document text, and API keys are redacted.
- **MCP contract tests** (`tests/test_server.py`, run in CI). An official MCP client connects in memory, over stdio and over streamable HTTP. It lists the 10 tools, checks that each publishes an output schema, calls each one, and validates the reply against `schema.py`. A failing tool returns a structured error, and the session continues. The config JSON in this README is launched exactly as written. HTTP keeps the SDK's DNS-rebinding protection.
- **File boundaries.** Over MCP the server reads documents and manifests only from the data folder and the folders listed in `INTERLOCK_ALLOWED_DIRS`; a manifest outside them is refused before it is opened, and a manifest's labelled-set folder must sit beside it, in `eval/gold`, or in those roots. The local CLI trusts the manifest path you give it. It writes the project manifest itself and accepts only files uploaded to that project. Each upload is checked as it arrives. Removed files go to `data/trash/`, never straight to deletion.
- **Supply chain.** CI actions are pinned to commit SHAs. CI runs ruff, mypy, 2,585 tests, the offline demo replay with its scorecard, the Docker path, and the UI checks and build, on every push, with no secrets.

## Models, cost and speed

Measured with `gpt-6.1-terra` through an OpenAI-compatible endpoint at $1.00 / $5.00 per million input / output tokens:

| Run | Cost | Time |
|---|---|---|
| Whole demo project, live (8 documents, 30 pages, 210 findings) | $0.148 | 173 s |
| Whole demo project, replayed | $0 | about 7 s |
| New project in the UI: EBMUD pp. 85–103 + one data sheet, live | $0.258 | 237 s |
| Practice set, live: VRE spec pp. 1–10 + two data sheets (544 findings emitted, 460 scored against labels) | $0.58 | 245 s |
| Blind set, live: OSU spec pp. 1–4 + three data sheets (312 labelled rows; 243 findings emitted, 249 scored) | $0.41 | 146 s |
| `extract_requirements`, 19 pages / 401 text units | $0.171 | 149 s |
| `check_submittal`, one supplier document | about $0.020 | about 56 s |
| `build_package`, one document | about $0.004 | about 13 s |
| Interfaces, changes, leveling, dates | $0 (code only) | under 1 s |

Model calls run in parallel (`INTERLOCK_CONCURRENCY`, default 4). Answers are cached by request, so re-running unchanged documents costs nothing. Native clients for OpenAI, Anthropic and Gemini are included. Only the OpenAI-compatible path has been measured, both in the cloud and with a local model.

<details>
<summary><b>Private deployment: an open-weight model, with no data leaving the machine</b></summary>

Interlock runs against any OpenAI-compatible server, so a local [Ollama](https://github.com/ollama/ollama) works with no code change. `scripts/local_llm.py` keeps Ollama's binary, models, keys, temp files and log inside `.local-llm/` (gitignored), and the server binds to 127.0.0.1 only.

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

The local model finds roughly 20–35 points fewer requirements than the cloud model. The parts that code owns do not change. Every quote is still re-found on its page, and what the model misses goes to a person instead of being guessed. On the demo, it missed the switchboard's 65 kA rating, so fault duty came back INDETERMINATE instead of PASS, and the award went to a person. Use it where documents cannot leave the building, and expect a longer "needs a person" list.

</details>

## What it does not do

- It does not replace a fault study, an arc-flash study or an engineer's review. Interface results are screens with stated assumptions.
- It does not read scanned pages or drawings without a text layer. Those go to a person.
- It does not read one-line diagrams. Links between packages come from the caller or from quoted spec text.
- It does not apply addenda written as instructions ("change 5.75% to 5.5%"). It flags them.
- It does not predict lead times or find alternative products.
- It does not convert Fahrenheit. Those comparisons go to a person.
- On real specs, recall and precision are below target. A property stated in other words is still often reported missing.
- Confidence is calibrated on the practice set but not on the blind set: hand-offs and model readings on transfer switches were right at different rates than on generators.
- The rules have been checked against public sources only. No engineer has reviewed them.

## Repository

```
src/interlock/   transports: server (MCP + CLI), api (HTTP for the UI)
                 orchestration: service · run storage: runs · manifests: manifest
                 specialists: extract, submittal, interfaces, changes, leveling, dates
                 shared core: schema (data contract), config, paths, docs, units, evidence,
                 reverify, inputs, plain, llm + providers, trace, review, export
ui/src/          React + TypeScript review UI
eval/            scorecard.py, reverify.py, LABELS.md, gold/
examples/demo/   sample documents (ours), project.json, recorded model answers
scripts/         fetch_data.py, record_demo.py, replay_demo.py, refresh_fixture.py, local_llm.py
tests/           2,585 tests, one file per module
```

- [ARCHITECTURE.md](ARCHITECTURE.md): how the pieces fit, where state lives, how errors travel, and every setting and HTTP route.
- [DATA.md](DATA.md): data sources. `scripts/fetch_data.py` fetches the public test PDFs and checks them against recorded SHA-256 hashes.

## License

Apache License 2.0. See [LICENSE](LICENSE). The public documents in `data/` keep their owners' terms (see `DATA.md`). The hackathon IP terms have not been published yet.
