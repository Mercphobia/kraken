"""Memory (docs/10-skills.md): cross-session facts under a quota.

The milestone's done criterion, as a test: a full memory refuses the next
fact and shows what it currently holds, so the refusal itself carries the
material a consolidation needs.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from kraken.memory import MemoryFullError, MemoryStore


def test_add_and_read_back_per_target(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "memory.json")
    store.add("user", "prefers short answers")
    store.add("memory", "the sandbox clock is UTC")
    assert store.facts("user") == ["prefers short answers"]
    assert store.facts("memory") == ["the sandbox clock is UTC"]
    assert store.all_facts() == ["prefers short answers", "the sandbox clock is UTC"]


def test_facts_survive_a_fresh_store(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "memory.json")
    store.add("user", "works in Asia/Jakarta")
    assert MemoryStore(tmp_path / "memory.json").facts("user") == ["works in Asia/Jakarta"]


def test_full_memory_refuses_and_shows_its_contents(tmp_path: Path) -> None:
    # why: a small quota keeps the test about the rule, not the default.
    store = MemoryStore(tmp_path / "memory.json", quota_chars=20)
    store.add("user", "1234567890")
    store.add("memory", "1234567890")
    with pytest.raises(MemoryFullError) as caught:
        store.add("user", "one more fact")
    message = str(caught.value)
    assert "1234567890" in message  # the current contents ride along
    assert store.all_facts() == ["1234567890", "1234567890"]  # nothing was added


def test_remove_frees_quota_for_consolidation(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "memory.json", quota_chars=12)
    store.add("user", "old wording!")
    store.remove("user", 0)
    store.add("user", "new")
    assert store.facts("user") == ["new"]


def test_unknown_target_is_refused(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "memory.json")
    with pytest.raises(ValueError):
        store.add("project", "facts about the user do not live per project")
