# Rules for every coding agent in this repo

Interlock is a suite of procurement specialist agents served over MCP. Judges run it on documents we have never seen. Accuracy is 40% of the score, and "not sure, check with a human" scores better than a confident wrong answer.

## Hard rules

1. `src/interlock/schema.py` is the contract. Do not edit it. If you need a field, stop and write the need in your final report.
2. The model proposes values and quotes. Code decides every numeric verdict, comparison and calculation. A requirement in words is judged by the model from a quote code has verified, with lower confidence and `decided_by: "model"`; never label a model's call as decided by code.
3. No value leaves a tool unless its quote is verified on its page (`interlock.evidence`).
4. Missing input, unknown unit, empty page or ambiguity gives `needs_human` / `INDETERMINATE` with a plain reason. Never guess. Never raise to the caller of a tool.
5. No project names, vendor names or project-specific values in `src/`. Rule constants cite their standard in a comment.
6. Never write "unsafe", "fails", "violation" or "non-compliant" in output text. Interface rules screen; a person decides.
7. Reuse `interlock.docs` (`norm`, `on_page`, `sentences`, `load`, `empty_pages`). Do not write another normaliser. Likewise read settings only through `interlock.config`, check names and paths with `interlock.paths`, and filter output text with `interlock.plain`.
8. Standard library first. No new dependency without saying why in the report. Installed: mcp 2.3 (FastMCP is renamed `mcp.server.MCPServer`), pydantic 2, openai 3, pymupdf, openpyxl, pytest.

## Layout

Module ownership, data flow and state: [ARCHITECTURE.md](ARCHITECTURE.md). Transports (`server`, `api`) parse and reply; `service` orchestrates; specialists do one job; the shared core never imports a transport or `service`. Tests patch names on `service` and `api`, so keep the re-export aliases there when moving code.

## Tests

- `uv run pytest -q` must pass before you finish. Put tests in `tests/test_<module>.py`.
- Every row of your task's edge-case table gets a test.
- Prove the tests can fail: break the logic once, see red, restore. Say which line you broke in the report.
- Synthetic documents in `tests/fixtures/` are ours. Name them `ours_*.json` (a list of page strings).

## Style

- Short functions, plain names, type hints, docstrings that say what and why.
- Mark a deliberate shortcut with `# ponytail: <ceiling>, <upgrade path>`.
- Windows machine: use `pathlib`, open files with `encoding="utf-8"`.

## Report (last message)

Files changed, test command output (last lines), the line you broke to prove a test fails, open questions, and anything in the task you did not do.
