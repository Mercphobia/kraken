"""Spawning the tool binary and reading its single JSON object.

The contract has three exit codes and they mean different things: 0 is a
result, 1 is a tool that ran and failed, 2 is a call the engine got wrong. A
call error must not be recorded as a tool result, because then the journal says
the tool answered when nothing ran.
"""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path

BINARY_NAME = "kraken-tools"

# Exit codes from tools-rs/crates/cli/src/err.rs.
EXIT_OK = 0
EXIT_TOOL_FAILED = 1
EXIT_BAD_CALL = 2


class ToolProcessError(RuntimeError):
    """The binary is missing or the call never produced a usable object."""


@dataclass(frozen=True)
class ToolResult:
    ok: bool
    text: str
    meta: dict[str, object]
    error: str | None


def find_binary(search: list[Path] | None = None) -> Path:
    """Locate the binary or say where it was looked for.

    A bare "tools: missing" leaves the reader guessing; naming the paths tried
    is the difference between a message and a hint.
    """
    candidates = search or [
        Path(__file__).resolve().parent.parent / "tools-rs" / "target" / "release" / BINARY_NAME,
        Path(__file__).resolve().parent.parent / "tools-rs" / "target" / "debug" / BINARY_NAME,
    ]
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
) -> ToolResult:
    """Run one tool call. Malformed calls raise; tool failures return a result.

    `env` is passed through only when the caller has a policy for it: the
    sandbox hands a cleaned environment, and `None` keeps the inherited one so
    a bare `kraken-tools` invocation still behaves like a normal command.
    """
    path = binary or find_binary()
    completed = subprocess.run(
        [str(path), tool, json.dumps(arguments)],
        capture_output=True,
        text=True,
        timeout=timeout_s,
        check=False,
        env=env,
    )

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


def version(binary: Path | None = None) -> str:
    """Version line including the build hash the binary was stamped with."""
    path = binary or find_binary()
    completed = subprocess.run(
        [str(path), "--version"], capture_output=True, text=True, timeout=30, check=False
    )
    if completed.returncode != 0:
        raise ToolProcessError(f"version: exit {completed.returncode}: {completed.stderr.strip()}")
    return completed.stdout.strip()
