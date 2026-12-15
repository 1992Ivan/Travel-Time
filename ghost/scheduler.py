from __future__ import annotations

import logging
from datetime import datetime

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from .fleet import Fleet, LaunchRejected

log = logging.getLogger("ghost.scheduler")


class GhostScheduler:
    def __init__(self, fleet: Fleet, schedules: list):
        self.fleet = fleet
        self.schedules = schedules
        self.sched = AsyncIOScheduler()

    def _job(self, sd):
        async def run():
            trig = datetime.now().astimezone()
            batch_id = f"{trig:%Y%m%d-%H%M}-{sd.id}"
            try:
                ids = self.fleet.launch(sd.vehicles, batch_id, sd.period)
                log.info("launched %s: %s", batch_id, ids)
            except LaunchRejected as e:
                log.warning("launch rejected for %s: %s", sd.id, e)
                self.fleet.bus.publish("alert", {"schedule": sd.id, "message": str(e)})
        return run

    def start(self):
        for sd in self.schedules:
            if not sd.enabled:
                continue
            self.sched.add_job(self._job(sd), CronTrigger.from_crontab(sd.cron), id=sd.id,
                               max_instances=1, coalesce=True, misfire_grace_time=300)
        self.sched.start()

    def stop(self):
        if self.sched.running:
            self.sched.shutdown(wait=False)

    def jobs_info(self) -> list:
        out = []
        for sd in self.schedules:
            job = self.sched.get_job(sd.id) if self.sched.running else None
            nrt = getattr(job, "next_run_time", None) if job else None
            out.append({"id": sd.id, "cron": sd.cron, "period": sd.period, "enabled": sd.enabled,
                        "routes": [v.route_id for v in sd.vehicles],
                        "next_run_time": nrt.isoformat() if nrt else None})
        return out
