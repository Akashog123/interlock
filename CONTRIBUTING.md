# Contributing to Interlock

Interlock is a set of procurement specialist tools served over MCP. These rules keep its answers traceable to the page they came from.

## Hard rules

1. `src/interlock/schema.py` is the contract between tools, the UI and MCP clients. Change it only on purpose, in its own commit, with the reason in the message.
2. The model proposes values and quotes. Code decides every numeric verdict, comparison and calculation. A requirement in words is judged by the model from a quote code has verified, with lower confidence and `decided_by: "model"`; never label a model's call as decided by code.
3. No value leaves a tool unless its quote is verified on its page (`interlock.evidence`).
4. Missing input, unknown unit, empty page or ambiguity gives `needs_human` / `INDETERMINATE` with a plain reason. Never guess. Never raise to the caller of a tool.
5. No project names, vendor names or project-specific values in `src/`. Rule constants cite their standard in a comment.
6. Never write "unsafe", "fails", "violation" or "non-compliant" in output text. Interface rules screen; a person decides.
7. Reuse `interlock.docs` (`norm`, `on_page`, `sentences`, `load`, `empty_pages`). Do not write another normaliser. Likewise read settings only through `interlock.config`, check names and paths with `interlock.paths`, and filter output text with `interlock.plain`.
8. Standard library first. Explain why each new dependency is needed. Installed: mcp 2.3 (FastMCP is renamed `mcp.server.MCPServer`), pydantic 2, openai 3, pymupdf, openpyxl, pytest.

## Layout

Module ownership, data flow and state: [ARCHITECTURE.md](ARCHITECTURE.md). Transports (`server`, `api`) parse and reply; `service` orchestrates; specialists do one job; the shared core never imports a transport or `service`. Tests patch names on `service` and `api`, so keep the re-export aliases there when moving code.

## Tests

- `uv run pytest -q` must pass before you finish. Put tests in `tests/test_<module>.py`.
- Every edge case a change handles gets a test.
- Prove a new test can fail: break the logic once, see it go red, restore it.
- Synthetic documents in `tests/fixtures/` are ours. Name them `ours_*.json` (a list of page strings).

## Style

- Short functions, plain names, type hints, docstrings that say what and why.
- Mark a deliberate shortcut with `# Limit: <ceiling>, <upgrade path>`.
- Portable paths and text: use `pathlib`, and open files with `encoding="utf-8"` (CI runs Linux, development also runs on Windows).
