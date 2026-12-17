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
    if a.max_minutes:
        try:
            await asyncio.wait_for(fleet.wait_all(), timeout=a.max_minutes * 60)
        except asyncio.TimeoutError:
            await fleet.shutdown()
    else:
        await fleet.wait_all()
    await fleet.provider.aclose()
    mine = [r for r in rows(fleet.storage, f"{now:%Y-%m-%d}") if r["run_id"] in ids]
    print(format_table(mine))
    if any(r["status"] == "failed" for r in mine):
        raise SystemExit(1)


def cmd_run(a):
    asyncio.run(_run(a))


def _slot_label(session: str, idx: int, stagger_min: float) -> str:
    base_min = 7 * 60 if session == "morning" else 16 * 60 + 30
    total = int(round(base_min + idx * stagger_min)) % (24 * 60)
    return f"{total // 60:02d}:{total % 60:02d}"


def _align_target(now, start_at: str | None):
    if not start_at:
        return None
    hh, mm = map(int, start_at.split(":"))
    target = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
    wait_s = (target - now).total_seconds()
    return target if 0 < wait_s <= 3600 else None


async def _window(a):
    import logging
    from .api import build_runtime
    from .reports import format_table, rows
    from .sheets import SheetsWriter

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    cfg = load_config(a.config)
    mock = a.mock or a.dry_run
    speed = 600.0 if a.dry_run and a.speed == 1.0 else a.speed
    no_sheets = a.no_sheets or a.dry_run
    vehicles = a.vehicles if a.vehicles is not None else (6 if a.session == "morning" else 8)
    max_minutes = a.max_minutes if a.max_minutes is not None else (240.0 if a.session == "morning" else 300.0)
    primary_id = "route_a" if a.session == "morning" else "route_b"
    secondary_id = "route_c" if a.session == "morning" else "route_d"
    period = "Peak_Morning" if a.session == "morning" else "Peak_Evening"

    def _is_configured(rid: str) -> bool:
        rd = cfg.routes.get(rid)
        return bool(rd and not rd.origin.startswith("SET_IN_ENV") and not rd.origin.startswith("REPLACE_ME"))

    route_ids = [primary_id]
    if _is_configured(secondary_id):
        route_ids.append(secondary_id)
    if a.dry_run and not _is_configured(primary_id):
        route_ids = ["demo"]

    fleet = build_runtime(cfg, mock, speed)
    fleet.storage.recover_interrupted()

    if not a.dry_run:
        target = _align_target(fleet.clock.now(), a.start_at)
        if target is not None:
            logging.info("Waiting until scheduled start %s", target.isoformat())
            await fleet.clock.sleep_until(target)

    sheets = None
    if not no_sheets and cfg.sheet_id and cfg.service_account_json:
        sheets = SheetsWriter(cfg.sheet_id, cfg.service_account_json)
        remote_used = sheets.month_calls()
        local_used = fleet.storage.month_calls()
        if remote_used > local_used:
            fleet.storage.add_usage(remote_used - local_used)
        sheets.start_consumer(fleet.bus)

    specs = [
        VehicleSpec(
            route_id=rid,
            label=_slot_label(a.session, i, a.stagger),
            start_delay_s=i * a.stagger * 60,
        )
        for rid in route_ids
        for i in range(vehicles)
    ]
    now = fleet.clock.now()
    ids = fleet.launch(specs, f"{now:%Y%m%d-%H%M%S}-{a.session}", period)
    try:
        await asyncio.wait_for(fleet.wait_all(), timeout=max_minutes * 60)
    except asyncio.TimeoutError:
        await fleet.shutdown()
    finally:
        if sheets is not None:
            await sheets.stop_and_flush()
        await fleet.provider.aclose()

    mine = [r for r in rows(fleet.storage, f"{now:%Y-%m-%d}") if r["run_id"] in ids]
    print(format_table(mine))
    if any(r["status"] == "failed" for r in mine):
        raise SystemExit(1)


def cmd_window(a):
    asyncio.run(_window(a))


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
    r.add_argument("--max-minutes", type=float, default=None, help="stop cleanly after N minutes")
    r.set_defaults(fn=cmd_run)
    pr = sub.add_parser("probe")
    pr.add_argument("--route", required=True)
    pr.set_defaults(fn=cmd_probe)
    rp = sub.add_parser("report")
    rp.add_argument("--date")
    rp.add_argument("--route")
    rp.set_defaults(fn=cmd_report)
    w = sub.add_parser("window")
    w.add_argument("--session", required=True, choices=["morning", "evening"])
    w.add_argument("--vehicles", type=int, default=None)
    w.add_argument("--stagger", type=float, default=30.0)
    w.add_argument("--max-minutes", type=float, default=None)
    w.add_argument("--mock", action="store_true")
    w.add_argument("--speed", type=float, default=1.0)
    w.add_argument("--dry-run", action="store_true")
    w.add_argument("--no-sheets", action="store_true")
    w.add_argument("--start-at", default=None, help="align first departure to HH:MM (if within 1h)")
    w.set_defaults(fn=cmd_window)
    a = p.parse_args(argv)
    a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
