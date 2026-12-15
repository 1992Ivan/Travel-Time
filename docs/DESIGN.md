# Ghost Vehicle (concurrent) - Design

Decisions: single asyncio process (FastAPI + APScheduler 3.x); each ghost vehicle is one asyncio Task;
file storage only (no DB); Google Routes API v2; plain HTML/JS front-end with Google Maps JS + Chart.js, SSE for live updates.

Concurrency model: one schedule entry = one departure. Overlapping trips (08:00, 08:30, 09:00 on the same route, each ~1h)
and different routes at the same time simply run as parallel tasks. A global semaphore limits in-flight API calls,
a concurrency cap and monthly call budget guard launches.

Algorithm per vehicle: initial route -> TimeProfile (time as function of distance, from step static durations x traffic ratio,
weighted by speed intervals) -> every dt advance along the profile on nominal time, re-request route from new position with heading,
dynamic_total = elapsed + remaining ETA, detect reroute via path overlap (<90% within 30 m), dead-reckon if API fails.
Waits use absolute deadlines t0 + k*dt so API latency does not accumulate.

Storage: data/runs/<date>/<run_id>/{meta.json,ticks.csv,routes.jsonl}; data/usage/<YYYY-MM>.json counts API calls.
