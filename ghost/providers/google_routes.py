from __future__ import annotations

import asyncio
from typing import Optional

import httpx

from .. import geo
from ..models import RouteResult, Step, Waypoint
from .base import ProviderError

URL = "https://routes.googleapis.com/directions/v2:computeRoutes"
FIELD_MASK = (
    "routes.duration,routes.staticDuration,routes.distanceMeters,"
    "routes.polyline.encodedPolyline,routes.legs.steps.distanceMeters,"
    "routes.legs.steps.staticDuration,routes.travelAdvisory.speedReadingIntervals"
)


def _secs(v) -> float:
    if v is None:
        return 0.0
    return float(str(v).rstrip("s") or 0)


def _wp(w: Waypoint) -> dict:
    if w.lat is not None and w.lng is not None:
        loc = {"latLng": {"latitude": w.lat, "longitude": w.lng}}
        if w.heading is not None:
            loc["heading"] = int(w.heading)
        return {"location": loc}
    return {"address": w.address}


def parse_response(data: dict) -> RouteResult:
    routes = data.get("routes") or []
    if not routes:
        raise ProviderError("no routes returned", retryable=False)
    r = routes[0]
    enc = (r.get("polyline") or {}).get("encodedPolyline", "")
    pts = geo.decode(enc)
    if len(pts) < 2:
        raise ProviderError("route has no polyline", retryable=False)
    steps = []
    for leg in r.get("legs") or []:
        for st in leg.get("steps") or []:
            steps.append(Step(float(st.get("distanceMeters", 0) or 0), _secs(st.get("staticDuration"))))
    intervals = []
    for it in (r.get("travelAdvisory") or {}).get("speedReadingIntervals") or []:
        intervals.append((int(it.get("startPolylinePointIndex", 0) or 0),
                          int(it.get("endPolylinePointIndex", 0) or 0),
                          it.get("speed", "NORMAL")))
    return RouteResult(
        duration_s=_secs(r.get("duration")),
        static_duration_s=_secs(r.get("staticDuration")),
        distance_m=float(r.get("distanceMeters", 0) or 0),
        points=pts, steps=steps, speed_intervals=intervals, encoded_polyline=enc,
    )


class GoogleRoutesProvider:
    def __init__(self, api_key: str, language_code: str = "zh-CN",
                 transport: Optional[httpx.AsyncBaseTransport] = None, backoffs=(2.0, 5.0)):
        self.api_key = api_key
        self.language_code = language_code
        self.backoffs = backoffs
        self.client = httpx.AsyncClient(timeout=15, transport=transport)

    async def aclose(self):
        await self.client.aclose()

    async def compute(self, origin: Waypoint, destination: Waypoint, routing_preference: str) -> RouteResult:
        body = {
            "origin": _wp(origin), "destination": _wp(destination),
            "travelMode": "DRIVE", "routingPreference": routing_preference,
            "extraComputations": ["TRAFFIC_ON_POLYLINE"],
            "polylineQuality": "HIGH_QUALITY", "units": "METRIC",
            "languageCode": self.language_code,
        }
        headers = {"X-Goog-Api-Key": self.api_key, "X-Goog-FieldMask": FIELD_MASK,
                   "Content-Type": "application/json"}
        attempt = 0
        while True:
            try:
                resp = await self.client.post(URL, json=body, headers=headers)
            except (httpx.TimeoutException, httpx.TransportError) as e:
                err = ProviderError(f"network error: {e!r}", retryable=True)
            else:
                if resp.status_code == 200:
                    return parse_response(resp.json())
                retry = resp.status_code == 429 or resp.status_code >= 500
                err = ProviderError(f"HTTP {resp.status_code}: {resp.text[:500]}", retryable=retry)
            if not err.retryable or attempt >= len(self.backoffs):
                raise err
            await asyncio.sleep(self.backoffs[attempt])
            attempt += 1
