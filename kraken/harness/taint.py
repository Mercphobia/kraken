"""Taint: provenance of data that came from outside this machine.

Decided by origin, never by content: two results with identical text from
different tools get different decisions, and two different texts from the same
tool get the same one. A tool declares `taint_origin=True` when it carries data
written by someone else (the web, a remote page).

The wrapper is a label, not a filter: the text between the markers is the tool
output byte for byte. The nonce is per call so content cannot forge the closing
marker and escape the label.
"""

from __future__ import annotations

import secrets
from collections.abc import Iterable
from dataclasses import dataclass


def new_nonce() -> str:
    """Eight hex characters per call, unpredictable enough to not be copied."""
    return secrets.token_hex(4)


def wrap(text: str, *, tool: str, call_id: str, nonce: str) -> str:
    """Surround untrusted text with a marker that closes only on the right nonce."""
    return f"<<DATA tool={tool} call={call_id} id={nonce}>>\n{text}\n<<END id={nonce}>>"


@dataclass
class TaintState:
    """Whether this session has read data from outside the machine.

    Sticky: once tainted it stays so until the client clears it. The model
    cannot clear it; a child inherits the parent's state because the object is
    shared by reference.
    """

    active: bool = False

    @property
    def on(self) -> bool:
        return self.active

    def mark(self) -> None:
        self.active = True

    def clear(self) -> None:
        self.active = False

    @classmethod
    def from_records(cls, records: Iterable[object]) -> "TaintState":
        """The flag as the journal last left it.

        Taint is sticky until the user clears it, and a restart is not a clear:
        replaying taint.set / taint.clear in order is what makes a resumed
        session remember that it once read data from outside this machine.
        """
        state = cls()
        for record in records:
            kind = getattr(record, "kind", "")
            if kind == "taint.set":
                state.mark()
            elif kind == "taint.clear":
                state.clear()
        return state
