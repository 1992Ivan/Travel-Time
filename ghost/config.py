from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

import yaml
from apscheduler.triggers.cron import CronTrigger
from dotenv import load_dotenv

from .models import RouteDef, ScheduleDef, Settings, VehicleSpec


@dataclass
class AppConfig:
    settings: Settings
    routes: dict
    schedules: list
    api_key: str = ""
    sheet_id: str = ""
    service_account_json: str = ""


def _spec(d: dict) -> VehicleSpec:
    return VehicleSpec(
        route_id=d["route"],
        label=d.get("label", ""),
        dt_s=d.get("dt_s"),
        routing_preference=d.get("routing_preference"),
        start_delay_s=float(d.get("start_delay_s", 0)),
    )


def load_config(path: str = "config/fleet.yaml") -> AppConfig:
    p = Path(path)
    load_dotenv(p.resolve().parent.parent / ".env")
    load_dotenv()
    raw = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    settings = Settings(**(raw.get("settings") or {}))
    routes = {
        rid: RouteDef(id=rid, name=r.get("name", rid), origin=str(r["origin"]), destination=str(r["destination"]))
        for rid, r in (raw.get("routes") or {}).items()
    }
    env_origin = os.environ.get("ROUTE_ORIGIN", "").strip().strip('"').strip("'")
    env_dest = os.environ.get("ROUTE_DESTINATION", "").strip().strip('"').strip("'")
    if env_origin and env_dest:
        if "route_a" in routes:
            routes["route_a"] = RouteDef(id="route_a", name=routes["route_a"].name, origin=env_origin, destination=env_dest)
        if "route_b" in routes:
            b_orig = os.environ.get("ROUTE_B_ORIGIN", "").strip().strip('"').strip("'") or env_dest
            b_dest = os.environ.get("ROUTE_B_DESTINATION", "").strip().strip('"').strip("'") or env_origin
            routes["route_b"] = RouteDef(id="route_b", name=routes["route_b"].name, origin=b_orig, destination=b_dest)
    env2_origin = os.environ.get("ROUTE2_ORIGIN", "").strip().strip('"').strip("'")
    env2_dest = os.environ.get("ROUTE2_DESTINATION", "").strip().strip('"').strip("'")
    if env2_origin and env2_dest:
        if "route_c" in routes:
            routes["route_c"] = RouteDef(id="route_c", name=routes["route_c"].name, origin=env2_origin, destination=env2_dest)
        if "route_d" in routes:
            routes["route_d"] = RouteDef(id="route_d", name=routes["route_d"].name, origin=env2_dest, destination=env2_origin)
    schedules = []
    for s in raw.get("schedules") or []:
        sd = ScheduleDef(
            id=s["id"], cron=s["cron"], period=s.get("period", s["id"]),
            vehicles=[_spec(v) for v in s.get("vehicles", [])],
            enabled=bool(s.get("enabled", True)),
        )
        for v in sd.vehicles:
            if v.route_id not in routes:
                raise ValueError(f"schedule {sd.id}: unknown route {v.route_id}")
        CronTrigger.from_crontab(sd.cron)  # raises on invalid cron
        schedules.append(sd)
    return AppConfig(
        settings=settings,
        routes=routes,
        schedules=schedules,
        api_key=os.environ.get("GOOGLE_MAPS_API_KEY", "").strip(),
        sheet_id=os.environ.get("GOOGLE_SHEET_ID", "").strip(),
        service_account_json=os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip(),
    )
