from __future__ import annotations

import math
from bisect import bisect_right

import polyline as _pl
from shapely.geometry import LineString, Point

R = 6371008.8


def decode(encoded: str) -> list:
    return [(a, b) for a, b in _pl.decode(encoded)]


def encode(points: list) -> str:
    return _pl.encode(points)


def haversine(a, b) -> float:
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * R * math.asin(math.sqrt(h))


class LocalProjector:
    def __init__(self, lat0: float, lng0: float):
        self.lat0, self.lng0 = lat0, lng0
        self.cos0 = math.cos(math.radians(lat0))

    def fwd(self, lat, lng):
        return (R * math.radians(lng - self.lng0) * self.cos0, R * math.radians(lat - self.lat0))

    def inv(self, x, y):
        return (self.lat0 + math.degrees(y / R), self.lng0 + math.degrees(x / (R * self.cos0)))


class Path:
    def __init__(self, points_latlng: list):
        pts = []
        for p in points_latlng:
            p = (float(p[0]), float(p[1]))
            if not pts or p != pts[-1]:
                pts.append(p)
        if not pts:
            raise ValueError("empty path")
        self.latlng = pts
        self.proj = LocalProjector(*pts[0])
        self.xy = [self.proj.fwd(*p) for p in pts]
        self.s = [0.0]
        for i in range(1, len(self.xy)):
            self.s.append(self.s[-1] + math.dist(self.xy[i - 1], self.xy[i]))
        self.length = self.s[-1]

    def index_at(self, s: float) -> int:
        """Index i of segment [i, i+1] containing s."""
        if len(self.s) < 2:
            return 0
        i = bisect_right(self.s, s) - 1
        return max(0, min(i, len(self.s) - 2))

    def _xy_at(self, s: float):
        s = max(0.0, min(self.length, s))
        if len(self.xy) == 1:
            return self.xy[0]
        i = self.index_at(s)
        seg = self.s[i + 1] - self.s[i]
        f = 0.0 if seg <= 0 else (s - self.s[i]) / seg
        (x0, y0), (x1, y1) = self.xy[i], self.xy[i + 1]
        return (x0 + (x1 - x0) * f, y0 + (y1 - y0) * f)

    def point_at(self, s: float):
        return self.proj.inv(*self._xy_at(s))

    def bearing_at(self, s: float) -> float:
        if len(self.xy) < 2:
            return 0.0
        i = self.index_at(min(s, self.length))
        (x0, y0), (x1, y1) = self.xy[i], self.xy[i + 1]
        return (math.degrees(math.atan2(x1 - x0, y1 - y0)) + 360) % 360

    def slice(self, s0: float, s1: float) -> list:
        s0 = max(0.0, min(self.length, s0))
        s1 = max(s0, min(self.length, s1))
        out = [self.point_at(s0)]
        for i, si in enumerate(self.s):
            if s0 < si < s1:
                out.append(self.latlng[i])
        out.append(self.point_at(s1))
        return out


def overlap_ratio(new_pts: list, ref_pts: list, tol_m: float = 30.0) -> float:
    if len(new_pts) < 2 or len(ref_pts) < 2:
        return 1.0
    proj = LocalProjector(*ref_pts[0])
    ref = [proj.fwd(*p) for p in ref_pts]
    new = [proj.fwd(*p) for p in new_pts]
    ref_ls, new_ls = LineString(ref), LineString(new)
    if ref_ls.length < 50 or new_ls.length < 50:
        return 1.0
    buf = ref_ls.buffer(tol_m)
    n = max(2, int(new_ls.length // 25) + 1)
    inside = sum(1 for k in range(n) if buf.contains(Point(*new_ls.interpolate(k / (n - 1), normalized=True).coords[0])))
    return inside / n
