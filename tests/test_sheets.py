import asyncio

import gspread

from ghost.events import EventBus
from ghost.sheets import RUNS_HEADER, TICKS_HEADER, SheetsWriter, to_myt


class FakeWorksheet:
    def __init__(self, title: str):
        self.title = title
        self.rows: list[list] = []
        self.fail_next = 0

    def row_values(self, row: int):
        return self.rows[row - 1] if 0 < row <= len(self.rows) else []

    def append_row(self, row: list, value_input_option="USER_ENTERED"):
        if self.fail_next > 0:
            self.fail_next -= 1
            raise RuntimeError("transient sheet error")
        self.rows.append(list(row))

    def get_all_records(self):
        if len(self.rows) < 2:
            return []
        hdr = self.rows[0]
        return [dict(zip(hdr, r)) for r in self.rows[1:]]


class FakeSpreadsheet:
    def __init__(self):
        self.sheets: dict[str, FakeWorksheet] = {}

    def worksheet(self, title: str):
        if title not in self.sheets:
            raise gspread.WorksheetNotFound(title)
        return self.sheets[title]

    def add_worksheet(self, title: str, rows: int = 1000, cols: int = 20):
        ws = FakeWorksheet(title)
        self.sheets[title] = ws
        return ws


class FakeClient:
    def __init__(self):
        self.ss = FakeSpreadsheet()

    def open_by_key(self, key: str):
        return self.ss


def test_headers_and_myt():
    cl = FakeClient()
    sw = SheetsWriter("sheet1", "{}", client=cl, backoffs=(0.0, 0.0))
    assert cl.ss.sheets["ticks"].rows[0] == TICKS_HEADER
    assert cl.ss.sheets["runs"].rows[0] == RUNS_HEADER
    assert to_myt("2026-12-15T00:00:00+00:00") == "2026-12-15 08:00:00"
    assert to_myt(None) == ""


async def test_append_and_month_calls():
    cl = FakeClient()
    sw = SheetsWriter("sheet1", "{}", client=cl, backoffs=(0.0, 0.0))
    await sw.append_tick({
        "tick": {
            "run_id": "r1", "batch_id": "b1", "departure_period": "Peak_Morning",
            "route_id": "route_a", "label": "07:00", "seq": 0,
            "timestamp": "2026-12-15T07:00:00+08:00", "elapsed_time_s": 0.0,
            "lat": 5.19, "lng": 100.53, "traveled_m": 0.0, "remaining_m": 49000.0,
            "eta_remaining_s": 2700.0, "dynamic_total_eta_s": 2700.0,
            "initial_eta_s": 2700.0, "is_rerouted": False, "reroute_count": 0,
            "heading_deg": 90, "api_ok": True,
        }
    })
    await sw.append_tick({
        "tick": {
            "run_id": "r1", "batch_id": "b1", "departure_period": "Peak_Morning",
            "route_id": "route_a", "label": "07:00", "seq": 1,
            "timestamp": "2026-12-15T07:45:00+08:00", "elapsed_time_s": 2700.0,
            "lat": 5.29, "lng": 100.26, "traveled_m": 49000.0, "remaining_m": 0.0,
            "eta_remaining_s": 0.0, "dynamic_total_eta_s": 2700.0,
            "initial_eta_s": 2700.0, "is_rerouted": False, "reroute_count": 0,
            "heading_deg": 0, "api_ok": True,
        }
    })
    assert cl.ss.sheets["ticks"].rows[1][-1] == "IN_PROGRESS"
    assert cl.ss.sheets["ticks"].rows[2][-1] == "ARRIVED"

    await sw.append_run({
        "run_id": "r1", "batch_id": "b1", "departure_period": "Peak_Morning",
        "route_id": "route_a", "label": "07:00",
        "started_at": "2026-12-15T07:00:00+08:00", "ended_at": "2026-12-15T07:45:00+08:00",
        "status": "completed", "initial_eta_s": 2700.0, "actual_duration_s": 2700.0,
        "error_s": 0.0, "reroute_count": 0, "api_calls": 16, "api_failures": 0,
    })
    await sw.append_run({
        "run_id": "r_old", "batch_id": "b0", "departure_period": "Peak_Morning",
        "route_id": "route_a", "label": "07:00",
        "started_at": "2026-11-15T07:00:00+08:00", "ended_at": "2026-11-15T07:45:00+08:00",
        "status": "completed", "initial_eta_s": 2700.0, "actual_duration_s": 2700.0,
        "error_s": 0.0, "reroute_count": 0, "api_calls": 99, "api_failures": 0,
    })
    assert sw.month_calls("2026-12") == 16
    assert sw.month_calls("2026-11") == 99


async def test_consumer_and_retry():
    cl = FakeClient()
    sw = SheetsWriter("sheet1", "{}", client=cl, backoffs=(0.0, 0.0))
    cl.ss.sheets["ticks"].fail_next = 2  # succeeds on 3rd attempt
    bus = EventBus()
    sw.start_consumer(bus)
    bus.publish("tick", {"tick": {"run_id": "r1", "eta_remaining_s": 100, "timestamp": "2026-12-15T07:00:00+08:00"}})
    bus.publish("run_finished", {"meta": {"run_id": "r1", "status": "completed", "api_calls": 5}})
    await sw.stop_and_flush()
    assert len(cl.ss.sheets["ticks"].rows) == 2
    assert len(cl.ss.sheets["runs"].rows) == 2

    # Permanent failure should not raise
    cl.ss.sheets["ticks"].fail_next = 5
    await sw.append_tick({"tick": {"run_id": "r2", "eta_remaining_s": 100}})
    assert len(cl.ss.sheets["ticks"].rows) == 2
