from __future__ import annotations

import asyncio
import json
from typing import AsyncIterator


class EventBus:
    def __init__(self):
        self._subs: set = set()

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=1000)
        self._subs.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue):
        self._subs.discard(q)

    def publish(self, etype: str, data: dict):
        for q in list(self._subs):
            try:
                q.put_nowait((etype, data))
            except asyncio.QueueFull:
                self._subs.discard(q)

    @staticmethod
    def format_sse(etype: str, data: dict) -> str:
        return f"event: {etype}\ndata: {json.dumps(data, ensure_ascii=False, default=str)}\n\n"
