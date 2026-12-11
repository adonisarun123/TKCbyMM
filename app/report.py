"""What a finished report says, shared by the web pages and the emailed report: where the queries rank,
which findings to fix first, and how the numbers changed against the previous period."""
from datetime import datetime, timezone
from functools import lru_cache
from urllib.parse import unquote, urlparse

from sqlalchemy import func, select

from .analysis.findings import SEVERITY_ORDER
from .config import settings
from .db import SessionLocal
from .models import QueryRow, Run

# Positions 1 to 20 (pages one and two) are drawn one by one; everything lower is summed beside them.
RANK_SLOTS = 20


def rank_profile(run) -> dict | None:
    """Where a finished run's queries rank in Google, or None when it has no query data."""
    if not run or run.status != "done":
        return None
    # Keyed on the finish time too: SQLite can reuse a deleted run's id.
    profile = _rank_profile(run.id, str(run.finished_at))
    return profile if profile["total"] else None


@lru_cache(maxsize=32)
def _rank_profile(run_id: int, _finished: str) -> dict:
    with SessionLocal() as session:
        impressions = func.sum(QueryRow.impressions)
        rows = session.execute(
            select(QueryRow.query, impressions, func.sum(QueryRow.clicks),
                   func.sum(QueryRow.position * QueryRow.impressions))
            .where(QueryRow.run_id == run_id).group_by(QueryRow.query)
        ).all()
    slots = [{"pos": p, "n": 0, "imps": 0, "clicks": 0} for p in range(1, RANK_SLOTS + 1)]
    below = {"n": 0, "imps": 0, "clicks": 0}
    positions = {}
    for query, imps, clicks, weighted in rows:
        if not imps:
            continue
        # A query shows on several pages; its position is Google's average, weighted by impressions.
        position = weighted / imps
        positions[query] = position
        slot = max(1, int(position + 0.5))  # 10.4 is page one, 10.5 is page two
        bucket = slots[slot - 1] if slot <= RANK_SLOTS else below
        bucket["n"] += 1
        bucket["imps"] += imps
        bucket["clicks"] += clicks or 0

    total = sum(s["n"] for s in slots) + below["n"]
    total_imps = sum(s["imps"] for s in slots) + below["imps"]

    def band(group: list[dict] | dict) -> dict:
        group = group if isinstance(group, list) else [group]
        n, imps = sum(s["n"] for s in group), sum(s["imps"] for s in group)
        return {"n": n, "imps": imps, "clicks": sum(s["clicks"] for s in group),
                "share": n / total if total else 0, "imp_share": imps / total_imps if total_imps else 0}

    top = max(s["n"] for s in slots) or 1
    for s in slots:
        s["h"] = round(100 * s["n"] / top, 1)
    return {
        "total": total, "slots": slots, "positions": positions,
        "page_one": band(slots[:10]), "page_two": band(slots[10:]), "below": band(below),
        "striking": sum(s["n"] for s in slots[7:]),
    }


COMPARE_GAP_DAYS = 7


def previous_report(session, run):
    """The report to compare a run with: the latest earlier finished run of the same domain whose search
    period ended at least a week before this one's. Reruns on the same data would show no change."""
    if not run or run.status != "done" or not run.period_end:
        return None
    try:
        cutoff = datetime.strptime(run.period_end, "%Y-%m-%d").date().toordinal() - COMPARE_GAP_DAYS
    except ValueError:
        return None
    candidates = session.scalars(
        select(Run).where(Run.domain_id == run.domain_id, Run.status == "done", Run.id != run.id,
                          Run.created_at < run.created_at, Run.period_end != "")
        .order_by(Run.created_at.desc()).limit(50)
    )
    for older in candidates:
        try:
            if datetime.strptime(older.period_end, "%Y-%m-%d").date().toordinal() <= cutoff:
                return older
        except ValueError:
            continue
    return None


def compare_ranks(current: dict, previous: dict | None, label: str = "") -> dict:
    """The current profile with the previous report's counts drawn on the same scale.
    Returns a new dict; the cached profiles are left untouched."""
    if not previous:
        return current
    top = max(max(s["n"] for s in current["slots"]), max(s["n"] for s in previous["slots"])) or 1
    slots = [dict(s, h=round(100 * s["n"] / top, 1), ph=round(100 * p["n"] / top, 1), pn=p["n"])
             for s, p in zip(current["slots"], previous["slots"])]
    return {
        **current, "slots": slots, "compare_label": label,
        "deltas": {key: current[key]["n"] - previous[key]["n"] for key in ("page_one", "page_two", "below")},
        "previous_below": previous["below"]["n"],
    }


def priorities(findings: list, limit: int = 6) -> list:
    """The most urgent findings: high first, then by how many people search for them."""
    ranked = sorted(findings, key=lambda f: (SEVERITY_ORDER[f.severity], -(f.impressions or 0), f.id))
    return ranked[:limit]


def crumbs(url: str) -> str:
    """https://www.site.com/registers/west-bengal/ -> site.com › registers › west-bengal, as a search result shows it."""
    parts = urlparse(url or "")
    host = parts.netloc[4:] if parts.netloc.startswith("www.") else parts.netloc
    if not host:
        return url or ""
    segments = [unquote(s) for s in parts.path.split("/") if s]
    if len(segments) > 3:
        segments = [segments[0], "…", segments[-1]]
    return " › ".join([host, *segments])


def short_date(value) -> str:
    """A stored UTC time as a day in the app's time zone: 20 Nov."""
    if not value:
        return ""
    local = value.replace(tzinfo=timezone.utc).astimezone(settings.tz)
    return f"{local.day} {local:%b}"


def isodate(value: str) -> str:
    """2026-11-08 -> 8 Nov 2026."""
    try:
        day = datetime.strptime(value or "", "%Y-%m-%d")
    except ValueError:
        return value or ""
    return f"{day.day} {day:%b %Y}"


def change(current, previous, lower_is_better: bool = False, absolute: bool = False) -> dict | None:
    """Change against the previous period. Green means better, whichever way the number moved."""
    if current is None or not previous:
        return None
    diff = current - previous if absolute else (current - previous) / previous
    if abs(diff) < (0.05 if absolute else 0.005):
        return {"text": "No change", "cls": "flat", "dir": "flat"}
    better = diff < 0 if lower_is_better else diff > 0
    text = f"{abs(diff):.1f}" if absolute else f"{abs(diff):.0%}"
    return {"text": text, "cls": "good" if better else "bad", "dir": "up" if diff > 0 else "down"}
