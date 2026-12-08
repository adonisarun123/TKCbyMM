"""Keyword clouds: what the site says, what people search, and the gap between the two."""
from collections import Counter

from .text import NGRAM_BOOST, content_tokens, matches_any, merge_plurals, term_counts

CLOUD_SIZE = 60
HEADING_WEIGHT = 3  # a phrase in a title or heading counts as much as three mentions in body text


def _drop_fragments(values: Counter) -> Counter:
    """Drop a word or phrase when most of its weight comes from one longer phrase,
    so "implants" and "implants cost" give way to "dental implants cost"."""
    drop = set()
    for term, value in values.items():
        words = term.split()
        for n in range(1, len(words)):
            for i in range(len(words) - n + 1):
                part = " ".join(words[i:i + n])
                if part in values and value >= 0.8 * values[part]:
                    drop.add(part)
    return Counter({t: v for t, v in values.items() if t not in drop})


def _top(values: Counter, size: int) -> list[list]:
    """Pick terms with a boost for phrases, then list them by their real value: [term, value, score]."""
    values = _drop_fragments(values)
    scored = [(term, value, value * NGRAM_BOOST[term.count(" ") + 1]) for term, value in values.items()]
    scored.sort(key=lambda row: row[2], reverse=True)
    picked = sorted(scored[:size], key=lambda row: row[1], reverse=True)
    return [[term, int(value), round(score, 1)] for term, value, score in picked]


def site_term_counts(pages: list[dict]) -> tuple[Counter, Counter]:
    """Return (all terms on the site, terms filtered for the cloud)."""
    per_page = []
    for page in pages:
        if not page.get("text"):
            continue
        counts = term_counts(page["text"])
        for heading in page.get("headings", []):
            for term in term_counts(heading):
                counts[term] += HEADING_WEIGHT
        per_page.append(counts)

    total: Counter = Counter()
    doc_freq: Counter = Counter()
    for counts in per_page:
        total.update(counts)
        doc_freq.update(counts.keys())

    n_pages = len(per_page)
    cloud: Counter = Counter()
    for term, count in total.items():
        if count < 2:
            continue
        # On every page but rarely more than once: leftover template text, not a topic.
        if n_pages >= 5 and doc_freq[term] / n_pages > 0.9 and count < 2 * n_pages:
            continue
        cloud[term] = count
    return total, merge_plurals(cloud)


def query_term_counts(rows: list[dict], brand_terms: list[str]) -> Counter:
    impressions: Counter = Counter()
    for row in rows:
        impressions[row["query"]] += row["impressions"]
    counts: Counter = Counter()
    for query, imps in impressions.items():
        if matches_any(query, brand_terms):
            continue
        for term in set(term_counts(query)):
            counts[term] += imps
    return merge_plurals(counts)


def _on_site(term: str, site_terms: Counter, page_tokens: list[set[str]]) -> bool:
    if any(form in site_terms for form in (term, term + "s", term + "es", term[:-1] if term.endswith("s") else "")):
        return True
    # A phrase is covered if one page uses all of its words, e.g. "dentist riverton" on a page
    # that says "family dentist in Riverton".
    words = content_tokens(term)
    return " " in term and bool(words) and any(words <= tokens for tokens in page_tokens)


def build_clouds(pages: list[dict], queries: list[dict], brand_terms: list[str]) -> dict:
    """queries: one row per query with its impressions (Google's per-query data)."""
    all_site_terms, site_cloud = site_term_counts(pages)
    page_tokens = [content_tokens(" ".join([*p.get("headings", []), p["text"]])) for p in pages if p.get("text")]
    query_cloud = query_term_counts(queries, brand_terms)
    clouds = {"site": _top(site_cloud, CLOUD_SIZE), "queries": _top(query_cloud, CLOUD_SIZE), "gap": []}
    if not page_tokens:
        # No page was read (blocked or empty), so every search term would look "missing". Say so instead.
        clouds["gap_unavailable"] = True
        return clouds
    ranked_queries = [row[0] for row in _top(query_cloud, 400)]
    gap = Counter({t: query_cloud[t] for t in ranked_queries if not _on_site(t, all_site_terms, page_tokens)})
    clouds["gap"] = _top(gap, CLOUD_SIZE)
    return clouds
