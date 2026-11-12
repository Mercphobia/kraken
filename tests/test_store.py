"""Store tests (docs/05-engine.md).

Not a database. Whoever needs a query has data that belongs in the journal
instead. What matters here: an interrupted write never leaves a half file, a
missing key is distinguishable from a stored null, and concurrent writers do not
lose each other's updates.
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path

import pytest

from kraken.store import Store


def test_missing_store_reads_as_none(tmp_path: Path) -> None:
    store = Store(tmp_path / "store.json")
    assert store.get("identity.pin") is None
    assert store.contains("identity.pin") is False


def test_stored_null_is_present_but_none(tmp_path: Path) -> None:
    # The first version could not tell these apart, which is the K5 pattern of
    # one type carrying two meanings.
    path = tmp_path / "store.json"
    Store(path).set("k", None)
    store = Store(path)
    assert store.get("k") is None
    assert store.contains("k") is True


def test_set_then_get_roundtrip(tmp_path: Path) -> None:
    path = tmp_path / "store.json"
    Store(path).set("identity.pin", "abc123")
    assert Store(path).get("identity.pin") == "abc123"


def test_keys_are_independent(tmp_path: Path) -> None:
    store = Store(tmp_path / "store.json")
    store.set("a", 1)
    store.set("b", [1, 2])
    store.set("a", 2)
    assert store.get("a") == 2
    assert store.get("b") == [1, 2]


def test_write_leaves_no_tmp_file(tmp_path: Path) -> None:
    path = tmp_path / "store.json"
    Store(path).set("k", "v")
    assert path.exists()
    assert not list(tmp_path.glob("*.tmp"))
    assert json.loads(path.read_text(encoding="utf-8")) == {"k": "v"}


def test_previous_version_survives_a_failed_write(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "store.json"
    store = Store(path)
    store.set("k", "old")

    def boom(*_args: object, **_kwargs: object) -> None:
        raise OSError("disk full")

    # The rename is the commit point; failing before it must leave the old file.
    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(OSError):
        store.set("k", "new")
    assert json.loads(path.read_text(encoding="utf-8")) == {"k": "old"}


def test_concurrent_writers_do_not_lose_updates(tmp_path: Path) -> None:
    path = tmp_path / "store.json"
    Store(path).set("seed", 0)
    barrier = threading.Barrier(4)

    def writer(tag: str) -> None:
        barrier.wait()
        for index in range(10):
            Store(path).set(f"{tag}.{index}", index)

    threads = [threading.Thread(target=writer, args=(f"t{n}",)) for n in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    data = json.loads(path.read_text(encoding="utf-8"))
    assert len(data) == 1 + 4 * 10


def test_nan_is_refused_instead_of_written(tmp_path: Path) -> None:
    path = tmp_path / "store.json"
    with pytest.raises(ValueError):
        Store(path).set("bad", float("nan"))
    assert not path.exists()


def test_corrupt_store_stops_instead_of_returning_empty(tmp_path: Path) -> None:
    path = tmp_path / "store.json"
    path.write_text("{not json", encoding="utf-8")
    store = Store(path)
    with pytest.raises(ValueError) as error:
        store.get("k")
    assert "store.json" in str(error.value)
