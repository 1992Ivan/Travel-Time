import math

from ghost import geo
from ghost.geo import Path, haversine, overlap_ratio


def test_decode_sample():
    pts = geo.decode("_p~iF~ps|U_ulLnnqC_mqNvxq`@")
    assert pts[0] == (38.5, -120.2)
    assert pts[1] == (40.7, -120.95)
    assert pts[2] == (43.252, -126.453)


def test_length_vs_haversine():
    pts = [(1.30, 103.80), (1.32, 103.85), (1.35, 103.90)]
    p = Path(pts)
    h = haversine(pts[0], pts[1]) + haversine(pts[1], pts[2])
    assert abs(p.length - h) / h < 0.005


def test_point_bearing_slice():
    p = Path([(0.0, 0.0), (0.0, 0.01)])
    mid = p.point_at(p.length / 2)
    assert abs(mid[1] - 0.005) < 1e-6
    assert abs(p.bearing_at(10) - 90) < 0.1
    sl = p.slice(100, 500)
    assert abs(sl[0][1] - p.point_at(100)[1]) < 1e-9
    assert abs(sl[-1][1] - p.point_at(500)[1]) < 1e-9


def test_overlap():
    a = [(0.0, 0.0), (0.0, 0.02)]
    assert overlap_ratio(a, a) > 0.99
    b = [(0.0045, 0.0), (0.0045, 0.02)]  # ~500 m north
    assert overlap_ratio(b, a) == 0.0
