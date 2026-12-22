"""Planification APScheduler (dans le process FastAPI)."""
from __future__ import annotations

import logging
import re

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from . import config, jobs
from .db import get_conn, get_setting

log = logging.getLogger(__name__)

_TIME_RE = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")


def read_schedule(db_path: str | None = None) -> dict:
    """Planification effective : réglages UI prioritaires sur les variables d'environnement."""
    collect_cron = config.default_collect_cron()
    every = config.default_gmail_every_hours()
    collect_time = None
    conn = get_conn(db_path)
    try:
        t = get_setting(conn, "collect_time")
        if isinstance(t, str) and (m := _TIME_RE.match(t)):
            collect_time = f"{int(m[1]):02d}:{m[2]}"
            collect_cron = f"{int(m[2])} {int(m[1])} * * *"
        h = get_setting(conn, "gmail_every_hours")
        if isinstance(h, int) and not isinstance(h, bool) and 1 <= h <= 168:
            every = h
    finally:
        conn.close()
    return {"collect_cron": collect_cron, "collect_time": collect_time, "gmail_every_hours": every}


def _collect_trigger(cron: str):
    tz = config.get_tz()
    try:
        return CronTrigger.from_crontab(cron, timezone=tz)
    except ValueError:
        log.error("COLLECT_CRON %r invalide, repli sur 30 1 * * *", cron)
        return CronTrigger.from_crontab("30 1 * * *", timezone=tz)


def _run(name: str) -> None:
    jobs.run_job(name)


def configure(scheduler: BackgroundScheduler, db_path: str | None = None) -> None:
    """(Re)programme les deux tâches selon la configuration courante."""
    sched = read_schedule(db_path)
    common = dict(replace_existing=True, coalesce=True, max_instances=1, misfire_grace_time=6 * 3600)
    scheduler.add_job(_run, _collect_trigger(sched["collect_cron"]), args=["collect"], id="collect", **common)
    scheduler.add_job(
        _run, IntervalTrigger(hours=sched["gmail_every_hours"], timezone=config.get_tz()),
        args=["gmail_sort"], id="gmail_sort", **common,
    )


def start(db_path: str | None = None) -> BackgroundScheduler:
    scheduler = BackgroundScheduler(timezone=config.get_tz())
    configure(scheduler, db_path)
    scheduler.start()
    log.info("Planificateur démarré : %s", [(j.id, str(j.trigger)) for j in scheduler.get_jobs()])
    return scheduler


def next_runs(scheduler: BackgroundScheduler | None) -> dict[str, str | None]:
    """Prochaine exécution prévue par tâche (pour l'UI)."""
    out: dict[str, str | None] = {n: None for n in jobs.JOBS}
    if scheduler is None:
        return out
    for job in scheduler.get_jobs():
        if job.next_run_time:
            out[job.id] = job.next_run_time.isoformat(timespec="minutes")
    return out
