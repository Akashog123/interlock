"""Links each model call to the tool call that made it, and writes a run's trace beside its outputs.

`call` holds the current tool call's id (service._call sets it); `sink` holds the run's trace.jsonl
(run_project sets it). Worker threads must be started with contextvars.copy_context().run, or both
are lost. Records are metadata only: ids, hashes, tokens, seconds, cost, errors. Never prompts or
document text.
"""
from __future__ import annotations

import json
import threading
from contextvars import ContextVar
from pathlib import Path

call: ContextVar[str | None] = ContextVar("tool_call_id", default=None)
sink: ContextVar[Path | None] = ContextVar("trace_file", default=None)
_lock = threading.Lock()


def write(line: str) -> None:
    """Append one JSON line to the current run's trace, if a run is tracing. Never raises."""
    path = sink.get()
    if path is None:
        return
    try:
        with _lock, path.open("a", encoding="utf-8") as stream:
            stream.write(line.rstrip("\n") + "\n")
    except OSError:
        pass  # a trace must not break the tool it describes


def record(fields: dict) -> None:
    write(json.dumps(fields, ensure_ascii=False, sort_keys=True))
