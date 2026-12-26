"""Knowledge: claims the agent has learned, per project (docs/10-skills.md).

A claim is a conclusion, and conclusions can be withdrawn. Retraction is a
state change to `archived`, never a deletion: "never written" and "written
then retracted" are different facts, and the trace of a wrong claim is how
the next session avoids learning it again. `query()` returns only `live`
claims, because a retracted claim that still reaches the context makes the
retraction meaningless; `get()` returns any state, because audit needs the
whole story.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import cast

from kraken.clock import Clock
from kraken.journal import new_id
from kraken.store import Store, Value

CLAIM_STATES = ("live", "superseded", "archived")


@dataclass(frozen=True)
class Claim:
    id: str
    text: str
    source: str
    session: str
    created: int
    state: str = "live"
    confidence: float = 1.0
    reason: str = ""
    superseded_by: str | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "id": self.id,
            "text": self.text,
            "source": self.source,
            "session": self.session,
            "created": self.created,
            "state": self.state,
            "confidence": self.confidence,
            "reason": self.reason,
            "superseded_by": self.superseded_by,
        }

    @staticmethod
    def from_dict(data: Mapping[str, object]) -> "Claim":
        return Claim(
            id=str(data["id"]),
            text=str(data["text"]),
            source=str(data["source"]),
            session=str(data["session"]),
            created=int(str(data["created"])),
            state=str(data.get("state", "live")),
            confidence=float(str(data.get("confidence", 1.0))),
            reason=str(data.get("reason", "")),
            superseded_by=(
                str(data["superseded_by"]) if data.get("superseded_by") is not None else None
            ),
        )


class KnowledgeStore:
    """Claims persisted as one list in the audited store (lock, fsync, replace)."""

    def __init__(self, path: Path, clock: Clock) -> None:
        self._store = Store(Path(path))
        self._clock = clock

    def _claims(self) -> list[Claim]:
        raw = self._store.get("claims")
        if not isinstance(raw, list):
            return []
        return [Claim.from_dict(item) for item in raw if isinstance(item, dict)]

    def _save(self, claims: list[Claim]) -> None:
        self._store.set("claims", cast(Value, [claim.to_dict() for claim in claims]))

    def add(
        self, text: str, *, source: str, session: str, confidence: float = 1.0
    ) -> Claim:
        claim = Claim(
            id=new_id(self._clock.now_ms()),
            text=text,
            source=source,
            session=session,
            created=self._clock.now_ms(),
            confidence=confidence,
        )
        self._save([*self._claims(), claim])
        return claim

    def query(self, text: str | None = None) -> list[Claim]:
        """Live claims only; `text` narrows by substring when given."""
        live = [claim for claim in self._claims() if claim.state == "live"]
        if text is None:
            return live
        needle = text.lower()
        return [claim for claim in live if needle in claim.text.lower()]

    def get(self, claim_id: str) -> Claim | None:
        for claim in self._claims():
            if claim.id == claim_id:
                return claim
        return None

    def all_claims(self) -> list[Claim]:
        return self._claims()

    def retract(self, claim_id: str, reason: str) -> Claim:
        """Archive a claim. Idempotent: a second retract changes nothing,
        including the reason, because the first decision is the record."""
        claims = self._claims()
        for index, claim in enumerate(claims):
            if claim.id != claim_id:
                continue
            if claim.state == "archived":
                return claim
            updated = replace(claim, state="archived", reason=reason)
            claims[index] = updated
            self._save(claims)
            return updated
        raise KeyError(f"knowledge: unknown claim {claim_id!r}")

    def supersede(self, claim_id: str, new_id: str) -> Claim:
        claims = self._claims()
        for index, claim in enumerate(claims):
            if claim.id != claim_id:
                continue
            updated = replace(claim, state="superseded", superseded_by=new_id)
            claims[index] = updated
            self._save(claims)
            return updated
        raise KeyError(f"knowledge: unknown claim {claim_id!r}")
