import pytest

from ghost.clock import FastClock
from ghost.events import EventBus
from ghost.fleet import Fleet, LaunchRejected
from ghost.models import RouteDef, Settings, VehicleSpec
from ghost.providers.mock import MockProvider
from ghost.storage import Storage

# ~5 km eastward route near the equator
ROUTES = {
    "r1": RouteDef("r1", "R1", "1.3000,103.8000", "1.3000,103.8450"),
    "r2": RouteDef("r2", "R2", "1.3500,103.8000", "1.3500,103.8450"),
}


def make(tmp_path, speed=2000, **kw):
    clock = FastClock(speed)
    provider = MockProvider(clock, latency_s=0.001)
    settings = Settings(data_dir=str(tmp_path), **kw)
    fleet = Fleet(settings, ROUTES, provider, clock, Storage(str(tmp_path)), EventBus())
    return fleet, provider


@pytest.fixture
def env(tmp_path):
    return make(tmp_path)


def load(fleet, run_id):
    return fleet.storage.load_run(run_id)


async def run_one(fleet, spec=None):
    ids = fleet.launch([spec or VehicleSpec("r1")], "b-test", "Test")
    await fleet.wait_all()
    return load(fleet, ids[0])


async def test_completes(env):
    fleet, _ = env
    r = await run_one(fleet)
    meta, ticks = r["meta"], r["ticks"]
    assert meta["status"] == "completed"
    assert [int(t["seq"]) for t in ticks] == list(range(len(ticks)))
    assert float(ticks[-1]["eta_remaining_s"]) == 0
    assert abs(float(ticks[-1]["dynamic_total_eta_s"]) - meta["actual_duration_s"]) < 0.2
    assert len(ticks) >= 3
    assert r["routes"][0]["seq"] == 0


async def test_api_failure_dead_reckoning(env):
    fleet, provider = env
    ids = fleet.launch([VehicleSpec("r1", start_delay_s=0)], "b-test", "Test")
    await __import__("asyncio").sleep(0.02)  # let first call pass
    provider.fail_next(1)
    await fleet.wait_all()
    r = load(fleet, ids[0])
    assert r["meta"]["status"] == "completed"
    assert any(t["api_ok"] == "False" for t in r["ticks"])


async def test_reroute_detected(env):
    fleet, provider = env
    provider.reroute_once_at_fraction(0.3)
    r = await run_one(fleet)
    assert r["meta"]["status"] == "completed"
    # mock returns to base path after the detour, which counts as a second reroute`n    assert r["meta"]["reroute_count"] >= 1
    assert sum(t["is_rerouted"] == "True" for t in r["ticks"]) == r["meta"]["reroute_count"]
    assert len(r["routes"]) == r["meta"]["reroute_count"] + 1

