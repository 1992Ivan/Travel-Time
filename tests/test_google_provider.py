import json

import httpx
import pytest

from ghost.geo import encode
from ghost.models import Waypoint
from ghost.providers.base import ProviderError
from ghost.providers.google_routes import FIELD_MASK, GoogleRoutesProvider

ENC = encode([(1.30, 103.80), (1.31, 103.81), (1.32, 103.83)])
OK = {"routes": [{"duration": "1234s", "staticDuration": "1000s", "distanceMeters": 5000,
                  "polyline": {"encodedPolyline": ENC},
                  "legs": [{"steps": [{"distanceMeters": 5000, "staticDuration": "1000s"}]}],
                  "travelAdvisory": {"speedReadingIntervals": [{"endPolylinePointIndex": 1, "speed": "SLOW"}]}}]}


def make(handler):
    return GoogleRoutesProvider("KEY", transport=httpx.MockTransport(handler), backoffs=(0.0, 0.0))


async def test_request_and_parse():
    seen = {}

    def h(req):
        seen["body"] = json.loads(req.content)
        seen["headers"] = req.headers
        return httpx.Response(200, json=OK)

    p = make(h)
    r = await p.compute(Waypoint(lat=1.3, lng=103.8, heading=90), Waypoint(address="Somewhere"), "TRAFFIC_AWARE")
    assert seen["body"]["origin"]["location"]["heading"] == 90
    assert seen["body"]["destination"] == {"address": "Somewhere"}
    assert "departureTime" not in seen["body"]
    assert seen["headers"]["x-goog-fieldmask"] == FIELD_MASK
    assert r.duration_s == 1234 and r.static_duration_s == 1000 and len(r.points) == 3
    assert r.speed_intervals == [(0, 1, "SLOW")]


async def test_no_heading():
    seen = {}

    def h(req):
        seen["body"] = json.loads(req.content)
        return httpx.Response(200, json=OK)

    await make(h).compute(Waypoint(lat=1.3, lng=103.8), Waypoint(lat=1.4, lng=103.9), "TRAFFIC_AWARE")
    assert "heading" not in seen["body"]["origin"]["location"]


async def test_retry_429():
    n = {"c": 0}

    def h(req):
        n["c"] += 1
        return httpx.Response(429, text="slow") if n["c"] == 1 else httpx.Response(200, json=OK)

    r = await make(h).compute(Waypoint(lat=1, lng=1), Waypoint(lat=2, lng=2), "TRAFFIC_AWARE")
    assert n["c"] == 2 and r.duration_s == 1234


async def test_400_not_retried():
    n = {"c": 0}

    def h(req):
        n["c"] += 1
        return httpx.Response(400, text="bad")

    with pytest.raises(ProviderError) as ei:
        await make(h).compute(Waypoint(lat=1, lng=1), Waypoint(lat=2, lng=2), "TRAFFIC_AWARE")
    assert not ei.value.retryable and n["c"] == 1 and "bad" in str(ei.value)
