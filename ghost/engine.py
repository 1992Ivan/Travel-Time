from __future__ import annotations

import asyncio
import logging
from datetime import timedelta

from . import geo
from .models import RouteDef, VehicleSpec, Waypoint
from .profile import TimeProfile
from .providers.base import ProviderError

log = logging.getLogger("ghost.engine")


class GhostVehicle:
    def __init__(self, fleet, meta: dict, spec: VehicleSpec, route: RouteDef):
        self.fleet = fleet
        self.meta = meta
        self.spec = spec
        self.route = route
        s = fleet.settings
        self.dt = float(spec.dt_s or s.dt_seconds)
        self.pref = spec.routing_preference or s.routing_preference
        # live state for snapshots
        self.ticks: list = []
        self.route_points: list = []
        self.traveled_points: list = []
        self.last_path_ahead: list = []
        self.last_tick_at: str | None = None

    @property
    def run_id(self) -> str:
        return self.meta["run_id"]

    def _save(self):
        self.fleet.storage.write_meta(self.meta)

    def _emit_tick(self, row: dict, path_ahead: list, route_points):
        self.fleet.storage.append_tick(self.meta, row)
        ev = {"run_id": self.run_id, "tick": row, "path_ahead": path_ahead,
              "server_time": self.fleet.clock.now().isoformat()}
        if route_points is not None:
            ev["route_points"] = route_points
            self.route_points = route_points
        self.last_path_ahead = path_ahead
        self.last_tick_at = ev["server_time"]
        self.ticks.append(row)
        self.traveled_points.append([row["lat"], row["lng"]])
        self.fleet.bus.publish("tick", ev)

    def _row(self, seq, t0, elapsed, lat, lng, traveled, remaining, eta_rem, dyn, rerouted, heading, api_ok, lat_ms):
        m = self.meta
        return {
            "batch_id": m["batch_id"], "run_id": m["run_id"], "route_id": m["route_id"], "label": m["label"],
            "departure_period": m["departure_period"], "seq": seq,
            "timestamp": (t0 + timedelta(seconds=elapsed)).isoformat(),
            "elapsed_time_s": round(elapsed, 1), "lat": round(lat, 6), "lng": round(lng, 6),
            "current_lat_lng": f"{lat:.6f},{lng:.6f}", "traveled_m": round(traveled, 1),
            "remaining_m": round(remaining, 1), "eta_remaining_s": round(eta_rem, 1),
            "dynamic_total_eta_s": round(dyn, 1), "initial_eta_s": round(m.get("initial_eta_s") or 0, 1),
            "is_rerouted": bool(rerouted), "reroute_count": m["reroute_count"],
            "heading_deg": heading, "api_ok": bool(api_ok), "api_latency_ms": round(lat_ms),
        }

    async def run(self):
        m = self.meta
        clock = self.fleet.clock
        try:
            m["status"] = "running"
            m["started_at"] = clock.now().isoformat()
            self._save()
            self.fleet.bus.publish("run_started", {"meta": m})
            if self.spec.start_delay_s > 0:
                await clock.sleep_until(clock.now() + timedelta(seconds=self.spec.start_delay_s))
            t0 = clock.now()
            m["started_at"] = t0.isoformat()
            origin = Waypoint.parse(self.route.origin)
            dest = Waypoint.parse(self.route.destination)
            route, lat_ms = await self.fleet.call_provider(self, origin, dest, self.pref)
            profile = TimeProfile.build(route)
            m["initial_eta_s"] = route.duration_s
            self._save()
            enc = route.encoded_polyline or geo.encode(route.points)
            self.fleet.storage.append_route(m, {"seq": 0, "encoded_polyline": enc,
                                                "duration_s": route.duration_s, "distance_m": route.distance_m})
            planned = [list(p) for p in profile.path.latlng]
            lat0, lng0 = profile.path.latlng[0]
            traveled_m = 0.0
            self._emit_tick(
                self._row(0, t0, 0.0, lat0, lng0, 0.0, profile.length, profile.total_time, profile.total_time,
                          False, round(profile.path.bearing_at(0)), True, lat_ms),
                profile.path_ahead(min(self.dt, profile.total_time)), planned)
            initial = route.duration_s
            max_elapsed = max(3 * initial, initial + 3600)
            elapsed_prev = 0.0
            seq = 0
            while True:
                seq += 1
                if profile.total_time <= self.dt:
                    elapsed = elapsed_prev + profile.total_time
                    await clock.sleep_until(t0 + timedelta(seconds=elapsed))
                    dlat, dlng = profile.path.latlng[-1]
                    traveled_m += profile.length
                    self._emit_tick(self._row(seq, t0, elapsed, dlat, dlng, traveled_m, 0.0, 0.0, elapsed,
                                              False, 0, True, 0), [[dlat, dlng, 0.0]], None)
                    m["status"] = "completed"
                    m["actual_duration_s"] = elapsed
                    m["error_s"] = initial - elapsed
                    break
                elapsed = elapsed_prev + self.dt
                await clock.sleep_until(t0 + timedelta(seconds=elapsed))
                lat, lng, s = profile.position_at_time(self.dt)
                heading = round(profile.path.bearing_at(s))
                old_remaining = profile.path.slice(s, profile.length)
                traveled_m += s
                rerouted = False
                api_ok = True
                lat_ms = 0
                try:
                    new_route, lat_ms = await self.fleet.call_provider(
                        self, Waypoint(lat=lat, lng=lng, heading=heading), dest, self.pref)
                    if new_route.distance_m < 50:
                        elapsed_prev = elapsed
                        self._emit_tick(self._row(seq, t0, elapsed, dest_lat(new_route), dest_lng(new_route),
                                                  traveled_m, 0.0, 0.0, elapsed, False, heading, True, lat_ms),
                                        [[lat, lng, 0.0]], None)
                        m["status"] = "completed"
                        m["actual_duration_s"] = elapsed
                        m["error_s"] = initial - elapsed
                        break
                    rerouted = geo.overlap_ratio(new_route.points, old_remaining) < 0.9
                    profile = TimeProfile.build(new_route)
                    if rerouted:
                        m["reroute_count"] += 1
                        enc = new_route.encoded_polyline or geo.encode(new_route.points)
                        self.fleet.storage.append_route(m, {"seq": seq, "encoded_polyline": enc,
                                                            "duration_s": new_route.duration_s,
                                                            "distance_m": new_route.distance_m})
                except ProviderError as e:
                    api_ok = False
                    m["api_failures"] += 1
                    m["error_message"] = str(e)[:300]
                    profile = profile.tail(self.dt)
                elapsed_prev = elapsed
                pts = [list(p) for p in profile.path.latlng] if (rerouted or not api_ok) else None
                if not api_ok:
                    pts = None
                self._emit_tick(
                    self._row(seq, t0, elapsed, lat, lng, traveled_m, profile.length, profile.total_time,
                              elapsed + profile.total_time, rerouted, heading, api_ok, lat_ms),
                    profile.path_ahead(min(self.dt, profile.total_time)), pts)
                self._save()
                if elapsed > max_elapsed:
                    m["status"] = "timeout"
                    break
        except asyncio.CancelledError:
            m["status"] = "interrupted" if self.fleet.shutting_down else "cancelled"
            raise
        except Exception as e:  # noqa: BLE001
            m["status"] = "failed"
            m["error_message"] = str(e)[:300]
            log.error("run %s failed: %s", self.run_id, m["error_message"])
        finally:
            m["ended_at"] = clock.now().isoformat()
            self._save()
            self.fleet.bus.publish("run_finished", {"run_id": self.run_id, "meta": m})


def dest_lat(r):
    return r.points[-1][0]


def dest_lng(r):
    return r.points[-1][1]
