"""Identity: the file that decides whether the model is confident or hesitant.

Every line in it gives permission or gives direction. A line that forbids
something is a refusal Kraken invented, and a model that reads one refusal
starts refusing lookalike requests that were never forbidden.

The pin exists for a different reason than control: an identity that changes
silently changes the agent's behaviour with nobody noticing. So a change is a
fact to show, with a diff, not a thing to prevent.
"""

from __future__ import annotations

import difflib
import hashlib
import os
from dataclasses import dataclass
from pathlib import Path


class IdentityError(RuntimeError):
    """The identity exists but cannot be read as text."""


@dataclass(frozen=True)
class Identity:
    text: str
    pin: str
    path: Path
    present: bool
    needs_approval: bool = False
    diff: str | None = None


def pin_of(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def same_pin(left: str, right: str) -> bool:
    return left == right


def unified_diff(old: str, new: str, name: str) -> str:
    return "".join(
        difflib.unified_diff(
            old.splitlines(keepends=True),
            new.splitlines(keepends=True),
            fromfile=f"a/{name}",
            tofile=f"b/{name}",
        )
    )


def load_identity(
    path: Path,
    expected_pin: str | None = None,
    previous_text: str | None = None,
) -> Identity:
    """Read the identity whole, and say whether it moved since the pin.

    Absent is not an error: it is reported, because without identity the model
    falls back to its default behaviour and the default is usually hesitation.
    Present but unreadable *is* an error, because reading it as absent would
    silently drop the identity the user wrote.
    """
    path = Path(path)
    if not path.exists():
        return Identity(text="", pin="", path=path, present=False)

    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise IdentityError(f"identity: cannot read {path}: {error}") from error

    pin = pin_of(text)
    if expected_pin is None or expected_pin == pin:
        return Identity(text=text, pin=pin, path=path, present=True)

    # A pin is enough to know approval is owed; the diff needs the old text,
    # which the caller holds when it has one. Withholding the diff because the
    # caller forgot the old text would still be right: approval without a diff
    # is honest, approval with a fabricated diff is not.
    diff = (
        unified_diff(previous_text, text, path.name)
        if previous_text is not None and previous_text != text
        else None
    )
    return Identity(
        text=text,
        pin=pin,
        path=path,
        present=True,
        needs_approval=True,
        diff=diff,
    )


def numbered_pin(pin: str) -> str:
    """A shortened pin for display, never for comparison."""
    return pin[:12] if pin else "none"


def propose_identity_change(
    path: Path,
    new_text: str,
    *,
    approve,  # Callable[[str], bool]: receives the diff, answers yes or no
) -> Identity:
    """Change the identity only through approval, with the diff as the question.

    The approver sees exactly what would change. Approved, the new text is
    written atomically and the returned Identity carries the diff that was
    approved; refused, the file is untouched and the returned Identity says
    approval is still owed, with the same diff attached. An unchanged text
    asks nothing: there is no change to approve.
    """
    path = Path(path)
    current = load_identity(path)
    if current.text == new_text:
        return current
    diff = unified_diff(current.text, new_text, path.name)
    if not approve(diff):
        return Identity(
            text=current.text,
            pin=current.pin,
            path=path,
            present=current.present,
            needs_approval=True,
            diff=diff,
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(new_text, encoding="utf-8")
    os.replace(temporary, path)
    return Identity(
        text=new_text,
        pin=pin_of(new_text),
        path=path,
        present=True,
        needs_approval=False,
        diff=diff,
    )
