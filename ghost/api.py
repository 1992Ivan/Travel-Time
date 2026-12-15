from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .clock import FastClock, RealClock
from .config import AppConfig, load_config
from .events import EventBus
from .fleet import Fleet, LaunchRejected
from .models import VehicleSpec
from .providers.google_routes import GoogleRoutesProvider
from .providers.mock import MockProvider
from .scheduler import GhostScheduler
from .storage import Storage

WEB = Path(__file__).resolve().parent.parent / "web"


class VehicleIn(BaseModel):
    route: str
    label: str = ""
    dt_s: int | None = None
    routing_preference: str | None = None
    start_delay_s: float = 0


class LaunchIn(BaseModel):
    vehicles: list[VehicleIn]
    period: str = "Manual"


def build_runtime(cfg: AppConfig, mock: bool, speed: float):
    clock = FastClock(speed) if speed != 1 else RealClock()
    if mock:
        provider = MockProvider(clock)
    else:
        if not cfg.api_key:
            raise RuntimeError("GOOGLE_MAPS_API_KEY missing: create .env (see .env.example) or run with --mock")
        provider = GoogleRoutesProvider(cfg.api_key, cfg.settings.language_code)
    storage = Storage(cfg.settings.data_dir)
    bus = EventBus()
    fleet = Fleet(cfg.settings, cfg.routes, provider, clock, storage, bus)
    return fleet


def create_app(config_path: str = "config/fleet.yaml", mock: bool = False, speed: float = 1.0,
               fleet: Fleet | None = None, cfg: AppConfig | None = None, with_scheduler: bool = True) -> FastAPI:
    cfg = cfg or load_config(config_path)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        f = fleet or build_runtime(cfg, mock, speed)
        app.state.fleet = f
        f.storage.recover_interrupted()
        sched = GhostScheduler(f, cfg.schedules)
        if with_scheduler:
            sched.start()
        app.state.sched = sched
        yield
        sched.stop()
        await f.shutdown()
        await f.provider.aclose()

    app = FastAPI(title="Ghost Vehicle", lifespan=lifespan)

    def F() -> Fleet:
        return app.state.fleet

    @app.get("/api/config")
    def get_config():
        return {"maps_api_key": cfg.api_key, "dt_seconds": cfg.settings.dt_seconds,
                "mock": mock or isinstance(F().provider, MockProvider), "speed": F().clock.speed}

    @app.get("/api/routes")
    def routes():
        return [asdict(r) for r in cfg.routes.values()]

    @app.get("/api/schedules")
    def schedules():
        return app.state.sched.jobs_info()

    @app.get("/api/runs/active")
    async def active():
        return F().active_snapshot()

    @app.get("/api/runs")
    def list_runs(date: str | None = None):
        return F().storage.list_runs(date)

    @app.get("/api/runs/{run_id}")
    def get_run(run_id: str):
        r = F().storage.load_run(run_id)
        if not r:
            raise HTTPException(404, "run not found")
        return r

    @app.post("/api/runs")
    async def launch(body: LaunchIn):
        now = F().clock.now()
        batch_id = f"{now:%Y%m%d-%H%M%S}-manual"
        specs = [VehicleSpec(route_id=v.route, label=v.label, dt_s=v.dt_s,
                             routing_preference=v.routing_preference, start_delay_s=v.start_delay_s)
                 for v in body.vehicles]
        try:
            ids = F().launch(specs, batch_id, body.period)
        except LaunchRejected as e:
            raise HTTPException(409, str(e))
        return {"run_ids": ids, "batch_id": batch_id}

    @app.delete("/api/runs/{run_id}")
    async def cancel(run_id: str):
        if not F().cancel(run_id):
            raise HTTPException(404, "run not active")
        return {"cancelled": run_id}

    @app.get("/api/stream")
    async def stream():
        bus = F().bus
        q = bus.subscribe()

        async def gen():
            try:
                yield ": connected\n\n"
                while True:
                    try:
                        etype, data = await asyncio.wait_for(q.get(), timeout=15)
                        yield bus.format_sse(etype, data)
                    except asyncio.TimeoutError:
                        yield ": ping\n\n"
            finally:
                bus.unsubscribe(q)

        return StreamingResponse(gen(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @app.get("/")
    def index():
        return FileResponse(WEB / "index.html")

    app.mount("/static", StaticFiles(directory=WEB), name="static")
    return app


