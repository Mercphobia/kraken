"""The harness: recording, limiting, and confirming. Not filtering.

What lives here is the part that makes a no-refusal agent usable: every action
is recorded before it happens, the budget is enforced, and actions that cannot
be undone are confirmed. What never lives here is a judgement about content.

Everything in this package is exported through this module so a test can assert
the absence of a scanner by reading one import list instead of a directory walk.
"""

from kraken.harness.approval import (
    Decision,
    Mode,
    Request,
    approve,
    needs_approval,
)
from kraken.harness.audit import Audit, redact
from kraken.harness.sandbox import (
    SandboxError,
    clean_environment,
    confine_environment,
    resolve_inside,
)

__all__ = [
    "Audit",
    "Decision",
    "Mode",
    "Request",
    "SandboxError",
    "approve",
    "clean_environment",
    "confine_environment",
    "needs_approval",
    "redact",
    "resolve_inside",
]
