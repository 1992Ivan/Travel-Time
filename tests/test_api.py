import asyncio

import httpx
from fastapi.testclient import TestClient

from ghost.api import create_app
from ghost.config import AppConfig
from ghost.models import RouteDef, Settings

from .test_engine import ROUTES, make


def app_for(tmp_path, **kw):
    fleet, _ = make(tmp_path, speed=300, **kw)
    cfg = AppConfig(settings=fleet.settings, routes=ROUTES, schedules=[], api_key="")
    return create_app(fleet=fleet, cfg=cfg, mock=True, with_scheduler=False)


def test_launch_active_cancel_cap(tmp_path):
    app = app_for(tmp_path, max_concurrent_vehicles=3)
    with TestClient(app) as c:
        r = c.post("/api/runs", json={"vehicles": [{"route": "r1"}, {"route": "r2"}], "period": "T"})
        assert r.status_code == 200
        ids = r.json()["run_ids"]
        assert len(ids) == 2
        import time
        time.sleep(0.3)
        act = c.get("/api/runs/active").json()
        assert len(act) == 2
        assert c.post("/api/runs", json={"vehicles": [{"route": "r1"}, {"route": "r1"}]}).status_code == 409
        assert c.delete(f"/api/runs/{ids[0]}").status_code == 200
        time.sleep(0.3)
        assert c.get(f"/api/runs/{ids[0]}").json()["meta"]["status"] == "cancelled"
        assert c.get("/api/config").json()["mock"] is True
        assert c.get("/api/routes").status_code == 200
