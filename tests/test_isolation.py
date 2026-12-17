"""Isolation detection and wrapping (docs/07-harness.md section 3).

Detection is a probe, not a guess: `user` only when the sudo probe succeeds,
`container` only when asked for by name, everything else is `none (advisory)`.
"""

from __future__ import annotations

from kraken.harness.isolation import Isolation, describe, detect


def test_without_any_isolation_the_doctor_says_advisory() -> None:
    found = detect(env={}, probe_user=False)
    assert found.mode == "none"
    assert found.advisory is True
    assert describe(found) == "none (advisory)"
    assert found.wrap(["echo", "hi"]) == ["echo", "hi"]


def test_user_mode_wraps_with_sudo_when_the_probe_succeeds() -> None:
    found = detect(env={}, probe_user=True)
    assert found.mode == "user"
    assert found.wrap(["ls"]) == ["sudo", "-n", "-u", "kraken-agent", "--", "ls"]
    assert describe(found).startswith("user (")


def test_container_mode_is_only_reported_when_asked_for() -> None:
    found = detect(env={"KRAKEN_ISOLATION": "container"})
    assert found.mode == "container"
    assert found.wrap(["ls"])[:2] == ["podman", "run"]
    assert describe(found).startswith("container (")


def test_an_explicit_user_request_is_honoured_without_the_probe() -> None:
    assert detect(env={"KRAKEN_ISOLATION": "user"}, probe_user=False).mode == "user"
    assert Isolation("none").advisory is True
