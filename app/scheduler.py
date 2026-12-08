"""Automatic runs: one cron job per active domain, rebuilt from the database at startup."""
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from sqlalchemy import select

from . import pipeline
from .config import settings
from .db import SessionLocal
from .models import Domain

DAYS = [("mon", "Monday"), ("tue", "Tuesday"), ("wed", "Wednesday"), ("thu", "Thursday"),
        ("fri", "Friday"), ("sat", "Saturday"), ("sun", "Sunday")]

_scheduler = BackgroundScheduler(timezone=settings.tz)


def _job_id(domain_id: int) -> str:
    return f"domain-{domain_id}"


def _run_scheduled(domain_id: int) -> None:
    pipeline.start_run(domain_id, "scheduled", send_report=True)


def sync_domain(domain: Domain) -> None:
    remove_domain(domain.id)
    if not domain.is_active or domain.schedule == "off":
        return
    fields = {"hour": domain.schedule_hour, "minute": 0}
    if domain.schedule == "weekly":
        fields["day_of_week"] = domain.schedule_day
    _scheduler.add_job(
        _run_scheduled,
        CronTrigger(timezone=settings.tz, **fields),
        id=_job_id(domain.id),
        args=[domain.id],
        replace_existing=True,
        coalesce=True,
        max_instances=1,
        misfire_grace_time=3600,
    )


def remove_domain(domain_id: int) -> None:
    if _scheduler.get_job(_job_id(domain_id)):
        _scheduler.remove_job(_job_id(domain_id))


def next_run(domain_id: int):
    job = _scheduler.get_job(_job_id(domain_id))
    return job.next_run_time if job else None


def start() -> None:
    _scheduler.start()
    with SessionLocal() as session:
        for domain in session.scalars(select(Domain)):
            sync_domain(domain)


def shutdown() -> None:
    if _scheduler.running:
        _scheduler.shutdown(wait=False)


def schedule_label(domain) -> str:
    if not domain.is_active:
        return "Paused"
    hour = f"{domain.schedule_hour:02d}:00"
    if domain.schedule == "daily":
        return f"Daily at {hour}"
    if domain.schedule == "weekly":
        day = dict(DAYS).get(domain.schedule_day, domain.schedule_day)
        return f"Weekly, {day} {hour}"
    return "Manual only"
