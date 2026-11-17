"""The harness claim that can only be checked by breaking it (K7).

One record per call, written before the tool runs. The settle here is a journal
that cannot take a write: if the call record fails, the tool must not run. And
the ordering: no `tool.result` may appear in the journal before the `tool.call`
with the same id, because a result that arrives first means the tool ran while
nobody was recording.

Revert-check for the ordering test: move the `tool_call_record_note` call in
`execute.execute_tool` below `run.run_tool` and this file goes red -- the tool
touches a file before the journal knows it exists.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from kraken.clock import FixedClock
from kraken.harness import approval, audit
from kraken.harness.execute import execute_tool
from kraken.journal import Journal, JournalError
from kraken.provider import ToolCall
from kraken.tools import ToolSpec

READ_SPEC = ToolSpec(
    name="read",
    description="Read a file.",
    effects=frozenset({"read"}),
    risk="read",
    reversible=True,
    schema={"type": "object", "properties": {}},
    impl="rust",
)


class RefusingJournal(Journal):
    """A journal whose writes fail, standing in for a full disk."""

    def append(self, kind: str, payload: dict[str, object] | None = None):  # type: ignore[override]
        raise JournalError(f"journal refuses: {kind}")


def ok_binary(tmp_path: Path, marker: Path) -> Path:
    payload = json.dumps({"ok": True, "text": "read", "meta": {}})
    path = tmp_path / "fake-tools"
    path.write_text(
        "#!/bin/sh\n"
        f'printf "%s\\n" \'touch {marker}\'\n'
        f"touch '{marker}'\n"
        f"printf '%s\\n' '{payload}'\n",
        encoding="utf-8",
    )
    path.chmod(0o755)
    return path


def test_an_unrecordable_call_does_not_run(tmp_path: Path) -> None:
    clock = FixedClock(1_700_000_000_000)
    trail = audit.Audit(RefusingJournal(tmp_path / "s.ndjson", clock, session="s"), clock)
    marker = tmp_path / "ran"
    binary = ok_binary(tmp_path, marker)

    with pytest.raises(JournalError):
        execute_tool(
            ToolCall(id="c1", name="read", arguments={"path": "a"}),
            {"read": READ_SPEC},
            mode=approval.Mode.AUTO,
            audit_trail=trail,
            binary=binary,
        )

    assert not marker.exists(), "the tool ran before the journal could record it"


def test_no_result_appears_before_its_call(tmp_path: Path) -> None:
    clock = FixedClock(1_700_000_000_000)
    journal = Journal(tmp_path / "s.ndjson", clock, session="s")
    trail = audit.Audit(journal, clock)
    execute_tool(
        ToolCall(id="c1", name="read", arguments={"path": "a"}),
        {"read": READ_SPEC},
        mode=approval.Mode.AUTO,
        audit_trail=trail,
        binary=ok_binary(tmp_path, tmp_path / "marker"),
    )

    seen_calls: set[str] = set()
    for record in journal.read_all():
        call_id = record.payload.get("call_id")
        if record.kind == "tool.call":
            assert call_id not in seen_calls, f"two call records for {call_id}"
            seen_calls.add(str(call_id))
        if record.kind == "tool.result":
            assert str(call_id) in seen_calls, f"result before call for {call_id}"
    assert seen_calls == {"c1"}
