"""Todo: the session task list (docs/06-tools.md, tier 2).

A plain list on disk: what is being worked on, and whether it is done.
Progress lives here, not in memory -- memory is for facts that outlive the
task, and a finished task list in every future context is noise.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import cast

from kraken.journal import new_id
from kraken.store import Store, Value


@dataclass(frozen=True)
class TodoItem:
    id: str
    text: str
    done: bool = False

    def to_dict(self) -> dict[str, object]:
        return {"id": self.id, "text": self.text, "done": self.done}

    @staticmethod
    def from_dict(data: Mapping[str, object]) -> "TodoItem":
        return TodoItem(
            id=str(data["id"]),
            text=str(data["text"]),
            done=bool(data.get("done", False)),
        )


class TodoStore:
    def __init__(self, path: Path) -> None:
        self._store = Store(Path(path))
        self._counter = 0

    def _items(self) -> list[TodoItem]:
        raw = self._store.get("items")
        return [TodoItem.from_dict(item) for item in raw if isinstance(item, dict)] if isinstance(raw, list) else []

    def _save(self, items: list[TodoItem]) -> None:
        self._store.set("items", cast(Value, [item.to_dict() for item in items]))

    def add(self, text: str) -> TodoItem:
        # new_id is time-based; a local counter keeps two adds inside one
        # millisecond distinct without a clock dependency here.
        self._counter += 1
        item = TodoItem(id=f"{new_id()}-{self._counter}", text=text)
        self._save([*self._items(), item])
        return item

    def items(self) -> list[TodoItem]:
        return self._items()

    def open_items(self) -> list[TodoItem]:
        return [item for item in self._items() if not item.done]

    def complete(self, item_id: str) -> TodoItem:
        items = self._items()
        for index, item in enumerate(items):
            if item.id == item_id:
                updated = replace(item, done=True)
                items[index] = updated
                self._save(items)
                return updated
        raise KeyError(f"todo: unknown item {item_id!r}")

    def clear_completed(self) -> None:
        self._save([item for item in self._items() if not item.done])
