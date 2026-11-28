# Interlock

Specialist procurement agents for Amber. Interlock checks each supplier package against the buyer's spec, then checks the packages against each other, and says which approved design assumption a new submittal breaks. Every value comes with the document, page and exact quote it came from. Amber calls it over MCP.

> Every package passed its own check. Here is the one that breaks the design, the page it's on, and the study that now needs updating.

Kaya AI Grand Challenge, Edition 2 · Track 03 (Vertical Agents) · Students division · Team: Akash O G, Riddhi Kumari, Kashmira Mathale (IIT Madras)

## The problem

On a data center job, the transformer and the switchboard are often bought from different suppliers. A public RFQ says it outright: the two bids "will be considered and awarded separately" (EBMUD RFQ 2406, p. 3). Each supplier's submittal is checked against its own section of the spec. Nobody owns the interface.

Example from the bundled demo: the spec asks for a 3,000 kVA, 480 V transformer with at least 5.75% impedance, feeding a 65 kA switchboard. After a supply problem, the supplier substitutes a unit at 5.75% nominal. It complies with the spec on its own. The submittal commits to natural ester insulating fluid, so the unit is liquid-filled and IEEE C57.12.00's -7.5% impedance tolerance applies (when a submittal does not state its construction, the screen uses the wider -10% of UL 1561 dry-type units). The fault current at the switchboard can then reach 3,608 A ÷ 5.319% = **67.8 kA, above the board's 65 kA rating**. Construction is a fixed phrase, so code reads it from the submittal's pages itself rather than relying on the model to point at it (if the pages state it two ways, a person decides). Interlock flags this as INVESTIGATE, quotes both values with their pages, shows the arithmetic, and drafts the request to update the fault study. It screens, and a person decides.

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

`interlock run` writes one JSON file per step and `interlock_report.xlsx` into the output folder (inside `runs/`). In the review UI, **Export to Excel** (on Needs a person and on Bids) builds the workbook at that moment from the run's outputs and every decision recorded since: it opens on an "Open decisions" sheet listing what still needs a person, with the latest decision and who made it. The as-run file stays in the folder.

**In the review UI, no JSON needed.** Start the UI (`uv run interlock ui`, then http://127.0.0.1:8770; build it once with `cd ui && npm ci && npm run build`, or use `docker compose up --build ui`) and choose **New project**:

1. Name the project, upload the spec PDF and, optionally, narrow it to the equipment pages.
2. Add one package per piece of equipment bought on its own: a short name (t1, msb1), the equipment type, a word from its section heading in the spec, and the supplier's submittal or data sheet. Under "Revision and delivery dates" you can add a revised submittal or substitution, and a required-on-site date with the quoted lead time.
3. Add the connections (which package feeds which). The interface screens run on these.
4. **Run project.** Results open when the run ends, on the same screens as the demo.

If the model cannot be reached (wrong URL or key, or the service is down), the run stops with that message and what to check, rather than finishing with every page handed to a person; a run that is still going says so and opens when it ends. Each PDF is checked as it is uploaded (a PDF that cannot be read is refused; pages with no text layer are named before the run) and stored under `data/uploads/` on this machine. "Remove file" moves it to `data/trash/` (a file a saved run uses is kept, so that run can still show its pages), and when `interlock ui` starts it moves upload folders that no run uses and nobody touched for 7 days to the same place. The server writes the project manifest itself and accepts only files uploaded to that project. Bid leveling needs priced bids with their quotes, so it runs from a manifest or over MCP.

**Project manifest** (what the UI writes; document names are relative to the manifest's folder):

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

Only `spec` is required. Package types: transformer, switchboard, switchgear, panelboard, ups, chiller, feeder, generator, utility, ats, other. `spec_section` is a word from the package's heading in the spec; requirements are routed to a package by the nearest heading that contains it, and requirements before any matching heading are reported as not checked. Quoted prices and lead times are verified on their page before they are used. `examples/demo/project.json` is a complete example.

**3. Connect Amber (or any MCP client).**

```json
{"mcpServers": {"interlock": {"command": "uv", "args": ["--directory", "/path/to/interlock", "run", "interlock", "serve"]}}}
```

Or over HTTP: `uv run interlock serve --http` (binds 127.0.0.1:8765, endpoint `/mcp`).

From Claude Desktop, a buyer can name a folder of PDFs and ask in plain words ("the supplier sent their data sheet as an alternative; can I accept it?"): the client lists the folder, calls `check_documents` and answers from `results`, with pages from both documents. To read a folder of your own, add it to `INTERLOCK_ALLOWED_DIRS` in the server's `env`.

`python mock_amber.py examples/demo/project.json` starts the server as a subprocess, then plays Amber: it lists the tools, calls them in order over MCP, and narrates the result.

The review UI's **Runs** page shows the same config with this checkout's path filled in (in Docker it leads with `docker compose up interlock` and the HTTP URL instead, since the container's own path is no use on your machine) (with a Copy button), the HTTP endpoint, and the server's live tool list with each tool's inputs.

**How MCP is tested** (`tests/test_server.py`, run in CI): an official MCP client connects in memory, over stdio and over streamable HTTP; it lists the 10 tools, checks each publishes an output schema, calls each one and validates the structured reply against `schema.py`. A failing tool returns a structured error and the session continues. The JSON above is read from this README, checked against what the UI shows, and launched exactly as written (`uv --directory … run interlock serve`) to list the tools and call one. HTTP keeps the SDK's DNS-rebinding protection.

**Tracing.** Every tool call gets an id, which is `run.log_id` in its output. Every model call made during it, live or replayed from a recorded answer, carries that id as `call_id`, including calls made on worker threads. A tool called inside another records its parent. `logs/calls.jsonl` and `logs/llm.jsonl` keep these lines for every call on the machine; `interlock run` and the UI also write `trace.jsonl` into the run's folder, and the Runs page shows it as a timeline: each tool call with its output file, seconds, model calls, tokens and cost. Below it, **Recent MCP calls** lists the latest 50 tool calls on the machine, newest first, with their model calls: the calls Amber, Claude Desktop or the CLI made outside any project run. Traces hold ids, hashes, tokens, time, cost and errors only, never prompts or document text, and API keys are redacted.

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
| `check_changes` | Two versions of a document; earlier findings and screens | What changed (layout, value, wording), which findings moved or went stale, and only the screens touched by a changed value re-run (also when a substitution comes on another manufacturer's data sheet). The rest are listed as untouched. In a project run, every connection is then screened again on the current packages (`interfaces_current.json`), so each screen cites the current documents; a result that differs from the untouched claim is reported |
| `level_bids` | Requirements, bids with cited prices and lead times, findings per bidder, optional required-on-site date, optional spec gaps | A requirement × bidder table, gaps no bidder meets, a delivery row per bidder, and either a recommended award with cited reasons or the open items that block one. When the cheapest eligible bid would be late and a dearer one would not, both options go to a person. Supplied findings are decided again in code. While any part of the spec could not be checked, the award waits for a person, with the lowest eligible bid named |
| `date_consequence` | Required-on-site date, cited lead time and the event it counts from, review period, the package's open findings | Each item ranked by urgency: submit-by and approve-by dates, spare days, on_track, at_risk or past_order_by, the drivers with their days, and one action. Each open finding costs a revise-and-resubmit round |
| `run_project` | A JSON project manifest | All of the above in order, saved as JSON plus an Excel report. The reply also carries `results`, so a client with no file access can answer from it: every interface screen (open ones with the arithmetic and quoted inputs), the drafted study-update request, compliance counts per document (live submittal, replaced one, or bid), the first 25 items that need a person, each with the supplier's and the spec's quote and page, the award and the order dates |
| `list_documents` | A folder | The PDFs in it (allowed folders only): name, path, pages, pages with no text layer, first line. So an agent can find which file is the spec and which is a supplier's data sheet |
| `check_documents` | A spec PDF and page range, packages with their submittal PDFs, which feeds which | The same as `run_project`, with no manifest to write: it builds and validates one in code, as the UI's New project page does, and saves it beside the run as `project.json`. Links are never guessed |

All outputs are pydantic models with JSON schemas (`src/interlock/schema.py`), so one tool's output feeds the next tool's input.

## How it decides

- **The model proposes, code decides the numbers.** The model reads documents and proposes values and quotes. Code makes every numeric comparison, every interface calculation, every date and the award rule. The model is never asked whether a number complies or whether two packages fit. A requirement written in words ("furnish lifting lugs") is judged by the model from a quote that code has found on the page; it carries a lower confidence and `decided_by: "model"`, so a reviewer can filter for it. In the demo, 148 of 210 findings are of this kind.
- **Every output states its confidence.** Findings and interface screens as before; requirements 0.90 (numeric, parsed in code) or 0.80 (words); changes, re-pointed findings and dates 0.95 when code computed them from verified inputs, 0.75 for a date whose lead time has no cite, and 0.60 for anything also handed to a person. Finding confidence was set from the checked practice labels: hand-offs 0.30, words read by the model 0.70, "not found" 0.80. On the blind set, findings stated around 0.79 were right 88% of the time. Those stated 0.95 were right 4 of 4. The blind set has fewer than 100 labelled findings, so the scorecard does not yet call confidence calibrated.
- **Cost is never shown as free by mistake.** When a model is called without a configured price, the run says the cost is unknown instead of $0.
- **No value without its quote.** A quote must be on its cited page as whole tokens (a quote cut out of a longer number, such as "5.75 %" from "15.75 %" or "-5.75 %", is not on the page) and must contain the value, compared after unit conversion. A bare number in a table takes only the unit tied to it: the label right before it on its line, or, when its line has none, the page's units only if they all measure the same thing. "Weight (kg) 75" is never 75 mm, and a cell under a header that prints mm, kPa and ft goes to a person ("check which column"). A rating printed as a range ("25 to 65 kA") never becomes one rating. Lead times verify only in weeks and review periods only in calendar days. Anything else is rejected and counted. The service re-checks every quote again at the tool boundary; it never trusts a "verified" flag it receives.
- **The extractor only classifies text we give it.** Every sentence, list item and table row in the page range gets an id. The model must classify each one, so coverage is counted, not estimated.
- **Doubt goes to a person.** A missing value, an unknown unit, a page with no text layer, candidate values that give different answers (nominal 5.75 % and tested 5.50 % against "= 5.75 %"), a value negated in its own sentence ("is not rated 65 kA"), a standard named only in an exception or denied after its name ("UL 891 certification is not provided", "label optional"), a standard only mentioned and not claimed, a number the model would have to judge (a unit code cannot read, such as psia), a "shall" sentence the model did not extract, an instruction-style addendum or an unrelated "new version" all come back as needs_human or INDETERMINATE, with what to check. New package ratings are still screened: the text comparison and the interface re-run are separate.
- **Every decision has a name.** In the review UI a person accepts or overrides a finding (an override needs a reason) or resolves an open item (with a note). Each decision is saved in the run's `reviews.jsonl` with the time and the reviewer's name; the server refuses a decision without one. An item stays open until it is resolved; "needs a person" has one definition (`interlock/review.py`), which the UI's Needs screen is checked against.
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

**Bundled demo.** Eight sample PDFs we wrote, every page marked as a sample. Labels are generated from the same data as the documents and checked by hand. Scored by `eval/scorecard.py`:

| Outcome | Result | Target |
|---|---|---|
| Requirements found (recall) | 100% | ≥ 95% |
| Requirements not invented (precision) | 90.3% | ≥ 90% |
| Verdict accuracy | 100% | ≥ 90% |
| Deviations marked "complies" | **0** | 0 |
| Interface screens in the run vs hand calculation | 100% | 100% |
| Changes found (precision / recall) | 100% / 100% | ≥ 90% |
| Earlier findings a revision makes out of date, flagged | 3 of 3 | all |
| Award state and bidder | 100% | 100% |
| Quotes re-found on their page | 496 of 496 | all |
| Adversarial inputs (prompt injection in a bid, blank page) | 100% handled | 100% |

These numbers show the pipeline works as designed on documents we wrote. They are not accuracy on real documents. Recorded live on 25 Nov after the adversarial-review fixes. Every demo scorecard row passes except T2 (confidence): "under-confident: 100% correct where it states 70%"; on this set, findings scored 0.70 were right every time. On 26 Nov the label for the original transformer gained the construction input its page 2 prints ("Provide natural ester insulating fluid"), which code now reads; its result is unchanged at 57.7 kA.

**Real public documents.** Re-counted on 27 Nov with the code after the adversarial-review fixes. The fixes make the tool stricter, so more items go to a person.

*Run your own documents, live.* We ran the EBMUD RFQ 2406 transformer and switchboard specs (pp. 85-103) against a public Xenerpower 1,500 kVA data sheet through the review UI's New project page, as a judge would: USD 0.258 and 237 s for the whole project (extraction USD 0.171, 149 s). It accounted for 401 of 401 text units (350 on 18 Nov, before the fixes), returned 312 requirements (63 numeric), handed 19 to a person with reasons, and rejected 7 model quotes that were not on their page. The live run found two gaps, both fixed with tests the same day. The data sheet prints "480 / 277 V Wye", and the connection word in the unit made code reject the transformer's secondary voltage, so every interface screen waited on it. And the independent re-check did not read "65,000 rms symmetrical amperes" or a supplier's "≤59 dBA", so it reported 359 of 363. Re-run on the same recorded model answers with the fixes: 369 of 369 quotes re-found; fault duty 1,804.2 A ÷ 5.175% = 34.9 kA against the spec's 65 kA, PASS (impedance taken 10% low because the sheet does not say dry-type or liquid-filled); voltage match PASS; breaker sizing and ground-fault protection INDETERMINATE, waiting on the main breaker rating, which these pages do not give.

*Labelled sets.* Our team checked the real-document labels on 24 Nov (`eval/LABELS.md`); the spec's "submit the following" document lists are not counted as requirements. On the practice set (Virginia Railway Express 60 kW generator spec against the Generac MDG75DF4 and Atlas Copco QAS 70 data sheets), re-counted on the same recorded model answers: requirement recall 93.1%, precision 80.5%, verdicts matching the label 76.2%, 2 dangerous errors and 346/346 quotes re-found. Both dangerous errors are requirements in words that the model judged at confidence 0.70 ("sufficient capacity to crank", "low battery voltage" alarm), marked `decided_by: model`. The blind set (Burlington Electric Department spec S0110, pad-mounted transformer, against a CWS 750 kVA data sheet) was first scored once after feature stop on 24 Nov. We scored it a second time on 27 Nov, live (USD 0.120, 120 s), to measure the review fixes; no change was made from its labels. Recall 78.3%, precision 64.8%, verdicts 89.2%, 1 dangerous error and 142/142 quotes re-found (24 Nov: 63.5%, 88.0%, 1, 146/146). The dangerous error is a model reading at 0.70: "Mineral Oil Cooled" taken as "self-cooled", which the label says the sheet does not state.


**Beyond electrical equipment.** The document agents (requirements, compliance, changes, bids, dates) know nothing about transformers; the interface rules do, on purpose. To see how far the rest carries, we ran the extractor live on two non-electrical specs on 18 Nov. Re-counted on 27 Nov with the current code: EBMUD pp. 48-84 re-run live (cost and time from that run); Winnipeg on the same recorded model answers (cost and time from the 18 Nov live run):

| Document | Text units | Requirements (numeric) | Quotes re-found | Handed to a person | Cost, time |
|---|---|---|---|---|---|
| EBMUD RFQ 2406 pp. 48-84: seismic qualification, seismic design, epoxy-bonded rebar, anchoring to concrete | 769 of 769 | 393 (21) | 393 of 393 | 52 | $0.255, 190 s |
| City of Winnipeg 45-2012, Section 23 21 23 Hydronic Pumps (metric, imperial in brackets, a pump schedule table) | 226 of 226 | 167 (14) | 167 of 167 | 59 | $0.098, 141 s |

The first pass found two ways a value could come out confidently wrong, both now fixed with tests: millimetres and feet in a model's unit field were read as inches (a regression from our own change that day), and "4,000 volts per mil" was read as 4,000 V. A bare number in a table cell is now read only in the unit tied to it; where the header mixes kinds of unit (this pump schedule prints mm, in, kPa and ft), the cell goes to a person with "check which column", because code cannot see table columns in the PDF text. Most of what still goes to a person is a quantity in words, a unit we deliberately do not convert (degrees Fahrenheit, which needs an offset), or a schedule cell printed identically on two rows, where only a person can say which row it is. On the 27 Nov re-count, 17 of Winnipeg's 59 hand-offs are cells of that pump schedule (page 3): a bare number with no unit tied to it now goes to a person rather than taking a unit printed elsewhere on the page. Interface screens exist only for electrical packages.

The fault-duty screen was checked against a real engineer's study: for the 1,500 kVA, 480 V transformer in the Rockford Public Schools bid set, the engineer's figure is 28.71 kA (pp. 24, 26). The bid set prints no transformer impedance, so we assumed the common 5.75%: our screen then gives 31.4 kA at nominal impedance and 33.9 kA at the tolerance limit. A screen should err in that direction. It covers the transformer's own contribution only, before motor contribution.

## Adversarial review

On 25 Nov an independent reviewer (OpenAI Codex, read-only, no model calls) was asked to break the promises above. It reported 18 defects. When checked, 10 reproduced on the real functions, 7 were confirmed by reading the code path, and 1 (no limits on upload size or concurrent runs) was plausible; none was rejected. Eight let a doubt become a confident answer: a cropped quote verified a different number, a denied certification read as "complies", a single-phase transformer got a three-phase fault current, conflicting values picked the convenient one, a range became a rating, months were read as weeks, a unit elsewhere on the page claimed a table cell, and repeated rating lines were deleted as page headers before coverage was counted. The rest: the independent re-check accepted wrong units, an award could be recommended while part of the spec went unchecked, a change to the second of two parallel transformers did not re-run their combined screen, a package that was never checked looked on track, a supplied verdict over MCP was trusted, a package name could write outside the run folder, two uploads with one name overwrote each other, a refused run request rewrote another run's manifest, and nothing bounded upload size in pages or text.

Each is fixed at its root (one rule where the paths meet, not a patch per symptom), and each has a test that fails when the fix is removed. The plan, the evidence and the order of work are in the team's notes; the tests are named after what they protect.

## Models, cost and speed

Measured with `gpt-6.1-terra` through an OpenAI-compatible endpoint at $1.00 / $5.00 per million input / output tokens (OpenAI standard pricing):

| Run | Cost | Time |
|---|---|---|
| New project in the UI, EBMUD pp. 85-103 + one data sheet, live (27 Nov) | $0.258 | 237 s |
| `extract_requirements`, EBMUD pp. 85-103 (19 pages, 401 text units), live (27 Nov) | $0.171 | 149 s |
| `extract_requirements`, demo spec (6 pages) | $0.025 | 50 s |
| `check_submittal`, one supplier document | about $0.020 | about 56 s |
| `build_package`, one document | about $0.004 | about 13 s |
| Interfaces, changes, leveling, dates | $0 (code only) | under 1 s |
| Whole demo project, live (recorded 25 Nov) | $0.148 | 173 s |
| Whole demo project, replayed | $0 | about 7 s |

**What 173 seconds covers.** Re-recorded live on 25 Nov for USD 0.148 with 26 recorded answers, the demo replays offline with no key. The live demo run read 8 documents (30 pages): it extracted 62 requirements from the spec, checked 6 supplier documents against them (210 findings, each with its quote), screened the transformer–switchboard connection (fault duty, voltage, breaker sizing, ground-fault protection), worked out what 2 revisions changed and which checks they broke, levelled 3 bids on price and delivery, and ranked the schedule risk. A replay today writes 496 quotes (475 in the recorded run; since 27 Nov the screens are taken again on the substitute transformer, so they cite it, adding 21), and every one is re-found on its page by a separate check that uses no model and none of the code that accepted the quote. We have not timed a person doing the same check.

Model calls run in parallel (`INTERLOCK_CONCURRENCY`, default 4). Answers are cached by request, so re-running unchanged documents is free. Native clients for OpenAI, Anthropic and Gemini are included; only the OpenAI-compatible path has been measured so far (cloud, and a local open-weight model: see Private deployment).


## Private deployment (open-weight model, no data leaves the machine)

Interlock runs against any OpenAI-compatible server, so a local [Ollama](https://github.com/ollama/ollama) works with no code change. `scripts/local_llm.py` keeps Ollama's binary, models, keys, temp files and log inside `.local-llm/` (gitignored), so deleting that folder removes everything. The server binds to 127.0.0.1 only.

```bash
# once: unzip ollama-windows-amd64.zip (or the Linux/macOS build) into .local-llm/ollama/, then
uv run python scripts/local_llm.py serve                     # leave running
uv run python scripts/local_llm.py pull qwen3.5:9b-q4_K_M    # 6.6 GB, Apache 2.0
```

```bash
INTERLOCK_PROVIDER=openai
INTERLOCK_BASE_URL=http://127.0.0.1:11434/v1
INTERLOCK_MODEL=qwen3.5:9b-q4_K_M
INTERLOCK_API_KEY=ollama                 # Ollama ignores it; the client needs a value
INTERLOCK_REASONING_EFFORT=none          # without it this model "thinks" for ~14k tokens per call (405 s for 2 pages)
```

The launcher sets a 32k-token context (Ollama's default is 4k on cards under 24 GB; our largest call is about 11k tokens) and an 8-bit KV cache.

**Measured on 25 Nov** on one desktop: RTX 5060 Ti 16 GB (model 100% on GPU), Ryzen 5 7600, 15 GB RAM; Ollama 0.40.17; `qwen3.5:9b-q4_K_M` (digest 56671c2ab938). Same manifests, same code, same scorecard as the cloud runs. Cloud = `gpt-6.1-terra`.

| Set | Model | Recall | Precision | Verdicts | Dangerous errors | Quotes re-found | Time | API cost |
|---|---|---|---|---|---|---|---|---|
| Demo (ours) | local | 73.2% | 95.3% | 97.9% | 0 | 334 of 334 | 354 s | none |
| | cloud | 100% | 90.3% | 100% | 0 | 475 of 475 | 173 s | $0.148 |
| Practice (VRE generator) | local | 57.7% | 85.4% | 61.3% | 1 | 170 of 170 | 973 s | none |
| | cloud | 93.1% | 80.5% | 76.9% | 3 | 346 of 346 | — | — |
| Blind (BED S0110) | local | 54.7% | 60.7% | 77.6% | 0 | 95 of 95 | 361 s | none |
| | cloud | 78.3% | 63.5% | 88.0% | 1 | 146 of 146 | — | $0.128 |

The local rows were measured before the 25 Nov fixes; the cloud demo row is the 25 Nov recording.

**Reading it.** The local model is not close to the cloud model: it finds roughly 20–35 points fewer requirements and is slower. What does not change is the part code owns. Every quote it returns is re-found on its page, and what it misses goes to a person instead of being guessed. On the demo it did not find the switchboard's 65 kA rating, so the fault-duty screen came back INDETERMINATE ("sccr_ka: not found; confirm the parameter") rather than PASS, and the award went to a person. Its one dangerous error is a requirement in words ("capable of operating at idle or light loads for extended periods") that it judged met although the data sheet does not say so. Electricity cost was not measured. Use the local model where documents cannot leave the building, and expect a longer "needs a person" list.

This run found a seam bug that the cloud model never hit: the local model writes values with their units ("3000 kVA", "13.8 kV delta"). The production check accepted them, but the independent re-check could not read them, and 12 of 334 quotes failed it. Verified values are now stored as the bare number when the text means the same quantity in the stated unit (`submittal._bare_number`, with tests); after the fix, 334 of 334 are re-found.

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
src/interlock/   transports: server (MCP + CLI), api (HTTP for the UI)
                 orchestration: service; run storage: runs; manifests: manifest
                 specialists: extract, submittal, interfaces, changes, leveling, dates
                 shared core: schema (data contract), config, paths, docs, units, evidence,
                 reverify, inputs, plain, llm + providers, trace, review, export
ui/src/          app, screens, components, api, domain, state, hooks
eval/            scorecard.py, reverify.py, LABELS.md, gold/
examples/demo/   sample documents (ours), project.json, recorded model answers
scripts/         fetch_data.py, record_demo.py, replay_demo.py, refresh_fixture.py, local_llm.py (folder-local Ollama)
tests/           2229 tests, one file per module
```

How the pieces fit, where state lives, how errors travel, every setting and HTTP route: [ARCHITECTURE.md](ARCHITECTURE.md).

Data sources and how they are used: [DATA.md](DATA.md). Public test PDFs are fetched by `scripts/fetch_data.py` and checked against recorded SHA-256 hashes.

CI (`.github/workflows/ci.yml`, actions pinned to commit SHAs) runs lint, mypy, the tests and the offline demo replay with its scorecard, and builds and checks the UI, on every push, with no secrets. The last run on `main` passed (19 Nov). The next push to main runs CI. On 28 Nov, Ruff (including `scripts/`) was clean, mypy had 0 errors in 29 files, and UI check, lint (0 errors, 0 warnings) and build passed.

## License

MIT. See [LICENSE](LICENSE). The public documents in `data/` keep their owners' terms (`DATA.md`). The hackathon IP terms are still not published.
