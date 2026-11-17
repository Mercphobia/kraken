"""Identity changes (docs/10-skills.md, kraken/identity.py): through approval.

The milestone's done criteria, as tests: an absent IDENTITY.md is not an
error, and a change goes through approval carrying a diff -- approved, the
file changes; refused, the file is byte-identical to before.
"""

from __future__ import annotations

from pathlib import Path

from kraken.identity import load_identity, propose_identity_change


def test_absent_identity_is_not_an_error(tmp_path: Path) -> None:
    identity = load_identity(tmp_path / "IDENTITY.md")
    assert identity.present is False
    assert identity.text == ""


def test_approved_change_writes_and_the_approver_saw_a_diff(tmp_path: Path) -> None:
    path = tmp_path / "IDENTITY.md"
    path.write_text("old line\n", encoding="utf-8")
    seen: list[str] = []

    def approve(diff: str) -> bool:
        seen.append(diff)
        return True

    result = propose_identity_change(path, "new line\n", approve=approve)
    assert path.read_text(encoding="utf-8") == "new line\n"
    assert result.present is True
    assert result.needs_approval is False
    assert "-old line" in seen[0] and "+new line" in seen[0]


def test_refused_change_leaves_the_file_untouched(tmp_path: Path) -> None:
    path = tmp_path / "IDENTITY.md"
    path.write_text("keep me\n", encoding="utf-8")
    result = propose_identity_change(path, "replace me\n", approve=lambda diff: False)
    assert path.read_text(encoding="utf-8") == "keep me\n"
    assert result.needs_approval is True
    assert result.diff is not None and "+replace me" in result.diff


def test_change_to_an_absent_identity_creates_it_when_approved(tmp_path: Path) -> None:
    path = tmp_path / "IDENTITY.md"
    result = propose_identity_change(path, "first identity\n", approve=lambda diff: True)
    assert path.read_text(encoding="utf-8") == "first identity\n"
    assert result.present is True


def test_unchanged_text_needs_no_approval(tmp_path: Path) -> None:
    path = tmp_path / "IDENTITY.md"
    path.write_text("same\n", encoding="utf-8")
    calls: list[str] = []
    result = propose_identity_change(
        path, "same\n", approve=lambda diff: calls.append(diff) or False
    )
    assert calls == []  # no change, no question
    assert result.needs_approval is False
