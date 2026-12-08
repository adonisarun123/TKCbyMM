"""Google Search Console performance data, read through the Search Console API."""
from datetime import date, timedelta
from urllib.parse import quote

import requests

from . import google_auth

API_ROOT = "https://searchconsole.googleapis.com/webmasters/v3"
DEMO_PROPERTY = "demo"
ROW_LIMIT = 25_000


class GSCError(RuntimeError):
    pass


def _session(account):
    from google.auth.transport.requests import AuthorizedSession

    try:
        return AuthorizedSession(google_auth.credentials(account))
    except (google_auth.AuthError, ValueError) as exc:
        raise GSCError(str(exc)) from exc


def _request(session, account, method: str, url: str, prop: str = "", **kwargs) -> dict:
    from google.auth.exceptions import RefreshError, TransportError

    try:
        resp = session.request(method, url, **kwargs)
    except RefreshError as exc:
        reason = exc.args[0] if exc.args else str(exc)
        if account.kind == "service_account":
            raise GSCError(
                f"Google rejected the key for {account.email}; the key or the service account may have been "
                f"deleted or disabled. Upload a current key on the Search Console accounts page. ({reason})"
            ) from exc
        raise GSCError(
            f"Google no longer accepts the saved sign-in for {account.email}. "
            f"Reconnect it on the Search Console accounts page. ({reason})"
        ) from exc
    except (TransportError, requests.RequestException) as exc:
        raise GSCError(f"Couldn't reach Google: {exc}") from exc

    if resp.status_code == 200:
        return resp.json()
    try:
        message = resp.json().get("error", {}).get("message", resp.text)
    except ValueError:
        message = resp.text
    if resp.status_code == 403:
        fix = ("add it as a user on that property in Search Console" if account.kind == "service_account"
               else "connect a Google account that can see the property, or pick another account for this domain")
        raise GSCError(f"{account.email} has no access to '{prop}': {fix}. ({message})")
    raise GSCError(f"Search Console API error {resp.status_code}: {message}")


def list_properties(account) -> list[dict]:
    data = _request(_session(account), account, "GET", f"{API_ROOT}/sites", timeout=30)
    return sorted(
        ({"siteUrl": s.get("siteUrl", ""), "permissionLevel": s.get("permissionLevel", "")}
         for s in data.get("siteEntry", [])),
        key=lambda s: s["siteUrl"],
    )


def query(account, prop: str, start: date, end: date, dimensions: list[str], max_rows: int = 100_000) -> list[dict]:
    """Search Analytics rows. No dimensions gives one row with the property's totals.

    dataState "all" includes Google's preliminary data for the latest days, as the Search Console
    Performance report does, so the numbers line up with what people see there.
    """
    session = _session(account)
    url = f"{API_ROOT}/sites/{quote(prop, safe='')}/searchAnalytics/query"
    rows: list[dict] = []
    start_row = 0
    while start_row < max_rows:
        body = {
            "startDate": start.isoformat(),
            "endDate": end.isoformat(),
            "type": "web",
            "dataState": "all",
            "rowLimit": ROW_LIMIT,
            "startRow": start_row,
        }
        if dimensions:
            body["dimensions"] = dimensions
        batch = _request(session, account, "POST", url, prop, json=body, timeout=120).get("rows", [])
        rows.extend(batch)
        if len(batch) < ROW_LIMIT or not dimensions:
            break
        start_row += ROW_LIMIT
    return rows


def latest_data_date(account, prop: str) -> date:
    """The most recent complete day Search Console has data for (today is always partial)."""
    yesterday = date.today() - timedelta(days=1)
    days = [r["keys"][0] for r in query(account, prop, yesterday - timedelta(days=10), yesterday, ["date"])]
    return date.fromisoformat(max(days)) if days else yesterday - timedelta(days=2)


def _metrics(row: dict) -> dict:
    return {
        "clicks": int(row.get("clicks", 0)),
        "impressions": int(row.get("impressions", 0)),
        "ctr": float(row.get("ctr", 0.0)),
        "position": float(row.get("position", 0.0)),
    }


def _totals(rows: list[dict]) -> dict:
    return _metrics(rows[0]) if rows else {"clicks": 0, "impressions": 0, "ctr": 0.0, "position": 0.0}


def fetch_performance(account, prop: str, lookback_days: int) -> dict:
    """Everything a run needs from Search Console for the period, plus the period before it.

    totals:   the property's own totals, exactly as the Performance report shows them. Never add up
              query rows for these: Google leaves rare and private searches out of query-level data,
              and per-page data counts an impression once for every page of the site that showed.
    queries:  one row per named query (exact per-query numbers)
    pages:    one row per page (exact per-page numbers, anonymized searches included)
    rows:     query x page detail, for the per-page checks (low CTR, cannibalization)
    previous: impressions per query in the period before, for rising and declining queries
    """
    if prop == DEMO_PROPERTY:
        from ..demo import demo_performance

        return demo_performance(lookback_days)

    end = latest_data_date(account, prop)
    start = end - timedelta(days=lookback_days - 1)
    prev_end = start - timedelta(days=1)
    prev_start = prev_end - timedelta(days=lookback_days - 1)

    return {
        "start": start.isoformat(),
        "end": end.isoformat(),
        "totals": _totals(query(account, prop, start, end, [])),
        "previous_totals": _totals(query(account, prop, prev_start, prev_end, [])),
        "queries": [{"query": r["keys"][0], **_metrics(r)} for r in query(account, prop, start, end, ["query"])],
        "pages": [{"page": r["keys"][0], **_metrics(r)} for r in query(account, prop, start, end, ["page"])],
        "rows": [{"query": r["keys"][0], "page": r["keys"][1], **_metrics(r)}
                 for r in query(account, prop, start, end, ["query", "page"])],
        "previous": {r["keys"][0]: int(r.get("impressions", 0))
                     for r in query(account, prop, prev_start, prev_end, ["query"])},
    }
