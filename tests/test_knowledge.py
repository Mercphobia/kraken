"""Knowledge claims (docs/10-skills.md): live, superseded, archived.

The milestone's done criteria, as tests: a retracted claim leaves query()
but stays readable through get(); retracting twice is idempotent; a
superseded claim points at its replacement and also leaves query().
"""

from __future__ import annotations

from pathlib import Path

import pytest

from kraken.clock import FixedClock
from kraken.knowledge import KnowledgeStore


def make_store(tmp_path: Path) -> KnowledgeStore:
    return KnowledgeStore(tmp_path / "knowledge.json", FixedClock(1_700_000_000_000))


def test_add_then_query_returns_live_claims(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    claim = store.add("the deploy uses port 8080", source="probe", session="s1")
    assert claim.state == "live"
    assert claim.confidence == 1.0
    assert [found.text for found in store.query()] == ["the deploy uses port 8080"]


def test_query_filters_by_text(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    store.add("deploy uses port 8080", source="probe", session="s1")
    store.add("database is postgres", source="probe", session="s1")
    assert [found.text for found in store.query("port")] == ["deploy uses port 8080"]


def test_retracted_claim_leaves_query_but_get_still_reads_it(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    claim = store.add("the cache TTL is 60s", source="docs", session="s1")
    retracted = store.retract(claim.id, "measured 300s in production")
    assert retracted.state == "archived"
    assert retracted.reason == "measured 300s in production"
    assert store.query() == []
    kept = store.get(claim.id)
    assert kept is not None
    assert kept.text == "the cache TTL is 60s"
    assert kept.state == "archived"


def test_retract_twice_is_idempotent(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    claim = store.add("staging mirrors production", source="guess", session="s1")
    first = store.retract(claim.id, "it does not")
    second = store.retract(claim.id, "a different second reason")
    assert second == first  # unchanged, reason and all: no duplicate record
    assert len(store.all_claims()) == 1


def test_retract_unknown_id_raises(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    with pytest.raises(KeyError):
        store.retract("no-such-claim", "reason")


def test_supersede_marks_old_claim_and_points_at_the_new_one(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    old = store.add("timeout is 30s", source="config", session="s1")
    new = store.add("timeout is 45s", source="config", session="s2")
    marked = store.supersede(old.id, new.id)
    assert marked.state == "superseded"
    assert marked.superseded_by == new.id
    assert [found.id for found in store.query()] == [new.id]
    assert store.get(old.id) is not None


def test_claims_survive_a_fresh_store_on_the_same_file(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    claim = store.add("persistent fact", source="probe", session="s1")
    store.retract(claim.id, "no longer true")
    reopened = make_store(tmp_path)
    kept = reopened.get(claim.id)
    assert kept is not None and kept.state == "archived"
    assert reopened.query() == []
