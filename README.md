# Ghost Vehicle (concurrent)

Simulates "ghost" vehicles driving real routes in real time, re-estimating the remaining trip time every `dt` (default 2 min)
via Google Routes API. Many vehicles can run concurrently (staggered departures on the same route, or different routes).

## Setup
```powershell
uv venv .venv --python <python3.12>
uv pip install --python .venv\Scripts\python.exe -r requirements.txt
copy .env.example .env      # then put GOOGLE_MAPS_API_KEY in .env (enable Routes API + Maps JavaScript API)
```
Edit `config/fleet.yaml`: fill `route_a`/`route_b` (addresses or `lat,lng`), set schedules `enabled: true`.

## Commands
```powershell
.venv\Scripts\python.exe -m ghost serve                 # scheduler + API + dashboard on http://127.0.0.1:8000
.venv\Scripts\python.exe -m ghost serve --mock --speed 30   # no API key; simulated traffic, 30x time
.venv\Scripts\python.exe -m ghost run --route demo --vehicles 3 --stagger 30 --mock --speed 600
.venv\Scripts\python.exe -m ghost probe --route route_a  # one real API call (sanity check)
.venv\Scripts\python.exe -m ghost report --date 2026-12-15
.venv\Scripts\python.exe -m pytest -q
```
Keep the machine awake while a trip is running (sleep interrupts runs, which are then marked `interrupted`).

## Data (`data/`, git-ignored)
- `runs/<date>/<run_id>/meta.json` - status, initial ETA, actual duration, error, reroutes, API calls
- `runs/<date>/<run_id>/ticks.csv` - one row per step (elapsed, position, ETA remaining, dynamic total ETA, ...)
- `runs/<date>/<run_id>/routes.jsonl` - encoded polylines (initial + each reroute)
- `usage/<YYYY-MM>.json` - API call counter (used by the monthly budget guard)
- `reports/` - aggregated CSV from `ghost report`

## Cost
~26 calls per 1 h trip at dt=120 s. Routes API traffic-aware requests fall in the Pro tier (free cap ~5,000/month;
verify in Cloud Console). `monthly_call_budget` in `fleet.yaml` blocks launches that would exceed it.

See `docs/DESIGN.md`.
