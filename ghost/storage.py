from __future__ import annotations

import csv
import json
import os
import threading
from datetime import datetime
from pathlib import Path

TICK_COLUMNS = [
    "batch_id", "run_id", "route_id", "label", "departure_period", "seq", "timestamp",
    "elapsed_time_s", "lat", "lng", "current_lat_lng", "traveled_m", "remaining_m",
    "eta_remaining_s", "dynamic_total_eta_s", "initial_eta_s", "is_rerouted", "reroute_count",
    "heading_deg", "api_ok", "api_latency_ms",
]


def _atomic_write(path: Path, text: str):
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


class Storage:
    def __init__(self, data_dir: str = "data"):
        self.root = Path(data_dir)
        self._lock = threading.Lock()
        self._dirs: dict = {}

    def run_dir(self, run_id: str, date: str) -> Path:
        d = self._dirs.get(run_id)
        if d is None:
            d = self.root / "runs" / date / run_id
            d.mkdir(parents=True, exist_ok=True)
            self._dirs[run_id] = d
        return d

    def write_meta(self, meta: dict):
        d = self.run_dir(meta["run_id"], meta["date"])
        _atomic_write(d / "meta.json", json.dumps(meta, ensure_ascii=False, indent=2, default=str))

    def append_tick(self, meta: dict, row: dict):
        d = self.run_dir(meta["run_id"], meta["date"])
        f = d / "ticks.csv"
        new = not f.exists()
        with open(f, "a", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=TICK_COLUMNS, extrasaction="ignore")
            if new:
                w.writeheader()
            w.writerow(row)
            fh.flush()

    def append_route(self, meta: dict, rec: dict):
        d = self.run_dir(meta["run_id"], meta["date"])
        with open(d / "routes.jsonl", "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec) + "\n")

    # ---- usage
    def _usage_file(self) -> Path:
        (self.root / "usage").mkdir(parents=True, exist_ok=True)
        return self.root / "usage" / f"{datetime.now():%Y-%m}.json"

    def month_calls(self) -> int:
        f = self._usage_file()
        if not f.exists():
            return 0
        try:
            return int(json.loads(f.read_text(encoding="utf-8")).get("calls", 0))
        except Exception:
            return 0

    def add_usage(self, n: int = 1):
        with self._lock:
            f = self._usage_file()
            _atomic_write(f, json.dumps({"calls": self.month_calls() + n}))

    # ---- reading
    def list_runs(self, date: str | None = None) -> list:
        base = self.root / "runs"
        if not base.exists():
            return []
        dates = [base / date] if date else sorted(p for p in base.iterdir() if p.is_dir())
        out = []
        for dd in dates:
            if not dd.exists():
                continue
            for rd in sorted(dd.iterdir()):
                m = rd / "meta.json"
                if m.exists():
                    try:
                        out.append(json.loads(m.read_text(encoding="utf-8")))
                    except Exception:
                        pass
        return out

    def load_run(self, run_id: str) -> dict | None:
        for meta in self.list_runs():
            if meta.get("run_id") == run_id:
                d = self.run_dir(run_id, meta["date"])
                ticks = []
                tf = d / "ticks.csv"
                if tf.exists():
                    with open(tf, newline="", encoding="utf-8") as fh:
                        ticks = list(csv.DictReader(fh))
                routes = []
                rf = d / "routes.jsonl"
                if rf.exists():
                    routes = [json.loads(line) for line in rf.read_text(encoding="utf-8").splitlines() if line.strip()]
                return {"meta": meta, "ticks": ticks, "routes": routes}
        return None

    def recover_interrupted(self) -> int:
        n = 0
        for meta in self.list_runs():
            if meta.get("status") in ("running", "pending"):
                meta["status"] = "interrupted"
                meta["ended_at"] = datetime.now().astimezone().isoformat()
                self.write_meta(meta)
                n += 1
        return n
