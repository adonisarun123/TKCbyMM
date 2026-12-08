"""Polite site crawler: reads sitemaps (including nested sitemap indexes), fetches pages and
extracts on-page SEO data."""
import gzip
import json
import re
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urldefrag, urljoin, urlparse
from urllib.robotparser import RobotFileParser

import requests
from bs4 import BeautifulSoup

from ..analysis.findings import url_key
from ..config import settings

TIMEOUT = 20
WORKERS = 4
MAX_SITEMAP_FILES = 1000  # sitemap files read per run, indexes included
MAX_SITEMAP_URLS = 500_000  # URLs read from sitemaps per run; the pages crawled are capped separately
DEFAULT_SITEMAP_PATHS = ["/sitemap.xml", "/sitemap_index.xml", "/wp-sitemap.xml"]
QUESTION_START = re.compile(
    r"^(how|what|why|when|where|which|who|can|does|do|is|are|should|will)\b", re.I
)
# Template parts that repeat on every page and would drown out the real content.
STRIP_TAGS = ["script", "style", "noscript", "svg", "nav", "header", "footer", "aside", "form", "iframe", "template"]
SKIP_EXTENSIONS = re.compile(r"\.(pdf|jpe?g|png|gif|webp|svg|zip|docx?|xlsx?|pptx?|mp4|mp3|css|js)$", re.I)


def _session() -> requests.Session:
    session = requests.Session()
    session.headers.update({
        "User-Agent": settings.crawler_user_agent,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    })
    name, _, value = settings.crawler_header.partition(":")
    if name.strip() and value.strip():
        session.headers[name.strip()] = value.strip()
    return session


# Bot protection answers with a challenge page instead of the content. Crawling on is pointless
# (and impolite): report it so the site owner can allowlist the crawler.
CHALLENGE_PAGES = {
    "vercel security checkpoint": "Vercel firewall (Security Checkpoint)",
    "just a moment...": "Cloudflare challenge",
    "attention required! | cloudflare": "Cloudflare firewall",
    "sucuri website firewall": "Sucuri firewall",
    "ddos-guard": "DDoS-Guard",
}


def _blocked_reason(resp: requests.Response) -> str:
    headers = {k.lower(): v.lower() for k, v in resp.headers.items()}
    if headers.get("x-vercel-mitigated") in ("challenge", "deny"):
        return "Vercel firewall (Security Checkpoint)"
    if headers.get("cf-mitigated") == "challenge":
        return "Cloudflare challenge"
    if resp.status_code in (403, 429, 503):
        head = resp.content[:4000].decode("utf-8", "ignore").lower()
        for marker, name in CHALLENGE_PAGES.items():
            if marker in head:
                return name
        if resp.status_code == 429:
            return "rate limited (HTTP 429), even after waiting"
    return ""


def _get(session: requests.Session, url: str) -> requests.Response:
    """GET that waits once and retries when a server says 'too many requests' without a challenge."""
    resp = session.get(url, timeout=TIMEOUT, allow_redirects=True)
    if resp.status_code == 429 and "x-vercel-mitigated" not in resp.headers and "cf-mitigated" not in resp.headers:
        try:
            wait = min(max(int(resp.headers.get("Retry-After", "5")), 1), 30)
        except ValueError:
            wait = 5
        time.sleep(wait)
        resp = session.get(url, timeout=TIMEOUT, allow_redirects=True)
    return resp


def _robots(session: requests.Session, site_url: str) -> RobotFileParser:
    parser = RobotFileParser()
    try:
        resp = session.get(urljoin(site_url, "/robots.txt"), timeout=TIMEOUT)
    except requests.RequestException:
        parser.allow_all = True
        return parser
    if resp.status_code in (401, 403):
        parser.disallow_all = True
    elif resp.status_code >= 400:
        parser.allow_all = True
    else:
        parser.parse(resp.text.splitlines())
    return parser


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


# --- Sitemaps ---------------------------------------------------------------------------

def _fetch_sitemap(session, url: str) -> dict:
    """Read one sitemap file. kind is index, urlset, text (one URL per line) or error."""
    result = {"kind": "error", "entries": [], "error": "", "blocked": ""}
    try:
        resp = _get(session, url)
    except requests.RequestException as exc:
        result["error"] = f"Couldn't fetch it: {exc}"[:300]
        return result
    finally:
        time.sleep(settings.crawl_delay)
    result["blocked"] = _blocked_reason(resp)
    if result["blocked"]:
        result["error"] = f"Blocked by {result['blocked']}"
        return result
    if resp.status_code != 200:
        result["error"] = f"HTTP {resp.status_code}"
        return result

    content = resp.content
    if content[:2] == b"\x1f\x8b":  # .xml.gz, whatever the server calls it
        try:
            content = gzip.decompress(content)
        except (OSError, EOFError):
            result["error"] = "The .gz file is corrupt"
            return result
    # A byte-order mark or blank lines before <?xml are common and make strict XML parsers give up.
    content = content.lstrip(b"\xef\xbb\xbf \t\r\n")

    if content.startswith(b"<"):
        head = content[:1000].lower()
        if b"<html" in head or b"<!doctype html" in head:
            result["error"] = "Returned a web page, not a sitemap"
            return result
        try:
            root = ET.fromstring(content)
        except ET.ParseError as exc:
            result["error"] = f"Invalid XML ({exc})"
            return result
        tag = _local(root.tag)
        if tag not in ("sitemapindex", "urlset"):
            result["error"] = f"Not a sitemap (the file starts with <{tag}>)"
            return result
        # Only the <loc> directly under each <url>/<sitemap>, not image:loc and friends.
        for entry in root:
            for child in entry:
                if _local(child.tag) == "loc" and child.text:
                    result["entries"].append(urljoin(url, child.text.strip()))
                    break
        result["kind"] = "index" if tag == "sitemapindex" else "urlset"
        return result

    lines = (line.strip() for line in content.decode("utf-8", "replace").splitlines())
    result["entries"] = [line for line in lines if line.startswith(("http://", "https://"))]
    if result["entries"]:
        result["kind"] = "text"
    else:
        result["error"] = "Not a sitemap"
    return result


def read_sitemaps(session, start_urls: list[str]) -> dict:
    """Follow sitemaps and sitemap indexes, nested to any depth, level by level.

    Returns {"files": [{url, parent, depth, kind, count, error}], "groups": {sitemap: [page urls]},
    "truncated": bool}. Each sitemap's URLs stay together, so pages can later be picked across all of them.
    """
    files, groups = [], {}
    seen: set[str] = set()
    total, truncated = 0, False
    level = [(url, "", 0) for url in dict.fromkeys(start_urls)]
    with ThreadPoolExecutor(WORKERS) as pool:
        while level:
            batch = []
            for url, parent, depth in level:
                if url in seen:
                    continue
                if len(seen) >= MAX_SITEMAP_FILES:
                    truncated = True
                    break
                seen.add(url)
                batch.append((url, parent, depth))
            next_level = []
            results = pool.map(lambda item: _fetch_sitemap(session, item[0]), batch)
            for (url, parent, depth), result in zip(batch, results):
                files.append({"url": url, "parent": parent, "depth": depth, "kind": result["kind"],
                              "count": len(result["entries"]), "error": result["error"], "blocked": result["blocked"]})
                if result["kind"] == "index":
                    next_level += [(child, url, depth + 1) for child in result["entries"]]
                elif result["entries"]:
                    room = MAX_SITEMAP_URLS - total
                    if len(result["entries"]) > room:
                        truncated = True
                    if room > 0:
                        groups[url] = result["entries"][:room]
                        total += len(groups[url])
            level = next_level
    return {"files": files, "groups": groups, "truncated": truncated}


def _log_sitemaps(info: dict, log) -> None:
    files = info["files"]
    kinds = [f["kind"] for f in files]
    log(f"Sitemaps ({info['source']}): read {len(files)} files ({kinds.count('index')} indexes, "
        f"{len(files) - kinds.count('index') - kinds.count('error')} with page URLs, {kinds.count('error')} unreadable), "
        f"{info['unique_urls']:,} unique page URLs")
    for f in files[:40]:
        indent = "  " * (f["depth"] + 1)
        if f["error"]:
            log(f"{indent}{f['url']}: could not be read ({f['error']})")
        elif f["kind"] == "index":
            log(f"{indent}{f['url']}: index of {f['count']} sitemap{'' if f['count'] == 1 else 's'}")
        else:
            log(f"{indent}{f['url']}: {f['count']:,} URL{'' if f['count'] == 1 else 's'}")
    if len(files) > 40:
        log(f"  ...and {len(files) - 40} more sitemap files")
    if info["truncated"]:
        log(f"  Stopped reading at {MAX_SITEMAP_FILES:,} sitemap files or {MAX_SITEMAP_URLS:,} URLs")


def discover_sitemaps(session, robots: RobotFileParser, site_url: str, sitemap_urls: list[str], log) -> dict:
    """Read the sitemaps set for the domain; failing that, those in robots.txt; failing that, the usual paths."""
    attempts = []
    if sitemap_urls:
        attempts.append(("domain settings", sitemap_urls))
    if robots.site_maps():
        attempts.append(("robots.txt", list(robots.site_maps())))
    attempts += [("default location", [urljoin(site_url, path)]) for path in DEFAULT_SITEMAP_PATHS]

    tried: set[str] = set()
    reported_failures: list[dict] = []  # problems with sitemaps someone declared, kept for the report
    for source, urls in attempts:
        urls = [u for u in urls if u not in tried]
        if not urls:
            continue
        tried.update(urls)
        info = read_sitemaps(session, urls)
        info["source"] = source
        if info["groups"]:
            info["files"] = reported_failures + info["files"]
            info["unique_urls"] = len({url_key(u) for group in info["groups"].values() for u in group})
            _log_sitemaps(info, log)
            return info
        if source != "default location":
            reported_failures += info["files"]
            log(f"No page URLs in the sitemaps from {source}: "
                + "; ".join(f"{f['url']} ({f['error'] or 'empty'})" for f in info["files"][:5]))
        blocked = next((f["blocked"] for f in info["files"] if f["blocked"]), "")
        if blocked:
            # Every other request would get the same answer, so stop asking.
            log(f"Stopped: the site's firewall is blocking the crawler ({blocked})")
            return {"source": "none", "files": reported_failures or info["files"], "groups": {},
                    "truncated": False, "unique_urls": 0, "blocked": blocked}
    return {"source": "none", "files": reported_failures, "groups": {}, "truncated": False, "unique_urls": 0}


def choose_pages(groups: dict[str, list[str]], limit: int, priority_urls) -> list[str]:
    """Pick up to `limit` pages: those that get search impressions first, then evenly across every
    sitemap, so one big blog or product sitemap can't use up the whole crawl."""
    by_key: dict[str, str] = {}
    for urls in groups.values():
        for url in urls:
            by_key.setdefault(url_key(url), url)
    if len(by_key) <= limit:
        return list(by_key.values())

    chosen: dict[str, str] = {}
    for url in priority_urls:
        key = url_key(url)
        if key in by_key and key not in chosen:
            chosen[key] = by_key[key]
            if len(chosen) >= limit:
                return list(chosen.values())

    queues = [iter(urls) for urls in groups.values()]
    while queues and len(chosen) < limit:
        for queue in list(queues):
            url = next(queue, None)
            if url is None:
                queues.remove(queue)
                continue
            chosen.setdefault(url_key(url), url)
            if len(chosen) >= limit:
                break
    return list(chosen.values())


def _follow_links(session, site_url: str, limit: int) -> list[str]:
    """Fallback when there is no sitemap: breadth-first crawl from the start URL."""
    queue, seen, found = [site_url], {site_url}, []
    while queue and len(found) < limit:
        url = queue.pop(0)
        found.append(url)
        try:
            resp = session.get(url, timeout=TIMEOUT)
        except requests.RequestException:
            continue
        if "html" not in resp.headers.get("content-type", ""):
            continue
        soup = BeautifulSoup(resp.text, "html.parser")
        for anchor in soup.find_all("a", href=True):
            link = urldefrag(urljoin(resp.url, anchor["href"]))[0]
            if link.startswith(site_url) and link not in seen and not SKIP_EXTENSIONS.search(link):
                seen.add(link)
                queue.append(link)
        time.sleep(settings.crawl_delay)
    return found


# --- Pages ------------------------------------------------------------------------------

def _schema_types(soup: BeautifulSoup) -> list[str]:
    types: set[str] = set()

    def walk(node):
        if isinstance(node, dict):
            value = node.get("@type")
            if isinstance(value, str):
                types.add(value)
            elif isinstance(value, list):
                types.update(v for v in value if isinstance(v, str))
            for child in node.values():
                walk(child)
        elif isinstance(node, list):
            for child in node:
                walk(child)

    for tag in soup.find_all("script", type="application/ld+json"):
        try:
            walk(json.loads(tag.string or tag.get_text() or ""))
        except ValueError:
            continue
    return sorted(types)


def parse_page(html: str | bytes) -> dict:
    soup = BeautifulSoup(html, "html.parser")
    title = soup.title.get_text(" ", strip=True) if soup.title else ""
    meta = soup.find("meta", attrs={"name": re.compile(r"^description$", re.I)})
    robots = soup.find("meta", attrs={"name": re.compile(r"^robots$", re.I)})
    canonical = soup.find("link", rel="canonical")
    h1s = [h.get_text(" ", strip=True) for h in soup.find_all("h1")]
    subheads = [h.get_text(" ", strip=True) for h in soup.find_all(["h2", "h3"])]
    questions = [h for h in subheads if h.endswith("?") or QUESTION_START.match(h)]
    schema = _schema_types(soup)

    for tag in soup.find_all(STRIP_TAGS):
        tag.decompose()
    body = soup.find("main") or soup.find("article") or soup.body or soup
    # Newlines keep block elements apart, so phrases don't run across paragraphs.
    text = body.get_text("\n", strip=True)

    return {
        "title": title,
        "meta_description": (meta.get("content") or "").strip() if meta else "",
        "noindex": bool(robots and "noindex" in (robots.get("content") or "").lower()),
        "canonical": canonical.get("href", "") if canonical else "",
        "h1": " | ".join(h1s),
        "h1_count": len(h1s),
        "headings": [title, *h1s, *subheads],
        "question_headings": len(questions),
        "schema_types": schema,
        "text": text,
        "word_count": len(re.findall(r"\w+", text)),
    }


def fetch_page(session, robots: RobotFileParser, url: str) -> dict:
    page = {
        "url": url, "final_url": url, "status_code": 0, "error": "", "title": "", "meta_description": "",
        "noindex": False, "canonical": "", "h1": "", "h1_count": 0, "headings": [], "question_headings": 0,
        "schema_types": [], "text": "", "word_count": 0, "blocked": "",
    }
    if not robots.can_fetch(settings.crawler_user_agent, url):
        page["error"] = "Blocked by robots.txt"
        return page
    try:
        resp = _get(session, url)
    except requests.RequestException as exc:
        page["error"] = str(exc)[:300]
        return page
    page["status_code"] = resp.status_code
    page["final_url"] = resp.url
    page["blocked"] = _blocked_reason(resp)
    if page["blocked"]:
        page["error"] = f"Blocked by {page['blocked']}"
        return page
    content_type = resp.headers.get("content-type", "")
    if resp.status_code == 200 and "html" in content_type:
        # Without a charset in the header, let the parser read the page's own <meta charset>
        # (requests would otherwise assume Latin-1 and garble non-English text).
        page.update(parse_page(resp.text if "charset" in content_type.lower() else resp.content))
        if "noindex" in resp.headers.get("x-robots-tag", "").lower():
            page["noindex"] = True
    time.sleep(settings.crawl_delay)
    return page


def crawl(site_url: str, sitemap_urls: list[str], max_pages: int, log, priority_urls=()) -> tuple[list[dict], dict]:
    """Crawl up to max_pages pages. priority_urls (pages with search impressions) are crawled first.
    Returns (pages, sitemap info)."""
    session = _session()
    robots = _robots(session, site_url)
    sitemaps = discover_sitemaps(session, robots, site_url, sitemap_urls, log)
    sitemaps.setdefault("blocked", "")
    if sitemaps["blocked"]:
        urls = [site_url]  # one request, so the report shows what the home page answers too
    elif sitemaps["groups"]:
        urls = choose_pages(sitemaps["groups"], max_pages, priority_urls)
        if sitemaps["unique_urls"] > len(urls):
            log(f"Crawling {len(urls)} of {sitemaps['unique_urls']:,} sitemap URLs (the page limit): pages with "
                "search impressions first, then an even share from every sitemap")
    else:
        log("No readable sitemap, so following links from the site URL instead")
        urls = _follow_links(session, site_url, max_pages)
    urls = [u for u in urls if urlparse(u).scheme in ("http", "https")]
    if not urls:
        return [], sitemaps

    # Check the first page on its own: if the firewall blocks it, it will block the rest.
    log(f"Crawling {len(urls)} pages")
    pages = [fetch_page(session, robots, urls[0])]
    if pages[0]["blocked"]:
        sitemaps["blocked"] = sitemaps["blocked"] or pages[0]["blocked"]
        log(f"Stopped: the site's firewall is blocking the crawler ({pages[0]['blocked']})")
    else:
        with ThreadPoolExecutor(WORKERS) as pool:
            pages += pool.map(lambda u: fetch_page(session, robots, u), urls[1:])
        blocked = [p for p in pages if p["blocked"]]
        if len(blocked) * 2 > len(pages):
            sitemaps["blocked"] = blocked[0]["blocked"]
    sitemaps["crawled"] = len(pages)
    return pages, sitemaps
