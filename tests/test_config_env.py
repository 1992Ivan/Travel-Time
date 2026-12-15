from ghost.config import load_config


def test_env_route_override(monkeypatch):
    monkeypatch.setenv("GOOGLE_MAPS_API_KEY", "AIzaTestKey\n")
    monkeypatch.setenv("ROUTE_ORIGIN", ' "1.1000,100.1000"\n ')
    monkeypatch.setenv("ROUTE_DESTINATION", " '2.2000,100.2000' ")
    monkeypatch.setenv("GOOGLE_SHEET_ID", "abc123\n")
    cfg = load_config("config/fleet.yaml")
    assert cfg.api_key == "AIzaTestKey"
    assert cfg.routes["route_a"].origin == "1.1000,100.1000"
    assert cfg.routes["route_a"].destination == "2.2000,100.2000"
    assert cfg.routes["route_b"].origin == "2.2000,100.2000"
    assert cfg.routes["route_b"].destination == "1.1000,100.1000"
    assert cfg.sheet_id == "abc123"
