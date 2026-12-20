"""Context compaction: the 80% rule from docs/05-engine.md.

Compaction runs inside a turn once the request passes 80% of the window, not
when the window is full. The model sees a structured digest (asked, tried,
result) plus the newest exchange; the raw messages stay in the journal; every
squeeze is a `context.compact` record with the estimate before and after; and
a summary built from a tainted history stays tainted.
"""

from __future__ import annotations

from pathlib import Path

from kraken.clock import FixedClock
from kraken.context import (
    COMPACT_AT,
    KEEP_RECENT,
    compact,
    digest,
    estimate_tokens,
    needs_compaction,
)
from kraken.journal import Journal
from kraken.loop import Budget, Loop, ToolOutcome
from kraken.provider import EchoProvider, Reply, ToolCall


def test_the_threshold_is_eighty_percent_of_the_window() -> None:
    mark = int(1000 * COMPACT_AT)
    assert mark == 800
    assert needs_compaction(mark - 1, 1000) is False
    assert needs_compaction(mark, 1000) is True
    assert needs_compaction(10**9, 0) is False, "no window number, no compaction"


def test_estimate_counts_system_messages_and_tools() -> None:
    messages = [{"role": "user", "content": "x" * 400}]
    bare = estimate_tokens(messages)
    assert estimate_tokens(messages, system="y" * 400) > bare
    assert estimate_tokens(messages, tools=[{"type": "function"}]) > bare


def test_the_digest_is_structured_not_a_transcript() -> None:
    text = digest(
        [
            {"role": "user", "content": "fix the parser"},
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {"function": {"name": "read", "arguments": '{"path": "a.py"}'}}
                ],
            },
            {"role": "tool", "content": "def parse(): ..."},
        ]
    )
    assert "- fix the parser" in text
    assert "- read" in text
    assert text.index("Asked:") < text.index("Tried:") < text.index("Result:")


def test_a_clipped_entry_states_the_omitted_count() -> None:
    text = digest([{"role": "tool", "content": "z" * 500}])
    assert "chars omitted)" in text
    assert "z" * 500 not in text


def test_the_digest_bounds_each_section_and_says_what_it_left_out() -> None:
    messages = [{"role": "user", "content": f"question {i}"} for i in range(20)]
    text = digest(messages)
    assert "earlier entries omitted)" in text
    assert "question 19" in text
    assert "question 0" not in text


def test_compaction_keeps_the_newest_exchange_and_drops_the_rest() -> None:
    messages = [{"role": "user", "content": f"m{i}"} for i in range(10)]
    out, summary = compact(messages)
    assert len(out) == KEEP_RECENT + 1
    assert out[0]["content"] == summary
    assert "[compacted context]" in summary
    assert [m["content"] for m in out[1:]] == [f"m{i}" for i in range(6, 10)]


def test_compaction_does_nothing_when_there_is_nothing_to_drop() -> None:
    messages = [{"role": "user", "content": "only"}]
    out, summary = compact(messages)
    assert out == messages and summary == ""


def test_a_tainted_summary_stays_tainted_under_a_nonce_marker() -> None:
    messages = [{"role": "user", "content": f"m{i}"} for i in range(8)]
    _out, summary = compact(messages, tainted=True, nonce="abcd1234")
    assert summary.startswith("<<DATA tool=context.compact call=summary id=abcd1234>>")
    assert summary.endswith("<<END id=abcd1234>>")
    body = summary.split(">>\n", 1)[1].rsplit("\n<<END", 1)[0]
    assert body == digest(messages[: len(messages) - KEEP_RECENT])


def _loop(tmp_path: Path, window_tokens: int, tainted=None) -> tuple[Loop, Journal, EchoProvider]:
    clock = FixedClock(1_700_000_000_000)
    journal = Journal(tmp_path / "s.ndjson", clock, session="s")
    script = [
        Reply(text="", tool_calls=[ToolCall(id=f"c{i}", name="read", arguments={"path": f"f{i}.py"})])
        for i in range(9)
    ] + [Reply(text="done")]
    provider = EchoProvider(script)
    loop = Loop(
        journal=journal,
        provider=provider,
        clock=clock,
        execute=lambda call: ToolOutcome(ok=True, text="r" * 400),
        budget=Budget(max_tokens=100_000, max_tool_calls=40, max_wall_s=900),
        tools=[{"type": "function", "function": {"name": "read"}}],
        system="sys",
        window_tokens=window_tokens,
        tainted=tainted,
    )
    return loop, journal, provider


def test_the_loop_compacts_once_the_window_passes_eighty_percent(tmp_path: Path) -> None:
    loop, journal, provider = _loop(tmp_path, window_tokens=600)  # threshold 480
    result = loop.run("go")
    assert result.answer == "done"

    compacts = [record for record in journal.read_all() if record.kind == "context.compact"]
    assert compacts, "the window was crossed and nothing was compacted"
    payload = compacts[0].payload
    assert payload["before"] >= 480 and payload["after"] < payload["before"]
    assert payload["dropped"] > 0 and payload["tainted"] is False
    # the request after the squeeze carried the digest instead of the raw start
    later = provider.seen[-1]
    assert any("[compacted context]" in str(m.get("content", "")) for m in later)
    assert journal.verify() == (True, -1)


def test_a_tainted_session_compacts_into_a_marked_summary(tmp_path: Path) -> None:
    loop, journal, provider = _loop(tmp_path, window_tokens=600, tainted=lambda: True)
    loop.run("go")
    compacts = [record for record in journal.read_all() if record.kind == "context.compact"]
    assert compacts and compacts[0].payload["tainted"] is True
    later = provider.seen[-1]
    assert any(
        str(m.get("content", "")).startswith("<<DATA tool=context.compact")
        for m in later
        if m.get("role") == "user"
    ), "the summary kept the taint marker"


def test_no_window_no_compaction(tmp_path: Path) -> None:
    loop, journal, _provider = _loop(tmp_path, window_tokens=0)
    loop.run("go")
    assert not [record for record in journal.read_all() if record.kind == "context.compact"]
