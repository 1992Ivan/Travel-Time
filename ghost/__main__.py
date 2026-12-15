from __future__ import annotations

import argparse
import asyncio
import sys

from .config import load_config
from .models import VehicleSpec, Waypoint


def cmd_serve(a):
    import uvicorn
    from .api import create_app
    app = create_app(a.config, mock=a.mock, speed=a.speed)
    uvicorn.run(app, host=a.host, port=a.port, log_level="info")


async def _run(a):
    from .api import build_runtime
    from .reports import COLS, format_table, rows
    cfg = load_config(a.config)
    fleet = build_runtime(cfg, a.mock, a.speed)
    fleet.storage.recover_interrupted()
    specs = [VehicleSpec(route_id=a.route, label=a.label or f"v{i + 1}", start_delay_s=i * a.stagger * 60)
             for i in range(a.vehicles)]
    now = fleet.clock.now()
    ids = fleet.launch(specs, f"{now:%Y%m%d-%H%M%S}-cli", "Manual")
    await fleet.wait_all()
    await fleet.provider.aclose()
    mine = [r for r in rows(fleet.storage, f"{now:%Y-%m-%d}") if r["run_id"] in ids]
    print(format_table(mine))


def cmd_run(a):
    asyncio.run(_run(a))


async def _probe(a):
    from .api import build_runtime
    cfg = load_config(a.config)
    fleet = build_runtime(cfg, False, 1)
    r = cfg.routes[a.route]
    try:
        res = await fleet.provider.compute(Waypoint.parse(r.origin), Waypoint.parse(r.destination),
                                           cfg.settings.routing_preference)
    finally:
        await fleet.provider.aclose()
    print(f"duration_s={res.duration_s} static_s={res.static_duration_s} distance_m={res.distance_m} "
          f"points={len(res.points)} steps={len(res.steps)} speed_intervals={len(res.speed_intervals)}")


def cmd_probe(a):
    asyncio.run(_probe(a))


def cmd_report(a):
    from .reports import format_table, write_report
    from .storage import Storage
    cfg = load_config(a.config)
    path, rs = write_report(Storage(cfg.settings.data_dir), a.date, a.route)
    print(format_table(rs))
    print(f"\nwritten: {path}")


def main(argv=None):
    p = argparse.ArgumentParser(prog="ghost")
    p.add_argument("--config", default="config/fleet.yaml")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8000)
    s.add_argument("--mock", action="store_true")
    s.add_argument("--speed", type=float, default=1.0)
    s.set_defaults(fn=cmd_serve)
    r = sub.add_parser("run")
    r.add_argument("--route", required=True)
    r.add_argument("--vehicles", type=int, default=1)
    r.add_argument("--stagger", type=float, default=0, help="minutes between vehicle departures")
    r.add_argument("--label", default="")
    r.add_argument("--mock", action="store_true")
    r.add_argument("--speed", type=float, default=1.0)
    r.set_defaults(fn=cmd_run)
    pr = sub.add_parser("probe")
    pr.add_argument("--route", required=True)
    pr.set_defaults(fn=cmd_probe)
    rp = sub.add_parser("report")
    rp.add_argument("--date")
    rp.add_argument("--route")
    rp.set_defaults(fn=cmd_report)
    a = p.parse_args(argv)
    a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
