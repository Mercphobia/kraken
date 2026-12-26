"""Workspace tools: atomic multi-file patch, repo map, and git inspection."""

from __future__ import annotations

import subprocess
from pathlib import Path

from kraken import checkpoints, pytools
from kraken.clock import FixedClock
from kraken.harness import approval, audit, sandbox
from kraken.harness.execute import execute_tool
from kraken.journal import Journal
from kraken.provider import ToolCall
from kraken.tools import CATALOG

SPECS = {spec.name: spec for spec in CATALOG}


def call(tmp_path: Path, name: str, arguments: dict[str, object]):
    return pytools.run_python_tool(
        name, arguments, tmp_path / "home", cwd=tmp_path
    )


def test_apply_patch_updates_creates_and_deletes_atomically(tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_text("hello world\n", encoding="utf-8")
    (tmp_path / "b.txt").write_text("remove me\n", encoding="utf-8")

    result = call(
        tmp_path,
        "apply_patch",
        {
            "edits": [
                {"path": "a.txt", "old": "world", "new": "kraken"},
                {"path": "c.txt", "create": True, "content": "new file\n"},
                {"path": "b.txt", "delete": True},
            ]
        },
    )

    assert result.ok is True, result.error
    assert (tmp_path / "a.txt").read_text(encoding="utf-8") == "hello kraken\n"
    assert (tmp_path / "c.txt").read_text(encoding="utf-8") == "new file\n"
    assert not (tmp_path / "b.txt").exists()
    assert "changed 3 file(s)" in result.text


def test_apply_patch_leaves_every_file_untouched_on_one_bad_edit(tmp_path: Path) -> None:
    target = tmp_path / "a.txt"
    target.write_text("one\n", encoding="utf-8")

    result = call(
        tmp_path,
        "apply_patch",
        {
            "edits": [
                {"path": "a.txt", "old": "one", "new": "two"},
                {"path": "b.txt", "old": "missing", "new": "x"},
            ]
        },
    )

    assert result.ok is False
    assert "does not exist" in str(result.error)
    assert target.read_text(encoding="utf-8") == "one\n"


def test_apply_patch_requires_unique_old_text_unless_replace_all(tmp_path: Path) -> None:
    target = tmp_path / "a.txt"
    target.write_text("x x x\n", encoding="utf-8")

    ambiguous = call(
        tmp_path, "apply_patch", {"edits": [{"path": "a.txt", "old": "x", "new": "y"}]}
    )
    assert ambiguous.ok is False
    assert "occurs 3 times" in str(ambiguous.error)

    replaced = call(
        tmp_path,
        "apply_patch",
        {"edits": [{"path": "a.txt", "old": "x", "new": "y", "replace_all": True}]},
    )
    assert replaced.ok is True
    assert target.read_text(encoding="utf-8") == "y y y\n"


def test_apply_patch_refuses_a_path_outside_the_workspace(tmp_path: Path) -> None:
    result = call(
        tmp_path,
        "apply_patch",
        {"edits": [{"path": "../escape.txt", "create": True, "content": "no"}]},
    )
    assert result.ok is False
    assert "escapes workspace" in str(result.error)


def test_tool_paths_includes_nested_apply_patch_edits(tmp_path: Path) -> None:
    paths = sandbox.tool_paths(
        "apply_patch",
        {"edits": [{"path": "a.txt"}, {"path": "sub/b.txt", "create": True}]},
    )
    assert paths == ["a.txt", "sub/b.txt"]
    outside = sandbox.resolve_inside
    assert outside(tmp_path, "a.txt") == tmp_path / "a.txt"


def test_apply_patch_checkpoints_every_file_before_writing(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "a.txt").write_text("old a\n", encoding="utf-8")
    (ws / "b.txt").write_text("old b\n", encoding="utf-8")
    clock = FixedClock(1_700_000_000_000)
    journal = Journal(tmp_path / "s.ndjson", clock, session="s")
    trail = audit.Audit(journal, clock)

    executed = execute_tool(
        ToolCall(
            id="c1",
            name="apply_patch",
            arguments={
                "edits": [
                    {"path": "a.txt", "old": "old", "new": "new"},
                    {"path": "b.txt", "old": "old", "new": "new"},
                ]
            },
        ),
        SPECS,
        mode=approval.Mode.AUTO,
        audit_trail=trail,
        home=tmp_path,
        cwd=ws,
        snapshots=True,
    )

    assert executed.ran is True
    records = checkpoints.read_all(tmp_path, "s")
    assert [row["path"] for row in records] == [str(ws / "a.txt"), str(ws / "b.txt")]


def test_repo_map_lists_files_and_python_symbols(tmp_path: Path) -> None:
    (tmp_path / "mod.py").write_text("class A:\n    pass\n\n\ndef run():\n    pass\n", encoding="utf-8")
    (tmp_path / "notes.txt").write_text("hi\n", encoding="utf-8")
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "skip.js").write_text("x\n", encoding="utf-8")

    result = call(tmp_path, "repo_map", {})

    assert result.ok is True
    assert "mod.py (6 lines)" in result.text
    assert "A, run" in result.text
    assert "notes.txt" in result.text
    assert "skip.js" not in result.text


def _git_repo(tmp_path: Path) -> None:
    for argv in (
        ["init", "-q"],
        ["config", "user.email", "tools@example.com"],
        ["config", "user.name", "Tools Test"],
    ):
        subprocess.run(["git", *argv], cwd=tmp_path, check=True)


def test_git_status_diff_and_commit(tmp_path: Path) -> None:
    _git_repo(tmp_path)
    (tmp_path / "a.txt").write_text("one\n", encoding="utf-8")
    subprocess.run(["git", "add", "a.txt"], cwd=tmp_path, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=tmp_path, check=True)
    (tmp_path / "a.txt").write_text("two\n", encoding="utf-8")

    status = call(tmp_path, "git_status", {})
    diff = call(tmp_path, "git_diff", {})
    commit = call(tmp_path, "git_commit", {"message": "change a", "stage_all": True})

    assert status.ok is True and " M a.txt" in status.text
    assert diff.ok is True and "-one" in diff.text and "+two" in diff.text
    assert commit.ok is True, commit.error
    log = subprocess.run(
        ["git", "log", "-1", "--pretty=%s"], cwd=tmp_path, capture_output=True, text=True, check=True
    )
    assert log.stdout.strip() == "change a"
