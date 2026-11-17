"""Todo (docs/06-tools.md, tier 2): the session task list on disk."""

from __future__ import annotations

from pathlib import Path

from kraken.todo import TodoStore


def test_add_list_complete(tmp_path: Path) -> None:
    store = TodoStore(tmp_path / "todo.json")
    first = store.add("write the parser")
    store.add("ship it")
    assert [item.text for item in store.items()] == ["write the parser", "ship it"]
    done = store.complete(first.id)
    assert done.done is True
    assert [item.text for item in store.open_items()] == ["ship it"]


def test_items_survive_a_fresh_store(tmp_path: Path) -> None:
    TodoStore(tmp_path / "todo.json").add("persist me")
    assert [item.text for item in TodoStore(tmp_path / "todo.json").items()] == ["persist me"]


def test_clear_completed_keeps_open_items(tmp_path: Path) -> None:
    store = TodoStore(tmp_path / "todo.json")
    item = store.add("finish me")
    store.add("keep me")
    store.complete(item.id)
    store.clear_completed()
    assert [held.text for held in store.items()] == ["keep me"]
