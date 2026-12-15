from __future__ import annotations

import asyncio
import time
from datetime import datetime, timedelta


class RealClock:
    speed = 1.0

    def now(self) -> datetime:
        return datetime.now().astimezone()

    async def sleep_until(self, dt: datetime) -> None:
        delta = (dt - self.now()).total_seconds()
        if delta > 0:
            await asyncio.sleep(delta)


class FastClock:
    """Virtual time = start + real_elapsed * speed."""

    def __init__(self, speed: float = 60.0, start: datetime | None = None):
        self.speed = float(speed)
        self._start = start or datetime.now().astimezone()
        self._mono0 = time.monotonic()

    def now(self) -> datetime:
        return self._start + timedelta(seconds=(time.monotonic() - self._mono0) * self.speed)

    async def sleep_until(self, dt: datetime) -> None:
        delta = (dt - self.now()).total_seconds()
        if delta > 0:
            await asyncio.sleep(delta / self.speed)
