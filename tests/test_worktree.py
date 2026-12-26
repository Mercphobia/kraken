"""Per-session git worktrees and the pull-request helper."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from kraken import cli, worktree


def _repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    for argv in (
        ["init", "-q"],
        ["config", "user.email", "wt@example.com"],
        ["config", "user.name", "Worktree Test"],
    ):
        subprocess.run(["git", *argv], cwd=repo, check=True)
    (repo / "a.txt").write_text("one\n", encoding="utf-8")
    subprocess.run(["git", "add", "a.txt"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=repo, check=True)
    return repo


def test_worktree_create_list_and_remove(tmp_path: Path, monkeypatch) -> None:
    repo = _repo(tmp_path)
    monkeypatch.chdir(repo)

    assert cli.main(["worktree", "create", "sess1", "--json"]) == 0
    target = tmp_path / "repo.worktrees" / "sess1"
    assert target.is_dir()
    assert (target / "a.txt").read_text(encoding="utf-8") == "one\n"

    listed = worktree.list_worktrees(worktree.repo_root(repo))
    assert any(row.path == target and row.branch == "kraken/sess1" for row in listed)

    assert cli.main(["worktree", "remove", "sess1"]) == 0
    assert not target.exists()


def test_worktree_rejects_bad_session_and_duplicate_path(tmp_path: Path, monkeypatch) -> None:
    repo = _repo(tmp_path)
    monkeypatch.chdir(repo)

    assert cli.main(["worktree", "create", "../escape"]) == 1
    assert cli.main(["worktree", "create", "sess1"]) == 0
    assert cli.main(["worktree", "create", "sess2", "--path", str(tmp_path / "repo.worktrees" / "sess1")]) == 1


def test_worktree_list_json_is_parseable(tmp_path: Path, monkeypatch, capsys) -> None:
    repo = _repo(tmp_path)
    monkeypatch.chdir(repo)
    cli.main(["worktree", "create", "sess1"])
    capsys.readouterr()
    assert cli.main(["worktree", "list", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert any(row["session"] == "sess1" for row in rows)
