"""The Python fallback for the file tools (docs/03-platform.md).

The plan says the engine still works where the Rust binary was never built.
Before this, a missing binary turned `read`, `write` and `list` into skips, so
the claim was only in the README. These tests hide the binary on purpose and
prove the three tools still answer, with the same shape the binary uses.

The explicit-binary failure stays a skip: a caller that named a path needs to
hear that the path is gone, not be quietly served by a different
implementation.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from kraken import pytools_fallback, toolproc
from kraken.clock import FixedClock
from kraken.harness import approval, audit
from kraken.harness.execute import execute_tool
from kraken.harness.run import ToolNotRun, run_tool
from kraken.journal import Journal
from kraken.provider import ToolCall
from kraken.tools import CATALOG

SPECS = {spec.name: spec for spec in CATALOG}


def hide_binary(monkeypatch: pytest.MonkeyPatch) -> None:
    def missing(search=None):
        raise toolproc.ToolProcessError("tools: missing (hidden by the test)")

    monkeypatch.setattr(toolproc, "find_binary", missing)


def test_write_then_read_round_trips_without_the_binary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    hide_binary(monkeypatch)
    target = tmp_path / "notes.txt"

    written = run_tool(
        SPECS["write"], {"path": str(target), "content": "halo\n"}, home=tmp_path
    )
    assert written.ok is True
    assert written.meta["impl"] == "python-fallback"
    assert target.read_text(encoding="utf-8") == "halo\n"
    # The temp file is the commit point, not litter next to the target.
    assert not (tmp_path / "notes.txt.kraken-tmp").exists()

    read = run_tool(SPECS["read"], {"path": str(target)}, home=tmp_path)
    assert read.ok is True
    assert read.text == "halo\n"
    assert read.meta["bytes"] == len("halo\n")


def test_write_creates_parents_only_when_asked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    hide_binary(monkeypatch)
    target = tmp_path / "a" / "b" / "c.txt"

    refused = run_tool(SPECS["write"], {"path": str(target), "content": "x"}, home=tmp_path)
    assert refused.ok is False
    assert not target.exists()

    created = run_tool(
        SPECS["write"],
        {"path": str(target), "content": "x", "create_parents": True},
        home=tmp_path,
    )
    assert created.ok is True
    assert target.read_text(encoding="utf-8") == "x"


def test_read_honours_offset(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    hide_binary(monkeypatch)
    target = tmp_path / "log.txt"
    target.write_text("0123456789abcdef", encoding="utf-8")

    result = run_tool(
        SPECS["read"], {"path": str(target), "offset": 2, "limit": 100}, home=tmp_path
    )
    assert result.text == "23456789abcdef"


def test_read_truncates_in_the_middle_and_keeps_the_tail(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    hide_binary(monkeypatch)
    target = tmp_path / "big.txt"
    target.write_text("A" * 5000 + "TAIL", encoding="utf-8")

    result = run_tool(SPECS["read"], {"path": str(target), "limit": 200}, home=tmp_path)
    assert "[truncated" in result.text
    assert result.text.startswith("A")
    assert result.text.endswith("TAIL")
    assert result.meta["truncated"] is True


def test_list_is_sorted_and_names_kind_and_size(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    hide_binary(monkeypatch)
    (tmp_path / "b.txt").write_text("bb", encoding="utf-8")
    (tmp_path / "a.txt").write_text("a", encoding="utf-8")
    (tmp_path / "sub").mkdir()

    result = run_tool(SPECS["list"], {"path": str(tmp_path)}, home=tmp_path)
    lines = result.text.splitlines()
    assert lines == sorted(lines)
    assert any(line.startswith("dir ") and line.endswith(" sub") for line in lines)
    assert any(line.startswith("file") and line.endswith(" a.txt") for line in lines)


def test_list_recursive_descends(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    hide_binary(monkeypatch)
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "deep.txt").write_text("x", encoding="utf-8")

    result = run_tool(SPECS["list"], {"path": str(tmp_path), "recursive": True}, home=tmp_path)
    assert "deep.txt" in result.text


def test_a_missing_file_is_a_tool_failure_not_a_crash(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    hide_binary(monkeypatch)
    result = run_tool(SPECS["read"], {"path": str(tmp_path / "nope")}, home=tmp_path)
    assert result.ok is False
    assert result.error
    assert "nope" in result.error


def test_only_file_tools_fall_back(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    hide_binary(monkeypatch)
    with pytest.raises(ToolNotRun):
        run_tool(SPECS["shell"], {"cmd": "true"}, home=tmp_path)


def test_an_explicit_missing_binary_stays_a_skip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    hide_binary(monkeypatch)
    with pytest.raises(ToolNotRun):
        run_tool(
            SPECS["read"],
            {"path": str(tmp_path / "a")},
            binary=tmp_path / "absent",
            home=tmp_path,
        )


def test_truncate_middle_never_splits_a_character() -> None:
    text, truncated = pytools_fallback.truncate_middle("\u00e9" * 40_000, 1000)
    assert truncated is True
    assert "\ufffd" not in text
    assert "[truncated" in text
    assert text.startswith("\u00e9")
    # Marker + kept head and tail stay near the requested ceiling.
    assert len(text.encode("utf-8")) < 1100


def test_truncate_middle_leaves_short_text_alone() -> None:
    text, truncated = pytools_fallback.truncate_middle("short", 100)
    assert (text, truncated) == ("short", False)


def test_the_harness_records_the_fallback_as_a_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    hide_binary(monkeypatch)
    target = tmp_path / "out.txt"
    clock = FixedClock(1_700_000_000_000)
    journal = Journal(tmp_path / "s.ndjson", clock, session="s")
    trail = audit.Audit(journal, clock)

    executed = execute_tool(
        ToolCall(id="c1", name="write", arguments={"path": str(target), "content": "ok"}),
        SPECS,
        mode=approval.Mode.AUTO,
        audit_trail=trail,
        home=tmp_path,
        inside_workspace=True,
    )

    assert executed.ran is True
    assert target.read_text(encoding="utf-8") == "ok"
    assert [record.kind for record in journal.read_all()] == [
        "approval.decision",
        "tool.call",
        "tool.result",
    ]
    # The journal carries the absence of a binary nowhere; the result is real.
    assert json.loads(json.dumps(journal.read_all()[-1].payload))["ok"] is True


def test_truncation_matches_the_shared_golden_vectors() -> None:
    vectors = json.loads(
        (Path(__file__).resolve().parent / "vectors" / "truncate.json").read_text(
            encoding="utf-8"
        )
    )["cases"]
    for case in vectors:
        out, truncated = pytools_fallback.truncate_middle(case["text"], case["limit"])
        assert out == case["output"], case["name"]
        assert truncated is case["truncated"], case["name"]
