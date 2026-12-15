from __future__ import annotations

import asyncio
import math

from .. import geo
from ..geo import Path
from ..models import RouteResult, Step, Waypoint
from .base import ProviderError


class MockProvider:
    """Deterministic synthetic provider. Routes are matched by origin/destination coordinates."""

    def __init__(self, clock, routes: dict | None = None, latency_s: float = 0.02):
        self.clock = clock
        self.latency_s = latency_s
        self._bases: dict = {}  # (dest lat,lng) -> Path
        self._routes = routes or {}
        self._fail_next = 0
        self._fail_routes: set = set()
        self._reroute_fraction: float | None = None
        self.calls = 0
        self.inflight = 0
        self.max_concurrent = 0

    # test hooks
    def fail_next(self, n: int = 1):
        self._fail_next = n

    def fail_route(self, dest_lat_lng):
        self._fail_routes.add(tuple(dest_lat_lng))

    def reroute_once_at_fraction(self, f: float):
        self._reroute_fraction = f

    def _base(self, o: Waypoint, d: Waypoint) -> Path:
        if o.lat is None or d.lat is None:
            raise ProviderError("mock provider needs lat,lng routes", retryable=False)
        key = (d.lat, d.lng)
        if key not in self._bases:
            # base path from first-seen origin
            self._bases[key] = self._make_path((o.lat, o.lng), (d.lat, d.lng))
        return self._bases[key]

    @staticmethod
    def _make_path(a, b) -> Path:
        proj = geo.LocalProjector(*a)
        bx, by = proj.fwd(*b)
        dist = math.hypot(bx, by)
        n = max(2, int(dist / 100))
        ux, uy = bx / dist, by / dist
        pts = []
        for i in range(n + 1):
            f = i / n
            off = 0.04 * dist * math.sin(math.pi * f * 3) * 0.1
            pts.append(proj.inv(bx * f - uy * off, by * f + ux * off))
        pts[0], pts[-1] = tuple(a), tuple(b)
        return Path(pts)
    async def aclose(self):
        pass

    async def compute(self, origin: Waypoint, destination: Waypoint, routing_preference: str) -> RouteResult:
        self.calls += 1
        self.inflight += 1
        self.max_concurrent = max(self.max_concurrent, self.inflight)
        try:
            await asyncio.sleep(self.latency_s)
            if self._fail_next > 0:
                self._fail_next -= 1
                raise ProviderError("mock transient failure", retryable=True)
            if destination.lat is not None and (destination.lat, destination.lng) in self._fail_routes:
                raise ProviderError("mock route failure", retryable=False)
            base = self._base(origin, destination)
            # project origin onto base path
            from shapely.geometry import LineString, Point
            xy = base.proj.fwd(origin.lat, origin.lng)
            ls = LineString(base.xy)
            s0 = ls.project(Point(*xy))
            remaining = base.length - s0
            pts = base.slice(s0, base.length)
            if self._reroute_fraction is not None and s0 / base.length >= self._reroute_fraction:
                self._reroute_fraction = None
                # detour: push middle points ~200 m perpendicular
                detour = []
                p2 = Path(pts)
                for i, (x, y) in enumerate(p2.xy):
                    f = i / max(1, len(p2.xy) - 1)
                    bump = 250 * math.sin(math.pi * f)
                    detour.append(p2.proj.inv(x, y + bump))
                pts = detour
            path = Path(pts)
            total_len = max(path.length, 1.0)
            static = total_len / (40 / 3.6)
            minute = self.clock.now().hour * 60 + self.clock.now().minute
            ratio = 1.3 + 0.3 * math.sin(2 * math.pi * minute / 30)
            nsteps = max(1, int(total_len // 1000))
            steps = [Step(total_len / nsteps, static / nsteps) for _ in range(nsteps)]
            mid = len(path.latlng) // 2
            intervals = [(0, len(path.latlng) - 1, "NORMAL")]
            if len(path.latlng) > 10:
                intervals += [(mid - len(path.latlng) // 10, mid + len(path.latlng) // 10, "TRAFFIC_JAM")]
            return RouteResult(duration_s=static * ratio, static_duration_s=static, distance_m=total_len,
                               points=path.latlng, steps=steps, speed_intervals=intervals,
                               encoded_polyline=geo.encode(path.latlng))
        finally:
            self.inflight -= 1

