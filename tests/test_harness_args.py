"""Argument validation against the declared schema (docs/13).

A call that does not match its declaration is refused before approval and
before any process starts; the reason names the field so the model can fix it.
"""

from __future__ import annotations

from pathlib import Path

from kraken.clock import FixedClock
from kraken.harness import audit
from kraken.harness.args import validate_arguments
from kraken.harness.execute import execute_tool
from kraken.journal import Journal
from kraken.tools import CATALOG
from kraken.tools import ToolSpec

SPECS = {spec.name: spec for spec in CATALOG}
SCHEMA = {
    "type": "object",
    "properties": {
        "path": {"type": "string"},
        "limit": {"type": "integer", "minimum": 1},
        "mode": {"type": "string", "enum": ["read", "write"]},
        "flag": {"type": "boolean"},
        "tags": {"type": "array", "items": {"type": "string"}},
        "nested": {"type": "object", "properties": {"n": {"type": "number"}}, "required": ["n"]},
    },
    "required": ["path"],
    "additionalProperties": False,
}


def test_a_fitting_call_passes() -> None:
    assert validate_arguments(SCHEMA, {"path": "a", "limit": 2, "mode": "read"}) is None
    assert validate_arguments(SCHEMA, {"path": "a", "nested": {"n": 1.5}, "tags": ["x"]}) is None


def test_missing_required_is_named() -> None:
    problem = validate_arguments(SCHEMA, {})
    assert problem == "arguments: missing required property 'path'"


def test_unexpected_property_is_refused() -> None:
    problem = validate_arguments(SCHEMA, {"path": "a", "extra": 1})
    assert problem == "arguments: unexpected property 'extra'"


def test_wrong_type_names_both_sides() -> None:
    assert validate_arguments(SCHEMA, {"path": 3}) == "arguments.path: expected string, got integer"
    assert validate_arguments(SCHEMA, {"path": "a", "limit": True}) == (
        "arguments.limit: expected integer, got boolean"
    )


def test_enum_minimum_and_items_are_checked() -> None:
    assert validate_arguments(SCHEMA, {"path": "a", "mode": "delete"}) == (
        'arguments.mode: must be one of ["read", "write"]'
    )
    assert validate_arguments(SCHEMA, {"path": "a", "limit": 0}) == "arguments.limit: must be at least 1"
    assert validate_arguments(SCHEMA, {"path": "a", "tags": [1]}) == (
        "arguments.tags[0]: expected string, got integer"
    )
    assert validate_arguments(SCHEMA, {"path": "a", "nested": {}}) == (
        "arguments.nested: missing required property 'n'"
    )


def test_a_spec_without_a_schema_accepts_anything() -> None:
    assert validate_arguments({}, {"anything": 1}) is None
    assert validate_arguments(None, {"anything": 1}) is None


def test_execute_refuses_before_approval_and_records_the_reason(tmp_path: Path) -> None:
    clock = FixedClock(1_700_000_000_000)
    journal = Journal(tmp_path / "s.ndjson", clock, session="s")
    from kraken.provider import ToolCall

    class Fake:
        pass

    spec = ToolSpec(
        name="walk",
        description="walk",
        effects=frozenset({"write"}),
        risk="write",
        reversible=False,
        schema=SCHEMA,
        impl="python",
    )
    asked: list[str] = []
    result = execute_tool(
        ToolCall(id="c1", name="walk", arguments={"path": "a", "extra": 1}),
        {"walk": spec},
        mode=__import__("kraken.harness.approval", fromlist=["Mode"]).Mode.ASK,
        audit_trail=audit.Audit(journal, clock),
        approver=lambda request, summary: asked.append("asked") or "approve",
    )
    assert result.ran is False
    assert "invalid arguments: arguments: unexpected property 'extra'" in result.text
    assert asked == [], "an invalid call must not reach a person for approval"
    skipped = [record for record in journal.read_all() if record.kind == "tool.skipped"]
    assert skipped and skipped[0].payload["reason"].startswith("invalid arguments:")
