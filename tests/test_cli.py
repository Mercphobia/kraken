"""The CLI's promises, checked against a real journal on disk.

Two of these are load-bearing and the rest are ordinary:

- `replay` must not be able to execute anything, proven by its import list.
- `verify` must print the index of the broken record, not just "corrupt".
"""

from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

from kraken import cli
from kraken.clock import FixedClock
from kraken.journal import Journal
from tests._helpers import config_home

REPO = Path(__file__).resolve().parent.parent


def make_journal(home: Path, session: str = "s1") -> Journal:
    root = home / "sessions"
    root.mkdir(parents=True, exist_ok=True)
    return Journal(root / f"{session}.ndjson", FixedClock(1_700_000_000_000), session=session)


def test_version_flag_exits_zero(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as caught:
        cli.main(["--version"])
    assert caught.value.code == 0
    assert "kraken" in capsys.readouterr().out


def test_sessions_on_an_empty_home_says_so_rather_than_printing_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = cli.main(["--home", str(tmp_path), "sessions"])
    assert code == 0
    # Silence reads as "still loading". A word is honest.
    assert "no sessions" in capsys.readouterr().out


def test_sessions_json_is_a_parseable_list(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    journal = make_journal(tmp_path)
    journal.append("turn.start", {"turn": "t1", "parent_turn": None})
    code = cli.main(["--home", str(tmp_path), "sessions", "--json"])
    assert code == 0
    parsed = json.loads(capsys.readouterr().out)
    assert isinstance(parsed, list)


def test_verify_reports_ok_for_an_intact_journal(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    journal = make_journal(tmp_path)
    journal.append("turn.start", {"turn": "t1", "parent_turn": None})
    journal.append("turn.end", {"turn": "t1", "answer": "hi"})
    code = cli.main(["--home", str(tmp_path), "verify"])
    assert code == 0
    assert "ok" in capsys.readouterr().out


def test_verify_prints_the_broken_record_index_not_just_a_verdict(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    journal = make_journal(tmp_path)
    journal.append("turn.start", {"turn": "t1", "parent_turn": None})
    journal.append("turn.end", {"turn": "t1", "answer": "hi"})

    # Corrupt the middle of the chain by rewriting one payload in place. The
    # stored hash no longer matches, which is what tampering looks like.
    lines = journal.path.read_text(encoding="utf-8").splitlines()
    first = json.loads(lines[0])
    first["payload"] = {"turn": "t9", "parent_turn": None}
    lines[0] = json.dumps(first, sort_keys=True, separators=(",", ":"))
    journal.path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    code = cli.main(["--home", str(tmp_path), "verify"])
    out = capsys.readouterr().out
    assert code == 1
    assert "BROKEN" in out
    assert "record 0" in out, "a bare 'corrupt' sends the reader hunting by hand"


def test_verify_json_names_the_session_and_index(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    journal = make_journal(tmp_path, session="abc")
    journal.append("turn.start", {"turn": "t1", "parent_turn": None})
    code = cli.main(["--home", str(tmp_path), "verify", "--json"])
    assert code == 0
    parsed = json.loads(capsys.readouterr().out)
    assert parsed == [
        {
            "session": "abc",
            "intact": True,
            "broken": -1,
            "anchor": "none",
            "anchor_detail": "no anchor written",
        }
    ]


def test_config_json_never_prints_a_credential_value(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    config_file = tmp_path / "config.toml"
    config_file.write_text(
        "[provider]\n"
        'base_url = "https://example.test/v1"\n'
        'model = "m"\n'
        'api_key_env = "SOMETHING"\n'
        "timeout_s = 30\n"
        "stream = false\n"
        "[budget]\n"
        "max_tokens_per_turn = 1000\n"
        "max_tool_calls_per_turn = 4\n"
        "max_wall_s_per_turn = 60\n"
        "max_delegation_depth = 3\n"
        "[harness]\n"
        'approval = "ask"\n'
        "approval_timeout_s = 300\n"
        'taint = "on"\n'
        "sandbox = false\n"
        "journal_fsync = true\n"
        "[tui]\n"
        'theme = "dark"\n'
        "[agent]\n"
        'identity_file = "IDENTITY.md"\n'
        'authority = "act"\n'
        'style = "plain"\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("KRAKEN_HOME", str(tmp_path))
    code = cli.main(["--home", str(tmp_path), "config", "--json"])
    assert code == 0
    parsed = json.loads(capsys.readouterr().out)
    # The variable's NAME is what the operator needs to see. Its value must never
    # be resolvable from config at all -- there is no key to hold one.
    assert parsed["provider.api_key_env"] == "SOMETHING"
    assert "provider.api_key" not in parsed
    assert not any(key == "provider.api_key" for key in parsed)


def test_replay_cannot_execute_because_it_does_not_import_anything_that_can() -> None:
    # The milestone's done-criterion, enforced by parsing the real source. A
    # comment promising "read-only" cannot fail a build; this can.
    forbidden = {
        "kraken.loop",
        "kraken.toolproc",
        "kraken.tools",
        "kraken.provider",
        "subprocess",
        "os.system",
        "os.execv",
    }
    tree = ast.parse((REPO / "kraken" / "replay.py").read_text(encoding="utf-8"))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
    hits = sorted(imported & forbidden)
    assert hits == [], f"replay imports something that can execute: {hits}"


def test_replay_of_a_shell_call_does_not_run_the_shell(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    marker = tmp_path / "SHELL_RAN"
    journal = make_journal(tmp_path)
    journal.append("tool.call", {"call_id": "c1", "name": "shell", "arguments": {"cmd": f"touch {marker}"}})

    code = cli.main(["--home", str(tmp_path), "replay", "s1"])
    assert code == 0
    assert "tool.call" in capsys.readouterr().out
    # The claim, measured: the journal says a shell ran, and replay did not.
    assert not marker.exists()


def test_replay_summary_counts_records_without_reading_payload_semantics(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    journal = make_journal(tmp_path)
    journal.append("turn.start", {"turn": "t1", "parent_turn": None})
    journal.append("tool.call", {"call_id": "c1", "name": "read", "arguments": {}})
    journal.append("tool.result", {"call_id": "c1", "ok": True})
    journal.append("turn.end", {"turn": "t1", "answer": "x"})

    code = cli.main(["--home", str(tmp_path), "replay", "s1", "--summary"])
    assert code == 0
    parsed = json.loads(capsys.readouterr().out)
    assert parsed["records"] == 4
    assert parsed["turns"] == 1
    assert parsed["tool_calls"] == 1
    assert parsed["failures"] == 0


def test_replay_of_a_missing_session_fails_loudly(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = cli.main(["--home", str(tmp_path), "replay", "nope"])
    assert code == 1
    assert "no journal" in capsys.readouterr().err


def test_replay_refuses_an_id_that_is_not_a_session_name(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = cli.main(["--home", str(tmp_path), "replay", "../../etc/passwd"])
    assert code == 2
    assert "invalid session id" in capsys.readouterr().err


def test_every_subcommand_in_the_plan_exists() -> None:
    parser = cli.build_parser()
    # argparse stores subparsers in a private attribute; reading it is the only
    # way to assert the vocabulary without running each command.
    actions = [a for a in parser._actions if a.dest == "command"]  # noqa: SLF001
    assert actions, "no subparsers registered"
    names = set(actions[0].choices or {})
    plan = {
        "run",
        "sessions",
        "replay",
        "knowledge",
        "identity",
        "verify",
        "anchor",
        "untaint",
        "usage",
        "doctor",
    }
    # `config` prints the resolved config; `cron` is the scheduler's side of
    # the plan's promise that cron runs fixed commands (docs/11, M7); `setup`
    # is the first-run half of bootstrap: config.toml and IDENTITY.md written
    # and loaded back before the user meets the engine. `fork` branches a
    # session from a prefix of another's journal (never mid-turn).
    # `gateway` serves the JSON-RPC TUI gateway (Hermes tui_gateway shape).
    assert names == plan | {"config", "cron", "setup", "skills", "providers", "auth", "fork", "worktree", "eval", "plugins", "mcp-serve", "gateway"}
    assert plan <= names


def truncate_last_line(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    path.write_text(text[:-40], encoding="utf-8")


def test_verify_reports_a_truncated_line_instead_of_crashing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    journal = make_journal(tmp_path)
    journal.append("turn.start", {"turn": "t1", "parent_turn": None})
    journal.append("turn.end", {"turn": "t1", "answer": "hi"})
    truncate_last_line(journal.path)

    code = cli.main(["--home", str(tmp_path), "verify"])
    out = capsys.readouterr().out
    assert code == 1
    assert "BROKEN" in out
    # The second line is the one that was cut: index 1, not a traceback.
    assert "record 1" in out


def test_sessions_lists_a_broken_journal_instead_of_taking_the_list_down(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    good = make_journal(tmp_path, session="good")
    good.append("turn.start", {"turn": "t1", "parent_turn": None})
    broken = make_journal(tmp_path, session="broken")
    broken.append("turn.start", {"turn": "t2", "parent_turn": None})
    truncate_last_line(broken.path)

    code = cli.main(["--home", str(tmp_path), "sessions", "--json"])
    rows = json.loads(capsys.readouterr().out)
    assert code == 1
    by_id = {row["id"]: row for row in rows}
    assert by_id["good"]["broken"] == -1
    assert by_id["broken"]["broken"] == 0


def test_config_reads_the_home_flag_when_the_environment_names_no_home(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    home = config_home(tmp_path)
    monkeypatch.delenv("KRAKEN_HOME", raising=False)
    code = cli.main(["--home", str(home), "config", "--json"])
    assert code == 0
    parsed = json.loads(capsys.readouterr().out)
    assert parsed["provider.model"] == "test-model"


def test_identity_reads_the_home_flag_not_the_environment(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    home = config_home(tmp_path)
    (home / "IDENTITY.md").write_text("act directly\n", encoding="utf-8")
    text = (home / "config.toml").read_text(encoding="utf-8")
    (home / "config.toml").write_text(
        text.replace('identity_file = "absent-IDENTITY.md"', 'identity_file = "IDENTITY.md"'),
        encoding="utf-8",
    )
    monkeypatch.delenv("KRAKEN_HOME", raising=False)

    code = cli.main(["--home", str(home), "identity", "--json"])
    parsed = json.loads(capsys.readouterr().out)
    assert code == 0
    assert parsed["ok"] is True
    assert parsed["path"] == str(home / "IDENTITY.md")



def make_signing_key(tmp_path: Path) -> tuple[Path, Path]:
    """A throwaway SSH key and an allowed_signers listing it as principal `op`."""
    import subprocess

    key = tmp_path / "id_ed25519"
    subprocess.run(
        ["ssh-keygen", "-t", "ed25519", "-f", str(key), "-N", "", "-q"], check=True
    )
    signers = tmp_path / "allowed_signers"
    signers.write_text(
        f"op {key.with_suffix('.pub').read_text(encoding='utf-8').strip()}\n",
        encoding="utf-8",
    )
    return key, signers


def anchor_journal(home: Path, session: str, key: Path) -> None:
    from kraken.anchor import Anchor, sign, write_anchor
    from kraken.journal import Journal as JournalCls

    journal = JournalCls(home / "sessions" / f"{session}.ndjson", FixedClock(1_700_000_000_000))
    records = journal.read_all()
    unsigned = Anchor(session=session, count=len(records), head=journal.head, signature="")
    write_anchor(
        home,
        Anchor(
            session=unsigned.session,
            count=unsigned.count,
            head=unsigned.head,
            signature=sign(unsigned, key),
        ),
    )


def rehash_every_record(path: Path) -> None:
    """Rewrite the whole chain with one payload changed and every hash recomputed."""
    import hashlib

    from kraken.journal import GENESIS

    lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    rewritten: list[dict[str, object]] = []
    prev = GENESIS
    for line in lines:
        record = json.loads(line)
        body: dict[str, object] = {
            "id": record["id"],
            "kind": record["kind"],
            "session": record["session"],
            "time": record["time"],
            "seq": record["seq"],
            "payload": {**record["payload"], "rewritten": True},
            "prev": prev,
        }
        digest = hashlib.sha256(
            json.dumps(body, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        rewritten.append({**body, "hash": digest})
        prev = digest
    path.write_text(
        "\n".join(json.dumps(record, sort_keys=True, separators=(",", ":")) for record in rewritten)
        + "\n",
        encoding="utf-8",
    )


def test_verify_reports_an_anchor_that_matches_the_chain(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    journal = make_journal(tmp_path)
    journal.append("turn.start", {"turn": "t1", "parent_turn": None})
    key, signers = make_signing_key(tmp_path)
    anchor_journal(tmp_path, "s1", key)
    code = cli.main(
        ["--home", str(tmp_path), "verify", "--signers", str(signers), "--principal", "op"]
    )
    out = capsys.readouterr().out
    assert code == 0
    assert "anchor=ok" in out


def test_verify_catches_a_full_rehash_that_the_chain_check_accepts(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    journal = make_journal(tmp_path)
    journal.append("turn.start", {"turn": "t1", "parent_turn": None})
    journal.append("turn.end", {"turn": "t1", "answer": "hi"})
    key, signers = make_signing_key(tmp_path)
    anchor_journal(tmp_path, "s1", key)

    rehash_every_record(journal.path)
    # The chain check alone is fooled by a complete re-hash; that is the hole
    # the anchor exists to close.
    assert Journal(journal.path, FixedClock(1_700_000_000_000), session="s1").verify() == (
        True,
        -1,
    )

    code = cli.main(
        ["--home", str(tmp_path), "verify", "--signers", str(signers), "--principal", "op"]
    )
    out = capsys.readouterr().out
    assert code == 1
    assert "ANCHOR s1 head-mismatch" in out


def test_verify_refuses_a_signature_that_does_not_verify(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    journal = make_journal(tmp_path)
    journal.append("turn.start", {"turn": "t1", "parent_turn": None})
    key, signers = make_signing_key(tmp_path)
    other_dir = tmp_path / "other"
    other_dir.mkdir()
    other_key, _ = make_signing_key(other_dir)
    anchor_journal(tmp_path, "s1", other_key)
    code = cli.main(
        ["--home", str(tmp_path), "verify", "--signers", str(signers), "--principal", "op"]
    )
    out = capsys.readouterr().out
    assert code == 1
    assert "ANCHOR s1 bad-signature" in out


def make_knowledge(home: Path, *texts: str):
    from kraken.clock import SystemClock as Clock
    from kraken.knowledge import KnowledgeStore

    store = KnowledgeStore(home / "knowledge.json", Clock())
    return [store.add(text, source="test", session="s1") for text in texts]


def test_knowledge_lists_live_claims_and_all_shows_retracted(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    kept, gone = make_knowledge(tmp_path, "kept claim", "gone claim")
    from kraken.clock import SystemClock as Clock
    from kraken.knowledge import KnowledgeStore

    KnowledgeStore(tmp_path / "knowledge.json", Clock()).retract(gone.id, "no longer true")

    assert cli.main(["--home", str(tmp_path), "knowledge"]) == 0
    out = capsys.readouterr().out
    assert "kept claim" in out and "gone claim" not in out

    assert cli.main(["--home", str(tmp_path), "knowledge", "--all"]) == 0
    out = capsys.readouterr().out
    assert "gone claim" in out and "[archived]" in out

    assert cli.main(["--home", str(tmp_path), "knowledge", "--json"]) == 0
    parsed = json.loads(capsys.readouterr().out)
    assert [claim["text"] for claim in parsed] == ["kept claim"]
    assert parsed[0]["id"] == kept.id


def test_knowledge_retract_by_id_and_unknown_id_is_a_bad_call(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (claim,) = make_knowledge(tmp_path, "a claim")

    code = cli.main(
        [
            "--home",
            str(tmp_path),
            "knowledge",
            "--retract",
            claim.id,
            "--reason",
            "was wrong",
            "--json",
        ]
    )
    assert code == 0
    parsed = json.loads(capsys.readouterr().out)
    assert parsed["state"] == "archived"
    assert parsed["reason"] == "was wrong"

    code = cli.main(["--home", str(tmp_path), "knowledge", "--retract", "nope"])
    assert code == 2
    assert "unknown claim" in capsys.readouterr().err


def test_untaint_appends_a_clear_record_to_the_named_session(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    journal = make_journal(tmp_path)
    journal.append("taint.set", {"tool": "fetch", "call_id": "c1"})
    code = cli.main(["--home", str(tmp_path), "untaint", "s1"])
    assert code == 0
    assert "taint: off (s1)" in capsys.readouterr().out
    kinds = [record.kind for record in journal.read_all()]
    assert kinds == ["taint.set", "taint.clear"]
    assert journal.verify() == (True, -1)


def test_untaint_defaults_to_the_newest_session_and_names_a_broken_chain(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from kraken.clock import SystemClock as Clock
    from kraken.journal import Journal as JournalCls
    from kraken.session import SessionStore

    home = config_home(tmp_path)
    store = SessionStore(home / "sessions", Clock())
    older = store.create(cwd="/old")
    newer = store.create(cwd="/new")
    store.journal_for(older.id).append("taint.set", {"tool": "fetch", "call_id": "c1"})
    store.journal_for(newer.id).append("taint.set", {"tool": "fetch", "call_id": "c1"})

    code = cli.main(["--home", str(home), "untaint"])
    assert code == 0
    assert f"({newer.id})" in capsys.readouterr().out
    assert JournalCls(
        home / "sessions" / f"{newer.id}.ndjson", Clock(), session=newer.id
    ).read_all()[-1].kind == "taint.clear"
    # The older session is untouched: untaint is one session's decision.
    assert store.journal_for(older.id).read_all()[-1].kind == "taint.set"

    store.journal_for(newer.id).path.write_text("not json\n", encoding="utf-8")
    code = cli.main(["--home", str(home), "untaint", newer.id])
    assert code == 1
    assert "refusing to extend a broken chain" in capsys.readouterr().err


def test_usage_sums_tokens_and_tool_calls_from_turn_end(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    journal = make_journal(tmp_path, "s1")
    journal.append("turn.end", {"turn": "t1", "answer": "a", "tokens": 120, "tool_calls": 2})
    journal.append("turn.end", {"turn": "t2", "answer": "b", "tokens": 30, "tool_calls": 0})
    journal.append("turn.start", {"turn": "t3", "parent_turn": None})

    code = cli.main(["--home", str(tmp_path), "usage"])
    out = capsys.readouterr().out
    assert code == 0
    assert "s1  tokens=150  turns=2  tool_calls=2" in out
    assert "total  tokens=150  turns=2  tool_calls=2" in out

    code = cli.main(["--home", str(tmp_path), "usage", "--json", "--session", "s1"])
    parsed = json.loads(capsys.readouterr().out)
    assert parsed["sessions"] == [
        {"session": "s1", "tokens": 150, "turns": 2, "tool_calls": 2}
    ]
    assert parsed["total"] == {"tokens": 150, "turns": 2, "tool_calls": 2}


def test_usage_refuses_a_bad_session_id_and_names_a_broken_journal(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    journal = make_journal(tmp_path, "s1")
    journal.append("turn.end", {"turn": "t1", "answer": "a", "tokens": 10, "tool_calls": 0})
    journal.path.write_text("not json\n", encoding="utf-8")

    code = cli.main(["--home", str(tmp_path), "usage"])
    out = capsys.readouterr().out
    assert code == 1
    assert "BROKEN s1 at record 0" in out

    code = cli.main(["--home", str(tmp_path), "usage", "--session", "../evil"])
    assert code == 2
    assert "invalid session id" in capsys.readouterr().err


def test_cron_list_prints_schedules(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from kraken.cron import CronStore

    home = config_home(tmp_path / "kh")
    CronStore(home / "cron.json").add("30 10 * * *", "echo hi")
    code = cli.main(["--home", str(home), "cron", "list"])
    assert code == 0
    out = capsys.readouterr().out
    assert "30 10 * * * echo hi" in out


def test_cron_tick_runs_due_jobs_and_says_which_ran(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from kraken.cron import CronStore

    home = config_home(tmp_path / "kh")
    path = home / "config.toml"
    path.write_text(
        path.read_text(encoding="utf-8").replace('approval = "ask"', 'approval = "auto"'),
        encoding="utf-8",
    )
    target = tmp_path / "ticked.txt"
    CronStore(home / "cron.json").add("30 10 * * *", f"touch {target}")

    code = cli.main(
        ["--home", str(home), "cron", "tick", "--now", "2026-12-20T10:30:00"]
    )
    assert code == 0
    out = capsys.readouterr().out
    assert "ran 30 10 * * * touch" in out
    assert target.exists()


def test_cron_tick_says_when_a_job_could_not_ask(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from kraken.cron import CronStore

    home = config_home(tmp_path / "kh")
    CronStore(home / "cron.json").add("30 10 * * *", "echo nope")
    code = cli.main(["--home", str(home), "cron", "tick", "--now", "2026-12-20T10:30:00"])
    assert code == 0
    out = capsys.readouterr().out
    assert "not run" in out
    assert "approval_unavailable" in out


def test_verify_accepts_a_journal_directory_and_its_anchor(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fixture = tmp_path / "journals"
    journal = make_journal(fixture)
    journal.append("turn.start", {"turn": "t1", "parent_turn": None})
    key, signers = make_signing_key(tmp_path)
    anchor_journal(fixture, "s1", key)
    code = cli.main(
        [
            "verify",
            str(fixture / "sessions"),
            "--signers",
            str(signers),
            "--principal",
            "op",
        ]
    )
    out = capsys.readouterr().out
    assert code == 0
    assert "anchor=ok" in out


def test_verify_refuses_a_path_like_session_id(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = cli.main(["--home", str(tmp_path), "verify", "../../etc/passwd"])
    assert code == 2
    assert "invalid session id" in capsys.readouterr().err


def test_repo_journal_fixture_verifies_with_its_anchor(
    capsys: pytest.CaptureFixture[str],
) -> None:
    fixture = REPO / "tests" / "fixtures" / "journals"
    code = cli.main(
        [
            "verify",
            "--signers",
            str(fixture / "allowed_signers"),
            "--principal",
            "op",
            str(fixture),
        ]
    )
    out = capsys.readouterr().out
    assert code == 0
    assert "anchor=ok" in out
