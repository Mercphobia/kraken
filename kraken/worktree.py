"""Git worktrees tied to a session, so parallel work starts on its own tree.

The worktree lives beside the repository by default (``<repo>.worktrees/<id>``)
instead of inside it: a nested checkout would show up as untracked files and
make every status noisy. The session id is validated with the same pattern the
session store uses, so a path segment cannot escape the parent directory.
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path

from kraken.session import SESSION_ID


class WorktreeError(RuntimeError):
    """A git worktree command failed or the named session is invalid."""


@dataclass(frozen=True)
class Worktree:
    session: str
    path: Path
    branch: str
    head: str = ""


def _git(cwd: Path, argv: list[str]) -> str:
    done = subprocess.run(
        ["git", "-C", str(cwd), *argv],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    if done.returncode != 0:
        detail = (done.stderr or done.stdout).strip() or f"git exited {done.returncode}"
        raise WorktreeError(detail)
    return done.stdout.strip()


def repo_root(cwd: Path | None = None) -> Path:
    output = _git(cwd or Path.cwd(), ["rev-parse", "--show-toplevel"])
    return Path(output).resolve()


def _check_session(session: str) -> None:
    if not SESSION_ID.match(session):
        raise WorktreeError(f"invalid session id {session!r}")


def default_path(root: Path, session: str) -> Path:
    return root.parent / f"{root.name}.worktrees" / session


def create(
    root: Path,
    session: str,
    *,
    base: str = "HEAD",
    branch: str | None = None,
    path: Path | None = None,
) -> Worktree:
    _check_session(session)
    target = (path.expanduser().resolve() if path is not None else default_path(root, session))
    if target.exists():
        raise WorktreeError(f"worktree path already exists: {target}")
    branch_name = branch or f"kraken/{session}"
    _git(root, ["worktree", "add", "-b", branch_name, str(target), base])
    head = _git(target, ["rev-parse", "HEAD"])
    return Worktree(session=session, path=target, branch=branch_name, head=head)


def list_worktrees(root: Path) -> list[Worktree]:
    output = _git(root, ["worktree", "list", "--porcelain"])
    rows: list[Worktree] = []
    path = ""
    branch = ""
    head = ""
    for line in [*output.splitlines(), ""]:
        if not line:
            if path:
                label = Path(path).name
                rows.append(
                    Worktree(session=label, path=Path(path), branch=branch, head=head)
                )
            path, branch, head = "", "", ""
            continue
        if line.startswith("worktree "):
            path = line.split(" ", 1)[1]
        elif line.startswith("branch refs/heads/"):
            branch = line.split("refs/heads/", 1)[1]
        elif line.startswith("HEAD "):
            head = line.split(" ", 1)[1]
    return rows


def find(root: Path, session: str) -> Worktree:
    _check_session(session)
    for row in list_worktrees(root):
        if row.path.name == session or row.session == session:
            return row
    candidate = default_path(root, session)
    if candidate.exists():
        branch = _git(candidate, ["rev-parse", "--abbrev-ref", "HEAD"])
        head = _git(candidate, ["rev-parse", "HEAD"])
        return Worktree(session=session, path=candidate, branch=branch, head=head)
    raise WorktreeError(f"no worktree for session {session!r}")


def remove(root: Path, session: str, *, force: bool = False) -> Worktree:
    row = find(root, session)
    argv = ["worktree", "remove"]
    if force:
        argv.append("--force")
    argv.append(str(row.path))
    _git(root, argv)
    return row


def open_pr(root: Path, session: str, *, title: str | None = None, body: str | None = None) -> str:
    row = find(root, session)
    branch = _git(row.path, ["rev-parse", "--abbrev-ref", "HEAD"])
    _git(row.path, ["push", "-u", "origin", branch])
    argv = ["pr", "create", "--head", branch]
    if title:
        argv += ["--title", title]
    if body:
        argv += ["--body", body]
    if not title:
        argv.append("--fill")
    done = subprocess.run(
        ["gh", *argv], cwd=row.path, capture_output=True, text=True, timeout=120, check=False
    )
    if done.returncode != 0:
        detail = (done.stderr or done.stdout).strip() or f"gh exited {done.returncode}"
        raise WorktreeError(detail)
    return done.stdout.strip()
