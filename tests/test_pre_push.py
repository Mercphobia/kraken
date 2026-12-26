"""The pre-push and hook-install guards for the plan-local rule (docs/17).

The push hook is the only layer that can stop a forced `git add` from sending
`docs/` or a plan file to a remote, so it is tested by running it against a
throwaway repository with a real commit range, not by grepping its text.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
HOOK = REPO / ".githooks" / "pre-push"
SETUP_HOOKS = REPO / "scripts" / "setup-hooks.sh"


def _git(cwd: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", *args], cwd=cwd, capture_output=True, text=True, check=True
    )
    return result.stdout.strip()


def _run_push_hook(tmp_path: Path, path: str) -> subprocess.CompletedProcess[str]:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test")
    target = repo / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("x\n", encoding="utf-8")
    hook = repo / ".githooks" / "pre-push"
    hook.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(HOOK, hook)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "test: add a file")
    head = _git(repo, "rev-parse", "HEAD")
    zero = "0" * 40
    remote = tmp_path / "remote.git"
    _git(tmp_path, "init", "--bare", "-q", str(remote))
    return subprocess.run(
        ["bash", ".githooks/pre-push", "origin", str(remote)],
        cwd=repo,
        input=f"refs/heads/main {head} refs/heads/main {zero}\n",
        capture_output=True,
        text=True,
    )


@pytest.mark.parametrize("path", ["README.md", "CHANGELOG.md", "planning.md"])
def test_the_push_hook_allows_ordinary_markdown(tmp_path: Path, path: str) -> None:
    result = _run_push_hook(tmp_path, path)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize(
    "path", ["docs/x.md", "PLAN.md", "plan.md", "plan-v2.md", "sub/a-plan.md"]
)
def test_the_push_hook_blocks_plan_files_case_insensitively(
    tmp_path: Path, path: str
) -> None:
    result = _run_push_hook(tmp_path, path)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "Push refused" in result.stdout + result.stderr


def test_setup_hooks_sets_the_repository_hooks_path(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    (repo / ".githooks").mkdir()
    shutil.copy2(HOOK, repo / ".githooks" / "pre-push")
    script = repo / "scripts" / "setup-hooks.sh"
    script.parent.mkdir()
    shutil.copy2(SETUP_HOOKS, script)
    result = subprocess.run(
        ["bash", "scripts/setup-hooks.sh"], cwd=repo, capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr
    assert _git(repo, "config", "--get", "core.hooksPath") == ".githooks"
