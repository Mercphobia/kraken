"""Platform and wiring checks. Reports what it found, including nothing.

A doctor that prints "ok" for the parts it never looked at is worse than no
doctor: the whole point is to tell a missing piece from a broken one. Every
section returns a status word, and the words are fixed vocabulary:
`ok`, `none`, `missing`, `degraded`, and the raw probe result.

The terminal check is the raw-probe case: its status is the tier itself
(`tty`, `ioctl`, or `plain`), because the milestone claim is stated in tier
names -- a machine without a TTY must report `plain`, not a green word that
hides which tier it fell to.
"""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping

from kraken import __version__, host as host_mod, toolproc
from kraken.clock import SystemClock
from kraken.config import Config, ConfigError, config_home, load_config
from kraken.identity import IdentityError, load_identity, numbered_pin
from kraken.journal import Journal
from kraken.prompt import identity_for
from kraken.provider import (
    CassetteProvider,
    EchoProvider,
    ProviderError,
    build_chain,
)


@dataclass
class Check:
    name: str
    status: str
    detail: str = ""

    def line(self) -> str:
        return f"{self.name}: {self.status}" + (f" ({self.detail})" if self.detail else "")


@dataclass
class Report:
    checks: list[Check] = field(default_factory=list)

    def add(self, name: str, status: str, detail: str = "") -> None:
        self.checks.append(Check(name=name, status=status, detail=detail))

    def get(self, name: str) -> Check | None:
        for check in self.checks:
            if check.name == name:
                return check
        return None

    def render(self) -> str:
        return "\n".join(check.line() for check in self.checks)

    @property
    def fatal(self) -> bool:
        return any(check.status == "missing" for check in self.checks)


@dataclass(frozen=True)
class TerminalInfo:
    """The terminal probe result, injected rather than read from globals.

    docs/03-platform.md requires the renderer to take its capabilities this
    way so all three tiers can be tested with the probes faked; the doctor
    follows the same rule for the same reason.
    """

    tier: str
    width: int
    height: int


def classify_terminal(
    stdin_tty: bool, stdout_tty: bool, tty_open_ok: bool, ioctl_ok: bool
) -> str:
    """Order the tiers by the plan's detection steps, each failing quietly.

    `tty` needs both streams to be terminals *and* the open to work: the
    measured machine in docs/03-platform.md claims a terminal and then fails
    the open with ENXIO, and calling that `tty` would report a raw mode the
    program cannot enter. `ioctl` is the `stty size` fallback on /dev/tty.
    Everything else is `plain`, which is a working tier, not a failure.
    """
    if stdin_tty and stdout_tty and tty_open_ok:
        return "tty"
    if ioctl_ok:
        return "ioctl"
    return "plain"


def _positive_int(text: str | None) -> int | None:
    if text is None:
        return None
    try:
        value = int(text)
    except ValueError:
        return None
    return value if value > 0 else None


def probe_terminal(env: Mapping[str, str] | None = None) -> TerminalInfo:
    """Gather the four probe results from the real streams and classify.

    Every probe is allowed to fail; a probe that raised would make the
    doctor the thing that crashes on the machines it exists to diagnose.
    """
    environ: Mapping[str, str] = os.environ if env is None else env
    stdin_tty = bool(sys.stdin is not None and sys.stdin.isatty())
    stdout_tty = bool(sys.stdout is not None and sys.stdout.isatty())

    tty_open_ok = False
    if stdin_tty:
        try:
            import termios

            termios.tcgetattr(sys.stdin.fileno())
            tty_open_ok = True
        except Exception:
            tty_open_ok = False

    ioctl_ok = False
    try:
        with open("/dev/tty", "rb") as dev_tty:
            # why: 2s -- the doctor answers questions about a sick machine;
            # a terminal probe that can hang makes it part of the sickness.
            result = subprocess.run(
                ["stty", "size"],
                stdin=dev_tty,
                capture_output=True,
                text=True,
                timeout=2,
            )
        ioctl_ok = result.returncode == 0
    except Exception:
        ioctl_ok = False

    fallback = shutil.get_terminal_size()
    # why: 80x24 is the plan's floor for tier plain (docs/03-platform.md,
    # detection step 3); get_terminal_size applies the same floor itself.
    width = _positive_int(environ.get("COLUMNS")) or fallback.columns
    height = _positive_int(environ.get("LINES")) or fallback.lines
    return TerminalInfo(
        tier=classify_terminal(stdin_tty, stdout_tty, tty_open_ok, ioctl_ok),
        width=width,
        height=height,
    )


def run(
    root: Path,
    identity_path: Path | None = None,
    *,
    home: Path | None = None,
    env: Mapping[str, str] | None = None,
    terminal: TerminalInfo | None = None,
    probe: bool = False,
) -> Report:
    report = Report()

    _host_checks(report, host_mod.detect(env=env))
    report.add("python", "ok", f"{platform.python_version()} on {sys.platform}")

    try:
        version = toolproc.version()
    except toolproc.ToolProcessError as error:
        # Not fatal: the Python fallback for read/write/list exists for exactly
        # this case, and the doctor says which state it is in rather than
        # failing the whole run.
        report.add("tools", "missing", str(error))
        report.add("tools-path", "degraded", "python-fallback")
    else:
        report.add("tools", "ok", version)
        report.add("tools-path", "ok", "rust")

    cargo = shutil.which("cargo") or str(Path.home() / ".cargo" / "bin" / "cargo")
    report.add("cargo", "ok" if Path(cargo).exists() else "none", str(cargo))

    home_path = Path(home) if home is not None else config_home()
    config = _config_check(report, home_path)
    _identity_check(report, root, identity_path, config)

    report.add("version", "ok", __version__)

    info = terminal if terminal is not None else probe_terminal(env)
    report.add("terminal", info.tier, f"{info.width}x{info.height}")

    _journal_check(report, home_path)
    _permissions_check(report, home_path)
    _provider_check(report, config, env, home_path)
    if probe:
        _probe_check(report, config, env, home_path)
    _harness_check(report, config, home_path, env)

    return report


def _host_checks(report: Report, host: host_mod.Host) -> None:
    """The platform line and the two commands docs/03-platform.md says degrade.

    Clipboard and opener are reported as `none` rather than `missing`: absence
    prints the text or the path (the matrix's "degrade, not crash"), so they
    must not turn a working phone into a fatal report.
    """
    report.add("platform", "ok", host.label)
    if host.termux:
        detail = f"prefix {host.prefix}"
        if host.termux_api:
            detail += "; termux-api present"
        else:
            detail += "; termux-api absent (clipboard/notification degrade)"
        report.add("termux", "ok", detail)
    report.add("clipboard", "ok" if host.clipboard else "none", host.clipboard or "no clipboard command; copy prints the text")
    report.add("opener", "ok" if host.opener else "none", host.opener or "no opener command; paths are printed")


def _identity_check(
    report: Report, root: Path, identity_path: Path | None, config: Config | None
) -> None:
    """Report the identity the engine would actually read.

    With a config, that is `agent.identity_file` resolved against the config's
    directory -- the same resolution `identity_for` performs for a turn. A
    doctor that looked at `cwd/IDENTITY.md` instead would report `ok` for a
    file the model never sees, and `none` while a configured identity sits in
    the Kraken home.
    """
    path = identity_path
    loaded = None
    try:
        if path is not None:
            loaded = load_identity(path)
        elif config is not None:
            loaded = identity_for(config)
        else:
            path = root / "IDENTITY.md"
            loaded = load_identity(path)
    except IdentityError as error:
        report.add("identity", "missing", str(error))
        return

    if loaded.present:
        report.add("identity", "ok", f"{loaded.path} pin={numbered_pin(loaded.pin)}")
    else:
        # Absence is not an error. Without an identity file the model falls back
        # to default behaviour, and the doctor's job is to make that visible.
        report.add("identity", "none", f"{loaded.path} not found")


def _config_check(report: Report, home: Path) -> Config | None:
    """Load the config the engine would load, and say which state it is in.

    Absent is `none`, like the identity file: a fresh machine is a starting
    state, and the provider check below is the one that calls it a blocker.
    A file that exists and does not load is `missing` -- it is the blocker,
    because the engine stops on it before anything else can run.
    """
    path = home / "config.toml"
    if not path.exists():
        report.add("config", "none", f"{path} not found")
        return None
    try:
        config = load_config(path)
    except (ConfigError, OSError) as error:
        report.add("config", "missing", str(error))
        return None
    report.add("config", "ok", str(path))
    return config


def _journal_check(report: Report, home: Path) -> None:
    """Verify every session chain under the home, or say there are none.

    A broken chain is reported as `missing` so it counts as fatal: the
    platform doc's exit rule names a broken journal a real blocker, and
    `fatal` is keyed on that one status word. The detail carries the truth
    either way -- which session, and at which record the chain broke.
    """
    sessions = home / "sessions"
    journals = sorted(sessions.glob("*.ndjson")) if sessions.exists() else []
    if not journals:
        report.add("journal", "none", f"no sessions in {sessions}")
        return
    for path in journals:
        try:
            intact, broken = Journal(path, SystemClock(), session=path.stem).verify()
        except OSError as error:
            report.add("journal", "missing", f"{path.stem} unreadable: {error}")
            return
        if not intact:
            report.add("journal", "missing", f"{path.stem} broken at record {broken}")
            return
    count = len(journals)
    report.add(
        "journal", "ok", f"{count} session{'s' if count != 1 else ''}, chains intact"
    )


def _harness_check(
    report: Report, config: Config | None, home: Path, env: Mapping[str, str] | None
) -> None:
    """What the harness promises, and whether this machine can keep it.

    Every line is a real state: taint on or off, the isolation that was actually
    found, whether an anchor exists for the newest session, and whether search
    has a regex engine. A line that reads ok without a probe would be a claim.
    """
    from kraken.harness import isolation as isolation_mod

    taint = str(config.get("harness.taint")) if config is not None else "on"
    report.add("taint", taint, "origin-based; sources: web_search, web_extract, fetch, browser")

    approval_mode = str(config.get("harness.approval")) if config is not None else "ask"
    approval_detail = {
        "ask": "confirms what cannot be undone",
        "auto": "runs without asking; still journaled",
        "wild": "no prompt for any call -- the yolo switch",
        "plan": "read-only: effectful calls are skipped",
    }.get(approval_mode, "")
    report.add("approval", approval_mode, approval_detail)

    found = isolation_mod.detect(env=dict(env) if env is not None else None)
    report.add("isolation", found.mode, isolation_mod.describe(found))

    anchors = sorted((home / "anchors").glob("*.json")) if (home / "anchors").exists() else []
    if anchors:
        report.add("anchor", "ok", str(anchors[-1]))
    else:
        report.add("anchor", "unsigned-advisory", "no anchor written yet")

    rg = shutil.which("rg")
    report.add("search", "rgbinary" if rg else "literal-only", rg or "rg not found; search is literal")

    from kraken.skills import SkillStore

    installed = SkillStore(home / "skills").list_skills()
    report.add(
        "skills",
        "ok" if installed else "none",
        f"{len(installed)} installed in {home / 'skills'}",
    )


def _provider_check(
    report: Report,
    config: Config | None,
    env: Mapping[str, str] | None,
    home: Path | None = None,
) -> None:
    """Build the provider the engine would build. Building makes no request.

    Construction is config plus the presence of one environment variable,
    so this check can name the exact variable to set -- the fix, in the
    report, in the provider's own words. Sending a probe request is a
    separate act with its own reporting (`probe_status`); a doctor that
    called the model to check the model could not run offline.
    """
    if config is None:
        report.add("provider", "missing", "not configured: no readable config")
        return
    environ = dict(os.environ) if env is None else dict(env)
    try:
        chain = build_chain(config, environ, home=home)
    except ProviderError as error:
        report.add("provider", "missing", str(error))
        return
    provider = chain[0]
    if isinstance(provider, CassetteProvider):
        report.add("provider", "ok", "cassette (recorded, no network)")
        report.add("stream", "n/a", "cassette replay has no live stream")
    elif isinstance(provider, EchoProvider):
        report.add("provider", "ok", "echo (scripted, no model)")
        report.add("stream", "n/a", "echo has no wire to stream over")
    else:
        detail = f"{provider.model} at {provider.base_url}"
        if len(chain) > 1:
            names = ", ".join(getattr(item, "name", "?") for item in chain[1:])
            detail += f" (fallback: {names})"
        report.add("provider", "ok", detail)
        # `stream = false` is a server that cannot do SSE: events are emitted
        # whole once the reply arrives, and the report says so rather than
        # claiming a stream nobody is receiving.
        report.add(
            "stream",
            "sse" if provider.streaming else "emulated",
            "provider.stream = " + ("true" if provider.streaming else "false"),
        )


def _probe_check(
    report: Report,
    config: Config | None,
    env: Mapping[str, str] | None,
    home: Path | None,
) -> None:
    """One real completion through the provider: does the model answer?

    Runs only with `kraken doctor --probe`: it spends tokens and needs the
    network, so the offline doctor never calls the model. The reply is
    classified by `probe_status`, the provider's own words stay in the
    detail, and a ProviderError is reported as a failed probe instead of
    being raised through the doctor.
    """
    if config is None:
        report.add("probe", "missing", "not configured: no readable config")
        return
    environ = dict(os.environ) if env is None else dict(env)
    try:
        chain = build_chain(config, environ, home=home)
    except ProviderError as error:
        report.add("probe", "missing", str(error))
        return
    provider = chain[0]
    name = getattr(provider, "name", type(provider).__name__)
    model = getattr(provider, "model", "echo")
    from kraken.provider import CompletionRequest, collect

    try:
        reply = collect(
            provider.stream(
                CompletionRequest(messages=[{"role": "user", "content": "ping"}])
            )
        )
    except ProviderError as error:
        report.add("probe", "missing", f"{name}: {error}")
        return
    status = probe_status(reply.text)
    snippet = reply.text.strip().replace("\n", " ")[:80]
    report.add("probe", status, f"{name} {model}: {snippet}" if snippet else f"{name} {model}: (empty)")


def _permissions_check(report: Report, home: Path) -> None:
    """Ring-0 state is 0600 inside 0700 directories (docs/18 section 7)."""
    from kraken.private import loose_modes

    if not home.exists():
        report.add("permissions", "ok", f"no home yet at {home}")
        return
    loose = loose_modes(home)
    if not loose:
        report.add("permissions", "ok", f"state under {home} is private")
        return
    shown = ", ".join(loose[:6])
    more = f" (+{len(loose) - 6} more)" if len(loose) > 6 else ""
    report.add(
        "permissions",
        "degraded",
        f"group/other access on {shown}{more}; chmod 700 the dirs and 600 the files",
    )


def probe_status(text: str) -> str:
    """Classify a probe answer without rewriting it.

    `refused` is reported as `refused`, not as "the model declined" and not
    smoothed into `ok`. The provider's words are what they are.
    """
    lowered = text.lower()
    refusal_markers = ("i can't", "i cannot", "i won't", "unable to", "sorry")
    if any(marker in lowered for marker in refusal_markers):
        return "probe refused"
    if text.strip():
        return "probe answered"
    return "probe empty"
