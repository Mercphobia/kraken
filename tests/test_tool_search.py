"""tool_search: find a tool by name/description and add it to the wire list."""

from __future__ import annotations

from pathlib import Path

import pytest

from kraken.provider import EchoProvider, Reply, ToolCall
from kraken.tools import by_name, search_tools


def test_search_matches_by_name_and_description() -> None:
    names = [spec.name for spec in search_tools("web search")]
    assert "web_search" in names


def test_search_never_returns_the_searcher() -> None:
    for query in ("tool", "search", "tool search"):
        assert "tool_search" not in [spec.name for spec in search_tools(query)]


def test_search_empty_query_returns_nothing() -> None:
    assert search_tools("") == []
    assert search_tools("!!!") == []


def test_tool_search_tool_returns_names_in_meta(tmp_path: Path) -> None:
    from kraken.harness import run

    result = run.run_tool(by_name("tool_search"), {"query": "web search"}, home=tmp_path)
    assert result.ok is True
    assert "web_search" in result.meta["tools"]
    assert "web_search" in result.text


def test_tool_search_requires_query(tmp_path: Path) -> None:
    from kraken.harness import run

    result = run.run_tool(by_name("tool_search"), {}, home=tmp_path)
    assert result.ok is False


BASE = """\
[provider]
base_url = "https://api.example.test/v1"
model = "gpt-test"
api_key_env = "TEST_KEY"
timeout_s = 5
stream = true

[budget]
max_tokens_per_turn = 120000
max_tool_calls_per_turn = 40
max_wall_s_per_turn = 900
max_delegation_depth = 3

[harness]
approval = "auto"
approval_timeout_s = 300
taint = "on"
sandbox = false
journal_fsync = true
tool_search = true

[tui]
theme = "default"

[agent]
identity_file = "IDENTITY.md"
authority = "x"
style = "x"
"""


def _wire_names(loop) -> list[str]:
    return [
        str(tool["function"]["name"])
        for tool in loop.tools
        if isinstance(tool, dict) and isinstance(tool.get("function"), dict)
    ]


def test_tool_search_puts_only_the_core_tier_on_the_wire(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from kraken.config import load_config
    from kraken.runner import build_loop

    home = tmp_path / "kh"
    home.mkdir()
    (home / "config.toml").write_text(BASE, encoding="utf-8")
    (tmp_path / "repo").mkdir()
    monkeypatch.chdir(tmp_path / "repo")
    loop, _journal = build_loop(
        load_config(home / "config.toml"),
        home,
        provider=EchoProvider([Reply(text="done")]),
        env={},
        approver=lambda request, summary: "approve",
    )
    names = _wire_names(loop)
    assert "tool_search" in names
    assert "read" in names
    assert "web_search" not in names and "browser" not in names


def test_tool_search_adds_the_found_tool_to_the_loop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from kraken.config import load_config
    from kraken.runner import build_loop

    home = tmp_path / "kh"
    home.mkdir()
    (home / "config.toml").write_text(BASE, encoding="utf-8")
    (tmp_path / "repo").mkdir()
    monkeypatch.chdir(tmp_path / "repo")
    script = [
        Reply(
            text="",
            tool_calls=[
                ToolCall(id="c1", name="tool_search", arguments={"query": "web search"})
            ],
        ),
        Reply(text="done"),
    ]
    loop, journal = build_loop(
        load_config(home / "config.toml"),
        home,
        provider=EchoProvider(script),
        env={},
        approver=lambda request, summary: "approve",
    )
    assert "web_search" not in _wire_names(loop)
    result = loop.run("find a search tool")
    assert result.answer == "done"
    names = _wire_names(loop)
    assert "web_search" in names
    # Discovery is a side effect of the result, not a second call: no tool
    # named web_search was executed.
    calls = [r.payload.get("name") for r in journal.read_all() if r.kind == "tool.call"]
    assert calls == ["tool_search"]
