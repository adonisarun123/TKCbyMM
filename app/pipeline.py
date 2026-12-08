"""One run for one domain: Search Console -> crawl -> keyword clouds -> findings -> email."""
import threading
import traceback
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from jinja2 import Environment, FileSystemLoader, select_autoescape
from sqlalchemy import insert, select, update

from . import accounts
from .analysis.findings import KINDS, build_findings
from .analysis.keywords import build_clouds
from .config import BASE_DIR, settings
from .db import SessionLocal
from .models import Finding, Page, QueryRow, Run, utcnow
from .notify.email import EmailError, send_email
from .sources import crawler, gsc

_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="run")
_lock = threading.Lock()
_active: dict[int, int] = {}  # domain_id -> run_id

_email_templates = Environment(
    loader=FileSystemLoader(BASE_DIR / "app" / "templates"), autoescape=select_autoescape()
)


def is_running(domain_id: int) -> bool:
    return domain_id in _active


def start_run(domain_id: int, trigger: str, send_report: bool, note: str = "") -> tuple[int, bool]:
    """Queue a run. Returns (run_id, created); a domain only ever has one run in flight.

    `note` is written as the first line of the run log.
    """
    with _lock:
        if domain_id in _active:
            return _active[domain_id], False
        with SessionLocal() as session:
            run = Run(domain_id=domain_id, trigger=trigger, status="queued")
            session.add(run)
            session.commit()
            run_id = run.id
        _active[domain_id] = run_id
    _executor.submit(_execute, domain_id, run_id, send_report, note)
    return run_id, True


def recover_interrupted_runs() -> None:
    with SessionLocal() as session:
        session.execute(
            update(Run)
            .where(Run.status.in_(["queued", "running"]))
            .values(status="failed", error="Interrupted: the app restarted during this run.", finished_at=utcnow())
        )
        session.commit()


def _execute(domain_id: int, run_id: int, send_report: bool, note: str = "") -> None:
    try:
        with SessionLocal() as session:
            run = session.get(Run, run_id)
            domain = run.domain

            def log(message: str) -> None:
                stamp = datetime.now(timezone.utc).strftime("%H:%M:%S")
                run.log = f"{run.log or ''}[{stamp}] {message}\n"
                session.commit()

            run.status = "running"
            run.started_at = utcnow()
            session.commit()
            if note:
                log(note)
            try:
                _pipeline(session, run, domain, log)
                run.status = "done"
            except Exception as exc:  # noqa: BLE001 - any failure should end the run cleanly
                session.rollback()
                run.status = "failed"
                run.error = str(exc) or exc.__class__.__name__
                log("Run failed:\n" + traceback.format_exc(limit=4))
            run.finished_at = utcnow()
            session.commit()
            _maybe_email(session, run, domain, send_report, log)
    finally:
        with _lock:
            _active.pop(domain_id, None)


def _page_row(run_id: int, page: dict) -> dict:
    return {
        "run_id": run_id,
        "url": page["url"][:1000],
        "final_url": (page.get("final_url") or "")[:1000],
        "status_code": page.get("status_code", 0),
        "title": page.get("title", ""),
        "meta_description": page.get("meta_description", ""),
        "h1": page.get("h1", ""),
        "h1_count": page.get("h1_count", 0),
        "word_count": page.get("word_count", 0),
        "canonical": (page.get("canonical") or "")[:1000],
        "noindex": page.get("noindex", False),
        "schema_types": ", ".join(page.get("schema_types", [])),
        "question_headings": page.get("question_headings", 0),
        "error": page.get("error", ""),
    }


def _pipeline(session, run: Run, domain, log) -> None:
    warnings: list[str] = []
    rows: list[dict] = []
    queries: list[dict] = []
    page_stats: list[dict] = []
    previous: dict = {}
    totals = {"clicks": 0, "impressions": 0, "ctr": 0.0, "position": 0.0}
    previous_totals = None
    account_email = ""

    if domain.gsc_property:
        log(f"Fetching Search Console data for {domain.gsc_property} (last {domain.lookback_days} days)")
        try:
            account = None
            if domain.gsc_property != gsc.DEMO_PROPERTY:
                account = accounts.resolve_account(session, domain)
                account_email = account.email
                log(f"Using Search Console account {account.email}")
            perf = gsc.fetch_performance(account, domain.gsc_property, domain.lookback_days)
        except gsc.GSCError as exc:
            warnings.append(f"Search Console data was skipped: {exc}")
            log(f"Search Console skipped: {exc}")
        else:
            rows, previous = perf["rows"], perf["previous"]
            queries, page_stats = perf["queries"], perf["pages"]
            totals, previous_totals = perf["totals"], perf["previous_totals"]
            run.period_start, run.period_end = perf["start"], perf["end"]
            if rows:
                session.execute(insert(QueryRow), [{"run_id": run.id, **r} for r in rows])
            log(f"Search Console totals {perf['start']} to {perf['end']}: {totals['clicks']:,} clicks, "
                f"{totals['impressions']:,} impressions")
            log(f"Got {len(queries):,} named queries, {len(page_stats):,} pages and {len(rows):,} query/page rows")
    else:
        warnings.append("No Search Console property is set for this domain, so this report covers the crawl only.")
        log("No Search Console property set")

    log(f"Crawling {domain.site_url}")
    # Pages that get search impressions are crawled first when the sitemaps list more than the page limit.
    priority = [p["page"] for p in sorted(page_stats, key=lambda p: p["impressions"], reverse=True)]
    pages, sitemaps = crawler.crawl(domain.site_url, domain.sitemap_list, domain.max_pages, log, priority)
    ok_pages = sum(1 for p in pages if p["status_code"] == 200 and not p.get("blocked"))
    log(f"Crawled {len(pages)} pages ({ok_pages} read)")
    if pages:
        session.execute(insert(Page), [_page_row(run.id, p) for p in pages])
    if sitemaps["blocked"]:
        warnings.append(
            f"The site's firewall blocked the crawler ({sitemaps['blocked']}), so its pages couldn't be read. "
            "Checks that need page content were skipped, including the 'Searched, not on site' cloud. "
            "See the 'Crawler blocked' finding for how to let the crawler in."
        )
    if sitemaps["unique_urls"] > len(pages):
        warnings.append(
            f"The sitemaps list {sitemaps['unique_urls']:,} pages and {len(pages):,} were crawled, the limit set for this "
            "domain. Pages with search impressions went first, then an even share from every sitemap. "
            "Raise Max pages to crawl in the domain settings to cover more."
        )
    if sitemaps["truncated"]:
        warnings.append(f"This site has more than {crawler.MAX_SITEMAP_FILES:,} sitemap files or "
                        f"{crawler.MAX_SITEMAP_URLS:,} sitemap URLs; the rest were not read.")

    log("Building keyword clouds")
    run.clouds = build_clouds(pages, queries, domain.brand_list)

    log("Checking for issues")
    findings = build_findings(domain, rows, previous, pages, sitemaps, page_stats)
    if findings:
        session.execute(insert(Finding), [{"run_id": run.id, **f} for f in findings])

    severities = Counter(f["severity"] for f in findings)
    named_clicks = sum(q["clicks"] for q in queries)
    named_impressions = sum(q["impressions"] for q in queries)
    by_impressions = lambda item: item["impressions"]  # noqa: E731
    run.stats = {
        "pages_crawled": len(pages),
        "pages_ok": ok_pages,
        "queries": len(queries),
        # The property's own totals from Google, never a sum of query rows (see gsc.fetch_performance).
        "clicks": totals["clicks"],
        "impressions": totals["impressions"],
        "ctr": totals["ctr"],
        "position": totals["position"],
        "previous": previous_totals,
        "named_query_share": {
            "clicks": named_clicks / totals["clicks"] if totals["clicks"] else None,
            "impressions": named_impressions / totals["impressions"] if totals["impressions"] else None,
        },
        "top_queries": sorted(queries, key=by_impressions, reverse=True)[:50],
        "top_pages": sorted(page_stats, key=by_impressions, reverse=True)[:50],
        "findings": {s: severities.get(s, 0) for s in ("high", "medium", "low")},
        "by_kind": dict(Counter(f["kind"] for f in findings)),
        "gsc_account": account_email,
        "sitemaps": {
            "source": sitemaps["source"],
            "files": sitemaps["files"][:300],
            "file_count": len(sitemaps["files"]),
            "unique_urls": sitemaps["unique_urls"],
            "crawled": len(pages),
            "blocked": sitemaps["blocked"],
        },
        "warnings": warnings,
    }
    log(f"Finished with {len(findings)} findings ({severities.get('high', 0)} high priority)")


def _should_email(domain, run: Run, send_report: bool) -> bool:
    """Whether this run's report is meant to go out. Missing recipients are reported by _maybe_email."""
    if run.trigger == "manual":
        return send_report
    if domain.email_mode == "never":
        return False
    if domain.email_mode == "issues":
        return run.status == "failed" or (run.stats or {}).get("findings", {}).get("high", 0) > 0
    return True


def _maybe_email(session, run: Run, domain, send_report: bool, log) -> None:
    if not _should_email(domain, run, send_report):
        return
    if not domain.email_list:
        log("Email skipped: this domain has no alert emails (add them under Edit)")
        return
    if not settings.smtp_configured:
        log(f"Email skipped: {settings.smtp_problem} (see Settings)")
        return
    subject, html, text = render_report(session, run, domain)
    try:
        send_email(domain.email_list, subject, html, text)
        log(f"Report emailed to {', '.join(domain.email_list)}")
    except EmailError as exc:
        log(f"Email failed: {exc}")


def render_report(session, run: Run, domain) -> tuple[str, str, str]:
    findings = session.scalars(select(Finding).where(Finding.run_id == run.id).order_by(Finding.id)).all()
    counts = Counter(f.kind for f in findings)
    groups = [(KINDS[kind][0], KINDS[kind][1], n) for kind, n in counts.most_common()]
    top = [f for f in findings if f.severity == "high"][:10] or findings[:10]
    link = f"{settings.app_base_url}/domains/{domain.id}?run={run.id}"
    stats = run.stats or {}
    high = stats.get("findings", {}).get("high", 0)

    if run.status == "failed":
        subject = f"[Keyword Radar] {domain.name}: run failed"
    else:
        subject = f"[Keyword Radar] {domain.name}: {len(findings)} findings, {high} high priority"

    html = _email_templates.get_template("email_report.html").render(
        domain=domain, run=run, stats=stats, groups=groups, top=top, link=link
    )
    lines = [subject, "", f"Open the full report: {link}", ""]
    if run.status == "failed":
        lines.append(f"Error: {run.error}")
    else:
        lines += [f"Clicks: {stats.get('clicks', 0):,}   Impressions: {stats.get('impressions', 0):,}", ""]
        lines += [f"- {label} ({category}): {n}" for label, category, n in groups]
        lines += ["", "Top issues:"] + [f"- [{f.severity}] {f.title} {f.url}" for f in top]
    return subject, html, "\n".join(lines)
