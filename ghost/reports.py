from __future__ import annotations

import csv
from pathlib import Path

from .storage import Storage

COLS = ["run_id", "batch_id", "route_id", "label", "departure_period", "status", "started_at",
        "initial_eta_min", "actual_min", "error_min", "reroute_count", "api_calls", "api_failures",
        "error_message"]


def _min(x):
    return None if x is None else round(float(x) / 60, 2)


def rows(storage: Storage, date: str | None = None, route: str | None = None) -> list:
    out = []
    for m in storage.list_runs(date):
        if route and m.get("route_id") != route:
            continue
        out.append({
            "run_id": m["run_id"], "batch_id": m["batch_id"], "route_id": m["route_id"], "label": m.get("label", ""),
            "departure_period": m.get("departure_period", ""), "status": m["status"],
            "started_at": m.get("started_at") or m.get("created_at"),
            "initial_eta_min": _min(m.get("initial_eta_s")), "actual_min": _min(m.get("actual_duration_s")),
            "error_min": _min(m.get("error_s")), "reroute_count": m.get("reroute_count", 0),
            "api_calls": m.get("api_calls", 0), "api_failures": m.get("api_failures", 0),
            "error_message": m.get("error_message") or "",
        })
    out.sort(key=lambda r: str(r["started_at"]))
    return out


def format_table(rs: list, cols=COLS) -> str:
    if not rs:
        return "(no runs)"
    widths = {c: max(len(c), *(len(str(r.get(c, ""))) for r in rs)) for c in cols}
    lines = ["  ".join(c.ljust(widths[c]) for c in cols)]
    for r in rs:
        lines.append("  ".join(str(r.get(c, "")).ljust(widths[c]) for c in cols))
    return "\n".join(lines)


def write_report(storage: Storage, date: str | None, route: str | None) -> tuple:
    rs = rows(storage, date, route)
    d = storage.root / "reports"
    d.mkdir(parents=True, exist_ok=True)
    path = d / f"report_{date or 'all'}.csv"
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=COLS)
        w.writeheader()
        w.writerows(rs)
    return path, rs
