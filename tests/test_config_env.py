from datetime import datetime, timedelta, timezone

from ghost.__main__ import _align_target
from ghost.config import load_config


def test_env_route_override(monkeypatch):
    monkeypatch.setenv("GOOGLE_MAPS_API_KEY", "AIzaTestKey\n")
    monkeypatch.setenv("ROUTE_ORIGIN", ' "1.1000,100.1000"\n ')
    monkeypatch.setenv("ROUTE_DESTINATION", " '2.2000,100.2000' ")
    monkeypatch.setenv("ROUTE2_ORIGIN", "3.3000,100.3000")
    monkeypatch.setenv("ROUTE2_DESTINATION", "4.4000,100.4000")
    monkeypatch.setenv("GOOGLE_SHEET_ID", "abc123\n")
    cfg = load_config("config/fleet.yaml")
    assert cfg.api_key == "AIzaTestKey"
    assert cfg.routes["route_a"].origin == "1.1000,100.1000"
    assert cfg.routes["route_a"].destination == "2.2000,100.2000"
    assert cfg.routes["route_b"].origin == "2.2000,100.2000"
    assert cfg.routes["route_b"].destination == "1.1000,100.1000"
    assert cfg.routes["route_c"].origin == "3.3000,100.3000"
    assert cfg.routes["route_c"].destination == "4.4000,100.4000"
    assert cfg.routes["route_d"].origin == "4.4000,100.4000"
    assert cfg.routes["route_d"].destination == "3.3000,100.3000"
    assert cfg.sheet_id == "abc123"


def test_align_target():
    myt = timezone(timedelta(hours=8))
    early = datetime(2026, 12, 16, 6, 47, 0, tzinfo=myt)
    assert _align_target(early, "07:00") == datetime(2026, 12, 16, 7, 0, 0, tzinfo=myt)
    late = datetime(2026, 12, 16, 7, 5, 0, tzinfo=myt)
    assert _align_target(late, "07:00") is None
    assert _align_target(early, None) is None
