"""Keyword Radar: configure client domains, run checks on demand or on a schedule, read the reports."""
import base64
import binascii
import csv
import io
import math
import re
import secrets
import zlib
from collections import Counter
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote_plus, unquote, urlparse

from fastapi import FastAPI, HTTPException, Request
from fastapi.exception_handlers import http_exception_handler
from starlette.exceptions import HTTPException as StarletteHTTPException
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from markupsafe import Markup, escape
from sqlalchemy import func, select

from . import accounts, demo, pipeline, scheduler
from .analysis.findings import CATEGORY_ORDER, KINDS, SEVERITY_ORDER
from .config import settings
from .db import SessionLocal, init_db
from .models import Domain, Finding, GoogleAccount, Page, QueryRow, Run, split_list, utcnow
from .notify.email import EmailError, send_email
from .sources import google_auth, gsc

APP_DIR = Path(__file__).resolve().parent
PUBLIC_PREFIXES = ("/demo-site", "/healthz")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
OAUTH_STATE_COOKIE = "kr_oauth_state"
MAX_KEY_FILE_BYTES = 100_000
MESSAGES = {
    "created": "Domain added. Click Run now for the first report, or wait for the schedule.",
    "saved": "Settings saved.",
    "deleted": "Domain deleted.",
    "already_running": "A run is already in progress for this domain, so you're looking at that one.",
    "running_cannot_delete": "Wait for the current run to finish before deleting this domain.",
    "account_removed": "Account removed. Domains that used it are back on Automatic.",
    "account_refreshed": "Property list refreshed.",
    "account_renamed": "Account renamed.",
    "google_cancelled": "Google sign-in was cancelled, so nothing was connected.",
    "google_state": "That sign-in link expired or didn't start here. Click Connect a Google account again.",
    "oauth_not_configured": "Google sign-in isn't set up yet. Follow the steps below first.",
}
DEFAULTS = {
    "name": "", "site_url": "", "gsc_property": "", "gsc_account_id": None, "sitemap_url": "", "brand_terms": "", "alert_emails": "",
    "schedule": "weekly", "schedule_day": "mon", "schedule_hour": 7, "email_mode": "always",
    "lookback_days": 28, "max_pages": 200, "min_impressions": 100, "thin_content_words": 300, "is_active": True,
}
CLOUD_TABS = [
    ("queries", "What people search", "Words and phrases from the queries the site appears for, sized by impressions. Brand terms are left out."),
    ("site", "What the site says", "Words and phrases the site's pages use most, with titles and headings counted extra."),
    ("gap", "Searched, not on site", "Search terms with impressions that never appear on any crawled page. These are content gaps."),
]


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    with SessionLocal() as session:
        accounts.import_env_service_account(session)
    pipeline.recover_interrupted_runs()
    scheduler.start()
    yield
    scheduler.shutdown()


app = FastAPI(title="Keyword Radar", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=APP_DIR / "static"), name="static")
templates = Jinja2Templates(directory=APP_DIR / "templates")


# --- Template helpers -----------------------------------------------------------

def _localtime(value) -> str:
    if not value:
        return ""
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(settings.tz).strftime("%d %b %Y, %H:%M")


def _shorturl(url: str) -> str:
    parts = urlparse(url or "")
    return (parts.path or "/") + (f"?{parts.query}" if parts.query else "")


def cloud_words(rows: list, unit: str) -> list[dict]:
    """Rows are [term, value, score]; size follows the real value (impressions or mentions)."""
    if not rows:
        return []
    top = max(r[1] for r in rows) or 1
    words = [{
        "term": term,
        "size": round(0.85 + 1.9 * math.sqrt(value / top), 2),
        # One hue, five steps: bigger words are also darker (lighter on dark backgrounds).
        "tier": 1 + min(4, int(5 * math.sqrt(value / top))),
        "label": f"{value:,} {unit}",
        "order": zlib.crc32(term[::-1].encode()),
    } for term, value, _score in rows]
    return sorted(words, key=lambda w: w["order"])  # stable "shuffle" so the cloud isn't a sorted list


HEALTH = {
    "none": "Not run yet",
    "running": "Running",
    "failed": "Last run failed",
    "high": "High-priority issues",
    "medium": "Medium-priority issues",
    "ok": "No major issues",
}


def health(run) -> str:
    """One word for how a domain's latest run went, used for the status dots."""
    if run is None:
        return "none"
    if run.status in ("queued", "running"):
        return "running"
    if run.status == "failed":
        return "failed"
    found = (run.stats or {}).get("findings", {})
    if found.get("high"):
        return "high"
    if found.get("medium"):
        return "medium"
    return "ok"


def _compact(value) -> str:
    """Stat-tile numbers: 1,284 / 12.9K / 392K / 4.2M (exact below 10,000)."""
    value = float(value or 0)
    if abs(value) < 10_000:
        return f"{int(round(value)):,}"
    for size, suffix in ((1e3, "K"), (1e6, "M"), (1e9, "B")):
        scaled = value / size
        text = f"{scaled:.1f}" if abs(scaled) < 100 else f"{scaled:.0f}"
        # 999,960 rounds to "1000K": step up to "1M" instead.
        if abs(float(text)) < 1000 or suffix == "B":
            return text.removesuffix(".0") + suffix


def _ago(value) -> str:
    if not value:
        return ""
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    now = datetime.now(timezone.utc)
    seconds = (now - value).total_seconds()
    local, today = value.astimezone(settings.tz), now.astimezone(settings.tz)
    if seconds < 60:
        return "Just now"
    if seconds < 3600:
        return f"{int(seconds // 60)} min ago"
    days = (today.date() - local.date()).days
    if days == 0:
        return f"Today, {local:%H:%M}"
    if days == 1:
        return f"Yesterday, {local:%H:%M}"
    if days < 7:
        return f"{local:%A}, {local:%H:%M}"
    return local.strftime("%d %b %Y")


def _isodate(value: str) -> str:
    """2026-11-08 -> 8 Nov 2026."""
    try:
        day = datetime.strptime(value or "", "%Y-%m-%d")
    except ValueError:
        return value or ""
    return f"{day.day} {day:%b %Y}"


def _host(url: str) -> str:
    host = urlparse(url or "").netloc or (url or "")
    return host[4:] if host.startswith("www.") else host


def _crumbs(url: str) -> str:
    """https://www.site.com/registers/west-bengal/ -> site.com › registers › west-bengal, as a search result shows it."""
    parts = urlparse(url or "")
    host = parts.netloc[4:] if parts.netloc.startswith("www.") else parts.netloc
    if not host:
        return url or ""
    segments = [unquote(s) for s in parts.path.split("/") if s]
    if len(segments) > 3:
        segments = [segments[0], "…", segments[-1]]
    return " › ".join([host, *segments])


def _mark_query(title: str, query: str) -> Markup:
    """Links the search term inside a finding's title to Google's live results for it."""
    title = title or ""
    quoted = f'"{query}"'
    if query and quoted in title:
        before, _, after = title.partition(quoted)
        link = (f'<a class="q" href="https://www.google.com/search?q={quote_plus(query)}" target="_blank" '
                f'rel="noopener noreferrer" title="See Google\'s results for this search">{escape(query)}</a>')
        return Markup(f"{escape(before)}“{link}”{escape(after)}")
    return escape(title)


def _url_key(url: str) -> str:
    """Matches a page across http/https, www and a trailing slash."""
    parts = urlparse(url or "")
    host = parts.netloc.lower().removeprefix("www.")
    return host + (parts.path.rstrip("/") or "") + (f"?{parts.query}" if parts.query else "")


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


def _page_titles(session, run_id: int) -> dict[str, str]:
    """Titles of the pages a run crawled, keyed by _url_key."""
    titles: dict[str, str] = {}
    for url, final_url, title in session.execute(
        select(Page.url, Page.final_url, Page.title).where(Page.run_id == run_id, Page.title != "")
    ):
        for u in (url, final_url):
            if u:
                titles.setdefault(_url_key(u), title.strip())
    return titles


def top_bars(rows: list, unit: str, limit: int = 15) -> list[dict]:
    if not rows:
        return []
    rows = sorted(rows, key=lambda r: r[1], reverse=True)[:limit]
    top = rows[0][1] or 1
    return [{"term": t, "pct": round(100 * v / top, 1), "label": f"{v:,} {unit}"} for t, v, _s in rows]


def change(current, previous, lower_is_better: bool = False, absolute: bool = False) -> dict | None:
    """Change against the previous period, for the report tiles. Green means better."""
    if current is None or not previous:
        return None
    diff = current - previous if absolute else (current - previous) / previous
    if abs(diff) < (0.05 if absolute else 0.005):
        return {"text": "No change", "cls": "flat", "dir": "flat"}
    better = diff < 0 if lower_is_better else diff > 0
    text = f"{abs(diff):.1f}" if absolute else f"{abs(diff):.0%}"
    return {"text": text, "cls": "good" if better else "bad", "dir": "up" if diff > 0 else "down"}


templates.env.filters["localtime"] = _localtime
templates.env.filters["shorturl"] = _shorturl
templates.env.filters["num"] = lambda v: f"{int(v or 0):,}"
templates.env.filters["pct"] = lambda v: f"{(v or 0):.1%}"
templates.env.filters["pct0"] = lambda v: f"{(v or 0):.0%}"
templates.env.filters["compact"] = _compact
templates.env.filters["ago"] = _ago
templates.env.filters["host"] = _host
templates.env.filters["isodate"] = _isodate
templates.env.filters["crumbs"] = _crumbs
templates.env.filters["mark_query"] = _mark_query
templates.env.globals.update(
    schedule_label=scheduler.schedule_label, cloud_words=cloud_words, top_bars=top_bars, change=change,
    health=health, HEALTH=HEALTH, KIND_LABELS={kind: v[0] for kind, v in KINDS.items()}, RANK_SLOTS=RANK_SLOTS,
    DAYS=scheduler.DAYS, CLOUD_TABS=CLOUD_TABS,
    # Changes whenever a static file changes, so browsers never keep a stale stylesheet.
    asset_version=int(max(p.stat().st_mtime for p in (APP_DIR / "static").iterdir())),
)


def render(request: Request, name: str, **context) -> HTMLResponse:
    context.setdefault("flash", MESSAGES.get(request.query_params.get("msg", "")))
    context.setdefault("current_domain", None)
    context.setdefault("nav_domains", _nav_domains())
    context.setdefault("app_user", settings.app_username if settings.app_password else "")
    return templates.TemplateResponse(request, name, context)


def _nav_domains() -> list[dict]:
    """Every domain with the health of its latest run, for the sidebar."""
    with SessionLocal() as session:
        latest = select(func.max(Run.id)).group_by(Run.domain_id)
        runs = {row.domain_id: row for row in session.execute(
            select(Run.domain_id, Run.status, Run.stats).where(Run.id.in_(latest)))}
        return [{"id": d.id, "name": d.name, "health": health(runs.get(d.id))}
                for d in session.scalars(select(Domain).order_by(Domain.name))]


@app.exception_handler(StarletteHTTPException)
async def http_error_page(request: Request, exc: StarletteHTTPException):
    """Friendly pages for people; the JSON API and other clients keep FastAPI's JSON errors."""
    wants_html = "text/html" in request.headers.get("accept", "")
    if not wants_html or request.url.path.startswith("/api/") or exc.status_code not in (404, 405):
        return await http_exception_handler(request, exc)
    response = render(request, "error.html", status=exc.status_code, detail=exc.detail, nav="")
    response.status_code = exc.status_code
    return response


# --- Access control ---------------------------------------------------------------

@app.middleware("http")
async def basic_auth(request: Request, call_next):
    if settings.app_password and not request.url.path.startswith(PUBLIC_PREFIXES):
        ok = False
        header = request.headers.get("authorization", "")
        if header.lower().startswith("basic "):
            try:
                user, _, password = base64.b64decode(header[6:]).decode().partition(":")
                ok = secrets.compare_digest(user.encode(), settings.app_username.encode()) and \
                    secrets.compare_digest(password.encode(), settings.app_password.encode())
            except (binascii.Error, UnicodeDecodeError):
                ok = False
        if not ok:
            return Response("Sign in required", 401, {"WWW-Authenticate": 'Basic realm="Keyword Radar"'})
    return await call_next(request)


# --- Domains ------------------------------------------------------------------------

def _get_domain(session, domain_id: int) -> Domain:
    domain = session.get(Domain, domain_id)
    if not domain:
        raise HTTPException(404, "Domain not found")
    return domain


def _normalize_site_url(value: str) -> str:
    value = (value or "").strip()
    if not value:
        return ""
    if not re.match(r"^https?://", value, re.I):
        value = "https://" + value
    parts = urlparse(value)
    return value if parts.path else value + "/"


def _parse_domain_form(form) -> tuple[dict, list[str]]:
    def number(key, default, low, high):
        try:
            return max(low, min(high, int(form.get(key, default))))
        except (TypeError, ValueError):
            return default

    def choice(key, options, default):
        value = form.get(key, default)
        return value if value in options else default

    values = {
        "name": form.get("name", "").strip(),
        "site_url": _normalize_site_url(form.get("site_url", "")),
        "gsc_property": form.get("gsc_property", "").strip(),
        "gsc_account_id": _account_id(form.get("gsc_account_id", "")),
        "sitemap_url": "\n".join(dict.fromkeys(split_list(form.get("sitemap_url", "")))),
        "brand_terms": ", ".join(split_list(form.get("brand_terms", ""))),
        "alert_emails": ", ".join(split_list(form.get("alert_emails", ""))),
        "schedule": choice("schedule", ("off", "daily", "weekly"), "weekly"),
        "schedule_day": choice("schedule_day", [d for d, _ in scheduler.DAYS], "mon"),
        "schedule_hour": number("schedule_hour", 7, 0, 23),
        "email_mode": choice("email_mode", ("always", "issues", "never"), "always"),
        "lookback_days": number("lookback_days", 28, 7, 90),
        "max_pages": number("max_pages", 200, 1, 5000),
        "min_impressions": number("min_impressions", 100, 1, 1_000_000),
        "thin_content_words": number("thin_content_words", 300, 0, 5000),
        "is_active": form.get("is_active") == "on",
    }
    errors = []
    if not values["name"]:
        errors.append("Enter a name for the domain.")
    site = urlparse(values["site_url"])
    if not values["site_url"] or not site.netloc:
        errors.append("Enter the site URL, for example https://www.client.com/.")
    bad_sitemaps = [u for u in split_list(values["sitemap_url"]) if not u.startswith(("http://", "https://"))]
    if bad_sitemaps:
        errors.append(f"Sitemap URLs must start with http:// or https://: {', '.join(bad_sitemaps)}")
    bad = [e for e in split_list(values["alert_emails"]) if not EMAIL_RE.match(e)]
    if bad:
        errors.append(f"These email addresses don't look right: {', '.join(bad)}")
    return values, errors


def _account_id(value: str) -> int | None:
    """A connected account's id from the form, or None for Automatic (also when it no longer exists)."""
    if not str(value).isdigit():
        return None
    with SessionLocal() as session:
        return int(value) if session.get(GoogleAccount, int(value)) else None


def _domain_form(request: Request, values: dict, errors: list[str], domain_id: int | None = None):
    # Suggestions come from each account's saved property list, so the form never waits on Google.
    with SessionLocal() as session:
        connected = accounts.all_accounts(session)
    properties = sorted(
        {(p["siteUrl"], a.email) for a in connected for p in a.properties or []}, key=lambda p: p[0]
    )
    return render(request, "domain_form.html", v=values, errors=errors, domain_id=domain_id,
                  accounts=connected, properties=properties, nav="domains", current_domain=domain_id)


@app.get("/", response_class=HTMLResponse)
def dashboard(request: Request):
    with SessionLocal() as session:
        rows = []
        for domain in session.scalars(select(Domain).order_by(Domain.name)):
            last = session.scalars(
                select(Run).where(Run.domain_id == domain.id).order_by(Run.id.desc()).limit(1)
            ).first()
            rows.append({"domain": domain, "last_run": last, "next_run": scheduler.next_run(domain.id),
                         "ranks": rank_profile(last)})
    busy = any(r["last_run"] and r["last_run"].status in ("queued", "running") for r in rows)
    return render(request, "dashboard.html", rows=rows, busy=busy, setup=_setup_issues(rows),
                  portfolio=_portfolio(rows), nav="domains")


def _portfolio(rows: list[dict]) -> dict:
    """Totals across every domain's latest finished report, for the dashboard tiles."""
    for r in rows:
        r["health"] = health(r["last_run"])
    stats = [r["last_run"].stats or {} for r in rows if r["last_run"] and r["last_run"].status == "done"]
    compared = [s for s in stats if s.get("previous")]
    next_runs = [r["next_run"] for r in rows if r["next_run"]]
    return {
        "domains": len(rows),
        "reported": len(stats),
        "clicks": sum(s.get("clicks", 0) for s in stats),
        "impressions": sum(s.get("impressions", 0) for s in stats),
        # Deltas only over domains that have a previous period to compare with.
        "clicks_now": sum(s.get("clicks", 0) for s in compared),
        "clicks_before": sum(s["previous"].get("clicks", 0) for s in compared),
        "impressions_now": sum(s.get("impressions", 0) for s in compared),
        "impressions_before": sum(s["previous"].get("impressions", 0) for s in compared),
        "high": sum(s.get("findings", {}).get("high", 0) for s in stats),
        "medium": sum(s.get("findings", {}).get("medium", 0) for s in stats),
        "low": sum(s.get("findings", {}).get("low", 0) for s in stats),
        "attention": sum(1 for r in rows if r["health"] in ("high", "failed")),
        "next_run": min(next_runs) if next_runs else None,
    }


def _setup_issues(rows: list[dict]) -> list[dict]:
    """Things that stop scheduled reports from reaching anyone, or stop a crawl, shown on the dashboard."""
    issues = []
    emailing = [r["domain"] for r in rows
                if r["domain"].is_active and r["domain"].schedule != "off" and r["domain"].email_mode != "never"]
    if emailing and settings.smtp_problem:
        issues.append({"text": f"Scheduled reports can't be emailed. {settings.smtp_problem}",
                       "links": [("Settings", "/settings")]})
    missing = [d for d in emailing if not d.email_list]
    if missing:
        issues.append({"text": "No alert emails set, so scheduled reports go to nobody:",
                       "links": [(d.name, f"/domains/{d.id}/edit") for d in missing]})
    blocked = [r["domain"] for r in rows
               if r["last_run"] and ((r["last_run"].stats or {}).get("sitemaps") or {}).get("blocked")]
    if blocked:
        issues.append({"text": "The site's firewall blocks the crawler, so page checks were skipped:",
                       "links": [(d.name, f"/domains/{d.id}") for d in blocked]})
    return issues


@app.get("/domains/new", response_class=HTMLResponse)
def new_domain(request: Request):
    return _domain_form(request, dict(DEFAULTS), [])


@app.post("/domains")
async def create_domain(request: Request):
    values, errors = _parse_domain_form(await request.form())
    if errors:
        return _domain_form(request, values, errors)
    with SessionLocal() as session:
        domain = Domain(**values)
        session.add(domain)
        session.commit()
        scheduler.sync_domain(domain)
        return RedirectResponse(f"/domains/{domain.id}?msg=created", status_code=303)


@app.get("/domains/{domain_id}/edit", response_class=HTMLResponse)
def edit_domain(request: Request, domain_id: int):
    with SessionLocal() as session:
        domain = _get_domain(session, domain_id)
        values = {key: getattr(domain, key) for key in DEFAULTS}
    return _domain_form(request, values, [], domain_id)


@app.post("/domains/{domain_id}/edit")
async def update_domain(request: Request, domain_id: int):
    values, errors = _parse_domain_form(await request.form())
    if errors:
        return _domain_form(request, values, errors, domain_id)
    with SessionLocal() as session:
        domain = _get_domain(session, domain_id)
        before = scheduler.schedule_key(domain)
        for key, value in values.items():
            setattr(domain, key, value)
        if scheduler.schedule_key(domain) != before:
            domain.schedule_set_at = utcnow()
        session.commit()
        scheduler.sync_domain(domain)
    return RedirectResponse(f"/domains/{domain_id}?msg=saved", status_code=303)


@app.post("/domains/{domain_id}/delete")
def delete_domain(domain_id: int):
    if pipeline.is_running(domain_id):
        return RedirectResponse(f"/domains/{domain_id}?msg=running_cannot_delete", status_code=303)
    with SessionLocal() as session:
        session.delete(_get_domain(session, domain_id))
        session.commit()
    scheduler.remove_domain(domain_id)
    return RedirectResponse("/?msg=deleted", status_code=303)


@app.post("/domains/{domain_id}/run")
async def run_domain(request: Request, domain_id: int):
    form = await request.form()
    with SessionLocal() as session:
        _get_domain(session, domain_id)
    run_id, created = pipeline.start_run(domain_id, "manual", send_report=form.get("email") == "on")
    suffix = "" if created else "&msg=already_running"
    return RedirectResponse(f"/domains/{domain_id}?run={run_id}{suffix}", status_code=303)


def _group_findings(findings: list[Finding]) -> list[dict]:
    groups: dict[str, dict] = {}
    for f in findings:
        label, category, advice = KINDS[f.kind]
        group = groups.setdefault(f.kind, {"kind": f.kind, "label": label, "category": category,
                                           "advice": advice, "severity": "low", "items": [],
                                           "counts": {"high": 0, "medium": 0, "low": 0}})
        group["items"].append(f)
        group["counts"][f.severity] = group["counts"].get(f.severity, 0) + 1
        if SEVERITY_ORDER[f.severity] < SEVERITY_ORDER[group["severity"]]:
            group["severity"] = f.severity
    return sorted(groups.values(), key=lambda g: (
        SEVERITY_ORDER[g["severity"]], CATEGORY_ORDER.index(g["category"]), -len(g["items"])))


@app.get("/domains/{domain_id}", response_class=HTMLResponse)
def domain_detail(request: Request, domain_id: int):
    with SessionLocal() as session:
        domain = _get_domain(session, domain_id)
        runs = session.scalars(
            select(Run).where(Run.domain_id == domain_id).order_by(Run.id.desc()).limit(50)
        ).all()
        wanted = request.query_params.get("run", "")
        run = next((r for r in runs if str(r.id) == wanted), None)
        if run is None and wanted.isdigit():
            older = session.get(Run, int(wanted))
            run = older if older and older.domain_id == domain_id else None
        run = run or (runs[0] if runs else None)
        account = session.get(GoogleAccount, domain.gsc_account_id) if domain.gsc_account_id else None
        account_label = account.email if account else "automatic"

        findings, top_queries, top_pages = [], [], []
        if run and run.status == "done":
            findings = session.scalars(select(Finding).where(Finding.run_id == run.id).order_by(Finding.id)).all()
            titles = _page_titles(session, run.id)
            top_pages = [dict(p, title=titles.get(_url_key(p.get("page", "")), ""))
                         for p in (run.stats or {}).get("top_pages", [])[:25]]
            # Newer runs store Google's exact per-query numbers; older ones only have query x page rows.
            top_queries = (run.stats or {}).get("top_queries", [])[:25]
            impressions = func.sum(QueryRow.impressions)
            for query, clicks, imps, pos_weight in [] if top_queries else session.execute(
                select(QueryRow.query, func.sum(QueryRow.clicks), impressions,
                       func.sum(QueryRow.position * QueryRow.impressions))
                .where(QueryRow.run_id == run.id).group_by(QueryRow.query)
                .order_by(impressions.desc()).limit(25)
            ):
                top_queries.append({"query": query, "clicks": clicks, "impressions": imps,
                                    "ctr": clicks / imps if imps else 0, "position": pos_weight / imps if imps else 0})

    ranks = rank_profile(run)
    return render(
        request, "domain_detail.html", d=domain, runs=runs, run=run, groups=_group_findings(findings),
        category_counts=Counter(f.category for f in findings), categories=CATEGORY_ORDER,
        total_findings=len(findings), top_queries=top_queries, top_pages=top_pages, next_run=scheduler.next_run(domain_id),
        running=pipeline.is_running(domain_id), account_label=account_label, nav="domains",
        current_domain=domain_id, priorities=_priorities(findings),
        ranks=ranks, positions=ranks["positions"] if ranks else {},
    )


def _priorities(findings: list[Finding], limit: int = 6) -> list[Finding]:
    """The most urgent findings for the report overview: high first, then by impressions."""
    ranked = sorted(findings, key=lambda f: (SEVERITY_ORDER[f.severity], -(f.impressions or 0), f.id))
    return ranked[:limit]


@app.get("/api/runs/{run_id}")
def run_status(run_id: int):
    with SessionLocal() as session:
        run = session.get(Run, run_id)
        if not run:
            raise HTTPException(404, "Run not found")
        return JSONResponse({"id": run.id, "status": run.status, "log": run.log, "error": run.error})


@app.get("/runs/{run_id}/findings.csv")
def findings_csv(run_id: int):
    with SessionLocal() as session:
        run = session.get(Run, run_id)
        if not run:
            raise HTTPException(404, "Run not found")
        domain_name = run.domain.name
        findings = session.scalars(select(Finding).where(Finding.run_id == run_id).order_by(Finding.id)).all()
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["Severity", "Category", "Issue type", "Issue", "Details", "Query", "Impressions", "URL", "What to do"])
    for f in findings:
        writer.writerow([f.severity, f.category, KINDS[f.kind][0], f.title, f.detail, f.query,
                         f.impressions, f.url, KINDS[f.kind][2]])
    slug = re.sub(r"[^a-z0-9]+", "-", domain_name.lower()).strip("-") or "domain"
    return Response(
        "﻿" + buffer.getvalue(),  # BOM so Excel opens it as UTF-8
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{slug}-run-{run_id}-findings.csv"'},
    )


# --- Settings -------------------------------------------------------------------------

def _settings_page(request: Request, test_result: tuple[bool, str] | None = None):
    with SessionLocal() as session:
        connected = accounts.all_accounts(session)
    return render(request, "settings.html", s=settings, accounts=connected, test_result=test_result,
                  tz_name=str(settings.tz), nav="settings")


@app.get("/settings", response_class=HTMLResponse)
def settings_page(request: Request):
    return _settings_page(request)


@app.post("/settings/test-email", response_class=HTMLResponse)
async def test_email(request: Request):
    to = (await request.form()).get("to", "").strip()
    if not EMAIL_RE.match(to):
        return _settings_page(request, (False, "Enter a valid email address."))
    try:
        send_email([to], "[Keyword Radar] Test email",
                   "<p>Keyword Radar can send email. Alerts will arrive like this one.</p>",
                   "Keyword Radar can send email. Alerts will arrive like this one.")
    except EmailError as exc:
        return _settings_page(request, (False, str(exc)))
    return _settings_page(request, (True, f"Test email sent to {to}."))


# --- Search Console accounts -------------------------------------------------------------

def _get_account(session, account_id: int) -> GoogleAccount:
    account = session.get(GoogleAccount, account_id)
    if not account:
        raise HTTPException(404, "Account not found")
    return account


def _accounts_page(request: Request, error: str | None = None, status_code: int = 200):
    with SessionLocal() as session:
        connected = accounts.all_accounts(session)
        usage = Counter(d.gsc_account_id for d in session.scalars(select(Domain)) if d.gsc_account_id)
    note = None
    added = request.query_params.get("added", "")
    account = next((a for a in connected if str(a.id) == added), None)
    if account and account.last_error:
        error = f"{account.email} was saved, but its properties couldn't be listed: {account.last_error}"
    elif account:
        note = f"Connected {account.email}. It can read {len(account.properties or [])} Search Console properties."
    response = render(request, "accounts.html", accounts=connected, usage=usage, note=note, error=error,
                      oauth_ready=settings.oauth_configured, redirect_uri=settings.oauth_redirect_uri,
                      nav="accounts")
    response.status_code = status_code
    return response


@app.get("/accounts", response_class=HTMLResponse)
def accounts_page(request: Request):
    return _accounts_page(request)


@app.post("/accounts/google/start")
def google_start():
    if not settings.oauth_configured:
        return RedirectResponse("/accounts?msg=oauth_not_configured", status_code=303)
    state = secrets.token_urlsafe(24)
    response = RedirectResponse(google_auth.authorization_url(state), status_code=303)
    # Lax still sends the cookie when Google redirects back with a top-level GET.
    response.set_cookie(OAUTH_STATE_COOKIE, state, max_age=600, httponly=True, samesite="lax",
                        secure=settings.app_base_url.startswith("https://"))
    return response


@app.get("/accounts/google/callback", response_class=HTMLResponse)
def google_callback(request: Request, code: str = "", state: str = "", error: str = ""):
    expected = request.cookies.get(OAUTH_STATE_COOKIE, "")
    if error:
        target = "/accounts?msg=google_cancelled"
    elif not (state and expected and secrets.compare_digest(state, expected)):
        target = "/accounts?msg=google_state"
    else:
        try:
            email, refresh_token = google_auth.exchange_code(code)
        except google_auth.AuthError as exc:
            response = _accounts_page(request, error=str(exc), status_code=400)
            response.delete_cookie(OAUTH_STATE_COOKIE)
            return response
        with SessionLocal() as session:
            account = accounts.save_account(session, "oauth", "", email, {"refresh_token": refresh_token})
            target = f"/accounts?added={account.id}"
    response = RedirectResponse(target, status_code=303)
    response.delete_cookie(OAUTH_STATE_COOKIE)
    return response


@app.post("/accounts/service-account", response_class=HTMLResponse)
async def add_service_account(request: Request):
    form = await request.form()
    upload = form.get("key_file")
    if not getattr(upload, "filename", ""):
        return _accounts_page(request, error="Choose the service account's JSON key file.", status_code=400)
    raw = await upload.read(MAX_KEY_FILE_BYTES + 1)
    if len(raw) > MAX_KEY_FILE_BYTES:
        return _accounts_page(request, error="That file is too large to be a key file.", status_code=400)
    try:
        info = google_auth.parse_service_account_key(raw)
    except google_auth.AuthError as exc:
        return _accounts_page(request, error=str(exc), status_code=400)
    with SessionLocal() as session:
        account = accounts.save_account(
            session, "service_account", form.get("name", "").strip()[:200], info["client_email"], info
        )
        account_id = account.id
    return RedirectResponse(f"/accounts?added={account_id}", status_code=303)


@app.post("/accounts/{account_id}/refresh")
def refresh_account(account_id: int):
    with SessionLocal() as session:
        accounts.refresh_properties(session, _get_account(session, account_id))
    return RedirectResponse("/accounts?msg=account_refreshed", status_code=303)


@app.post("/accounts/{account_id}/rename")
async def rename_account(request: Request, account_id: int):
    name = (await request.form()).get("name", "").strip()[:200]
    with SessionLocal() as session:
        account = _get_account(session, account_id)
        if name:
            account.name = name
            session.commit()
    return RedirectResponse("/accounts?msg=account_renamed", status_code=303)


@app.post("/accounts/{account_id}/delete")
def remove_account(account_id: int):
    with SessionLocal() as session:
        accounts.delete_account(session, _get_account(session, account_id))
    return RedirectResponse("/accounts?msg=account_removed", status_code=303)


# --- Demo -------------------------------------------------------------------------------

@app.post("/demo")
def create_demo():
    with SessionLocal() as session:
        domain = session.scalars(select(Domain).where(Domain.gsc_property == gsc.DEMO_PROPERTY)).first()
        if not domain:
            domain = Domain(
                name=demo.NAME, site_url=demo.base_url(), sitemap_url=demo.base_url() + "sitemap.xml",
                gsc_property=gsc.DEMO_PROPERTY, brand_terms="bright smile", schedule="off",
                min_impressions=100, thin_content_words=200,
            )
            session.add(domain)
            session.commit()
        domain_id = domain.id
    run_id, _ = pipeline.start_run(domain_id, "manual", send_report=False)
    return RedirectResponse(f"/domains/{domain_id}?run={run_id}", status_code=303)


@app.get("/demo-site/{slug:path}", response_class=HTMLResponse)
def demo_page(slug: str):
    sitemap = demo.sitemap_file(slug)
    if sitemap:
        return Response(sitemap[0], media_type=sitemap[1])
    html = demo.render_page(slug)
    if html is None:
        return HTMLResponse("<h1>Not found</h1>", status_code=404)
    return HTMLResponse(html)


@app.get("/healthz")
def healthz():
    return {"ok": True}
