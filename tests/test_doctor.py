"""Doctor checks beyond platform: version, terminal, config, journal, provider.

The milestone list (docs/11-milestones.md, M3) names five things the doctor
reports, and until now three of them were not checks at all: a machine could
have no config, a broken journal chain, or no provider key and the doctor
still printed only green-looking platform lines. These tests pin the five
reports, each in the state that matters -- present, absent, and broken are
three different answers, and a doctor that merges them is decoration.

Terminal classification is a pure function of four probe results, so all
three tiers are tested with the probes faked, the way docs/03-platform.md
requires of the TUI renderer: no test here needs a real terminal.
"""

from __future__ import annotations

from pathlib import Path

from kraken import __version__
from kraken.clock import FixedClock
from kraken.doctor import TerminalInfo, classify_terminal
from kraken.doctor import run as doctor_run
from kraken.journal import Journal
from kraken.session import SessionStore
from tests._helpers import config_home

PLAIN = TerminalInfo(tier="plain", width=80, height=24)


def run_doctor(tmp_path: Path, home: Path, env: dict[str, str] | None = None):
    return doctor_run(
        tmp_path,
        home=home,
        env={} if env is None else env,
        terminal=PLAIN,
    )


def test_classify_terminal_tty_needs_both_streams_and_a_working_open() -> None:
    assert classify_terminal(True, True, True, False) == "tty"
    assert classify_terminal(True, True, True, True) == "tty"


def test_classify_terminal_falls_to_ioctl_when_the_tty_open_fails() -> None:
    # The measured machine in docs/03-platform.md: the streams claim to be
    # terminals and the open fails with ENXIO. That is tier ioctl when
    # `stty size` still answers on /dev/tty, not tier tty.
    assert classify_terminal(True, True, False, True) == "ioctl"
    assert classify_terminal(True, False, False, True) == "ioctl"


def test_classify_terminal_plain_is_the_floor() -> None:
    assert classify_terminal(True, True, False, False) == "plain"
    assert classify_terminal(False, False, False, False) == "plain"


def test_doctor_reports_the_engine_version(tmp_path: Path) -> None:
    report = run_doctor(tmp_path, home=tmp_path / "kh")
    check = report.get("version")
    assert check is not None
    assert check.status == "ok"
    assert __version__ in check.detail


def test_doctor_reports_the_terminal_tier_and_size(tmp_path: Path) -> None:
    report = run_doctor(tmp_path, home=tmp_path / "kh")
    check = report.get("terminal")
    assert check is not None
    # M8's provable case: a machine with no TTY reports plain, by name.
    assert check.status == "plain"
    assert "80x24" in check.detail


def test_doctor_reports_config_none_when_there_is_no_file(tmp_path: Path) -> None:
    report = run_doctor(tmp_path, home=tmp_path / "kh")
    check = report.get("config")
    assert check is not None
    assert check.status == "none"


def test_doctor_reports_config_ok_when_the_file_loads(tmp_path: Path) -> None:
    home = config_home(tmp_path / "kh")
    report = run_doctor(tmp_path, home=home)
    check = report.get("config")
    assert check is not None
    assert check.status == "ok"
    assert "config.toml" in check.detail


def test_doctor_reports_a_broken_config_as_a_blocker(tmp_path: Path) -> None:
    home = tmp_path / "kh"
    home.mkdir()
    (home / "config.toml").write_text('[provider]\nmodel = "x"\n', encoding="utf-8")
    report = run_doctor(tmp_path, home=home)
    check = report.get("config")
    assert check is not None
    assert check.status == "missing"
    assert check.detail != ""
    assert report.fatal


def test_doctor_reports_journal_none_before_any_session(tmp_path: Path) -> None:
    report = run_doctor(tmp_path, home=tmp_path / "kh")
    check = report.get("journal")
    assert check is not None
    assert check.status == "none"


def test_doctor_reports_journal_ok_with_a_session_count(tmp_path: Path) -> None:
    home = tmp_path / "kh"
    store = SessionStore(home / "sessions", FixedClock(1_700_000_000_000))
    store.create(cwd="/w")
    report = run_doctor(tmp_path, home=home)
    check = report.get("journal")
    assert check is not None
    assert check.status == "ok"
    assert "1 session" in check.detail
    assert "chains intact" in check.detail


def test_doctor_reports_a_broken_journal_chain_as_a_blocker(tmp_path: Path) -> None:
    home = tmp_path / "kh"
    store = SessionStore(home / "sessions", FixedClock(1_700_000_000_000))
    session = store.create(cwd="/w")
    path = home / "sessions" / f"{session.id}.ndjson"
    # One edited byte in a recorded payload: the chain must notice, and the
    # doctor must say broken, with the record index, not "corrupt".
    path.write_text(
        path.read_text(encoding="utf-8").replace('"/w"', '"/x"'), encoding="utf-8"
    )
    report = run_doctor(tmp_path, home=home)
    check = report.get("journal")
    assert check is not None
    assert check.status == "missing"
    assert "broken" in check.detail
    assert report.fatal


def test_doctor_reports_provider_missing_without_a_config(tmp_path: Path) -> None:
    report = run_doctor(tmp_path, home=tmp_path / "kh")
    check = report.get("provider")
    assert check is not None
    assert check.status == "missing"
    assert "not configured" in check.detail
    assert report.fatal


def test_doctor_reports_the_echo_provider_by_name(tmp_path: Path) -> None:
    home = config_home(tmp_path / "kh")
    report = run_doctor(tmp_path, home=home, env={"KRAKEN_PROVIDER": "echo"})
    check = report.get("provider")
    assert check is not None
    assert check.status == "ok"
    assert "echo" in check.detail


def test_doctor_names_the_missing_api_key_variable(tmp_path: Path) -> None:
    home = config_home(tmp_path / "kh")
    report = run_doctor(tmp_path, home=home, env={})
    check = report.get("provider")
    assert check is not None
    assert check.status == "missing"
    # The fix is one environment variable; the doctor's job is to name it.
    assert "KRAKEN_TEST_KEY" in check.detail


def test_doctor_reports_the_configured_model_when_the_key_is_present(
    tmp_path: Path,
) -> None:
    home = config_home(tmp_path / "kh")
    report = run_doctor(tmp_path, home=home, env={"KRAKEN_TEST_KEY": "not-a-real-key"})
    check = report.get("provider")
    assert check is not None
    assert check.status == "ok"
    assert "test-model" in check.detail


def test_doctor_reports_stream_emulated_when_the_provider_cannot_stream(
    tmp_path: Path,
) -> None:
    # `provider.stream = false` means events are emitted whole once the reply
    # arrives; the report names the emulation instead of claiming a stream.
    home = config_home(tmp_path / "kh")
    report = run_doctor(tmp_path, home=home, env={"KRAKEN_TEST_KEY": "not-a-real-key"})
    check = report.get("stream")
    assert check is not None
    assert check.status == "emulated"


def test_doctor_reports_sse_when_streaming_is_on(tmp_path: Path) -> None:
    home = config_home(tmp_path / "kh")
    config_path = home / "config.toml"
    config_path.write_text(
        config_path.read_text(encoding="utf-8").replace("stream = false", "stream = true"),
        encoding="utf-8",
    )
    report = run_doctor(tmp_path, home=home, env={"KRAKEN_TEST_KEY": "not-a-real-key"})
    check = report.get("stream")
    assert check is not None
    assert check.status == "sse"


def test_identity_is_resolved_from_the_config_home_not_the_working_directory(
    tmp_path: Path,
) -> None:
    home = config_home(tmp_path / "kh")
    (home / "IDENTITY.md").write_text("act directly\n", encoding="utf-8")
    text = (home / "config.toml").read_text(encoding="utf-8")
    (home / "config.toml").write_text(
        text.replace('identity_file = "absent-IDENTITY.md"', 'identity_file = "IDENTITY.md"'),
        encoding="utf-8",
    )

    report = run_doctor(tmp_path, home=home, env={"KRAKEN_PROVIDER": "echo"})
    check = report.get("identity")
    assert check is not None
    assert check.status == "ok"
    assert str(home / "IDENTITY.md") in check.detail


def test_a_truncated_journal_is_reported_not_raised(tmp_path: Path) -> None:
    home = config_home(tmp_path / "kh")
    sessions = home / "sessions"
    sessions.mkdir(parents=True, exist_ok=True)
    journal = Journal(sessions / "s1.ndjson", FixedClock(1_700_000_000_000), session="s1")
    journal.append("turn.start", {"turn": "t1", "parent_turn": None})
    text = journal.path.read_text(encoding="utf-8")
    journal.path.write_text(text[:-30], encoding="utf-8")

    report = run_doctor(tmp_path, home=home, env={"KRAKEN_PROVIDER": "echo"})
    check = report.get("journal")
    assert check is not None
    assert check.status == "missing"
    assert "broken at record" in check.detail
