"""Freeze the three request strings used in the recorded-answer cache key."""
import hashlib
import json
from pathlib import Path
from typing import get_args

import pydantic

from interlock import extract, submittal
from interlock.schema import PARAMS, PackageType, Requirement, RunInfo

PIN = Path(__file__).with_name("fixtures") / "prompt_freeze.json"


class Recorder:
    concurrency = 1

    def __init__(self):
        self.calls = []

    def run_info(self, tool):
        return RunInfo(tool=tool)

    def json(self, system, user, schema):
        # This schema_json formula mirrors src/interlock/llm.py:168-169 and must change with it.
        shape = json.dumps(schema.model_json_schema(), sort_keys=True, ensure_ascii=False)
        self.calls.append((system, user, shape))
        if schema is extract.ExtractionResponse:
            # Account for the sole unit so production extraction doesn't retry it.
            return {"units": [{"id": "U001", "category": "other"}]}, None
        return None, "stub"


def _digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False).encode("utf-8")).hexdigest()


def _capture(tmp_path):
    calls = {}
    assert set(PARAMS) == set(get_args(PackageType))
    package = Recorder()
    for kind in PARAMS:
        submittal._build_package("d", ["p1"], "NAME_A", kind, package, True)
    calls["package"] = package.calls

    for site, count, words in [("locate", 26, False), ("judge", 16, True)]:
        model = Recorder()
        reqs = [
            Requirement(id=f"R{i:03}", doc="d", page=1, package="p", quote="x", parameter="voltage_v",
                        kind="words" if words else "numeric", operator="text" if words else "=")
            for i in range(1, count + 1)
        ]
        submittal._search(reqs, "d", ["p1"], model, words)
        calls[site] = model.calls

    model = Recorder()
    doc = tmp_path / "d.json"
    doc.write_text('["x"]', encoding="utf-8")
    result = extract.extract_requirements(str(doc), 1, 1, llm=model)
    assert result.error is None
    calls["extract"] = model.calls
    assert {site: len(batch) for site, batch in calls.items()} == {
        "package": 11, "locate": 2, "judge": 2, "extract": 1,
    }
    return {f"{site}:{i}": call for site, batch in calls.items() for i, call in enumerate(batch)}


def test_package_requests_ignore_name():
    first, second = Recorder(), Recorder()
    for kind in PARAMS:
        submittal._build_package("d", ["p1"], "NAME_A", kind, first, True)
        submittal._build_package("d", ["p1"], "NAME_B", kind, second, True)
    assert len(first.calls) == len(PARAMS)
    assert first.calls == second.calls


def test_only_package_requests_moved(tmp_path):
    # Pre-R1 guard: delete with the Gate 1 re-pin, when test_prompt_freeze covers every part again.
    calls = _capture(tmp_path)
    pin = json.loads(PIN.read_text(encoding="utf-8"))
    parts = {name: _digest(call) for name, call in calls.items()}
    unexpected = sorted(k for k in parts.keys() | pin["parts"].keys()
                        if not k.startswith("package:") and parts.get(k) != pin["parts"].get(k))
    assert not unexpected, f"Changed model requests outside package:*: {unexpected}"


def test_prompt_freeze(tmp_path):
    calls = _capture(tmp_path)
    pin = json.loads(PIN.read_text(encoding="utf-8"))
    parts = {name: _digest(call) for name, call in calls.items()}
    moved = sorted(k for k in parts.keys() | pin["parts"].keys() if parts.get(k) != pin["parts"].get(k))
    # Only package:* is expected to move before the Gate 1 recording and re-pin.
    assert not moved, (
        f"Changed model requests: {moved} (only package:* expected before R1; "
        f"pydantic {pydantic.VERSION}; pinned under {pin['pydantic']})"
    )
    assert _digest(list(calls.values())) == pin["sha256"]
