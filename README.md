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
~17 calls per 50 min trip at `dt_seconds: 180`. With 14 weekday trips/day (~308/month), total usage is ~5,200 calls/month. `monthly_call_budget: 6000` in `fleet.yaml` guards against unexpected overruns (and syncs from the Google Sheet `runs` tab on GitHub Actions).

## GitHub Actions + Google Sheets (Headless Cloud Mode)

Run automatically on weekdays without keeping your PC on (Malaysia Time UTC+8: morning 07:00–09:30 × 6 staggered vehicles; evening 16:30–20:00 × 8 staggered vehicles).

1. **Google Cloud Console**:
   - Enable **Routes API** and **Google Sheets API**.
   - Create a **Service Account** (IAM & Admin → Service Accounts), create a JSON key, and download it.
2. **Google Sheet**:
   - Create a private Google Sheet, copy its Sheet ID from the URL (`https://docs.google.com/spreadsheets/d/<SHEET_ID>/edit`).
   - Click **Share** and add the Service Account's `client_email` as **Editor**.
   - The simulator automatically creates two tabs: `ticks` (3-min step logs) and `runs` (trip summaries + monthly API usage).
3. **GitHub Repository Secrets** (Settings → Secrets and variables → Actions):
   - `GOOGLE_MAPS_API_KEY`: your `AIza...` Google Maps API key
   - `GOOGLE_SERVICE_ACCOUNT_JSON`: full contents of the Service Account JSON file
   - `GOOGLE_SHEET_ID`: your Google Sheet ID
   - `ROUTE_ORIGIN`: morning origin (`lat,lng` or address)
   - `ROUTE_DESTINATION`: morning destination (`route_b` automatically reverses `DESTINATION -> ORIGIN`)
4. **Privacy check before pushing to a Public Repo**:
   - `config/fleet.yaml` stores placeholders (`SET_IN_ENV_OR_SECRET`). If earlier local git commits contained your real coordinates, reset git history before pushing publicly:
     ```powershell
     Remove-Item -Recurse -Force .git
     git init
     git add -A
     git commit -m "Initial public commit"
     ```
5. **Manual testing from GitHub**:
   - Go to **Actions → Morning/Evening Ghost Vehicle Simulation → Run workflow** (`workflow_dispatch`) to run a manual test (e.g. `vehicles: 2`, `max_minutes: 10`, or `dry_run: true`).
   - Local dry-run test:
     ```powershell
     .venv\Scripts\python.exe -m ghost window --session morning --dry-run
     ```

See `docs/DESIGN.md`.
