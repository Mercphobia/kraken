"""Tool process contract tests (M1c exit criteria).

The binary is built by scripts/build-tools.sh; these tests skip honestly when it
is absent rather than passing on an untested path. The claim under test is that
exactly one JSON object crosses the boundary, that the exit code distinguishes
a tool failure from a malformed call, and that truncation lands on a character
boundary with a marker naming how much was dropped.
"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from kraken import toolproc

REPO = Path(__file__).resolve().parent.parent
BINARY = REPO / "tools-rs" / "target" / "release" / "kraken-tools"

# Not skipif: a skipped test is a ratchet violation (docs/16-aturan-koding.md K6)
# and leaves the contract unverified. The binary is a build artifact, so the
# honest failure is "build it", raised at import time.
if not BINARY.is_file():
    raise RuntimeError(
        f"{BINARY} is missing; run scripts/build-tools.sh before pytest"
    )


def run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(BINARY), *args], capture_output=True, text=True, check=False, timeout=120
    )


def test_read_prints_exactly_one_json_object(tmp_path: Path) -> None:
    path = tmp_path / "a.txt"
    path.write_text("hello", encoding="utf-8")
    completed = run("read", json.dumps({"path": str(path)}))
    # Parsing the whole stdout as one document is the assertion: a log line on
    # stdout would make this raise.
    payload = json.loads(completed.stdout)
    assert payload["ok"] is True
    assert payload["text"] == "hello"
    assert completed.returncode == 0


def test_missing_file_fails_with_a_reason_and_exit_1(tmp_path: Path) -> None:
    completed = run("read", json.dumps({"path": str(tmp_path / "nope")}))
    payload = json.loads(completed.stdout)
    assert payload["ok"] is False
    assert payload["text"] == ""
    assert "no such file" in payload["error"].lower() or "os error 2" in payload["error"]
    # The first version exited 0 here, which made a failure look like a result.
    assert completed.returncode == 1


def test_bad_arguments_exit_2_and_print_nothing_on_stdout() -> None:
    completed = run("read", "not json")
    assert completed.returncode == 2
    assert completed.stdout.strip() == ""
    assert "JSON" in completed.stderr


def test_missing_required_argument_exits_2(tmp_path: Path) -> None:
    completed = run("read", json.dumps({"offset": 0}))
    assert completed.returncode == 2
    assert "path" in completed.stderr
    # Exit 2 means no result exists, so stdout must be empty. Emitting an object
    # would leave the engine choosing which channel to believe.
    assert completed.stdout.strip() == ""


def test_unknown_tool_exits_2() -> None:
    completed = run("frobnicate", "{}")
    assert completed.returncode == 2
    assert "unknown tool" in completed.stderr


def test_large_file_is_truncated_with_a_marker_naming_the_loss(tmp_path: Path) -> None:
    path = tmp_path / "big.txt"
    path.write_text("x" * 40_000, encoding="utf-8")
    payload = json.loads(run("read", json.dumps({"path": str(path)})).stdout)
    assert payload["ok"] is True
    assert payload["meta"]["truncated"] is True
    assert "truncated" in payload["text"]
    # Both ends survive: the last lines of a long output are usually the ones
    # that matter.
    assert payload["text"].startswith("xxx")
    assert payload["text"].endswith("xxx")


def test_cjk_truncation_stays_valid_utf8(tmp_path: Path) -> None:
    path = tmp_path / "cjk.txt"
    # A CJK character is three bytes, so a byte-boundary cut lands mid-character.
    path.write_text("\u6f22" * 20_000, encoding="utf-8")
    completed = run("read", json.dumps({"path": str(path)}))
    # json.loads on the raw text is the test: a byte-boundary cut produces
    # invalid UTF-8 and the decode inside subprocess already fails loudly.
    payload = json.loads(completed.stdout)
    assert payload["ok"] is True
    assert "\ufffd" not in payload["text"]


def test_write_is_atomic_and_leaves_no_temp_file(tmp_path: Path) -> None:
    path = tmp_path / "out.txt"
    payload = json.loads(
        run("write", json.dumps({"path": str(path), "content": "data"})).stdout
    )
    assert payload["ok"] is True
    assert path.read_text(encoding="utf-8") == "data"
    assert list(tmp_path.glob("*kraken-tmp*")) == []


def test_list_is_sorted_so_two_runs_agree(tmp_path: Path) -> None:
    for name in ("b.txt", "a.txt", "c.txt"):
        (tmp_path / name).write_text("x", encoding="utf-8")
    first = json.loads(run("list", json.dumps({"path": str(tmp_path)})).stdout)["text"]
    second = json.loads(run("list", json.dumps({"path": str(tmp_path)})).stdout)["text"]
    assert first == second
    assert first.splitlines() == sorted(first.splitlines())


def test_version_names_triple_and_build_hash() -> None:
    line = run("--version").stdout.strip()
    assert line.startswith("kraken-tools ")
    assert "target=" in line
    assert "build=" in line


def test_toolproc_reads_the_same_contract(tmp_path: Path) -> None:
    path = tmp_path / "a.txt"
    path.write_text("through the engine", encoding="utf-8")
    result = toolproc.call("read", {"path": str(path)}, binary=BINARY)
    assert result.ok is True
    assert result.text == "through the engine"


def test_toolproc_raises_on_a_malformed_call(tmp_path: Path) -> None:
    # A 2 is an engine bug, so it must not be handed to the model as a result.
    with pytest.raises(toolproc.ToolProcessError) as error:
        toolproc.call("read", {"offset": 3}, binary=BINARY)
    assert "exit 2" in str(error.value)


def test_missing_binary_names_the_paths_it_tried(tmp_path: Path) -> None:
    with pytest.raises(toolproc.ToolProcessError) as error:
        toolproc.find_binary([tmp_path / "absent"])
    assert "tools: missing" in str(error.value)
    assert "absent" in str(error.value)


def test_version_through_the_engine_matches_the_binary() -> None:
    assert toolproc.version(BINARY) == run("--version").stdout.strip()


def process_is_running(pid: int) -> bool:
    try:
        state = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8").split()[2]
    except (FileNotFoundError, ProcessLookupError):
        return False
    return state != "Z"


def test_cancel_escalates_to_sigkill_and_reaches_shell_descendants(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    script = tmp_path / "ignore_term.py"
    pids_file = tmp_path / "pids"
    script.write_text(
        "import os, signal, subprocess, sys, time\n"
        "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
        "child = subprocess.Popen([sys.executable, '-c', "
        "'import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(60)'])\n"
        "with open(sys.argv[1], 'w') as out:\n"
        "    out.write(f'{os.getpid()} {child.pid}')\n"
        "time.sleep(60)\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(toolproc, "CANCEL_GRACE_S", 0.1, raising=False)
    cancel = threading.Event()
    completed: list[toolproc.ToolResult] = []
    failures: list[BaseException] = []

    def invoke() -> None:
        try:
            completed.append(
                toolproc.call(
                    "shell",
                    {"cmd": f"{shlex.quote(sys.executable)} {shlex.quote(str(script))} {shlex.quote(str(pids_file))}"},
                    binary=BINARY,
                    timeout_s=30,
                    cancelled=cancel.is_set,
                )
            )
        except BaseException as error:
            failures.append(error)

    worker = threading.Thread(target=invoke)
    worker.start()
    deadline = time.monotonic() + 5
    while worker.is_alive() and not pids_file.exists() and time.monotonic() < deadline:
        time.sleep(0.01)
    assert not failures, str(failures[0]) if failures else ""
    assert pids_file.exists(), "the shell command did not start"

    parent, child = [int(value) for value in pids_file.read_text(encoding="utf-8").split()]
    cancel.set()
    worker.join(timeout=5)

    assert not worker.is_alive(), "cancel did not unblock the tool call"
    assert not failures, str(failures[0]) if failures else ""
    assert completed[0].ok is False
    assert completed[0].error == "cancelled"
    deadline = time.monotonic() + 3
    while (process_is_running(parent) or process_is_running(child)) and time.monotonic() < deadline:
        time.sleep(0.01)
    assert not process_is_running(parent)
    assert not process_is_running(child)


def test_no_forbidden_crates_in_the_tree() -> None:
    """Only serde and serde_json, plus their transitive dependencies.

    A regex, tokio or reqwest in this tree is a dependency the plan refused for
    a reason: the binary is spawned per call and must stay cheap to start.
    """
    cargo = shutil.which("cargo") or str(Path.home() / ".cargo" / "bin" / "cargo")
    # Not a skip: the tree is part of the dependency contract, and cargo lives
    # in ~/.cargo/bin on this machine (see scripts/build-tools.sh).
    assert Path(cargo).exists(), f"cargo not found at {cargo}"
    completed = subprocess.run(
        [cargo, "tree", "--manifest-path", str(REPO / "tools-rs" / "Cargo.toml"), "--prefix", "none"],
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    assert completed.returncode == 0, completed.stderr.strip()[:400]
    names = {
        line.strip().split(" ")[0]
        for line in completed.stdout.splitlines()
        if line.strip()
    }
    forbidden = {"regex", "tokio", "reqwest", "hyper", "async-std"}
    assert names & forbidden == set(), sorted(names & forbidden)
