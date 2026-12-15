import json
from datetime import datetime

from ghost.storage import Storage, TICK_COLUMNS


def meta(rid="r1", status="running"):
    return {"run_id": rid, "date": "2026-01-01", "status": status}


def test_meta_and_ticks(tmp_path):
    s = Storage(str(tmp_path))
    m = meta()
    s.write_meta(m)
    s.append_tick(m, {c: 1 for c in TICK_COLUMNS})
    s.append_tick(m, {c: 2 for c in TICK_COLUMNS})
    r = s.load_run("r1")
    assert r["meta"]["status"] == "running"
    assert len(r["ticks"]) == 2
    lines = (tmp_path / "runs" / "2026-01-01" / "r1" / "ticks.csv").read_text().splitlines()
    assert lines[0].split(",") == TICK_COLUMNS
    assert not list((tmp_path / "runs" / "2026-01-01" / "r1").glob("*.tmp"))


def test_recover_and_usage(tmp_path):
    s = Storage(str(tmp_path))
    s.write_meta(meta("a", "running"))
    s.write_meta(meta("b", "completed"))
    assert s.recover_interrupted() == 1
    assert s.load_run("a")["meta"]["status"] == "interrupted"
    assert s.load_run("b")["meta"]["status"] == "completed"
    s.add_usage(3)
    s.add_usage(2)
    assert s.month_calls() == 5
