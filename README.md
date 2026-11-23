# Interlock

Specialist procurement agents for Amber. Interlock checks each supplier package against the buyer's spec, then checks the packages against each other, and says which approved design assumption a new submittal breaks. Every value comes with the document, page and exact quote it came from. Amber calls it over MCP.

> Every package passed its own check. Here is the one that breaks the design, the page it's on, and the study that now needs updating.

Kaya AI Grand Challenge, Edition 2 · Track 03 (Vertical Agents) · Students division · Team: _names and colleges to be added_

## The problem

On a data center job, the transformer and the switchboard are often bought from different suppliers. A public RFQ says it outright: the two bids "will be considered and awarded separately" (EBMUD RFQ 2406, p. 3). Each supplier's submittal is checked against its own section of the spec. Nobody owns the interface.

Example from the bundled demo: the spec asks for a 3,000 kVA, 480 V transformer with at least 5.75% impedance, feeding a 65 kA switchboard. After a supply problem, the supplier substitutes a unit at 5.75% nominal. It complies with the spec on its own. The submittal commits to natural ester insulating fluid, so the unit is liquid-filled and IEEE C57.12.00's -7.5% impedance tolerance applies (when a submittal does not state its construction, the screen uses the wider -10% of UL 1561 dry-type units). The fault current at the switchboard can then reach 3,608 A ÷ 5.319% = **67.8 kA, above the board's 65 kA rating**. Interlock flags this as INVESTIGATE, quotes both values with their pages, shows the arithmetic, and drafts the request to update the fault study. It screens, and a person decides.

## Run it

Needs Python 3.12 and [uv](https://docs.astral.sh/uv/).

```bash
git clone <this repository> interlock && cd interlock
uv sync
```

**1. See it work without a model or key (about 30 seconds).** Replays the bundled demo from recorded model answers, then scores it against the labels:

```bash
uv run python scripts/replay_demo.py
```

The replay is labelled as a replay. It reuses answers recorded with the model named in `examples/demo/recorded_cache/RECORDING.json`; new documents need a model.

**2. Run it on your own documents.** Copy `.env.example` to `.env` and set a provider:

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

`interlock run` writes one JSON file per step and `interlock_report.xlsx` into the output folder (inside `runs/`).

**3. Connect Amber (or any MCP client).**

```json
{"mcpServers": {"interlock": {"command": "uv", "args": ["--directory", "/path/to/interlock", "run", "interlock", "serve"]}}}
```

Or over HTTP: `uv run interlock serve --http` (binds 127.0.0.1:8765, endpoint `/mcp`).

`python mock_amber.py examples/demo/project.json` starts the server as a subprocess, then plays Amber: it lists the tools, calls them in order over MCP, and narrates the result.

**With Docker instead** (no Python or Node on the host). Measured on our machine (Docker 29.4, 18 Nov): the first image build takes 139 s with no cache; the demo replay then takes about 30 s.

```bash
docker compose --profile demo run --build --rm demo    # replays the recorded demo into runs/demo_replay, then scores it
docker compose up --build ui                           # review UI on http://localhost:8770
```

The `interlock` service serves MCP over HTTP on 127.0.0.1:8765.

## The tools

| Tool | Takes | Returns |
|---|---|---|
| `extract_requirements` | A spec PDF and page range | Every requirement with its quote and page, numeric ones with operator, value and unit. Coverage: "N of N text units accounted for" |
| `check_submittal` | Requirements, a supplier document, the package | One finding per requirement: complies, deviates, missing or needs_human, with the supplier's quote and page. Plus the package's cited ratings |
| `build_package` | A document and package type | Only the ratings whose quotes were verified on the page |
| `check_interfaces` | Package ratings and which feeds which | Seven cross-package screens: PASS, INVESTIGATE or INDETERMINATE, with both quotes, the arithmetic and the assumptions. A draft study-update request when anything needs investigating |
| `check_changes` | Two versions of a document; earlier findings and screens | What changed (layout, value, wording), which findings moved or went stale, and only the screens touched by a changed value re-run (also when a substitution comes on another manufacturer's data sheet). The rest are listed as untouched |
| `level_bids` | Requirements, bids with cited prices and lead times, findings per bidder, optional required-on-site date | A requirement × bidder table, gaps no bidder meets, a delivery row per bidder, and either a recommended award with cited reasons or the open items that block one. When the cheapest eligible bid would be late and a dearer one would not, both options go to a person |
| `date_consequence` | Required-on-site date, cited lead time and the event it counts from, review period, the package's open findings | Each item ranked by urgency: submit-by and approve-by dates, spare days, on_track, at_risk or past_order_by, the drivers with their days, and one action. Each open finding costs a revise-and-resubmit round |
| `run_project` | A JSON project manifest | All of the above in order, saved as JSON plus an Excel report |

All outputs are pydantic models with JSON schemas (`src/interlock/schema.py`), so one tool's output feeds the next tool's input.

## How it decides

- **The model proposes, code decides the numbers.** The model reads documents and proposes values and quotes. Code makes every numeric comparison, every interface calculation, every date and the award rule. The model is never asked whether a number complies or whether two packages fit. A requirement written in words ("furnish lifting lugs") is judged by the model from a quote that code has found on the page; it carries a lower confidence and `decided_by: "model"`, so a reviewer can filter for it. In the demo, 145 of 208 findings are of this kind.
- **Every output states its confidence.** Findings and interface screens as before; requirements 0.90 (numeric, parsed in code) or 0.80 (words); changes, re-pointed findings and dates 0.95 when code computed them from verified inputs, 0.75 for a date whose lead time has no cite, and 0.60 for anything also handed to a person. Finding confidence was set from the checked practice labels: hand-offs 0.30, words read by the model 0.70, "not found" 0.80. On the blind set, findings stated around 0.79 were right 88% of the time. Those stated 0.95 were right 4 of 4. The blind set has fewer than 100 labelled findings, so the scorecard does not yet call confidence calibrated.
- **Cost is never shown as free by mistake.** When a model is called without a configured price, the run says the cost is unknown instead of $0.
- **No value without its quote.** A quote must be on its cited page and must contain the value (numbers compared after unit conversion, token by token, so 5.75 never matches 15.75). Anything else is rejected and counted. The service re-checks every quote again at the tool boundary; it never trusts a "verified" flag it receives.
- **The extractor only classifies text we give it.** Every sentence, list item and table row in the page range gets an id. The model must classify each one, so coverage is counted, not estimated.
- **Doubt goes to a person.** A missing value, an unknown unit, a page with no text layer, conflicting values, a value negated in its own sentence ("is not rated 65 kA"), a standard named only in an exception, a "shall" sentence the model did not extract, an instruction-style addendum or an unrelated "new version" all come back as needs_human or INDETERMINATE, with what to check. New package ratings are still screened: the text comparison and the interface re-run are separate.
- **Interface screens state their assumptions.** Utility treated as unlimited unless its fault level is given; motor contribution not included; three-phase symmetrical only; not valid for arc flash or ground faults. PASS needs a 10% margin below the rating. The margin is our choice: at 4 × motor full-load current and 5.75% impedance it covers running motors up to about half the transformer rating, and a high X/R ratio at a large transformer can use it up. Beyond that, the fault study decides.

| Rule | Check | Basis |
|---|---|---|
| Fault duty | Available fault current at the transformer secondary vs the switchboard's short-circuit rating (NEC 110.9, 110.10) | FLA ÷ Zmin. Tolerance from the construction the submittal states: liquid-immersed, IEEE C57.12.00 (-7.5% above 2.5% Z, else -10%); dry-type, UL 1561 (-10%); not stated, -10%. A guaranteed minimum %Z replaces the tolerance. X/R is not checked |
| Voltage match | Source vs load voltage, phases, frequency | ANSI C84.1 / NEMA MG-1 utilization voltages (460 V motors on 480 V systems); a board's or transfer switch's voltage rating is a maximum (a 600 V board on a 480 V system) |
| Secondary protection | Main breaker vs 125% of transformer secondary current | NEC Table 450.3(A) or 450.3(B), chosen from the quoted primary voltage (over or up to 1000 V); next standard size per NEC 240.6(A) for fuses and fixed-trip breakers only; an adjustable trip counts at its highest setting |
| UPS bypass | Source within the UPS bypass voltage and frequency range; the UPS needs no more wires than the source has (a quoted wye secondary such as 480Y/277 V counts as 4-wire) | UPS data sheet values |
| Chiller feeder | Conductor ampacity ≥ MCA; breaker ≤ MOCP | Chiller data sheet values |
| Generator to transfer switch | Matching voltage, phases and frequency; continuous current and fault current within ratings | Generator full-load current sizing practice. Fault current = FLA ÷ (X″d less 10% tolerance), with X″d moved to the generator's kVA base when the data sheet states its base. Without that base the current is a lower bound: it can show a problem but cannot clear one. UL 1008 withstand and closing rating with our 10% margin; the rating's basis (time-based, specific breaker or fuse) is the engineer's |
| Ground-fault protection | Equipment protection on mains at least 1000 A, above 150 V to ground and at most 1000 V phase-to-phase | NEC 230.95, 215.10 and 240.13 (2023 and 2026 thresholds; under the 2020 NEC, 215.10 stops at 600 V). Solid grounding assumed (a wye rating does not exclude high-resistance grounding, which is exempt); the breaker counts at its highest setting; engineer reviews exceptions |

## Results so far

**Bundled demo.** Eight sample PDFs we wrote, every page marked as a sample. Labels are generated from the same data as the documents and have not yet been checked by a person. Scored by `eval/scorecard.py`:

| Outcome | Result | Target |
|---|---|---|
| Requirements found (recall) | 100% | ≥ 95% |
| Requirements not invented (precision) | 93.3% | ≥ 90% |
| Verdict accuracy | 100% (196 findings) | ≥ 90% |
| Deviations marked "complies" | **0** | 0 |
| Interface screens in the run vs hand calculation | 100% | 100% |
| Changes found (precision / recall) | 100% / 100% | ≥ 90% |
| Earlier findings a revision makes out of date, flagged | 3 of 3 | all |
| Award state and bidder | 100% | 100% |
| Quotes re-found on their page | 461 of 461 | all |
| Adversarial inputs (prompt injection in a bid, blank page) | 100% handled | 100% |

These numbers show the pipeline works as designed on documents we wrote. They are not accuracy on real documents. Every demo scorecard row passes except T2 (confidence): "under-confident: 100% correct where it states 70%". On this set, findings scored 0.70 were right every time.

**Real public documents.** On the EBMUD RFQ 2406 transformer and switchboard specs (pp. 85-103), a live run on 18 Nov accounted for 350 of 350 text units. Re-counted with the current code on the same recorded model answers, it returns 292 requirements (59 numeric), and every one of the 292 quotes is found again on its page by an independent check. It hands 18 items to a person, each with its reason: for example "Six cans of aerosol touch-up paint" (a quantity in words), "at least 8 hours at the maximum operating pressure" (two comparison words compete), and 3 sentences with "shall" or "must" that the model did not extract as requirements. It rejected 4 model quotes that were not verbatim on their page. Our team checked the real-document labels on 24 Nov (`eval/LABELS.md`). The spec's "submit the following" document lists are not counted as requirements. On the practice set (Virginia Railway Express 60 kW generator spec against the Generac MDG75DF4 and Atlas Copco QAS 70 data sheets), the latest live run had requirement recall 93.1%, precision 80.5%, verdicts matching the label 76.9%, 3 dangerous errors and 346/346 quotes re-found. One dangerous error is a scoring artefact: the labels split one sentence into five rows. Two are model readings that change between runs. The blind set (Burlington Electric Department spec S0110, pad-mounted transformer, against a CWS 750 kVA data sheet) was scored once after feature stop on 24 Nov, at a live cost of USD 0.128. It had recall 78.3%, precision 63.5%, verdicts 88.0%, 1 dangerous error and 146/146 quotes re-found. The dangerous error is a pairing artefact: the label "self-cooled" was paired with the tool's "mineral oil" row from the same sentence. The tool's answer for the oil is right.


**Beyond electrical equipment.** The document agents (requirements, compliance, changes, bids, dates) know nothing about transformers; the interface rules do, on purpose. To see how far the rest carries, we ran the extractor live on two non-electrical specs on 18 Nov. Counts are from the current code on the same recorded model answers; cost and time are from the live run:

| Document | Text units | Requirements (numeric) | Quotes re-found | Handed to a person | Cost, time |
|---|---|---|---|---|---|
| EBMUD RFQ 2406 pp. 48-84: seismic qualification, seismic design, epoxy-bonded rebar, anchoring to concrete | 707 of 707 | 379 (20) | 379 of 379 | 51 | $0.238, 192 s |
| City of Winnipeg 45-2012, Section 23 21 23 Hydronic Pumps (metric, imperial in brackets, a pump schedule table) | 226 of 226 | 188 (33) | 188 of 188 | 44 | $0.098, 141 s |

The first pass found two ways a value could come out confidently wrong, both now fixed with tests: millimetres and feet in a model's unit field were read as inches (a regression from our own change that day), and "4,000 volts per mil" was read as 4,000 V. A bare number in a table cell is now checked in the unit printed in its column header, and is rejected if that unit is not on the page. Most of what still goes to a person is a quantity in words, a unit we deliberately do not convert (degrees Fahrenheit, which needs an offset), or a schedule cell printed identically on two rows, where only a person can say which row it is. Interface screens exist only for electrical packages.

The fault-duty screen was checked against a real engineer's study: for the 1,500 kVA, 480 V transformer in the Rockford Public Schools bid set, the engineer's figure is 28.71 kA (pp. 24, 26). The bid set prints no transformer impedance, so we assumed the common 5.75%: our screen then gives 31.4 kA at nominal impedance and 33.9 kA at the tolerance limit. A screen should err in that direction. It covers the transformer's own contribution only, before motor contribution.

## Models, cost and speed

Measured with `gpt-6.1-terra` through an OpenAI-compatible endpoint at $1.00 / $5.00 per million input / output tokens (OpenAI standard pricing):

| Run | Cost | Time |
|---|---|---|
| `extract_requirements`, EBMUD pp. 85-103 (19 pages, 350 text units) | $0.153 | 158 s |
| `extract_requirements`, demo spec (6 pages) | $0.025 | 50 s |
| `check_submittal`, one supplier document | about $0.020 | about 56 s |
| `build_package`, one document | about $0.004 | about 13 s |
| Interfaces, changes, leveling, dates | $0 (code only) | under 1 s |
| Whole demo project, live (recorded 24 Nov) | $0.146 | 183 s |
| Whole demo project, replayed | $0 | about 7 s |

**What 183 seconds covers.** Re-recorded live on 24 Nov for USD 0.146 with 26 recorded answers, the demo replays offline with no key. The live demo run read 8 documents (30 pages): it extracted 60 requirements from the spec, checked 6 supplier documents against them (208 findings, each with its quote), screened the transformer–switchboard connection (fault duty, voltage, breaker sizing, ground-fault protection), worked out what 2 revisions changed and which checks they broke, levelled 3 bids on price and delivery, and ranked the schedule risk. Every one of the 461 quotes in that output is re-found on its page by a separate check that uses no model and none of the code that accepted the quote. We have not timed a person doing the same check.

Model calls run in parallel (`INTERLOCK_CONCURRENCY`, default 4). Answers are cached by request, so re-running unchanged documents is free. Native clients for OpenAI, Anthropic and Gemini are included; only the OpenAI-compatible path has been measured so far.

## What it does not do

- It does not replace a fault study, an arc-flash study or an engineer's review. Interface results are screens with stated assumptions.
- It does not read scanned pages or drawings without a text layer; those are handed to a person.
- It does not apply addenda written as instructions ("change 5.75% to 5.5%"); it flags them.
- It does not predict lead times or find alternative products.
- Links between packages come from the caller or from quoted spec text; it does not read one-line diagrams.
- Recall and precision on the blind set are below target, and verdict accuracy on the practice set is below the 90% target.
- Fahrenheit is never converted to Celsius; those comparisons go to a person.
- Engineer review of the rules is against public sources only.

## Repository

```
src/interlock/   schema (shared data contract), docs, units, evidence, extract, submittal,
                 interfaces, changes, leveling, dates, llm + providers, service, server, export
eval/            scorecard.py, reverify.py, LABELS.md, gold/
examples/demo/   sample documents (ours), project.json, recorded model answers
scripts/         fetch_data.py, record_demo.py, replay_demo.py
tests/           1990 tests, one file per module
```

Data sources and how they are used: [DATA.md](DATA.md). Public test PDFs are fetched by `scripts/fetch_data.py` and checked against recorded SHA-256 hashes.

CI (`.github/workflows/ci.yml`, actions pinned to commit SHAs) runs lint, mypy, the tests and the offline demo replay with its scorecard, and builds and checks the UI, on every push, with no secrets. The last run on `main` passed (19 Nov). The next push to main runs CI. On 24 Nov, Ruff was clean, mypy had 0 errors in 21 files, and UI check, lint (0 errors) and build passed.

## License

MIT. See [LICENSE](LICENSE). The public documents in `data/` keep their owners' terms (`DATA.md`). The hackathon IP terms are still not published.
