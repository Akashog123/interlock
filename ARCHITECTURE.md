# Architecture

How Interlock is put together, where its state lives, and how errors travel. Setup and results are in [README.md](README.md); the rules every change follows are in [CONTRIBUTING.md](CONTRIBUTING.md).

## Layers

```
 Amber / Claude Desktop / mock_amber.py          Browser (ui/)
            │ MCP (stdio or streamable HTTP)          │ HTTP /api/*
            ▼                                         ▼
       server.py  ─── 10 MCP tools + CLI         api.py ─── Starlette routes, one background job at a time
            │                                         │            │
            └──────────────┬──────────────────────────┘            ▼
                           ▼                                   runs.py  (saved run folders, report, uploads)
                     service.py  ─── audited tool wiring, _Project orchestration
                           │
      ┌────────────┬───────┼────────────┬─────────────┬───────────┐
   extract.py  submittal.py  interfaces.py  changes.py  leveling.py  dates.py     specialists
      └────────────┴───────┬────────────┴─────────────┴───────────┘
                           ▼
   docs · units · evidence · reverify · inputs · manifest · paths · plain · llm → providers/*   shared core
                           ▼
                       schema.py   the data contract (frozen; every tool reads and writes these models)
                       config.py   every environment read
```

Dependencies point down only. `server` and `api` are transports: they parse input, call `service`, and shape the reply. `service` owns orchestration. The specialists own one job each. The shared core never imports a transport or `service`.

## Modules

| Module | Owns |
|---|---|
| `schema.py` | Pydantic models for every tool's input and output. Frozen: changing it changes the contract Amber relies on |
| `config.py` | Environment and `.env` reads, evaluated at call time |
| `paths.py` | Allowed document and output roots, name rules, page-range checks, `InputError` |
| `docs.py` | PDF loading, text normalisation, page matching. The one normaliser (CONTRIBUTING rule 7) |
| `units.py` | Engineering quantities and unit conversion, without model arithmetic |
| `evidence.py` | Checks that a proposed quote and value are really on their page |
| `reverify.py` | Re-finds saved citations with no model, for audit |
| `inputs.py` | Re-verifies values and quotes a caller passes in before a tool trusts them |
| `plain.py` | Credential redaction and the screening vocabulary (no "unsafe", "fails", ...) |
| `llm.py`, `providers/` | One model client (OpenAI-compatible, Anthropic, Gemini), cache replay, cost and token log |
| `trace.py` | Links each model call to the tool call that made it |
| `extract.py` | Spec → cited requirements, with every text unit accounted for |
| `submittal.py` | Supplier document vs requirements: complies, deviates, missing, needs a person |
| `interfaces.py` | Cross-package rules (fault duty, voltage match, breaker sizing, UPS, chiller feeder) |
| `changes.py` | Reissue and substitution diff, and which earlier findings it touches |
| `leveling.py` | Bids on one requirement list; award rule applied by code |
| `dates.py` | Order-by and spare-day arithmetic |
| `manifest.py` | Project manifest validation, requirement routing, manifest writing |
| `review.py` | Open decisions derived from saved outputs; decision names |
| `export.py` | The Excel workbook |
| `service.py` | Each tool wrapped with audit logging; `_Project` runs a whole manifest |
| `runs.py` | Reading saved runs, refreshing the report, upload trash and sweep, review appends |
| `server.py` | MCP tool registration and the `interlock` CLI |
| `api.py` | HTTP routes for the UI; page images; job state |

`service.py` re-exports names that moved to `paths`, `inputs`, `manifest` and `plain`, and `api.py` re-exports names that moved to `runs`. Tests patch them on the old module, so the aliases are deliberate.

## A project run, end to end

1. A manifest (`examples/demo/project.json`, an upload, or `check_documents`) is validated by `manifest.py`.
2. `_Project` extracts requirements from the spec, then checks every supplier and bid document in parallel (`INTERLOCK_PROJECT_CONCURRENCY`).
3. The model proposes values and quotes; `evidence.py` verifies each quote on its page; code decides every number (CONTRIBUTING rule 2).
4. Interface rules screen the linked packages; changes re-run only what they touch; bids are levelled; dates are computed.
5. Each step's output is written as JSON to `runs/<name>/`, with `summary.json`, `trace.jsonl`, `reverify.json`, `scorecard.json` (when gold labels exist) and `interlock_report.xlsx`.

## Where state lives

| State | Home | Owner |
|---|---|---|
| Tool outputs for a run | `runs/<name>/*.json` | `service._Project` writes, `runs.py` reads |
| Reviewer decisions | `runs/<name>/reviews.jsonl` (append only) | `runs.py` |
| Running job | in memory, `api._jobs` under `api._lock` | `api.py`. After a restart a run shows as `unknown`; its files are still on disk |
| Model answers | `.cache/llm/` (`INTERLOCK_CACHE`), keyed by request | `llm.py`. Replay with `INTERLOCK_OFFLINE=1` |
| Call and model logs | `logs/calls.jsonl`, `logs/llm.jsonl` | `service._audit`, `llm.py`. Secrets redacted |
| Source PDFs and their text | `data/` (`INTERLOCK_DATA`), uploads in `data/uploads/` | `docs.py`, `api.py` |
| UI: runs list and config | `AppDataProvider` (`ui/src/app/app-data.tsx`), refreshed on focus and after a new run | UI |
| UI: one run | `useResource` per route; refetched after a review is saved | UI |
| UI: theme, reviewer name | `localStorage` (a convenience; the server stores the name on every decision) | UI |

## Errors

- **Tools never raise to their caller** (CONTRIBUTING rule 4). Missing input, an unknown unit or an empty page gives `needs_human` or `INDETERMINATE` with a plain reason. An unexpected exception becomes a structured tool error, and its traceback goes to the log on stderr (stdout carries the MCP protocol).
- **HTTP** errors are always JSON `{"error": "..."}`: 400 for bad input, 403 for a non-local Host or Origin, 404 for a missing run or file, 409 for a name or job conflict, 500 for anything unexpected (traceback logged, never sent).
- **UI** calls go through one function (`ui/src/api/http.ts`) that returns `{data, error, status}` and keeps the server's reason. A screen that throws while rendering is caught by `ErrorBoundary`, which offers a reload.

## Configuration

Model settings are read from the environment, with `.env` as a fallback. Folder and process settings (`INTERLOCK_DATA` to `INTERLOCK_IN_CONTAINER` below) come from the real environment only, because the CLI, Docker and MCP client configs set them per process. See [.env.example](.env.example).

| Variable | Default | Purpose |
|---|---|---|
| `INTERLOCK_PROVIDER` | `openai` | `openai`, `anthropic` or `gemini` |
| `INTERLOCK_MODEL`, `INTERLOCK_API_KEY`, `INTERLOCK_BASE_URL` | | Model, key (falls back to the provider's own variable), endpoint |
| `INTERLOCK_EFFORT`, `INTERLOCK_REASONING_EFFORT` | `medium`, unset | Anthropic effort; OpenAI `reasoning_effort` |
| `INTERLOCK_PRICE_IN`, `INTERLOCK_PRICE_OUT` | | USD per 1M tokens, for the cost figures |
| `INTERLOCK_CACHE`, `INTERLOCK_OFFLINE` | `.cache/llm`, `0` | Answer cache; replay only |
| `INTERLOCK_CONCURRENCY` | `4` | Parallel model calls per tool |
| `INTERLOCK_PRIVATE` | `0` | `1` refuses any model endpoint not on this machine or a private network |
| `INTERLOCK_OCR`, `INTERLOCK_OCR_MAX_PAGES` | `1`, `60` | OCR image-only pages when Tesseract data is found (`TESSDATA_PREFIX`); page limit per document |
| `INTERLOCK_DATA`, `INTERLOCK_RUNS` | `data`, `runs` | Document and run folders |
| `INTERLOCK_PROJECT_CONCURRENCY` | `3` | Documents checked in parallel per project |
| `INTERLOCK_ALLOWED_DIRS` | | Extra folders the tools may read and write (path-separator list) |
| `INTERLOCK_UI_DIST` | `ui/dist` | Built UI served by `interlock ui` |
| `INTERLOCK_IN_CONTAINER` | | Set by the Dockerfile; changes the connection instructions shown |

## HTTP API (`interlock ui`)

Local requests only: `LocalRequests` rejects any Host or Origin that is not this machine with 403, so another website cannot read runs or start work.

| Route | Purpose |
|---|---|
| `GET /api/config` | Provider, model, whether a key is set, offline mode |
| `GET/POST /api/runs` | List saved runs; start a run from a manifest |
| `GET /api/runs/{run}` | One run's summary and step outputs |
| `GET /api/runs/{run}/status` | `running`, `done`, `failed` or `unknown` |
| `POST /api/runs/{run}/reviews` | Record a decision on an open item |
| `GET /api/runs/{run}/report.xlsx`, `/open`, `/trace` | Workbook, open-item count, call trace |
| `GET /api/mcp`, `/api/trace/recent` | MCP connection details; recent calls made outside a run |
| `GET /api/page` | A PDF page as an image with the quote highlighted |
| `PUT/DELETE /api/uploads/{project}/{file}`, `POST /api/uploads/{project}/run` | Upload, remove, run uploaded PDFs |

## UI (`ui/src`)

```
app/         shell, navigation, theme, shared runs/config, error boundary
screens/     overview, interfaces, compliance, changes, bids, schedule, needs, runs, new-project
components/  evidence, trace, connection map, bar list, states, layout, ui/ primitives
api/         http.ts (the one fetch path), client.ts (endpoints), validate.ts (response checks)
domain/      types, derive (pure view models with tests), project
state/       use-resource, router, reviewer
hooks/       use-run-job, use-review-submit, use-list-detail-focus, use-copy
lib/, styles/  status maps, helpers, Tailwind tokens
```

Screens render; `domain/` decides. Any logic worth testing lives in `domain/` and runs under `node --experimental-strip-types` without a browser.

## Adding a specialist tool

1. Models in `schema.py` (a contract change: agree it first).
2. The logic in its own module, using `docs`, `evidence` and `units`, returning `needs_human` when unsure.
3. A wrapper in `service.py` through `_call`, so it is audited and never raises.
4. Registration in `server.py`, and a test per edge case in `tests/test_<module>.py`.

## Checks

`uv run pytest -q`, `uv run ruff check src tests eval examples scripts mock_amber.py`, `uv run mypy`, the offline demo replay (`INTERLOCK_OFFLINE=1 uv run python scripts/replay_demo.py`), and in `ui/` `npm run lint`, `npm run build` and `npm run check`. CI runs all of them and also builds the Docker image and replays the demo inside it.
