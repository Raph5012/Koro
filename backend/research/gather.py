"""Collects the evidence a study sheet is written from: Wikipedia articles (Polish and English, with their last
edit date) plus web pages found by several searches (with publication dates). Every source gets a number [n]
that the sheet cites, and only passages relevant to the topic are kept, within the model's context budget."""
from __future__ import annotations

import logging
import re
import threading
from concurrent.futures import ThreadPoolExecutor

import requests

from backend.research import web
from backend.research.sources import authority, domain

log = logging.getLogger(__name__)
WIKI_UA = "LearningApp/0.1 (local study app; python-requests)"
_wiki_slots = threading.Semaphore(2)           # Wikipedia answers 429 to more parallel requests
_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="gather")


# ---------- Wikipedia ----------
def _wiki(lang: str, params: dict, timeout: float = 8) -> dict:
    with _wiki_slots:
        try:
            resp = requests.get(f"https://{lang}.wikipedia.org/w/api.php",
                                params={"format": "json", "formatversion": 2, **params},
                                headers={"User-Agent": WIKI_UA}, timeout=timeout)
            return resp.json() if resp.ok else {}
        except (requests.RequestException, ValueError) as exc:
            log.info("Wikipedia %s failed: %s", lang, exc)
            return {}


def wiki_search(lang: str, query: str, limit: int = 3) -> list[str]:
    data = _wiki(lang, {"action": "query", "list": "search", "srsearch": query, "srlimit": limit})
    return [hit["title"] for hit in data.get("query", {}).get("search", [])]


def wiki_article(lang: str, title: str) -> dict | None:
    data = _wiki(lang, {"action": "query", "prop": "extracts|revisions|info", "explaintext": 1,
                        "exsectionformat": "wiki", "rvprop": "timestamp", "inprop": "url",
                        "titles": title, "redirects": 1})
    pages = data.get("query", {}).get("pages", [])
    if not pages or pages[0].get("missing"):
        return None
    page = pages[0]
    text = page.get("extract") or ""
    if len(text) < 300:
        return None
    revs = page.get("revisions") or [{}]
    return {"title": page.get("title", title), "url": page.get("fullurl") or
            f"https://{lang}.wikipedia.org/wiki/{page.get('title', title).replace(' ', '_')}",
            "text": text, "date": (revs[0].get("timestamp") or "")[:10], "lang": lang}


BAD_IMAGE = re.compile(r"(?i)logo|icon|flag|symbol|commons-|wiki|padlock|question_book|disambig|ambox|oojs|edit-|"
                       r"metro|stub|portal|crystal_clear|nuvola|red_pencil|folder|signature|podpis|herb_|coat_of_arms")


# schemes, charts and maps look like grey boxes in a lesson: Koro draws those itself (flow blocks, Mermaid)
NOT_PHOTO = re.compile(r"(?i)diagram|schemat|scheme|schema|chart|graph|wykres|cycle|cykl|equation|r[oó]wnanie|"
                       r"formula|wz[oó]r|structure|struktur|mechanism|mechanizm|pathway|process|proces|map[a_ ]|"
                       r"location|lokalizacja|plot|infographic|timeline|table|tabela|overview|svg|model|krok|step")


def _plain(html_text: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", html_text or "").split())


def wiki_images(lang: str, title: str, terms: set[str], limit: int = 5) -> list[dict]:
    """Pictures from the article (Wikimedia Commons), best matching the topic first: diagrams, photos, maps."""
    data = _wiki(lang, {"action": "query", "generator": "images", "titles": title, "gimlimit": 40,
                        "prop": "imageinfo", "iiprop": "url|size|extmetadata", "iiurlwidth": 720,
                        "iiextmetadatafilter": "ImageDescription|LicenseShortName|Artist"})
    out = []
    for page in data.get("query", {}).get("pages", []):
        name = page.get("title", "")
        info = (page.get("imageinfo") or [{}])[0]
        url = info.get("thumburl") or info.get("url") or ""
        if (BAD_IMAGE.search(name) or not url or (info.get("width") or 0) < 250 or (info.get("height") or 0) < 150
                or not re.search(r"(?i)\.(jpe?g|webp)$", name)):     # photographs only
            continue
        meta = info.get("extmetadata", {})
        desc = _plain(meta.get("ImageDescription", {}).get("value", ""))[:200]
        label = re.sub(r"(?i)^(file|plik):|\.\w+$", "", name).replace("_", " ")
        if NOT_PHOTO.search(label + " " + desc[:80]):
            continue
        score = len(terms & web.keywords(label + " " + desc))
        out.append({"url": url.split("?")[0], "page": info.get("descriptionurl", ""), "label": label,
                    "desc": desc or label, "license": _plain(meta.get("LicenseShortName", {}).get("value", "")),
                    "author": _plain(meta.get("Artist", {}).get("value", ""))[:80], "score": score})
    out.sort(key=lambda x: x["score"], reverse=True)
    return out[:limit]


SKIP_SECTIONS = re.compile(r"(?i)^(see also|references|external links|further reading|notes|bibliography|"
                           r"zobacz też|przypisy|bibliografia|linki zewnętrzne|uwagi|literatura)$")


def wiki_chunks(article: dict) -> list[tuple[str, str]]:
    """(section heading, text) pieces of an article, reference sections dropped."""
    chunks, heading, buf = [], "Wstęp", []
    for line in article["text"].split("\n"):
        m = re.match(r"^=+\s*(.+?)\s*=+$", line.strip())
        if m:
            if buf:
                chunks.append((heading, "\n".join(buf)))
            heading, buf = m.group(1), []
        elif line.strip():
            buf.append(line.strip())
    if buf:
        chunks.append((heading, "\n".join(buf)))
    return [(h, t) for h, t in chunks if not SKIP_SECTIONS.match(h) and len(t) > 80]


def _pick_chunks(chunks: list[tuple[str, str]], terms: set[str], budget: int) -> str:
    """The introduction plus the sections that best match the topic, in article order, within budget chars."""
    scored = []
    for i, (heading, text) in enumerate(chunks):
        words = web.keywords(heading + " " + text[:1500])
        score = len(terms & words) + (100 if i == 0 else 0)
        scored.append((score, i))
    keep, used = set(), 0
    for score, i in sorted(scored, reverse=True):
        size = len(chunks[i][1]) + len(chunks[i][0]) + 6
        if used + min(size, 4000) > budget:
            continue
        keep.add(i)
        used += min(size, 4000)
    return "\n".join(f"## {chunks[i][0]}\n{chunks[i][1][:4000]}" for i in sorted(keep))


# ---------- gathering ----------
def gather(plan: dict, query: str, budget: int, on_status=lambda text: None,
           max_pages: int = 8) -> tuple[list[dict], list[dict]]:
    """max_pages is lower for a paid cloud model: fewer pages, so fewer tokens of sources to send."""
    terms = web.keywords(" ".join([query, plan.get("title", ""), plan.get("title_en", ""),
                                   " ".join(plan.get("sections", []))]))
    freshness = "year" if plan.get("time_sensitive") else "any"

    on_status("Szukam w Wikipedii i w sieci")
    wiki_jobs = [("pl", plan.get("wiki_query_pl") or plan.get("title") or query),
                 ("en", plan.get("wiki_query_en") or plan.get("title_en") or query)]
    title_futures = [(lang, _pool.submit(wiki_search, lang, q, 2)) for lang, q in wiki_jobs]
    queries = [q for q in (plan.get("queries_en", [])[:3] + plan.get("queries_pl", [])[:2]) if q.strip()] or [query]
    web_future = _pool.submit(web.search_many, queries, freshness, bool(plan.get("time_sensitive")))

    articles = []
    for lang, fut in title_futures:
        try:
            titles = fut.result(timeout=15)
        except Exception:
            titles = []
        for t in titles[:1]:          # the best article per language; the 2nd hit is often a different subject
            articles.append(_pool.submit(wiki_article, lang, t))
    wiki = [a for a in (f.result() for f in articles) if a]

    try:
        results = web_future.result(timeout=30)
    except Exception:
        results = []
    results = [r for r in results if "wikipedia.org" not in r["url"] and authority(r["url"]) >= 4]
    if len(results) < 4:
        # search engines often answer "no results" to long queries: try again with short, plain ones
        on_status("Szukam jeszcze raz, prościej")
        simple = list(dict.fromkeys(q for q in (plan.get("title"), plan.get("title_en"), query) if q))
        more = web.search_many(simple, freshness, False)
        seen = {r["url"] for r in results}
        results += [r for r in more if r["url"] not in seen and "wikipedia.org" not in r["url"]
                    and authority(r["url"]) >= 4]
    ranked = web.rank(results, terms, "general", freshness)[:max_pages]
    on_status(f"Czytam {len(ranked)} stron i {len(wiki)} artykułów")
    web.fetch_pages(ranked, freshness, timeout=12)

    sources: list[dict] = []
    wiki_budget = int(budget * (0.6 if ranked else 0.95))
    per_article = wiki_budget // max(1, len(wiki))
    for a in wiki:
        text = _pick_chunks(wiki_chunks(a), terms, per_article)
        if text:
            sources.append({"title": f"Wikipedia ({a['lang']}): {a['title']}", "url": a["url"], "domain": domain(a["url"]),
                            "date": a["date"], "date_kind": "edytowano", "kind": "wiki", "text": text})
    left = budget - sum(len(s["text"]) for s in sources)
    pages = [r for r in ranked if r.get("page")]
    for r in pages:
        if left < 600:
            break
        passage = web.relevant_passages(r["page"], terms, limit=min(3500, max(800, left // max(1, len(pages)))))
        if len(passage) < 200:
            continue
        sources.append({"title": r["title"] or domain(r["url"]), "url": r["url"], "domain": domain(r["url"]),
                        "date": r.get("published") or "", "date_kind": "opublikowano", "kind": "web",
                        "text": passage.replace(" | ", "\n")})
        left -= len(passage)
    for n, s in enumerate(sources, 1):
        s["n"] = n
    images: list[dict] = []
    for a in wiki:
        try:
            images += wiki_images(a["lang"], a["title"], terms)
        except Exception as exc:              # pictures are a bonus: never fail the sheet for them
            log.info("No pictures for %s: %s", a["title"], exc)
    seen, unique = set(), []
    for im in sorted(images, key=lambda x: x["score"], reverse=True):
        if im["url"] not in seen:
            seen.add(im["url"])
            unique.append(im)
    for n, im in enumerate(unique[:7], 1):
        im["n"] = n
    log.info("Gathered %d sources (%d wiki, %d web), %d chars", len(sources), len(wiki),
             len(sources) - len(wiki), sum(len(s["text"]) for s in sources))
    return sources, unique[:7]
