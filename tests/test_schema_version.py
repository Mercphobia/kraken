"""Schema version on the opening journal record (docs/05).

The opening record names the layout (`schema: 1`); a journal that names a
different number is refused with its own words -- `verify` says why it is
BROKEN, not only where -- and a journal written before the field existed is
still readable, because absence means this schema.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from kraken import cli
from kraken.clock import FixedClock
from kraken.journal import SUPPORTED_SCHEMA, Journal, JournalError
from kraken.session import SCHEMA_VERSION, SessionStore

CLOCK = FixedClock(1_700_000_000_000)


def _journal(home: Path, session: str) -> Journal:
    root = home / "sessions"
    root.mkdir(parents=True, exist_ok=True)
    return Journal(root / f"{session}.ndjson", CLOCK, session=session)


def test_the_opening_record_names_schema_one(tmp_path: Path) -> None:
    store = SessionStore(tmp_path / "sessions", CLOCK)
    session = store.create(cwd=str(tmp_path))
    first = store.journal_for(session.id).read_all()[0]
    assert first.kind == "session.created"
    assert first.payload["schema"] == SCHEMA_VERSION == SUPPORTED_SCHEMA == 1

    ensured = store.ensure("fixed", cwd=str(tmp_path))
    opened = store.journal_for(ensured.id).read_all()[0]
    assert opened.payload["schema"] == 1


def test_a_journal_from_another_schema_is_refused_with_its_number(tmp_path: Path) -> None:
    journal = _journal(tmp_path, "s9")
    journal.path.write_text("", encoding="utf-8")
    # write an opening record that names a later schema
    import json
    from kraken.journal import GENESIS, new_id

    body = {
        "id": new_id(CLOCK.now_ms()),
        "kind": "session.created",
        "session": "s9",
        "time": CLOCK.now(),
        "seq": 0,
        "payload": {"cwd": str(tmp_path), "name": "", "schema": 2},
        "prev": GENESIS,
    }
    import hashlib

    digest = hashlib.sha256(journal.canonical(body).encode("utf-8")).hexdigest()
    journal.path.write_text(json.dumps({**body, "hash": digest}) + "\n", encoding="utf-8")

    with pytest.raises(JournalError) as caught:
        journal.read_all()
    message = str(caught.value)
    assert "schema 2" in message and "reads schema 1" in message
    assert journal.verify() == (False, 0)


def test_an_old_journal_without_the_field_is_still_schema_one(tmp_path: Path) -> None:
    journal = _journal(tmp_path, "s1")
    journal.append("session.created", {"cwd": str(tmp_path), "name": ""})
    journal.append("turn.start", {"turn": "t1", "parent_turn": None})
    assert [record.kind for record in journal.read_all()] == ["session.created", "turn.start"]


def test_the_cli_verify_line_carries_the_reason(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    home = tmp_path / "kh"
    journal = _journal(home, "s9")
    import hashlib
    import json
    from kraken.journal import GENESIS, new_id

    body = {
        "id": new_id(CLOCK.now_ms()),
        "kind": "session.created",
        "session": "s9",
        "time": CLOCK.now(),
        "seq": 0,
        "payload": {"cwd": str(tmp_path), "name": "", "schema": 7},
        "prev": GENESIS,
    }
    digest = hashlib.sha256(journal.canonical(body).encode("utf-8")).hexdigest()
    journal.path.write_text(json.dumps({**body, "hash": digest}) + "\n", encoding="utf-8")

    assert cli.main(["--home", str(home), "verify", "s9"]) == 1
    out = capsys.readouterr().out
    assert "BROKEN s9 at record 0" in out
    assert "schema 7" in out
