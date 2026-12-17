"""Anchor: a signed statement of where a journal chain stood.

A hash chain proves nothing was edited without re-hashing everything. A signed
head proves the chain was not re-hashed: the signature covers
`kraken-anchor <session> <count> <head>` and cannot be produced without the
operator's key. One small JSON file per session under the engine home, kept
outside the workspace so the agent cannot rewrite it as part of a task.
"""

from __future__ import annotations

import json
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

ANCHOR_DIRNAME = "anchors"
NAMESPACE = "kraken-anchor"


class AnchorError(RuntimeError):
    pass


@dataclass(frozen=True)
class Anchor:
    session: str
    count: int
    head: str
    signature: str = ""


def statement(session: str, count: int, head: str) -> bytes:
    """The exact bytes the signature covers. Changing one character breaks it."""
    return f"{NAMESPACE} {session} {count} {head}\n".encode("utf-8")


def sign(anchor: Anchor, key: Path) -> str:
    """Sign the statement with an SSH key; returns the PEM-armoured signature."""
    try:
        with tempfile.TemporaryDirectory() as tmp:
            message = Path(tmp) / "message"
            message.write_bytes(statement(anchor.session, anchor.count, anchor.head))
            done = subprocess.run(
                ["ssh-keygen", "-Y", "sign", "-f", str(key), "-n", NAMESPACE, str(message)],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            if done.returncode != 0:
                raise AnchorError(f"ssh-keygen sign failed: {done.stderr.strip()}")
            return (Path(tmp) / "message.sig").read_text(encoding="utf-8")
    except (OSError, subprocess.SubprocessError) as error:
        raise AnchorError(f"anchor sign failed: {error}") from error


def anchor_path(home: Path, session: str) -> Path:
    return Path(home) / ANCHOR_DIRNAME / f"{session}.json"


def write_anchor(home: Path, anchor: Anchor) -> Path:
    path = anchor_path(home, session=anchor.session)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "session": anchor.session,
                "count": anchor.count,
                "head": anchor.head,
                "signature": anchor.signature,
            },
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )
    return path


def read_anchor(home: Path, session: str) -> Anchor | None:
    path = anchor_path(home, session)
    if not path.exists():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise AnchorError(f"anchor {path} unreadable: {error}") from error
    return Anchor(
        session=str(raw.get("session", session)),
        count=int(raw.get("count", 0)),
        head=str(raw.get("head", "")),
        signature=str(raw.get("signature", "")),
    )


def verify(anchor: Anchor, allowed_signers: Path, principal: str = "op") -> bool:
    """True only when the signature verifies over the exact statement."""
    if not anchor.signature:
        return False
    try:
        with tempfile.TemporaryDirectory() as tmp:
            message = Path(tmp) / "message"
            message.write_bytes(statement(anchor.session, anchor.count, anchor.head))
            signature = Path(tmp) / "message.sig"
            signature.write_text(anchor.signature, encoding="utf-8")
            done = subprocess.run(
                [
                    "ssh-keygen",
                    "-Y",
                    "verify",
                    "-f",
                    str(allowed_signers),
                    "-I",
                    principal,
                    "-n",
                    NAMESPACE,
                    "-s",
                    str(signature),
                ],
                stdin=message.open("rb"),
                capture_output=True,
                timeout=30,
                check=False,
            )
            return done.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False
