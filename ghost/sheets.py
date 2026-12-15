from __future__ import annotations

import asyncio
import json
import logging
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import gspread
from google.oauth2.service_account import Credentials

from .events import EventBus

log = logging.getLogger("ghost.sheets")

MYT = timezone(timedelta(hours=8))
SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]

TICKS_HEADER = [
    "run_id", "batch_id", "session_label", "route_id", "label", "seq",
    "timestamp_myt", "elapsed_sec", "current_lat", "current_lng",
    "traveled_m", "remaining_m", "remaining_sec", "total_eta_sec",
    "initial_eta_sec", "rerouted", "reroute_count", "heading_deg",
    "api_ok", "status",
]

RUNS_HEADER = [
    "run_id", "batch_id", "session_label", "route_id", "label",
    "started_at_myt", "ended_at_myt", "status", "initial_eta_min",
    "actual_min", "error_min", "reroute_count", "api_calls", "api_failures",
]


def to_myt(iso_str: str | None) -> str:
    if not iso_str:
        return ""
    dt = datetime.fromisoformat(str(iso_str))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(MYT).strftime("%Y-%m-%d %H:%M:%S")


def _min(x):
    return "" if x is None else round(float(x) / 60.0, 2)


def _load_sa_info(raw_or_path: str) -> dict:
    s = raw_or_path.strip()
    if not s.startswith("{"):
        p = Path(s)
        if p.is_file():
            s = p.read_text(encoding="utf-8")
    return json.loads(s)


class SheetsWriter:
    def __init__(self, sheet_id: str, service_account_json: str, client=None, backoffs=(2.0, 5.0)):
        self.sheet_id = sheet_id
        self.backoffs = backoffs
        if client is None:
            info = _load_sa_info(service_account_json)
            creds = Credentials.from_service_account_info(info, scopes=SCOPES)
            client = gspread.authorize(creds)
        self.client = client
        self.spreadsheet = client.open_by_key(sheet_id)
        self.ticks_ws = self._ensure_ws("ticks", TICKS_HEADER)
        self.runs_ws = self._ensure_ws("runs", RUNS_HEADER)
        self._lock = asyncio.Lock()
        self._bus: EventBus | None = None
        self._queue: asyncio.Queue | None = None
        self._task: asyncio.Task | None = None

    def _ensure_ws(self, title: str, header: list[str]):
        try:
            ws = self.spreadsheet.worksheet(title)
        except gspread.WorksheetNotFound:
            ws = self.spreadsheet.add_worksheet(title=title, rows=1000, cols=len(header))
        first_row = ws.row_values(1)
        if not first_row:
            ws.append_row(header, value_input_option="USER_ENTERED")
        return ws

    def month_calls(self, ym: str | None = None) -> int:
        ym = ym or datetime.now(MYT).strftime("%Y-%m")
        total = 0
        for row in self.runs_ws.get_all_records():
            started = str(row.get("started_at_myt", ""))
            if started.startswith(ym):
                try:
                    total += int(row.get("api_calls") or 0)
                except (TypeError, ValueError):
                    pass
        return total

    def _append_sync(self, ws, row: list):
        attempts = len(self.backoffs) + 1
        for i in range(attempts):
            try:
                ws.append_row(row, value_input_option="USER_ENTERED")
                return
            except Exception as e:  # noqa: BLE001
                if i >= len(self.backoffs):
                    log.warning("Failed to append row to %s after %d attempts: %r", getattr(ws, "title", ws), attempts, e)
                    return
                time.sleep(self.backoffs[i])

    async def append_tick(self, event: dict):
        t = event.get("tick") or event
        eta_rem = float(t.get("eta_remaining_s", 0) or 0)
        status = "ARRIVED" if eta_rem == 0 else "IN_PROGRESS"
        row = [
            t.get("run_id", ""),
            t.get("batch_id", ""),
            t.get("departure_period", ""),
            t.get("route_id", ""),
            t.get("label", ""),
            t.get("seq", 0),
            to_myt(t.get("timestamp")),
            t.get("elapsed_time_s", 0),
            t.get("lat", ""),
            t.get("lng", ""),
            t.get("traveled_m", 0),
            t.get("remaining_m", 0),
            eta_rem,
            t.get("dynamic_total_eta_s", 0),
            t.get("initial_eta_s", 0),
            bool(t.get("is_rerouted", False)),
            t.get("reroute_count", 0),
            t.get("heading_deg", 0),
            bool(t.get("api_ok", True)),
            status,
        ]
        async with self._lock:
            await asyncio.to_thread(self._append_sync, self.ticks_ws, row)

    async def append_run(self, meta: dict):
        row = [
            meta.get("run_id", ""),
            meta.get("batch_id", ""),
            meta.get("departure_period", ""),
            meta.get("route_id", ""),
            meta.get("label", ""),
            to_myt(meta.get("started_at")),
            to_myt(meta.get("ended_at")),
            meta.get("status", ""),
            _min(meta.get("initial_eta_s")),
            _min(meta.get("actual_duration_s")),
            _min(meta.get("error_s")),
            meta.get("reroute_count", 0),
            meta.get("api_calls", 0),
            meta.get("api_failures", 0),
        ]
        async with self._lock:
            await asyncio.to_thread(self._append_sync, self.runs_ws, row)

    def start_consumer(self, bus: EventBus) -> asyncio.Task:
        self._bus = bus
        self._queue = bus.subscribe()

        async def _consume():
            assert self._queue is not None
            try:
                while True:
                    item = await self._queue.get()
                    if item is None:
                        while not self._queue.empty():
                            rem = self._queue.get_nowait()
                            if rem is not None:
                                await self._handle(rem)
                        break
                    await self._handle(item)
            finally:
                if self._bus and self._queue:
                    self._bus.unsubscribe(self._queue)

        self._task = asyncio.create_task(_consume(), name="sheets-consumer")
        return self._task

    async def _handle(self, item: tuple):
        etype, data = item
        if etype == "tick":
            await self.append_tick(data)
        elif etype == "run_finished":
            await self.append_run(data.get("meta") or data)

    async def stop_and_flush(self):
        if self._queue is not None:
            await self._queue.put(None)
        if self._task is not None:
            await self._task
            self._task = None
