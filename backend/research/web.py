"""Web search (free: ddgs metasearch over several engines) and page reading.

- Several queries run in parallel; each falls back to other engines when one returns nothing (DuckDuckGo alone
  often fails intermittently, which used to leave the model with no evidence at all).
- Pages are read in full (paragraphs, list items, table cells: tracklists live in lists and tables), their
  publication date is taken from the page metadata, and only the passages relevant to the question are kept."""
from __future__ import annotations

import json
import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from html.parser import HTMLParser

import requests

from backend.research.cache import TTL, TTLCache
from backend.research.sources import authority, domain

log = logging.getLogger(__name__)
USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
              "Chrome/131.0 Safari/537.36")
BACKENDS = ("auto", "duckduckgo", "brave", "yahoo", "startpage", "mojeek")
TIMELIMIT = {"day": "d", "week": "w", "month": "m", "year": "y"}
QUERY_BUDGET = 7.0             # seconds one query may spend trying fallback engines
PAGE_LIMIT = 60_000            # characters of page text kept before picking passages
_search_cache = TTLCache()
_page_cache = TTLCache(200)
_pool = ThreadPoolExecutor(max_workers=8, thread_name_prefix="research")


# ---------- search ----------
def _ddgs_call(kind: str, query: str, count: int, timelimit: str | None) -> list[dict]:
    from ddgs import DDGS
    client = DDGS(timeout=5)
    last_error = None
    deadline = time.monotonic() + QUERY_BUDGET          # try other engines only while there is time left
    for backend in BACKENDS if kind == "text" else ("auto", "bing"):
        if time.monotonic() > deadline:
            last_error = last_error or "time budget used up"
            break
        try:
            kwargs = {"region": "us-en", "max_results": count, "backend": backend}
            if timelimit:
                kwargs["timelimit"] = timelimit
            items = getattr(client, kind)(query, **kwargs) or []
            if items:
                return items
        except Exception as exc:          # "No results found", rate limits, timeouts: try the next engine
            last_error = exc
    if last_error:
        log.info("Web %s search '%s' found nothing: %s", kind, query, last_error)
    return []


def _normalize(item: dict, kind: str) -> dict | None:
    url = item.get("url") or item.get("href") or ""
    if not url.startswith(("http://", "https://")):
        return None
    return {"title": (item.get("title") or "").strip()[:160], "url": url,
            "snippet": " ".join((item.get("body") or "").split())[:400],
            # the engines' own dates are often wrong ("2 hours ago" misread): only the URL date is used here;
            # the page's own metadata replaces it once the page is read
            "date": url_date(url), "source": item.get("source") or domain(url),
            "kind": kind}


def url_date(url: str) -> str:
    """Many news URLs carry their date (/2026/12/07/). More reliable than the search engine's date guess."""
    m = re.search(r"(?<!\d)(20\d\d)[/-](0[1-9]|1[0-2])[/-](0[1-9]|[12]\d|3[01])(?!\d)", url)
    if m:
        return "-".join(m.groups())
    m = re.search(r"(?<!\d)(0[1-9]|1[0-2])-?(0[1-9]|[12]\d|3[01])-?(20\d\d)(?!\d)", url)     # 12-07-2026, 12072026
    if m:
        return f"{m.group(3)}-{m.group(1)}-{m.group(2)}"
    m = re.search(r"(?<!\d)(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])(2[0-9])(?!\d)", url)       # 120726
    return f"20{m.group(3)}-{m.group(1)}-{m.group(2)}" if m else ""


def search_one(query: str, freshness: str = "any", news: bool = False, count: int = 6) -> list[dict]:
    """Text results (plus news results when asked). Cached; empty results are not cached."""
    timelimit = TIMELIMIT.get(freshness)
    key = ("search", query.lower(), freshness, news)

    def run():
        out = [r for r in (_normalize(i, "text") for i in _ddgs_call("text", query, count, timelimit)) if r]
        if news:
            out += [r for r in (_normalize(i, "news") for i in _ddgs_call("news", query, count, timelimit or "w")) if r]
        return out
    return _search_cache.remember(key, TTL.get(freshness, TTL["any"]), run)


def search_many(queries: list[str], freshness: str = "any", news: bool = False) -> list[dict]:
    """All queries in parallel, merged without duplicates (same URL), in query order."""
    futures = [_pool.submit(search_one, q, freshness, news) for q in queries]
    merged, seen = [], set()
    deadline = time.monotonic() + QUERY_BUDGET + 8          # shared: the queries run at the same time
    for f in futures:
        try:
            results = f.result(timeout=max(0.05, deadline - time.monotonic()))
        except Exception as exc:
            log.warning("Search failed: %s", exc)
            continue
        for r in results:
            key = r["url"].split("#")[0].rstrip("/")
            if key not in seen:
                seen.add(key)
                merged.append(r)
    return merged


# ---------- pages ----------
class _PageParser(HTMLParser):
    """Readable text from paragraphs, headings, list items and table cells; skips menus, scripts and footers.
    Also collects publication-date metadata."""
    SKIP = {"script", "style", "nav", "footer", "header", "aside", "form", "noscript", "svg", "button", "select"}
    BLOCK = {"p", "h1", "h2", "h3", "h4", "li", "td", "th", "dd", "dt", "figcaption", "blockquote", "tr"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.skip = 0
        self.buf: list[str] = []
        self.parts: list[str] = []
        self.dates: list[str] = []
        self.jsonld: list[str] = []
        self._in_jsonld = False
        self.title = ""
        self._in_title = False

    def _flush(self):
        text = " ".join("".join(self.buf).split())
        self.buf = []
        if len(text) > 2:
            self.parts.append(text)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "meta":
            prop = (a.get("property") or a.get("name") or a.get("itemprop") or "").lower()
            if prop in ("article:published_time", "og:published_time", "datepublished", "date", "pubdate",
                        "publish-date", "parsely-pub-date", "article:modified_time", "dc.date"):
                self.dates.append(a.get("content") or "")
        elif tag == "time" and a.get("datetime"):
            self.dates.append(a["datetime"])
        elif tag == "script" and (a.get("type") or "").lower() == "application/ld+json":
            self._in_jsonld = True
        elif tag == "title":
            self._in_title = True
        if tag in self.SKIP:
            self.skip += 1
        elif tag in self.BLOCK or tag == "br":
            self._flush()

    def handle_endtag(self, tag):
        if tag == "script":
            self._in_jsonld = False
        if tag == "title":
            self._in_title = False
        if tag in self.SKIP:
            self.skip = max(0, self.skip - 1)
        elif tag in self.BLOCK:
            self._flush()

    def handle_data(self, data):
        if self._in_jsonld:
            self.jsonld.append(data)
        elif self._in_title:
            self.title += data
        elif not self.skip:
            self.buf.append(data)


def _parse_date(value: str) -> str:
    m = re.search(r"(20\d\d|19\d\d)-(\d\d)-(\d\d)", value or "")
    return m.group(0) if m else ""


def parse_page(html: str) -> dict:
    p = _PageParser()
    try:
        p.feed(html)
        p.close()
    except Exception:
        pass
    p._flush()
    published = ""
    for blob in p.jsonld:
        try:
            data = json.loads(blob)
        except Exception:
            continue
        for obj in data if isinstance(data, list) else data.get("@graph", [data]) if isinstance(data, dict) else []:
            if isinstance(obj, dict) and obj.get("datePublished"):
                published = _parse_date(str(obj["datePublished"]))
                break
        if published:
            break
    published = published or next((d for d in map(_parse_date, p.dates) if d), "")
    lines, total = [], 0
    for part in p.parts:                 # drop repeated boilerplate lines
        if lines and part == lines[-1]:
            continue
        lines.append(part)
        total += len(part)
        if total > PAGE_LIMIT:
            break
    return {"text": "\n".join(lines), "published": published, "title": " ".join(p.title.split())}


def fetch_page(url: str, freshness: str = "any", timeout: float = 6) -> dict:
    def run():
        try:
            resp = requests.get(url, headers={"User-Agent": USER_AGENT, "Accept-Language": "en-US,en;q=0.8"},
                                timeout=timeout, stream=True)
            ctype = resp.headers.get("content-type", "")
            if resp.status_code != 200 or "html" not in ctype:
                return {"text": "", "published": "", "title": "", "error": f"HTTP {resp.status_code}"}
            raw = resp.raw.read(1_500_000, decode_content=True)
            charset = "utf-8"
            if "charset=" in ctype:
                charset = ctype.split("charset=")[-1].split(";")[0].strip() or "utf-8"
            try:
                html = raw.decode(charset, errors="ignore")
            except LookupError:
                html = raw.decode("utf-8", errors="ignore")
            return parse_page(html)
        except Exception as exc:
            log.info("Could not read %s: %s", url, exc)
            return {"text": "", "published": "", "title": "", "error": str(exc)[:80]}
    ttl = 10 * 60 if freshness == "day" else 60 * 60
    return _page_cache.remember(("page", url), ttl, run, keep=lambda v: bool(v.get("text")))


def fetch_pages(results: list[dict], freshness: str = "any", timeout: float = 8) -> None:
    """Read pages in parallel and attach page text and dates to the results (in place)."""
    futures = {_pool.submit(fetch_page, r["url"], freshness): r for r in results}
    deadline = time.monotonic() + timeout         # one budget for all pages: a slow site cannot add up the waits
    for f, r in futures.items():
        try:
            page = f.result(timeout=max(0.05, deadline - time.monotonic()))
        except Exception:
            page = {"text": "", "published": ""}
        r["page"] = page.get("text", "")
        r["published"] = page.get("published") or url_date(r["url"]) or r.get("date") or ""


# ---------- relevance ----------
_STOP = set("""a an the and or of to in on for with at by from is are was were be been it its this that these those
what which who whom whose when where why how do does did can could should would will i you he she they we me my your
his her their our list all tell about give show please latest newest new recent current""".split())


def keywords(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9][a-z0-9'&.-]*", (text or "").lower()) if w not in _STOP and len(w) > 1}


def relevant_passages(text: str, terms: set[str], limit: int = 1800) -> str:
    """The parts of a page that mention the question's terms, with their neighbours (a tracklist is many short
    lines right after a heading that names the album), in page order."""
    lines = [ln for ln in (text or "").split("\n") if ln.strip()]
    if not lines or not terms:
        return " ".join(lines)[:limit]
    scores = [len(terms & keywords(ln)) for ln in lines]
    keep = set()
    for i, s in enumerate(scores):
        if s >= max(1, min(2, len(terms) // 2)):
            keep.update(range(max(0, i - 1), min(len(lines), i + 25 if s >= 2 else i + 3)))
    if not keep:
        return ""
    out, total = [], 0
    for i in sorted(keep):
        out.append(lines[i])
        total += len(lines[i]) + 3
        if total > limit:
            break
    return " | ".join(out)[:limit]


def recency_days(published: str) -> int | None:
    try:
        return (date.today() - datetime.strptime(published[:10], "%Y-%m-%d").date()).days
    except Exception:
        return None


def rank(results: list[dict], terms: set[str], intent: str, freshness: str) -> list[dict]:
    """Authority first, then how well the title/snippet matches, then recency (for fresh questions)."""
    def score(r):
        s = authority(r["url"], intent) * 2.0
        s += min(4, len(terms & keywords(r["title"] + " " + r["snippet"])))
        days = recency_days(r.get("published") or r.get("date") or "")
        if freshness in ("day", "week", "month") and days is not None:
            s += 3 if days <= 2 else 1.5 if days <= 14 else -2 if days > 120 else 0
        return s
    for r in results:
        r["score"] = round(score(r), 1)
    return sorted(results, key=lambda r: r["score"], reverse=True)
