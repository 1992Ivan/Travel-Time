from __future__ import annotations

from typing import Protocol

from ..models import RouteResult, Waypoint


class ProviderError(Exception):
    def __init__(self, message: str, retryable: bool = False):
        super().__init__(message)
        self.retryable = retryable


class RoutingProvider(Protocol):
    async def compute(self, origin: Waypoint, destination: Waypoint, routing_preference: str) -> RouteResult: ...

    async def aclose(self) -> None: ...
