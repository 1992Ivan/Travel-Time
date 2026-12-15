from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

LatLng = tuple  # (lat, lng)

_COORD_RE = re.compile(r"^\s*-?\d+(\.\d+)?\s*,\s*-?\d+(\.\d+)?\s*$")


@dataclass
class Waypoint:
    lat: Optional[float] = None
    lng: Optional[float] = None
    address: Optional[str] = None
    heading: Optional[int] = None

    @classmethod
    def parse(cls, text: str) -> "Waypoint":
        if _COORD_RE.match(text):
            a, b = text.split(",")
            return cls(lat=float(a), lng=float(b))
        return cls(address=text.strip())


@dataclass
class Step:
    distance_m: float
    static_duration_s: float


@dataclass
class RouteResult:
    duration_s: float
    static_duration_s: float
    distance_m: float
    points: list
    steps: list = field(default_factory=list)
    # (start_idx, end_idx, speed) speed in NORMAL/SLOW/TRAFFIC_JAM
    speed_intervals: list = field(default_factory=list)
    encoded_polyline: str = ""


@dataclass
class Settings:
    dt_seconds: int = 120
    routing_preference: str = "TRAFFIC_AWARE"
    max_concurrent_vehicles: int = 10
    max_inflight_requests: int = 4
    monthly_call_budget: int = 4500
    est_trip_minutes: int = 60
    data_dir: str = "data"
    language_code: str = "zh-CN"


@dataclass
class RouteDef:
    id: str
    name: str
    origin: str
    destination: str


@dataclass
class VehicleSpec:
    route_id: str
    label: str = ""
    dt_s: Optional[int] = None
    routing_preference: Optional[str] = None
    start_delay_s: float = 0


@dataclass
class ScheduleDef:
    id: str
    cron: str
    period: str
    vehicles: list
    enabled: bool = True
