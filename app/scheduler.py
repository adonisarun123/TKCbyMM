"""Automatic runs: one cron job per active domain, rebuilt from the database at startup.

The jobs live in memory, so a run that falls due while the app is stopped (or the computer is asleep)
would be lost. catch_up() runs at startup and every few minutes, and starts any run that was missed.
"""
import logging
from datetime import datetime, timedelta, timezone

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger
from sqlalchemy import select

from . import pipeline
from .config import settings
from .db import SessionLocal
from .models import Domain, Run

log = logging.getLogger("keyword_radar.scheduler")

DAYS = [("mon", "Monday"), ("tue", "Tuesday"), ("wed", "Wednesday"), ("thu", "Thursday"),
        ("fri", "Friday"), ("sat", "Saturday"), ("sun", "Sunday")]
DAY_INDEX = {day: i for i, (day, _) in enumerate(DAYS)}

_scheduler = BackgroundScheduler(timezone=settings.tz)

# A run that is due goes to its cron job first. Only once it is this late does catch_up() start it,
# which keeps the two from racing. The cron job's own grace period must stay shorter than this.
CATCH_UP_AFTER = timedelta(minutes=15)
CRON_GRACE_SECONDS = 600
CATCH_UP_EVERY_MINUTES = 10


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
        misfire_grace_time=CRON_GRACE_SECONDS,
    )


def schedule_key(domain: Domain) -> tuple:
    """The fields that decide when a domain runs automatically."""
    return (domain.is_active, domain.schedule, domain.schedule_day, domain.schedule_hour)


def last_due(domain: Domain, now: datetime) -> datetime | None:
    """The latest time at or before `now` when the domain's schedule was due, in the schedule's time zone."""
    if not domain.is_active or domain.schedule not in ("daily", "weekly"):
        return None
    local = now.astimezone(settings.tz)
    due = local.replace(hour=domain.schedule_hour, minute=0, second=0, microsecond=0)
    if domain.schedule == "weekly":
        weekday = DAY_INDEX.get(domain.schedule_day, 0)
        due -= timedelta(days=(local.weekday() - weekday) % 7)
    if due > local:
        due -= timedelta(days=7 if domain.schedule == "weekly" else 1)
    return due


def catch_up(now: datetime | None = None) -> list[int]:
    """Start the scheduled runs that were missed. Returns the ids of the domains that were started."""
    now = now or datetime.now(timezone.utc)
    started = []
    with SessionLocal() as session:
        for domain in session.scalars(select(Domain).where(Domain.is_active.is_(True))):
            due = last_due(domain, now)
            if due is None or now - due < CATCH_UP_AFTER:
                continue
            due_utc = due.astimezone(timezone.utc).replace(tzinfo=None)
            set_at = max(t for t in (domain.created_at, domain.schedule_set_at, datetime.min) if t)
            if set_at > due_utc:
                continue  # the domain or its schedule is newer than this due time
            already = session.scalar(
                select(Run.id).where(
                    Run.domain_id == domain.id, Run.trigger == "scheduled", Run.created_at >= due_utc
                ).limit(1)
            )
            if already:
                continue
            note = (f"Catching up the run that was due {due:%a %d %b %H:%M} ({due.tzname()}), "
                    "missed because Keyword Radar was not running then.")
            _, created = pipeline.start_run(domain.id, "scheduled", send_report=True, note=note)
            if created:
                log.info("Started missed scheduled run for %s (due %s)", domain.name, due.isoformat())
                started.append(domain.id)
    return started


def _catch_up_job() -> None:
    try:
        catch_up()
    except Exception:  # noqa: BLE001 - keep the scheduler alive; try again next time
        log.exception("Catching up missed runs failed")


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
    # Runs now, then every few minutes, so it also covers a computer that slept through a run.
    _scheduler.add_job(
        _catch_up_job,
        IntervalTrigger(minutes=CATCH_UP_EVERY_MINUTES, timezone=settings.tz),
        id="catch-up",
        next_run_time=datetime.now(settings.tz),
        replace_existing=True,
        coalesce=True,
        max_instances=1,
        misfire_grace_time=None,
    )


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
