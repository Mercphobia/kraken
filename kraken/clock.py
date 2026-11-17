"""One source of time (docs/05-engine.md, P2).

Every record timestamp goes through a Clock so a test can pin it, and so
derived values are computed once instead of once per consumer.
"""

from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Protocol


class Clock(Protocol):
    """Two implementations below; the second is FixedClock, used by every test."""

    def now_ms(self) -> int: ...

    def now(self) -> str: ...


class SystemClock:
    def now_ms(self) -> int:
        return int(time.time() * 1000)

    def now(self) -> str:
        return _iso(self.now_ms())


class FixedClock:
    def __init__(self, millis: int) -> None:
        self._millis = millis

    def now_ms(self) -> int:
        return self._millis

    def now(self) -> str:
        return _iso(self._millis)


def _iso(millis: int) -> str:
    moment = datetime.fromtimestamp(millis / 1000, tz=timezone.utc)
    return moment.strftime("%Y-%m-%dT%H:%M:%S.") + f"{millis % 1000:03d}Z"
