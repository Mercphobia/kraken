"""The Python half of a tool call: declaration in, Rust binary out.

No policy here. Approval decides whether a call runs, `audit` writes the
records, and this module only does the one thing left: turn a declared call into
a process and turn the process's object into a `ToolResult`.

The binary paths are injected. A module that discovers the workspace from
`__file__` cannot be pointed at a fake binary in a test, and a test that cannot
make the binary say no has not tested the failure path.
"""

from __future__ import annotations

from pathlib import Path

from kraken import pytools, toolproc
from kraken.tools import ToolSpec


class ToolNotRun(RuntimeError):
    """The call never became a result: missing binary, wrong call, bad output.

    Separate from a tool result on purpose. A `ToolResult` with `ok=False` means
    the tool ran and failed; this means nothing ran, and the loop records it as
    an error rather than pretending the tool answered.
    """


def run_tool(
    spec: ToolSpec,
    arguments: dict[str, object],
    binary: Path | None = None,
    timeout_s: int = 120,
    *,
    home: Path | None = None,
    delegate_fn=None,  # Callable[[str], str] | None: the loop's delegator, when wired
    ask_fn=None,  # Callable[..., str | None] | None: the clarify asker, when wired
    env: dict[str, str] | None = None,
    prefix: list[str] | None = None,
    cwd: Path | None = None,
) -> toolproc.ToolResult:
    """Run one declared call down the path its declaration names.

    `impl="rust"` goes to the binary. `impl="python"` goes to the engine-side
    implementation in `pytools`, which needs the engine home to root its
    state; without one the call is refused with the reason, rather than
    silently routed to the binary -- a declaration that names a path the
    engine does not take is a lie that shows up much later.
    """
    if spec.impl == "python":
        if home is None:
            raise ToolNotRun(
                f"{spec.name}: declared impl 'python' needs the engine home, "
                "and none was wired"
            )
        try:
            return pytools.run_python_tool(
                spec.name, arguments, Path(home), delegate_fn=delegate_fn, cwd=cwd,
                ask_fn=ask_fn,
            )
        except pytools.ToolNotWired as error:
            # Nothing ran: the harness records this as a skip with a reason,
            # not as a result the tool supposedly gave.
            raise ToolNotRun(str(error)) from error
    if spec.impl == "mcp":
        from kraken import mcp as mcp_mod

        try:
            ok, text = mcp_mod.call_tool(
                spec.mcp_server,
                list(spec.mcp_command),
                spec.mcp_tool,
                arguments,
                tuple(spec.mcp_env),
                url=spec.mcp_url,
            )
        except mcp_mod.McpError as error:
            raise ToolNotRun(f"{spec.name}: {error}") from error
        return toolproc.ToolResult(
            ok=ok,
            text=text,
            meta={"server": spec.mcp_server, "tool": spec.mcp_tool},
            error=None if ok else (text or "mcp tool reported an error"),
        )
    if spec.impl != "rust":
        raise ToolNotRun(
            f"{spec.name}: declared impl {spec.impl!r} has no runner in the engine"
        )
    resolved: Path | None = None
    if binary is not None:
        # An explicitly supplied path is the caller's decision. Falling back
        # here would make "the binary I named is missing" untestable, and the
        # harness needs that failure to stay reachable.
        if not Path(binary).is_file():
            raise ToolNotRun(f"{spec.name}: binary missing at {binary}")
        resolved = Path(binary)
    else:
        try:
            resolved = toolproc.find_binary()
        except toolproc.ToolProcessError as error:
            # Tier 1: read/write/list have a Python implementation for a
            # machine where the binary was never built. Anything else stays a
            # skip, because an absent shell must not look like a success.
            if spec.name in pytools.PYTHON_FALLBACK:
                return pytools.run_fallback(spec.name, arguments)
            raise ToolNotRun(f"{spec.name}: {error}") from error
    try:
        return toolproc.call(
            spec.name,
            arguments,
            binary=resolved,
            timeout_s=timeout_s,
            env=env,
            prefix=prefix,
            cwd=cwd,
        )
    except (toolproc.ToolProcessError, OSError) as error:
        raise ToolNotRun(f"{spec.name}: {error}") from error


def text_for_model(result: toolproc.ToolResult) -> str:
    """What the model reads. A failure carries its own reason, unedited."""
    if result.ok:
        return result.text
    if result.error:
        return f"{result.text}\n\n[error: {result.error}]" if result.text else f"[error: {result.error}]"
    return result.text
