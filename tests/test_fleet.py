import asyncio
from datetime import datetime

from ghost.models import VehicleSpec
from ghost.storage import Storage

from .test_engine import load, make
import pytest


async def test_concurrent_overlapping(tmp_path):
    fleet, provider = make(tmp_path, speed=3000, max_inflight_requests=2)
    specs = [VehicleSpec("r1", label=f"a{i}", start_delay_s=i * 600) for i in range(3)] + \
            [VehicleSpec("r2", label="b0"), VehicleSpec("r2", label="b1", start_delay_s=300)]
    ids = fleet.launch(specs, "b-conc", "Test")
    assert len(fleet.active) == 5
    await fleet.wait_all()
    runs = [load(fleet, i) for i in ids]
    assert all(r["meta"]["status"] == "completed" for r in runs)
    wins = sorted((datetime.fromisoformat(r["meta"]["started_at"]), datetime.fromisoformat(r["meta"]["ended_at"]),
                   r["meta"]["label"]) for r in runs)
    overlaps = sum(1 for i in range(len(wins)) for j in range(i + 1, len(wins)) if wins[j][0] < wins[i][1])
    assert overlaps >= 3
    assert provider.max_concurrent <= 2
    assert not fleet.active


async def test_cancel_one(tmp_path):
    fleet, _ = make(tmp_path, speed=500)
    ids = fleet.launch([VehicleSpec("r1"), VehicleSpec("r2")], "b-c", "Test")
    await asyncio.sleep(0.1)
    assert fleet.cancel(ids[0])
    await fleet.wait_all()
    assert load(fleet, ids[0])["meta"]["status"] == "cancelled"
    assert load(fleet, ids[1])["meta"]["status"] == "completed"


async def test_fail_route_isolated(tmp_path):
    fleet, provider = make(tmp_path)
    provider.fail_route((1.3500, 103.8450))
    ids = fleet.launch([VehicleSpec("r1"), VehicleSpec("r2")], "b-f", "Test")
    await fleet.wait_all()
    assert load(fleet, ids[0])["meta"]["status"] == "completed"
    assert load(fleet, ids[1])["meta"]["status"] == "failed"


async def test_cap_and_budget(tmp_path):
    fleet, _ = make(tmp_path, max_concurrent_vehicles=2)
    ids = fleet.launch([VehicleSpec("r1"), VehicleSpec("r1")], "b-cap", "T")
    with pytest.raises(Exception) as e:
        fleet.launch([VehicleSpec("r1")], "b-cap2", "T")
    assert "concurrency" in str(e.value)
    await fleet.shutdown()
    fleet2, _ = make(tmp_path / "x", monthly_call_budget=10)
    with pytest.raises(Exception) as e:
        fleet2.launch([VehicleSpec("r1")], "b", "T")
    assert "budget" in str(e.value)
    with pytest.raises(Exception):
        fleet2.launch([VehicleSpec("nope")], "b", "T")
