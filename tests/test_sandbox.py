"""Sandbox: a path cage, and honest about what it is not.

The plan is specific: on Termux there are no Linux namespaces, so the sandbox is
path-only and the doctor says `sandbox: path-only` instead of implying an
isolation it does not provide.

What the sandbox does not do is equally under test. It refuses escapes by
resolution (`..`, symlinks pointing out), not by name: a list of forbidden paths
is a blacklist, and a blacklist in the harness is the scanner this project
excludes.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from kraken.harness.sandbox import (
    SandboxError,
    clean_environment,
    confine_environment,
    resolve_inside,
)


def test_relative_path_inside_workspace_is_allowed(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    workspace.mkdir()
    assert resolve_inside(workspace, "a.txt") == workspace / "a.txt"


def test_absolute_path_inside_workspace_is_allowed(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    workspace.mkdir()
    inner = workspace / "sub" / "a.txt"
    assert resolve_inside(workspace, str(inner)) == inner


def test_parent_traversal_is_refused(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    workspace.mkdir()
    with pytest.raises(SandboxError) as error:
        resolve_inside(workspace, "../outside.txt")
    assert "outside" in str(error.value) or "workspace" in str(error.value)


def test_deep_parent_traversal_is_refused(tmp_path: Path) -> None:
    workspace = tmp_path / "ws" / "deep"
    workspace.mkdir(parents=True)
    with pytest.raises(SandboxError):
        resolve_inside(tmp_path / "ws", "../../etc/passwd")


def test_absolute_path_outside_workspace_is_refused(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    workspace.mkdir()
    with pytest.raises(SandboxError):
        resolve_inside(workspace, "/etc/passwd")


def test_symlink_pointing_outside_is_refused(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    workspace.mkdir()
    outside = tmp_path / "secret.txt"
    outside.write_text("s", encoding="utf-8")
    (workspace / "link").symlink_to(outside)
    # Refused by resolution, not by the name "secret" or the name "link".
    with pytest.raises(SandboxError):
        resolve_inside(workspace, "link")


def test_symlink_pointing_inside_is_allowed(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "real.txt").write_text("x", encoding="utf-8")
    (workspace / "link").symlink_to(workspace / "real.txt")
    assert resolve_inside(workspace, "link") == workspace / "real.txt"


def test_a_path_that_only_looks_system_ish_is_allowed(tmp_path: Path) -> None:
    # `ws/etc/shadow` is not `/etc/shadow`. Refusing on name would make a
    # legitimate project directory unusable.
    workspace = tmp_path / "ws"
    (workspace / "etc").mkdir(parents=True)
    assert resolve_inside(workspace, "etc/shadow") == workspace / "etc" / "shadow"


def test_environment_is_reduced_to_the_allowed_set(tmp_path: Path) -> None:
    source = {
        "PATH": "/bin",
        "HOME": "/root",
        "LANG": "C.UTF-8",
        "TERM": "xterm",
        "AWS_SECRET_ACCESS_KEY": "leak",
        "SSH_AUTH_SOCK": "/tmp/agent",
    }
    cleaned = clean_environment(source, extra={"MY_VAR": "declared"})
    assert set(cleaned) == {"PATH", "HOME", "LANG", "TERM", "MY_VAR"}
    assert "AWS_SECRET_ACCESS_KEY" not in cleaned


def test_clean_environment_reads_the_real_process_by_default() -> None:
    os.environ["KRAKEN_PROBE_UNRELATED"] = "x"
    try:
        cleaned = clean_environment()
        assert "KRAKEN_PROBE_UNRELATED" not in cleaned
        assert "PATH" in cleaned or "PATH" not in os.environ
    finally:
        del os.environ["KRAKEN_PROBE_UNRELATED"]


def test_undeclared_variable_is_not_passed_through() -> None:
    cleaned = clean_environment({"PATH": "/bin", "RANDOM_THING": "1"})
    assert "RANDOM_THING" not in cleaned


def test_confine_environment_refuses_a_cwd_outside_the_workspace(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    workspace.mkdir()
    with pytest.raises(SandboxError):
        confine_environment(workspace, str(tmp_path))


def test_confine_environment_accepts_a_cwd_inside(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    sub = workspace / "sub"
    sub.mkdir(parents=True)
    working, _environment = confine_environment(workspace, str(sub))
    assert working == sub


def test_nonexistent_workspace_is_refused(tmp_path: Path) -> None:
    with pytest.raises(SandboxError):
        resolve_inside(tmp_path / "absent", "a.txt")
