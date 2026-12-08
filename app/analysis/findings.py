"""Rules that turn Search Console data and crawl results into actionable findings."""
import re
from collections import Counter, defaultdict
from urllib.parse import urlparse

from .text import content_tokens, matches_any

# kind: (label, category, what to do about it)
KINDS = {
    "low_ctr": ("Low click-through rate", "SEO",
                "Rewrite the title tag and meta description to match what searchers want: lead with the benefit, add a number or price."),
    "striking_distance": ("Striking distance (positions 8-20)", "SEO",
                          "Strengthen the ranking page: cover the topic more fully, answer related questions and link to it from strong pages."),
    "cannibalization": ("Keyword cannibalization", "SEO",
                        "Pick one page to own this query. Merge or differentiate the others and point internal links at the main page."),
    "content_gap": ("Content gap", "SEO",
                    "No page covers this search well. Create a dedicated page or section that targets it."),
    "answer_gap": ("Answer gap", "AEO",
                   "Add a question heading with a short, direct answer near the top of the page, plus an FAQ block with FAQPage schema."),
    "no_schema": ("No structured data", "AEO",
                  "Add JSON-LD schema (Organization, LocalBusiness, Article, Service or FAQPage as relevant) so search and AI engines understand the page."),
    "rising_query": ("Rising query", "Trend",
                     "Demand is growing. Make sure a strong page targets this query."),
    "declining_query": ("Declining query", "Trend",
                        "Impressions dropped sharply. Check rankings, recent page changes and competitor pages."),
    "crawler_blocked": ("Crawler blocked by the site's firewall", "Technical",
                        "Let the crawler in. On Vercel: open the project's Firewall and add a custom rule that "
                        "bypasses requests carrying the crawler's secret header (CRAWLER_HEADER in .env), or turn off "
                        "Attack Challenge Mode if it was left on. On Cloudflare: Security > WAF > a custom rule with the "
                        "Skip action for that header. Page content is read again on the next run."),
    "http_error": ("Broken page", "Technical",
                   "Fix the page or redirect it, and remove it from the sitemap and internal links."),
    "sitemap_error": ("Sitemap can't be read", "Technical",
                      "Fix the sitemap so it loads as valid XML with HTTP 200, or remove it from the sitemap index "
                      "and robots.txt. Search engines can't use URLs listed only in a broken sitemap."),
    "not_in_sitemap": ("Ranking page missing from sitemaps", "Technical",
                       "Add the page to a sitemap so search engines recrawl it reliably, unless it shouldn't be indexed."),
    "noindex": ("Noindex page in sitemap", "Technical",
                "Remove noindex pages from the sitemap, or remove the noindex tag if the page should rank."),
    "missing_title": ("Missing title tag", "Technical", "Add a unique, descriptive title tag."),
    "duplicate_title": ("Duplicate title tags", "Technical", "Give each page its own title that matches its main topic."),
    "missing_meta": ("Missing meta description", "Technical",
                     "Write a meta description that answers the search and invites the click."),
    "missing_h1": ("Missing H1", "Technical", "Add one H1 that states the page's main topic."),
    "multiple_h1": ("Multiple H1s", "Technical", "Keep one H1 per page and turn the others into H2s."),
    "thin_content": ("Thin content", "Technical",
                     "Expand the page with useful detail, or merge it into a stronger page."),
}
CATEGORY_ORDER = ["SEO", "AEO", "Trend", "Technical"]
SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2}

# Rough average organic CTR by position. Real curves vary by industry and SERP features.
EXPECTED_CTR = {1: 0.27, 2: 0.15, 3: 0.10, 4: 0.07, 5: 0.055, 6: 0.045, 7: 0.035, 8: 0.03, 9: 0.025, 10: 0.02}
QUESTION_QUERY = re.compile(
    r"^(how|what|why|when|where|which|who|can|does|do|is|are|should|will)\b|\bvs\.?\b|\bversus\b", re.I
)
MAX_PER_KIND = 200


def normalize_url(url: str) -> str:
    parts = urlparse(url)
    return f"{parts.netloc.lower()}{parts.path.rstrip('/')}"


def url_key(url: str) -> str:
    """Like normalize_url, but keeps the query string: '?page=2' is a different URL in a sitemap."""
    parts = urlparse(url.split("#", 1)[0])
    return f"{parts.netloc.lower()}{parts.path.rstrip('/')}" + (f"?{parts.query}" if parts.query else "")


def _aggregate(rows: list[dict]) -> dict:
    by_query: dict = defaultdict(lambda: {"impressions": 0, "clicks": 0, "pos_weight": 0.0, "pages": Counter()})
    for row in rows:
        q = by_query[row["query"]]
        q["impressions"] += row["impressions"]
        q["clicks"] += row["clicks"]
        q["pos_weight"] += row["position"] * row["impressions"]
        q["pages"][row["page"]] += row["impressions"]
    for q in by_query.values():
        q["position"] = q["pos_weight"] / q["impressions"] if q["impressions"] else 0.0
    return by_query


def _coverage(query: str, page: dict | None) -> float | None:
    """Share of the query's words that appear on the page."""
    if not page or not page.get("text"):
        return None
    wanted = content_tokens(query)
    if not wanted:
        return None
    have = page.get("_tokens")
    if have is None:
        have = page["_tokens"] = content_tokens(" ".join([*page.get("headings", []), page["text"]]))
    return len(wanted & have) / len(wanted)


def build_findings(domain, rows: list[dict], previous: dict, pages: list[dict], sitemaps: dict | None = None,
                   page_stats: list[dict] | None = None) -> list[dict]:
    min_imp = max(1, domain.min_impressions)
    brand = domain.brand_list
    findings: list[dict] = []

    def add(kind, severity, title, detail, url="", query="", impressions=0):
        findings.append({
            "kind": kind, "category": KINDS[kind][1], "severity": severity, "title": title,
            "detail": detail, "url": url, "query": query, "impressions": int(impressions),
        })

    def weight(imps):
        return "high" if imps >= 5 * min_imp else "medium"

    page_index = {}
    for page in pages:
        page_index[normalize_url(page["url"])] = page
        page_index.setdefault(normalize_url(page.get("final_url") or page["url"]), page)

    # --- Search Console rules -------------------------------------------------
    for row in rows:
        imps, pos = row["impressions"], row["position"]
        if imps < min_imp or pos > 10.5:
            continue
        expected = EXPECTED_CTR[max(1, min(10, round(pos)))]
        if row["ctr"] < expected * 0.5:
            add("low_ctr", weight(imps), f'Low CTR for "{row["query"]}"',
                f"{imps:,} impressions, CTR {row['ctr']:.1%} at position {pos:.1f} (typical is about {expected:.0%}).",
                row["page"], row["query"], imps)

    by_query = _aggregate(rows)
    for query, q in by_query.items():
        imps, pos = q["impressions"], q["position"]
        best_page = q["pages"].most_common(1)[0][0] if q["pages"] else ""
        page = page_index.get(normalize_url(best_page))
        is_brand = matches_any(query, brand)

        if imps >= min_imp:
            strong = [(url, n) for url, n in q["pages"].most_common() if n / imps >= 0.2]
            if len(strong) >= 2:
                listing = "; ".join(f"{url} ({n / imps:.0%})" for url, n in strong[:4])
                add("cannibalization", "medium", f'{len(strong)} pages compete for "{query}"',
                    f"{imps:,} impressions split across: {listing}.", strong[0][0], query, imps)

        if imps >= min_imp and not is_brand:
            coverage = _coverage(query, page)
            if pos > 20 or (pos > 10 and coverage is not None and coverage < 0.6):
                note = f" The best page only uses {coverage:.0%} of the query's words." if coverage is not None else ""
                add("content_gap", weight(imps), f'No strong page for "{query}"',
                    f"{imps:,} impressions at average position {pos:.1f}.{note}", best_page, query, imps)
            elif 8 <= pos <= 20:
                add("striking_distance", weight(imps), f'"{query}" is close to page one',
                    f"{imps:,} impressions at average position {pos:.1f}.", best_page, query, imps)

        if QUESTION_QUERY.search(query) and imps >= max(1, min_imp // 2) and page and page.get("status_code") == 200:
            if page.get("question_headings", 0) == 0 and "FAQPage" not in page.get("schema_types", []):
                add("answer_gap", "medium", f'No direct answer for "{query}"',
                    f"{imps:,} impressions. The ranking page has no question headings or FAQ schema, "
                    "so AI answers are less likely to quote it.", best_page, query, imps)

        before = previous.get(query, 0)
        if before >= min_imp and imps <= before * 0.5:
            add("declining_query", weight(before), f'"{query}" is declining',
                f"Impressions fell from {before:,} to {imps:,} versus the previous period.", best_page, query, imps)
        elif imps >= min_imp and (before == 0 or (imps >= before * 1.5 and imps - before >= min_imp / 2)):
            change = "new this period" if before == 0 else f"up from {before:,}"
            add("rising_query", "low", f'"{query}" is rising',
                f"{imps:,} impressions, {change}.", best_page, query, imps)

    # --- Crawl rules ----------------------------------------------------------
    titles: dict = defaultdict(list)
    for page in pages:
        url, status = page["url"], page.get("status_code", 0)
        if page.get("blocked"):
            continue  # reported once below as crawler_blocked, not as a broken page
        if page.get("error") or status >= 400 or status == 0:
            reason = page.get("error") or f"HTTP {status}"
            add("http_error", "high", f"{reason}", f"{url} returned {reason}.", url)
            continue
        if status != 200 or not page.get("text") and not page.get("title"):
            continue
        if page.get("noindex"):
            add("noindex", "medium", "Page is set to noindex", f"{url} is in the sitemap but tells search engines not to index it.", url)
            continue
        if not page.get("title"):
            add("missing_title", "high", "Missing title tag", "", url)
        else:
            titles[page["title"].strip().lower()].append(page)
        if not page.get("meta_description"):
            add("missing_meta", "low", "Missing meta description", "", url)
        if page.get("h1_count", 0) == 0:
            add("missing_h1", "medium", "Missing H1", "", url)
        elif page["h1_count"] > 1:
            add("multiple_h1", "low", f"{page['h1_count']} H1 headings", page.get("h1", ""), url)
        if page.get("word_count", 0) < domain.thin_content_words:
            add("thin_content", "low", f"Only {page.get('word_count', 0)} words",
                f"Below the {domain.thin_content_words}-word threshold set for this domain.", url)
        if not page.get("schema_types"):
            add("no_schema", "low", "No structured data", "No JSON-LD schema found on the page.", url)

    for same in titles.values():
        if len(same) > 1:
            urls = ", ".join(p["url"] for p in same[:5])
            add("duplicate_title", "medium", f'{len(same)} pages titled "{same[0]["title"]}"', urls, same[0]["url"])

    # --- Sitemap rules ----------------------------------------------------------
    if sitemaps and sitemaps.get("blocked"):
        blocked_files = sum(1 for f in sitemaps["files"] if f.get("blocked"))
        blocked_pages = sum(1 for p in pages if p.get("blocked"))
        add("crawler_blocked", "high", f"The site's firewall blocked the crawler: {sitemaps['blocked']}",
            f"{blocked_files} sitemap file(s) and {blocked_pages} page(s) got a challenge or block instead of content, "
            "so no on-page, content or sitemap checks could run for this site.", domain.site_url)
    if sitemaps:
        for f in sitemaps["files"]:
            if f.get("blocked"):
                continue
            if f["error"]:
                listed = f" It is listed in {f['parent']}." if f["parent"] else ""
                add("sitemap_error", "high", "Sitemap can't be read", f"{f['url']}: {f['error']}.{listed}", f["url"])
        # Only when every sitemap was read in full; otherwise "missing" pages may just be in an unread one.
        complete = sitemaps["groups"] and not sitemaps["truncated"] and not any(f["error"] for f in sitemaps["files"])
        if complete:
            listed = {url_key(u) for group in sitemaps["groups"].values() for u in group}
            site_host = urlparse(domain.site_url).netloc.lower()
            # Google's per-page totals; summing query rows would miss anonymized searches.
            page_imps: Counter = Counter()
            if page_stats is not None:
                for item in page_stats:
                    page_imps[item["page"]] += item["impressions"]
            else:
                for row in rows:
                    page_imps[row["page"]] += row["impressions"]
            for url, imps in page_imps.most_common():
                if imps < min_imp:
                    break
                if urlparse(url).netloc.lower() == site_host and url_key(url) not in listed:
                    add("not_in_sitemap", weight(imps), "Page with search traffic isn't in any sitemap",
                        f"{imps:,} impressions this period, but none of the sitemaps list it.", url, impressions=imps)

    # Keep the biggest opportunities first, and cap each kind so one noisy rule can't flood a report.
    findings.sort(key=lambda f: (SEVERITY_ORDER[f["severity"]], -f["impressions"]))
    kept, per_kind = [], Counter()
    for finding in findings:
        per_kind[finding["kind"]] += 1
        if per_kind[finding["kind"]] <= MAX_PER_KIND:
            kept.append(finding)
    return kept
