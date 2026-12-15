from __future__ import annotations

import asyncio
import math
import time
import uuid

from .engine import GhostVehicle
from .events import EventBus
from .models import Settings, VehicleSpec, Waypoint
from .providers.base import ProviderError


class LaunchRejected(Exception):
    pass


class Fleet:
    def __init__(self, settings: Settings, routes: dict, provider, clock, storage, bus: EventBus | None = None):
        self.settings = settings
        self.routes = routes
        self.provider = provider
        self.clock = clock
        self.storage = storage
        self.bus = bus or EventBus()
        self.sem = asyncio.Semaphore(settings.max_inflight_requests)
        self.active: dict = {}  # run_id -> (vehicle, task)
        self.shutting_down = False
        self.tasks: set = set()

    async def call_provider(self, vehicle: GhostVehicle, origin: Waypoint, dest: Waypoint, pref: str):
        async with self.sem:
            t = time.monotonic()
            vehicle.meta["api_calls"] += 1
            self.storage.add_usage(1)
            route = await self.provider.compute(origin, dest, pref)
            return route, (time.monotonic() - t) * 1000

    def _estimate_calls(self, spec: VehicleSpec) -> int:
        dt = spec.dt_s or self.settings.dt_seconds
        return math.ceil(self.settings.est_trip_minutes * 60 / dt) + 1

    def launch(self, specs: list, batch_id: str, period: str) -> list:
        if not specs:
            raise LaunchRejected("no vehicles specified")
        for sp in specs:
            if sp.route_id not in self.routes:
                raise LaunchRejected(f"unknown route: {sp.route_id}")
        if len(self.active) + len(specs) > self.settings.max_concurrent_vehicles:
            raise LaunchRejected(
                f"concurrency cap: {len(self.active)} active + {len(specs)} > {self.settings.max_concurrent_vehicles}")
        est = sum(self._estimate_calls(sp) for sp in specs)
        used = self.storage.month_calls()
        if used + est > self.settings.monthly_call_budget:
            raise LaunchRejected(f"monthly API budget: used {used} + est {est} > {self.settings.monthly_call_budget}")
        run_ids = []
        for i, sp in enumerate(specs, 1):
            run_id = f"{batch_id}-{sp.route_id}-v{i}-{uuid.uuid4().hex[:4]}"
            route = self.routes[sp.route_id]
            now = self.clock.now()
            meta = {
                "run_id": run_id, "batch_id": batch_id, "date": f"{now:%Y-%m-%d}", "route_id": sp.route_id,
                "route_name": route.name, "label": sp.label, "departure_period": period,
                "spec": {"dt_s": sp.dt_s or self.settings.dt_seconds,
                         "routing_preference": sp.routing_preference or self.settings.routing_preference,
                         "start_delay_s": sp.start_delay_s},
                "status": "pending", "created_at": now.isoformat(), "started_at": None, "ended_at": None,
                "initial_eta_s": None, "actual_duration_s": None, "error_s": None, "reroute_count": 0,
                "api_calls": 0, "api_failures": 0, "error_message": None,
            }
            self.storage.write_meta(meta)
            v = GhostVehicle(self, meta, sp, route)
            task = asyncio.create_task(v.run(), name=run_id)
            self.active[run_id] = (v, task)
            self.tasks.add(task)
            task.add_done_callback(lambda t, rid=run_id: self._done(rid, t))
            run_ids.append(run_id)
        return run_ids

    def _done(self, run_id: str, task):
        self.active.pop(run_id, None)
        self.tasks.discard(task)

    def cancel(self, run_id: str) -> bool:
        item = self.active.get(run_id)
        if not item:
            return False
        item[1].cancel()
        return True

    def active_snapshot(self) -> list:
        out = []
        for rid, (v, _t) in self.active.items():
            out.append({"meta": v.meta, "route_points": v.route_points, "traveled": v.traveled_points,
                        "ticks": v.ticks, "path_ahead": v.last_path_ahead, "last_tick_at": v.last_tick_at,
                        "server_time": self.clock.now().isoformat()})
        return out

    async def wait_all(self):
        while self.tasks:
            await asyncio.gather(*list(self.tasks), return_exceptions=True)

    async def shutdown(self):
        self.shutting_down = True
        for t in list(self.tasks):
            t.cancel()
        await asyncio.gather(*list(self.tasks), return_exceptions=True)
