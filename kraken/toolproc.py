"""Spawning the tool binary and reading its single JSON object.

The contract has three exit codes and they mean different things: 0 is a
result, 1 is a tool that ran and failed, 2 is a call the engine got wrong. A
call error must not be recorded as a tool result, because then the journal says
the tool answered when nothing ran.
"""

from __future__ import annotations

import json
import os
import signal
import shutil
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

BINARY_NAME = "kraken-tools"

# Exit codes from tools-rs/crates/cli/src/err.rs.
EXIT_OK = 0
EXIT_TOOL_FAILED = 1
EXIT_BAD_CALL = 2
# why: the engine plan gives a cancelled process five seconds to exit cleanly.
CANCEL_GRACE_S = 5.0
# A short poll keeps cancel responsive without turning wait into a busy loop.
POLL_S = 0.1
PROCESS_GROUP_ENV = "KRAKEN_TOOL_PROCESS_GROUP"


class ToolProcessError(RuntimeError):
    """The binary is missing or the call never produced a usable object."""


@dataclass(frozen=True)
class ToolResult:
    ok: bool
    text: str
    meta: dict[str, object]
    error: str | None


def binary_candidates(
    which: Callable[[str], str | None] | None = None,
    prefix: str | None = None,
) -> list[Path]:
    """Where the tools binary is looked for, in order.

    The repo build comes first (bootstrap leaves it under tools-rs/target),
    then PATH, then Termux's `$PREFIX/bin`, which is where `pkg`-managed files
    live on a phone. `which` and `prefix` are parameters so a test never has
    to change the real PATH or environment.
    """
    root = Path(__file__).resolve().parent.parent
    candidates = [
        root / "tools-rs" / "target" / "release" / BINARY_NAME,
        root / "tools-rs" / "target" / "debug" / BINARY_NAME,
    ]
    finder = shutil.which if which is None else which
    on_path = finder(BINARY_NAME)
    if on_path:
        candidates.append(Path(on_path))
    prefix_value = os.environ.get("PREFIX", "") if prefix is None else prefix
    if prefix_value:
        candidates.append(Path(prefix_value) / "bin" / BINARY_NAME)
    return candidates


def find_binary(search: list[Path] | None = None) -> Path:
    """Locate the binary or say where it was looked for.

    A bare "tools: missing" leaves the reader guessing; naming the paths tried
    is the difference between a message and a hint.
    """
    candidates = list(search) if search is not None else binary_candidates()
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    looked = ", ".join(str(candidate) for candidate in candidates)
    raise ToolProcessError(f"tools: missing ({BINARY_NAME} not found; looked in {looked})")


def call(
    tool: str,
    arguments: dict[str, object],
    binary: Path | None = None,
    timeout_s: int = 120,
    env: dict[str, str] | None = None,
    cancelled: Callable[[], bool] | None = None,
    prefix: list[str] | None = None,
    cwd: Path | None = None,
) -> ToolResult:
    """Run one tool call. Malformed calls raise; tool failures return a result.

    `env` is passed through only when the caller has a policy for it: the
    sandbox hands a cleaned environment, and `None` keeps the inherited one so
    a bare `kraken-tools` invocation still behaves like a normal command.
    """
    path = binary or find_binary()
    environment = dict(os.environ) if env is None else dict(env)
    if os.name == "posix":
        # The shell tool inherits this group instead of creating a second one.
        # It removes the marker before spawning the user's command.
        environment[PROCESS_GROUP_ENV] = "1"
    process = subprocess.Popen(
        [*(prefix or []), str(path), tool, json.dumps(arguments)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=environment,
        cwd=str(cwd) if cwd is not None else None,
        start_new_session=os.name == "posix",
    )
    deadline = time.monotonic() + timeout_s
    was_cancelled = False
    stdout = ""
    stderr = ""
    while True:
        if cancelled is not None and cancelled():
            was_cancelled = True
            _signal_group(process, signal.SIGTERM)
            # The grace period is about the group, not the leader: the direct
            # child dying from SIGTERM closes its pipes and `communicate` would
            # return while grandchildren are still running, so the SIGKILL
            # never happened. Wait for the group to empty, then escalate.
            grace = time.monotonic() + CANCEL_GRACE_S
            while time.monotonic() < grace and _group_alive(process):
                time.sleep(POLL_S)
            if _group_alive(process):
                _signal_group(process, signal.SIGKILL)
            stdout, stderr = process.communicate()
            break
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            _signal_group(process, signal.SIGKILL)
            stdout, stderr = process.communicate()
            raise subprocess.TimeoutExpired(
                process.args, timeout_s, output=stdout, stderr=stderr
            )
        try:
            stdout, stderr = process.communicate(timeout=min(POLL_S, remaining))
        except subprocess.TimeoutExpired:
            continue
        break

    if was_cancelled:
        return ToolResult(
            ok=False, text=stdout, meta={"cancelled": True}, error="cancelled"
        )
    completed = subprocess.CompletedProcess(process.args, process.returncode, stdout, stderr)

    if completed.returncode == EXIT_BAD_CALL:
        # The engine built this call, so a 2 means the engine is wrong. It is a
        # bug in Kraken, not a result to hand the model.
        detail = completed.stderr.strip() or completed.stdout.strip()
        raise ToolProcessError(f"{tool}: rejected call (exit 2): {detail}")

    stdout = completed.stdout.strip()
    if not stdout:
        detail = completed.stderr.strip()
        raise ToolProcessError(f"{tool}: no output on stdout (stderr: {detail})")

    try:
        payload = json.loads(stdout)
    except json.JSONDecodeError as error:
        raise ToolProcessError(
            f"{tool}: stdout is not one JSON object ({error.msg}): {stdout[:200]}"
        ) from error
    if not isinstance(payload, dict):
        raise ToolProcessError(f"{tool}: stdout is JSON but not an object")

    ok = payload.get("ok")
    text = payload.get("text")
    meta = payload.get("meta")
    error_text = payload.get("error")
    if not isinstance(ok, bool) or not isinstance(text, str):
        raise ToolProcessError(f"{tool}: result is missing ok/text: {stdout[:200]}")
    if not isinstance(meta, dict):
        meta = {}
    if error_text is not None and not isinstance(error_text, str):
        error_text = str(error_text)

    if completed.returncode not in (EXIT_OK, EXIT_TOOL_FAILED):
        raise ToolProcessError(f"{tool}: unexpected exit {completed.returncode}")
    if completed.returncode == EXIT_TOOL_FAILED and ok:
        # The two channels disagree, and believing either one is a guess.
        raise ToolProcessError(f"{tool}: exit 1 but result says ok: true")

    return ToolResult(ok=ok, text=text, meta=meta, error=error_text)


def _group_alive(process: subprocess.Popen[str]) -> bool:
    """Whether any process in the tool's own group still exists."""
    if os.name != "posix":
        return process.poll() is None
    try:
        os.killpg(process.pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _signal_group(process: subprocess.Popen[str], sig: signal.Signals) -> None:
    """Signal the tool's own group, without touching the engine's group."""
    if os.name != "posix":
        if sig == signal.SIGKILL:
            process.kill()
        else:
            process.terminate()
        return
    try:
        os.killpg(process.pid, sig)
    except ProcessLookupError:
        pass


def version(binary: Path | None = None) -> str:
    """Version line including the build hash the binary was stamped with."""
    path = binary or find_binary()
    completed = subprocess.run(
        [str(path), "--version"], capture_output=True, text=True, timeout=30, check=False
    )
    if completed.returncode != 0:
        raise ToolProcessError(f"version: exit {completed.returncode}: {completed.stderr.strip()}")
    return completed.stdout.strip()
