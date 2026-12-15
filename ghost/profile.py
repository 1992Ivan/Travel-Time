from __future__ import annotations

from bisect import bisect_right

from .geo import Path
from .models import RouteResult

SPEED_WEIGHT = {"NORMAL": 1.0, "SLOW": 2.0, "TRAFFIC_JAM": 4.0}


class TimeProfile:
    """Monotonic map between distance s (m) and time T (s) along a path."""

    def __init__(self, path: Path, T: list):
        self.path = path
        self.S = path.s
        self.T = T
        self.total_time = T[-1]
        self.length = path.length

    @classmethod
    def build(cls, route: RouteResult) -> "TimeProfile":
        path = Path(route.points)
        n = len(path.s) - 1  # segments
        if n < 1:
            return cls(path, [0.0] * len(path.s))
        seg_len = [path.s[j + 1] - path.s[j] for j in range(n)]
        # speed weights per segment
        w = [1.0] * n
        for (a, b, sp) in route.speed_intervals:
            wt = SPEED_WEIGHT.get(sp, 1.0)
            for j in range(max(0, a), min(n, b)):
                w[j] = wt
        lw = [seg_len[j] * w[j] for j in range(n)]
        times = [0.0] * n
        total = path.length
        k = route.duration_s / route.static_duration_s if route.static_duration_s > 0 else 1.0
        if route.steps and total > 0 and sum(st.distance_m for st in route.steps) > 0:
            scale = total / sum(st.distance_m for st in route.steps)
            bounds, acc = [], 0.0
            for st in route.steps:
                acc += st.distance_m * scale
                bounds.append(acc)
            step_of = []
            for j in range(n):
                mid = path.s[j] + seg_len[j] / 2
                step_of.append(min(bisect_right(bounds, mid), len(route.steps) - 1))
            groups: dict = {}
            for j, si in enumerate(step_of):
                groups.setdefault(si, []).append(j)
            for si, js in groups.items():
                step_time = route.steps[si].static_duration_s * k
                denom = sum(lw[j] for j in js)
                for j in js:
                    times[j] = step_time * (lw[j] / denom) if denom > 0 else 0.0
        else:
            denom = sum(lw)
            for j in range(n):
                times[j] = route.duration_s * lw[j] / denom if denom > 0 else 0.0
        tot = sum(times)
        if tot <= 0:
            denom = sum(lw) or 1.0
            times = [route.duration_s * lw[j] / denom for j in range(n)]
            tot = sum(times)
        if tot > 0:
            f = route.duration_s / tot
            times = [t * f for t in times]
        T = [0.0]
        for t in times:
            T.append(T[-1] + t)
        return cls(path, T)

    def _interp(self, xs, ys, x):
        if x <= xs[0]:
            return ys[0]
        if x >= xs[-1]:
            return ys[-1]
        i = bisect_right(xs, x) - 1
        i = max(0, min(i, len(xs) - 2))
        dx = xs[i + 1] - xs[i]
        if dx <= 0:
            return ys[i + 1]
        return ys[i] + (ys[i + 1] - ys[i]) * (x - xs[i]) / dx

    def time_at(self, s: float) -> float:
        return self._interp(self.S, self.T, s)

    def s_at(self, t: float) -> float:
        return self._interp(self.T, self.S, t)

    def position_at_time(self, t: float):
        s = self.s_at(t)
        lat, lng = self.path.point_at(s)
        return lat, lng, s

    def remaining_time_from_time(self, t: float) -> float:
        return max(0.0, self.total_time - t)

    def tail(self, t: float) -> "TimeProfile":
        s = self.s_at(t)
        start = self.path.point_at(s)
        pts = [start] + [self.path.latlng[i] for i in range(len(self.S)) if self.S[i] > s]
        if len(pts) < 2:
            pts = [start, self.path.latlng[-1]]
        new_path = Path(pts)
        T = [0.0]
        t_s = self.time_at(s)
        # rebuild T for new path vertices
        full_pts_s = [s] + [self.S[i] for i in range(len(self.S)) if self.S[i] > s]
        if len(full_pts_s) < 2:
            full_pts_s = [s, self.length]
        T = [self.time_at(x) - t_s for x in full_pts_s]
        # path may have dropped duplicate points; resample if lengths differ
        if len(T) != len(new_path.s):
            T = [0.0] + [self.total_time - t_s] * (len(new_path.s) - 1)
        return TimeProfile(new_path, T)

    def path_ahead(self, t_end: float, max_points: int = 200) -> list:
        t_end = max(0.0, min(t_end, self.total_time))
        s_end = self.s_at(t_end)
        ts = [0.0]
        pts = [self.path.point_at(0.0)]
        for i, si in enumerate(self.S):
            if 0 < si < s_end:
                tt = self.T[i]
                if tt > ts[-1]:
                    ts.append(tt)
                    pts.append(self.path.latlng[i])
        if t_end > ts[-1] or len(ts) == 1:
            ts.append(t_end)
            pts.append(self.path.point_at(s_end))
        if len(ts) > max_points:
            step = (len(ts) - 1) / (max_points - 1)
            idx = sorted({round(i * step) for i in range(max_points)})
            ts = [ts[i] for i in idx]
            pts = [pts[i] for i in idx]
        return [[p[0], p[1], t] for p, t in zip(pts, ts)]
