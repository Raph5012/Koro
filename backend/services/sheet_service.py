"""Making a study sheet: plan -> gather sources -> write from the sources with citations -> check every claim
against its sources -> fix contradicted claims and highlight uncertain ones.

Progress goes to the page through an emit(kind, data) callback: status, sources, token, verify, done, error."""
from __future__ import annotations

import html
import logging
import re
import threading
import time
from datetime import date

from backend import prompts
from backend.db.session import session_scope
from backend.models import Section, Sheet, Topic
from backend.providers import gentle, ollama
from backend.research import gather as gather_mod
from backend.research import web

log = logging.getLogger(__name__)
_job_lock = threading.Lock()           # one sheet at a time: Ollama answers one request at a time anyway
VERIFY_BATCH = 9
CITE = re.compile(r"\[(\d{1,2})\]")
MATH = re.compile(r"\$\$[^$]+\$\$|\$[^$\n]+\$")


# ---------- topics ----------
def create_topic(query: str, lang: str = "pl", depth: str = "normal", section_id: int | None = None) -> dict:
    query = " ".join((query or "").split())[:500]
    if not query:
        raise ValueError("Wpisz temat.")
    with session_scope() as s:
        if section_id and not s.get(Section, int(section_id)):
            section_id = None
        t = Topic(title=query[:200], query=query, lang=lang if lang in ("pl", "en") else "pl",
                  depth=depth if depth in prompts.DEPTH else "normal", section_id=int(section_id) if section_id else None)
        s.add(t)
        s.flush()
        return {"id": t.id, "title": t.title}


def list_topics() -> list[dict]:
    """Sidebar list. Only the newest sheet's status and stats per topic: the sheets' text and claims are big and
    the list is reloaded often."""
    with session_scope() as s:
        topics = s.query(Topic).order_by(Topic.updated_at.desc()).all()
        latest = {}
        for sid, tid, status, stats in (s.query(Sheet.id, Sheet.topic_id, Sheet.status, Sheet.stats)
                                        .order_by(Sheet.id).all()):
            latest[tid] = (status, stats or {})
        out = []
        for t in topics:
            status, stats = latest.get(t.id, ("none", {}))
            out.append({"id": t.id, "title": t.title, "updated": t.updated_at.isoformat(), "section_id": t.section_id,
                        "status": status, "unsure": stats.get("unsure", 0)})
        return out


def typical_seconds() -> int | None:
    """How long a sheet usually takes here (median of the last 6), shown while one is being made."""
    with session_scope() as s:
        rows = (s.query(Sheet.stats).filter(Sheet.status == "ready").order_by(Sheet.id.desc()).limit(6).all())
    secs = sorted(r[0]["seconds"] for r in rows if r[0] and r[0].get("seconds"))
    return secs[len(secs) // 2] if secs else None


def get_topic(topic_id: int) -> dict | None:
    with session_scope() as s:
        t = s.get(Topic, topic_id)
        if not t:
            return None
        last = t.sheets[-1] if t.sheets else None
        return {"id": t.id, "title": t.title, "query": t.query, "lang": t.lang, "depth": t.depth,
                "section_id": t.section_id,
                "sheet": _sheet_dict(last) if last else None}


def delete_topic(topic_id: int) -> None:
    with session_scope() as s:
        t = s.get(Topic, topic_id)
        if t:
            s.delete(t)


def _sheet_dict(sh: Sheet) -> dict:
    return {"id": sh.id, "status": sh.status, "markdown": sh.markdown, "claims": sh.claims or [],
            "sources": [{k: v for k, v in src.items() if k != "text"} for src in (sh.sources or [])],
            "stats": sh.stats or {}, "error": sh.error, "model": sh.model, "created": sh.created_at.isoformat()}


def mark_interrupted() -> None:
    """At start-up: sheets still "working" belong to a run that ended with the app; say so instead of spinning."""
    with session_scope() as s:
        for sh in s.query(Sheet).filter(Sheet.status == "working").all():
            sh.status, sh.error = "error", "Przerwane, bo aplikacja została zamknięta. Kliknij Odśwież, żeby zrobić arkusz od nowa."


def save_markdown(sheet_id: int, markdown: str) -> None:
    """The page repaired a diagram: keep the repaired text."""
    with session_scope() as s:
        sh = s.get(Sheet, sheet_id)
        if sh and markdown:
            sh.markdown = markdown


# ---------- claims ----------
def _sentences(text: str) -> list[str]:
    """Split a line into sentences; a citation belongs to the sentence before it."""
    parts = re.split(r"(?<=[.!?])\s+(?=[\"„(*]*[A-ZĄĆĘŁŃÓŚŹŻ0-9])", text)
    return [p for p in parts if p.strip()]


def extract_claims(markdown: str) -> list[dict]:
    """Sentences with a citation or a number, every table body row, and the texts inside the app's own
    flow/cards blocks (boxes are facts too). Mermaid is checked separately (check_diagrams)."""
    claims, fence, in_table_body = [], None, False
    for i, line in enumerate(markdown.split("\n")):
        stripped = line.strip()
        if stripped.startswith("```"):
            fence = None if fence is not None else (stripped[3:].strip().lower() or "code")
            continue
        if fence in ("flow", "cards"):
            if stripped.startswith("->") or stripped == "---" or re.match(r"(?i)^img:\s*\d+$", stripped):
                continue
            if re.match(r"^\[[^\]]{1,40}\]\s", stripped) and not CITE.match(stripped):
                continue                                   # "[Badge] Title" line of a card
            text = stripped.split("|", 1)[1].strip() if fence == "flow" and "|" in stripped else stripped
            text = re.sub(r"^[-*+]\s+", "", text)
            if len(CITE.sub("", text).strip()) > 12:
                claims.append({"line": i, "text": text, "table": False})
            continue
        if not stripped.startswith("|"):
            in_table_body = False
        if fence or not stripped or stripped.startswith("#"):
            continue
        if re.match(r"^\|?[\s:|-]+\|?$", stripped):          # | --- | --- |: the rows below are the table body
            in_table_body = True
            continue
        if stripped.startswith("|"):
            # every body row is a claim, cited or not (a row of examples is facts too); the header row is not
            if in_table_body and len(CITE.sub("", stripped).strip("| ")) > 8:
                claims.append({"line": i, "text": stripped, "table": True})
            continue
        if re.match(r"^!\[[^\]]*\]\([^)]*\)\s*$", stripped):
            continue                                       # a picture line: its caption is not a claim
        body = re.sub(r"^(>\s*)*(💡\s*)?(\d+[.)]\s+|[-*+]\s+)?", "", stripped)
        for sent in _sentences(body):
            plain = MATH.sub("", CITE.sub("", sent))        # formulas are not claims: their digits are not facts
            if CITE.search(sent) or re.search(r"\d", plain):
                if len(plain.strip(" .,:;")) > 12:
                    claims.append({"line": i, "text": sent.strip(), "table": False})
    for n, c in enumerate(claims, 1):
        c["id"] = n
        c["cites"] = sorted({int(x) for x in CITE.findall(c["text"])})
    return claims


def resolve_images(markdown: str, images: list[dict]) -> str:
    """![caption](img:N) -> the real picture URL; unknown numbers are dropped. Same for "img: N" in cards."""
    by_n = {im["n"]: im for im in images}

    def md_img(m: re.Match) -> str:
        im = by_n.get(int(m.group(2)))
        return f"![{m.group(1)}]({im['url']})" if im else ""

    def card_img(m: re.Match) -> str:
        im = by_n.get(int(m.group(1)))
        return f"img: {im['url']}" if im else ""
    markdown = re.sub(r"!\[([^\]]*)\]\(img:\s*(\d+)\)", md_img, markdown)
    return re.sub(r"(?im)^\s*img:\s*(\d+)\s*$", card_img, markdown)


def images_prompt(images: list[dict]) -> str:
    if not images:
        return "(brak obrazów: nie wstawiaj obrazów)"
    return "\n".join(f"img:{im['n']} — {im['label']}: {im['desc']}" for im in images)


def _digits(text: str) -> str:
    return re.sub(r"[\s.,\u00a0\u202f]", "", text)


def numbers_in(text: str) -> list[str]:
    """Numbers of at least two digits in a claim (citations removed), e.g. years, counts, amounts."""
    plain = CITE.sub("", text)
    found = re.findall(r"\d[\d\s.,\u00a0\u202f]*\d", plain)
    return [n for n in (_digits(x) for x in found) if len(n) >= 2]


def stems(text: str) -> set[str]:
    """Word stems (first 6 letters): Polish inflects words ("chloroplasty", "chloroplastach"), so whole-word
    matching misses most of the evidence."""
    return {w[:6] for w in web.keywords(text) if len(w) > 2}


def _pieces(src: dict) -> list[str]:
    lines = [ln for ln in src["text"].split("\n") if ln.strip() and not ln.startswith("## ")]
    out = []
    for ln in lines:                                   # long paragraphs -> sentences
        out.extend(_sentences(ln) if len(ln) > 400 else [ln])
    return out


def _best_passage(src: dict, terms: set[str], nums: list[str], windows: int, limit: int) -> tuple[float, str]:
    pieces = _pieces(src)
    scored = [(len(terms & stems(p)) + 2 * sum(1 for x in nums if x in _digits(p)), j) for j, p in enumerate(pieces)]
    best = sorted(scored, reverse=True)[:windows]
    keep = sorted({k for sc, j in best if sc > 0 for k in (j - 1, j, j + 1) if 0 <= k < len(pieces)})
    return sum(sc for sc, _ in best), " ".join(pieces[k] for k in keep)[:limit]


def evidence_for(claim: dict, sources: dict[int, dict], windows: int = 4, limit: int = 1200,
                 others: int = 0) -> str:
    """The best-matching passages of the cited sources (all sources when nothing is cited). others > 0 adds the
    best passages of uncited sources too (the writer sometimes cites the wrong number)."""
    plain = CITE.sub("", claim["text"])
    terms, nums = stems(plain), numbers_in(claim["text"])
    cited = [sources[n] for n in claim["cites"] if n in sources]
    picked = []
    for src in cited or list(sources.values()):
        score, text = _best_passage(src, terms, nums, windows, limit)
        if text:
            picked.append((score, src["n"], text))
    if not cited:
        picked = sorted(picked, reverse=True)[:3]
    elif others:
        rest = [(*_best_passage(s, terms, nums, 2, 700), s["n"]) for s in sources.values() if s not in cited]
        picked += [(sc, n, t) for sc, t, n in sorted(rest, reverse=True)[:others] if t]
    return "\n".join(f"[{n}] {t}" for _, n, t in picked) or "(brak pasujących fragmentów)"


def parse_verdicts(text: str) -> dict[int, dict]:
    """Lines "id | S | quote", "id | P | note", "id | U | note", "id | C | note | fixed sentence"."""
    out = {}
    for line in text.splitlines():
        parts = [p.strip() for p in line.strip().strip("`*").split("|")]
        if len(parts) < 2:
            continue
        num = re.sub(r"\D", "", parts[0])
        code = parts[1][:1].upper()
        if not num or code not in prompts.VERDICT_CODES:
            continue
        verdict = prompts.VERDICT_CODES[code]
        third = parts[2].strip('"„”') if len(parts) > 2 else ""
        out[int(num)] = {"verdict": verdict, "quote": third if code == "S" else "",
                         "note": "" if code == "S" else third,
                         "fix": "|".join(parts[3:]).strip() if code == "C" and len(parts) > 3 else ""}
    return out


def _check(batch: list[dict], by_n: dict, frugal: bool = False, **evidence_kw) -> dict[int, dict]:
    """One request checks several claims; a compact line format (not JSON) keeps the answer short and fast."""
    blocks = [f"### Twierdzenie {c['id']}\n{c['text']}\nFragmenty źródeł:\n{evidence_for(c, by_n, **evidence_kw)}"
              for c in batch]
    if not frugal:
        gentle.breathe()                   # a short idle moment for the screen between requests (local model only)
    try:
        text = ollama.complete([{"role": "system", "content": prompts.VERIFY_SYSTEM},
                                {"role": "user", "content": "\n\n".join(blocks)}],
                               temperature=0.1, max_tokens=120 * len(batch) + 100)
    except ollama.AIError as exc:
        log.warning("Verification batch failed: %s", exc)
        return {}
    found = parse_verdicts(text)
    ids = {c["id"] for c in batch}
    return {k: v for k, v in found.items() if k in ids}


def quote_found(quote: str, sources: list[dict]) -> bool:
    """Is the verifier's quote really in a source? Word-stem overlap, so small copying slips still count."""
    words = stems(quote)
    if len(words) < 3:
        return False
    return any(len(words & stems(src["text"])) >= 0.8 * len(words) for src in sources)


VERDICT_WORDS = {"supported", "partial", "unsupported", "contradicted", ""}


def verify_claims(claims: list[dict], sources: list[dict], on_progress=lambda done, total: None,
                  frugal: bool = False) -> list[dict]:
    """Two passes. Pass 1: every claim against short passages of its cited sources. Pass 2: claims that did
    not pass get a second look with much more of their sources (and of the other sources), so a claim is not
    flagged only because the matching sentence was missed.
    frugal (a paid cloud model): one pass only, in bigger batches, so the instructions are sent fewer times."""
    by_n = {s["n"]: s for s in sources}
    results: dict[int, dict] = {}
    size = 16 if frugal else VERIFY_BATCH
    for start in range(0, len(claims), size):
        results.update(_check(claims[start:start + size], by_n, frugal, **({"windows": 3, "limit": 700} if frugal else {})))
        on_progress(min(start + size, len(claims)), len(claims), 1)
    doubtful = [] if frugal else [c for c in claims if results.get(c["id"], {}).get("verdict") != "supported"]
    for start in range(0, len(doubtful), 3):
        second = _check(doubtful[start:start + 3], by_n, windows=8, limit=2600, others=2)
        for cid, r in second.items():
            if cid in results or r.get("verdict") == "supported":
                results[cid] = r
        on_progress(min(start + 3, len(doubtful)), len(doubtful), 2)
    out = []
    for c in claims:
        r = results.get(c["id"], {"verdict": "unchecked", "note": "Nie udało się sprawdzić.", "fix": ""})
        verdict, note, fix = r.get("verdict", "unchecked"), (r.get("note") or "").strip(), (r.get("fix") or "").strip()
        if note.lower() in VERDICT_WORDS:
            note = ""
        # The model must quote its evidence; a "supported" with a quote that is not in the sources is not trusted.
        quote = (r.get("quote") or "").strip()
        if verdict == "supported" and not quote_found(quote, sources):
            verdict, note = "partial", "Weryfikator nie wskazał fragmentu źródła, który to potwierdza."
        # Hard check: every number in the claim must appear in a cited source (models miss changed digits).
        cited_text = _digits(" ".join(by_n[n]["text"] for n in c["cites"] if n in by_n))
        missing = [x for x in numbers_in(c["text"]) if cited_text and x not in cited_text]
        if missing and verdict == "supported":
            verdict, note = "partial", f"Liczba {', '.join(missing[:3])} nie występuje w cytowanym źródle."
        out.append({**c, "verdict": verdict, "note": note, "fix": fix, "quote": quote})
    return out


def _attr(text: str) -> str:
    # "$" escaped too: the page renders $...$ as math, and math inside an attribute broke the HTML
    return html.escape(CITE.sub("", text), quote=True).replace("$", "&#36;")


def _same_topic(fix: str, original: str) -> bool:
    """A correction must be about the same thing (shared words), not some other sentence from the sources."""
    a, b = stems(CITE.sub("", original)), stems(CITE.sub("", fix))
    return bool(a) and len(a & b) >= max(1, 0.3 * min(len(a), len(b)))


def apply_verification(markdown: str, claims: list[dict]) -> str:
    """Contradicted claims are replaced by the corrected text and marked as corrected; unsupported or partial
    ones are highlighted as uncertain (kept as written: an automatic rewrite of a half-right sentence tends to
    lose correct details), with the reason on hover."""
    lines = markdown.split("\n")
    for c in claims:
        line = lines[c["line"]]
        if c["text"] not in line:
            continue
        verdict, fix = c["verdict"], c["fix"]
        if c["table"]:
            if verdict in ("unsupported", "contradicted", "partial"):
                c["status"] = "unsure"
                mark = f'<mark class="unsure badge-only" data-note="{_attr(c["note"] or "Niepewne")}">?</mark>'
                lines[c["line"]] = re.sub(r"\|\s*$", f" {mark} |", line, count=1) if line.rstrip().endswith("|") \
                    else line + " " + mark
            else:
                c["status"] = "ok" if verdict == "supported" else "unchecked"
            continue
        if (verdict == "contradicted" and fix and fix != c["text"] and CITE.search(fix)
                and _same_topic(fix, c["text"])):
            c["status"] = "fixed"
            new = f'<mark class="fixed" data-note="{_attr("Poprawione po sprawdzeniu. Było: " + CITE.sub("", c["text"]))}">{fix}</mark>'
        elif verdict in ("unsupported", "partial", "contradicted"):
            c["status"] = "unsure"
            if len(CITE.sub("", c["text"]).strip()) < 40 or "**" in c["text"][:3]:
                continue        # a short phrase or a bold term: listed under the sheet, not highlighted in the text
            new = f'<mark class="unsure" data-note="{_attr(c["note"] or "Źródła tego nie potwierdzają.")}">{c["text"]}</mark>'
        else:
            c["status"] = "ok" if verdict == "supported" else "unchecked"
            continue
        lines[c["line"]] = line.replace(c["text"], new, 1)
    return "\n".join(lines)


MERMAID_KEYWORDS = {"graph", "flowchart", "mindmap", "timeline", "title", "section", "root", "subgraph", "end",
                    "td", "lr", "tb", "rl", "bt", "sequencediagram", "participant", "classdef", "style"}


def diagram_labels(code: str) -> list[str]:
    """Readable labels of a Mermaid diagram: quoted/bracketed node texts and plain lines (mindmap, timeline)."""
    labels = re.findall(r'[\[({]+"?([^"\])}\[]{3,}?)"?[\])}]+', code)
    for line in code.split("\n"):
        t = line.strip()
        if not t or re.search(r"-->|---|==>|-\.->|[\[\]{}()]", t):
            continue
        t = re.sub(r"^(root|section|title)\s+", "", t, flags=re.I)
        for part in t.split(":"):
            part = part.strip()
            if len(part) > 2 and part.lower() not in MERMAID_KEYWORDS and not re.fullmatch(r"[\w-]+\s+(TD|LR|TB|RL|BT)", part):
                labels.append(part)
    return list(dict.fromkeys(x.strip() for x in labels if x.strip()))


def check_diagrams(markdown: str, sources: list[dict]) -> tuple[str, list[str]]:
    """Diagrams are not sentences, so the claim check skips them. Each label must have its words in the sources
    or in the sheet's text (which is checked claim by claim); labels that do not get listed under the diagram."""
    prose = re.sub(r"```[\s\S]*?```", " ", markdown)      # the sheet's own (checked) text, e.g. Polish names
    corpus = stems(" ".join(s["text"] for s in sources) + " " + prose)
    flagged_all: list[str] = []

    def review(m: re.Match) -> str:
        code = m.group(1)
        flagged = []
        for label in diagram_labels(code):
            words = {w for w in stems(label) if not w.isdigit()}
            if words and len(words & corpus) < 0.6 * len(words):
                flagged.append(label)
        if not flagged:
            return m.group(0)
        flagged_all.extend(flagged)
        note = "; ".join(flagged[:6])
        return (m.group(0) + "\n\n" +
                f'<mark class="unsure badge-only" data-note="Tych elementów diagramu nie ma w źródłach.">Niepotwierdzone w źródłach: {html.escape(note)}</mark>')
    return re.sub(r"```mermaid\n([\s\S]*?)```", review, markdown), flagged_all


def clean_markdown(text: str) -> str:
    text = text.strip()
    text = re.sub(r"^```(?:markdown|md)?\s*\n", "", text)
    text = re.sub(r"\n```\s*$", "", text)
    # the app lists the sources itself: drop a bibliography the model may add anyway
    text = re.split(r"\n#{1,3}\s*(Źródła|Bibliografia|Sources|References)\s*\n", text)[0]
    return text.strip()


def sources_prompt(sources: list[dict]) -> str:
    return "\n\n".join(f"=== ŹRÓDŁO [{s['n']}] {s['title']} ({s['domain']}, {s['date_kind']} {s['date'] or 'data nieznana'}) ===\n"
                       f"{s['text']}" for s in sources)


# ---------- the whole job ----------
def generate(topic_id: int, emit) -> None:
    with _job_lock, gentle.gentle():       # low priority for the model server: the PC stays usable
        _generate(topic_id, emit)


def _generate(topic_id: int, emit) -> None:
    t0 = time.monotonic()
    today = date.today().isoformat()
    with session_scope() as s:
        t = s.get(Topic, topic_id)
        if not t:
            return
        query, lang, depth = t.query, t.lang, t.depth
        model = ollama.current_model()
        frugal = ollama.frugal(model)          # a paid cloud model: fewer sources, shorter answer, one check
        sheet = Sheet(topic_id=topic_id, status="working", model=model)
        s.add(sheet)
        s.flush()
        sheet_id = sheet.id
    emit("start", {"sheet_id": sheet_id, "model": model})
    try:
        emit("status", {"text": "Planuję arkusz", "step": 1})
        plan = ollama.complete_json(
            [{"role": "system", "content": prompts.PLAN_SYSTEM.format(today=today)},
             {"role": "user", "content": f"Temat ucznia: {query}"}], prompts.PLAN_SCHEMA, max_tokens=700)
        title = (plan.get("title") or query).strip()[:200]
        with session_scope() as s:
            s.get(Topic, topic_id).title = title
        emit("title", {"title": title})

        emit("status", {"text": "Szukam źródeł", "step": 2})
        sources, images = gather_mod.gather(plan, query, ollama.source_budget(model),
                                    on_status=lambda text: emit("status", {"text": text, "step": 2}),
                                    max_pages=4 if frugal else 8)
        if not sources:
            raise ollama.AIError("Nie znalazłem żadnych źródeł (brak internetu?). Bez źródeł nie piszę arkusza, "
                                 "żeby nie uczyć Cię niesprawdzonych rzeczy.")
        emit("sources", {"sources": [{k: v for k, v in x.items() if k != "text"} for x in sources], "images": images})

        emit("status", {"text": "Piszę arkusz ze źródeł", "step": 3})
        gentle.calm_model_server()
        system = prompts.WRITE_SYSTEM.format(
            lang_name=prompts.LANG_NAME.get(lang, "polsku"), today=today, depth=prompts.DEPTH[depth],
            sections=", ".join(plan.get("sections", [])) or "dobierz sam",
            visuals="; ".join(plan.get("visual_ideas", [])) or "dobierz sam")
        user = (f"Temat: {title}\n\nŹRÓDŁA:\n\n{sources_prompt(sources)}\n\nOBRAZY (Wikimedia Commons), których możesz "
                f"użyć:\n{images_prompt(images)}\n\nNapisz arkusz do nauki tematu: {title}.")
        parts, buf, last = [], [], time.monotonic()
        for token in ollama.stream([{"role": "system", "content": system}, {"role": "user", "content": user}],
                                   temperature=0.3, max_tokens=6000 if frugal else 4000):   # length follows the topic; only checking is kept light
            parts.append(token)
            buf.append(token)
            if time.monotonic() - last > 0.08:
                emit("token", {"text": "".join(buf)})
                buf, last = [], time.monotonic()
        if buf:
            emit("token", {"text": "".join(buf)})
        markdown = clean_markdown("".join(parts))
        t_write = time.monotonic() - t0

        claims = extract_claims(markdown)
        emit("status", {"text": f"Arkusz gotowy do czytania. Sprawdzam {len(claims)} twierdzeń ze źródłami", "step": 4})
        checked = verify_claims(claims, sources, on_progress=lambda d, n, rnd: emit("status", {"text": (
            f"Możesz już czytać. Sprawdzam twierdzenia ze źródłami ({d}/{n})" if rnd == 1 else
            f"Drugie sprawdzenie wątpliwych twierdzeń ({d}/{n})"), "step": 4}), frugal=frugal)
        final = apply_verification(markdown, checked)
        final, diagram_flags = check_diagrams(final, sources)
        final = resolve_images(final, images)
        counts = {k: sum(1 for c in checked if c.get("status") == k) for k in ("ok", "fixed", "unsure", "unchecked")}
        counts["unsure"] += len(diagram_flags)
        stats = {**counts, "claims": len(checked), "sources": len(sources), "as_of": today,
                 "time_sensitive": bool(plan.get("time_sensitive")), "seconds": round(time.monotonic() - t0),
                 "write_seconds": round(t_write), "uncited": sum(1 for c in checked if not c["cites"]),
                 "diagram_flags": diagram_flags, "images": images}
        claim_view = [{k: c.get(k) for k in ("id", "text", "cites", "verdict", "note", "fix", "quote", "status")} for c in checked]
        with session_scope() as s:
            sh = s.get(Sheet, sheet_id)
            sh.markdown, sh.sources, sh.claims, sh.stats, sh.status = final, sources, claim_view, stats, "ready"
            s.get(Topic, topic_id).updated_at = sh.created_at
        log.info("Sheet %s ready in %ss: %s", sheet_id, stats["seconds"], counts)
        emit("done", {"topic": get_topic(topic_id)})
    except Exception as exc:                 # noqa: BLE001  (shown to the learner)
        log.exception("Sheet generation failed")
        with session_scope() as s:
            sh = s.get(Sheet, sheet_id)
            sh.status, sh.error = "error", str(exc)[:500]
        emit("error", {"text": str(exc)[:300] if isinstance(exc, (ollama.AIError, ValueError))
                       else f"Coś poszło nie tak: {exc}"[:300]})


def fix_mermaid(code: str) -> str:
    text = ollama.complete([{"role": "system", "content": prompts.MERMAID_FIX_SYSTEM},
                            {"role": "user", "content": code}], temperature=0.1, max_tokens=800)
    return re.sub(r"^```(?:mermaid)?\s*|\s*```$", "", text.strip())
