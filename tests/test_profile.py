from ghost.models import RouteResult, Step
from ghost.profile import TimeProfile


def line(n=101, dlng=0.0001):
    return [(0.0, i * dlng) for i in range(n)]


def route(**kw):
    pts = line()
    base = dict(duration_s=1000.0, static_duration_s=800.0, distance_m=1112.0, points=pts,
                steps=[Step(556, 400), Step(556, 400)], speed_intervals=[])
    base.update(kw)
    return RouteResult(**base)


def test_uniform():
    p = TimeProfile.build(route())
    assert abs(p.total_time - 1000) < 1e-6
    assert abs(p.time_at(p.length / 2) - 500) < 5
    s = p.length * 0.3
    assert abs(p.s_at(p.time_at(s)) - s) < 1e-3


def test_jam_slower():
    r = route(steps=[], speed_intervals=[(40, 60, "TRAFFIC_JAM")])
    p = TimeProfile.build(r)
    assert abs(p.total_time - 1000) < 1e-6
    t_jam = p.time_at(p.path.s[60]) - p.time_at(p.path.s[40])
    t_norm = p.time_at(p.path.s[20]) - p.time_at(p.path.s[0])
    assert t_jam > 3 * t_norm


def test_tail():
    p = TimeProfile.build(route())
    t = p.tail(300)
    assert abs(t.total_time - 700) < 2
    assert t.length < p.length


def test_path_ahead():
    p = TimeProfile.build(route())
    a = p.path_ahead(120)
    ts = [x[2] for x in a]
    assert ts == sorted(ts) and ts[0] == 0 and ts[-1] <= 120 + 1e-6
    assert len(p.path_ahead(1000)) <= 200
