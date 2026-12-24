"""Termux detection and the doctor rows it drives (docs/03-platform.md).

No probe here runs a command or needs an Android device: the detector takes
the environment and a root path that the tests fake, and the doctor rows are
plain fields of the report.
"""

from __future__ import annotations

from pathlib import Path

from kraken import host as host_mod
from kraken.doctor import TerminalInfo
from kraken.doctor import run as doctor_run

PLAIN = TerminalInfo(tier="plain", width=80, height=24)


def test_termux_is_detected_from_the_environment() -> None:
    found = host_mod.detect(
        env={"TERMUX_VERSION": "0.118.1", "PREFIX": "/data/data/com.termux/files/usr"},
        kernel="5.15.41-android13-8",
        machine="aarch64",
        which=lambda name: None,
    )
    assert found.termux is True and found.android is True
    assert found.prefix == "/data/data/com.termux/files/usr"
    assert found.label == "linux aarch64 (Termux)"


def test_termux_is_detected_from_the_root_path_alone(tmp_path: Path) -> None:
    (tmp_path / "data" / "data" / "com.termux").mkdir(parents=True)
    found = host_mod.detect(
        env={},
        root=tmp_path,
        kernel="6.1.0-gki",
        machine="aarch64",
        which=lambda name: None,
    )
    assert found.termux is True
    assert found.prefix == host_mod.TERMUX_PREFIX
    assert found.termux_api is False


def test_android_kernel_without_termux_is_named_and_plain_linux_is_not(tmp_path: Path) -> None:
    android = host_mod.detect(
        env={}, root=tmp_path, kernel="5.10.274-android14", machine="aarch64", which=lambda n: None
    )
    assert android.termux is False and android.android is True
    assert android.label == "linux aarch64 (Android kernel)"
    assert android.prefix == ""

    plain = host_mod.detect(
        env={"PATH": ""}, root=tmp_path, kernel="6.1.0-29-generic", machine="x86_64", which=lambda n: None
    )
    assert plain.termux is False and plain.android is False
    assert plain.label == "linux x86_64"


def test_termux_api_clipboard_and_opener_are_read_from_which() -> None:
    table = {
        "termux-clipboard-set": "/usr/bin/termux-clipboard-set",
        "termux-open": "/usr/bin/termux-open",
        "termux-notification": "/usr/bin/termux-notification",
    }
    found = host_mod.detect(
        env={"TERMUX_VERSION": "0.118"},
        kernel="5.15-android",
        machine="aarch64",
        which=lambda name: table.get(name),
    )
    assert found.termux_api is True
    assert found.clipboard == "termux-clipboard-set"
    assert found.opener == "termux-open"


def test_doctor_reports_termux_and_degrades_quietly(tmp_path: Path) -> None:
    home = tmp_path / "kh"
    env = {"TERMUX_VERSION": "0.118", "PREFIX": "/data/data/com.termux/files/usr"}
    report = doctor_run(tmp_path, home=home, env=env, terminal=PLAIN)
    platform_row = report.get("platform")
    assert platform_row is not None and platform_row.status == "ok"
    assert "(Termux)" in platform_row.detail
    termux_row = report.get("termux")
    assert termux_row is not None and "/data/data/com.termux/files/usr" in termux_row.detail
    # No clipboard or opener command in the fake env: absent is `none`, never
    # `missing`, because the matrix says these degrade instead of crashing.
    clipboard = report.get("clipboard")
    assert clipboard is not None and clipboard.status == "none"
    opener = report.get("opener")
    assert opener is not None and opener.status == "none"
    isolation_row = report.get("isolation")
    assert isolation_row is not None and isolation_row.status == "none"
    assert "advisory" in isolation_row.detail
    assert report.fatal is False or report.get("provider") is not None


def test_doctor_without_termux_has_no_termux_row(tmp_path: Path) -> None:
    home = tmp_path / "kh"
    report = doctor_run(tmp_path, home=home, env={"PATH": ""}, terminal=PLAIN)
    assert report.get("termux") is None
    platform_row = report.get("platform")
    assert platform_row is not None and "(Termux)" not in platform_row.detail


def test_tool_binary_search_covers_path_and_the_termux_prefix(tmp_path: Path) -> None:
    from kraken import toolproc

    bin_dir = tmp_path / "prefix" / "bin"
    bin_dir.mkdir(parents=True)
    installed = bin_dir / "kraken-tools"
    installed.write_text("x", encoding="utf-8")
    candidates = toolproc.binary_candidates(
        which=lambda name: "/usr/bin/kraken-tools" if name == "kraken-tools" else None,
        prefix=str(tmp_path / "prefix"),
    )
    strings = [str(candidate) for candidate in candidates]
    assert strings[0].endswith("tools-rs/target/release/kraken-tools")
    assert "/usr/bin/kraken-tools" in strings
    assert str(installed) in strings
    bare = toolproc.binary_candidates(which=lambda name: None, prefix="")
    assert [str(c) for c in bare] == strings[:2]
