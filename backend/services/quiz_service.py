"""Quizzes about a topic, made only from what passed the fact check.

Two kinds of questions:
- auto (no model, instant): put steps in order (flow blocks, sequences), fill the gap (bold key terms, years in
  verified sentences), match pairs (term -> description from lists and cards);
- model (on request): multiple choice with believable wrong answers, open questions graded by the model.

Answers are checked here, not in the page, so open answers can be graded and every attempt is stored."""
from __future__ import annotations

import difflib
import logging
import random
import re
import threading
import unicodedata
from datetime import datetime, timezone

from sqlalchemy import func

from backend import prompts
from backend.db.session import session_scope
from backend.models import Attempt, QuizItem, Sheet, Topic
from backend.providers import gentle, ollama
from backend.services.sheet_service import CITE, stems

log = logging.getLogger(__name__)
_model_lock = threading.Lock()
AUTO_VERSION = 2                          # bump when the auto question generators change
SEQ_WORDS = re.compile(r"(?i)etap|krok|kolejn|przebieg|faz[aey]|okres|proces|chronolog|najpierw|następnie|cykl|"
                       r"stages?|steps?|order|phases?|sequence|timeline|oś czasu")
SKIP_SECTION = re.compile(r"(?i)najważniejsze do zapamiętania|key takeaways|podsumowanie")


# ---------- text helpers ----------
def plain(text: str) -> str:
    """Markdown/marks/citations out: what the learner should see in a question."""
    text = re.sub(r"<mark[^>]*>|</mark>", "", text or "")
    text = CITE.sub("", text)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"\\(rightarrow|to|longrightarrow)\b", "→", text)
    text = re.sub(r"\\(leftarrow)\b", "←", text)
    text = re.sub(r"\\text\{([^}]*)\}", r"\1", text)
    text = text.replace("$", "")
    text = re.sub(r"[*_`]{1,3}", "", text)
    text = re.sub(r"^\s*(>\s*)+", "", text)
    return " ".join(text.split()).strip(" .;:")


def norm(text: str) -> str:
    text = unicodedata.normalize("NFKD", (text or "").lower().replace("ł", "l"))
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return " ".join(re.sub(r"[^\w\s]", " ", text).split())


def close_enough(answer: str, expected: str) -> bool:
    """Typed answers: case, Polish letters and small typos do not matter, and an inflected form of the same
    word counts ("chloroplastach" for "chloroplasty")."""
    a, e = norm(answer), norm(expected)
    if not a or not e:
        return False
    if a == e:
        return True
    if difflib.SequenceMatcher(None, a, e).ratio() >= 0.85:
        return True
    aw, ew = a.split(), e.split()
    if len(aw) == len(ew) and all(len(x) >= 4 and len(y) >= 4 and
                                  len(_common_prefix(x, y)) >= max(4, min(len(x), len(y)) - 3)
                                  for x, y in zip(aw, ew)):
        return True
    return False


def _common_prefix(a: str, b: str) -> str:
    n = 0
    while n < min(len(a), len(b)) and a[n] == b[n]:
        n += 1
    return a[:n]


def _cites(text: str) -> list[int]:
    return sorted({int(x) for x in CITE.findall(text or "")})


def _unverified(line: str) -> bool:
    return 'class="unsure' in line


# ---------- auto questions (from the sheet's structure) ----------
def _sections(markdown: str) -> list[tuple[str, list[str]]]:
    """(heading, lines) per ## section, code blocks kept inside their section."""
    out, heading, lines = [], "", []
    for line in markdown.split("\n"):
        if re.match(r"^#{1,3}\s", line):
            if lines:
                out.append((heading, lines))
            heading, lines = plain(re.sub(r"^#+\s*(\d+\.\s*)?", "", line)), []
        else:
            lines.append(line)
    if lines:
        out.append((heading, lines))
    return out


def order_items(markdown: str) -> list[dict]:
    items = []
    for heading, lines in _sections(markdown):
        if SKIP_SECTION.search(heading):
            continue
        text = "\n".join(lines)
        for body in re.findall(r"```flow[ \t]*\n([\s\S]*?)```", text):
            boxes = [ln.strip() for ln in body.split("\n") if ln.strip() and not ln.strip().startswith("->")]
            if any(_unverified(b) for b in boxes) or not 3 <= len(boxes) <= 7:
                continue
            steps = [{"text": plain(b.split("|", 1)[0]), "detail": plain(b.split("|", 1)[1]) if "|" in b else ""}
                     for b in boxes]
            if len({s["text"] for s in steps}) == len(steps) and all(2 < len(s["text"]) < 90 for s in steps):
                items.append({"kind": "order", "prompt": f"Ułóż we właściwej kolejności: {heading or 'etapy'}",
                              "steps": steps, "cites": _cites(body),
                              "explanation": " → ".join(s["text"] for s in steps)})
        # numbered lists that describe a sequence (stages, steps, periods)
        run, context = [], ""
        for line in lines + [""]:
            m = re.match(r"^\s*\d+[.)]\s+(.*)$", line)
            if m and not line.startswith(" " * 4):
                run.append(m.group(1))
                continue
            if len(run) >= 3 and not any(_unverified(r) for r in run) and (
                    SEQ_WORDS.search(context + " " + heading) or _years_ascending(run)):
                steps = []
                for r in run[:7]:
                    label = re.match(r"^\*\*(.+?)\*\*", r)
                    steps.append({"text": plain(label.group(1) if label else r)[:90],
                                  "detail": plain(r[label.end():]) if label else ""})
                if len({s["text"] for s in steps}) == len(steps):
                    items.append({"kind": "order", "prompt": f"Ułóż we właściwej kolejności: {heading or 'kroki'}",
                                  "steps": steps, "cites": _cites(" ".join(run)),
                                  "explanation": " → ".join(s["text"] for s in steps)})
            run = []
            if line.strip():
                context = line
    return items


def _years_ascending(run: list[str]) -> bool:
    years = [int(m.group(0)) for m in (re.search(r"\b(1\d{3}|20\d\d)\b", r) for r in run) if m]
    return len(years) == len(run) and years == sorted(years) and len(set(years)) > 1


def cloze_items(claims: list[dict], limit: int = 8) -> list[dict]:
    """Gap-fill from verified sentences: the bold key term (or a year) is the gap."""
    items, used = [], set()
    for c in claims:
        if c.get("status") != "ok" or c.get("table") or c["text"].lstrip().startswith("|"):
            continue
        raw = c["text"]
        if not 40 <= len(plain(raw)) <= 280:
            continue
        for term in re.findall(r"\*\*([^*]{3,40})\*\*", raw):
            t = plain(term)
            if norm(t) in used or len(t) < 3 or re.fullmatch(r"[\d\s.,-]+", t):
                continue
            if t.endswith(":") or term.rstrip().endswith(":"):
                continue                  # "**Label:** text" is a heading, not a fact to recall
            if " (" in t:                  # "RuBP (rybulozo-1,5-bisfosforan)": type the name, keep the rest as a clue
                t, rest = t.split(" (", 1)
                raw = raw.replace(f"**{term}**", f"**{t}** ({rest}", 1)
                term = t
            if len(t) > 30 or len(t.split()) > 3:
                continue
            sentence = plain(raw.replace(f"**{term}**", "@@GAP@@", 1))
            if "@@GAP@@" not in sentence or sentence.startswith("@@GAP@@:"):
                continue
            before, after = sentence.split("@@GAP@@", 1)
            if len(before) + len(after) < 25 or term.rstrip().endswith(":") or re.match(r"^\s*[:–—-]", after):
                continue                  # "**Label:** text" is a heading, not a fact to recall
            used.add(norm(t))
            items.append({"kind": "cloze", "prompt": "Uzupełnij lukę", "before": before, "after": after,
                          "answer": t, "cites": c["cites"], "explanation": plain(raw)})
            break
        if len(items) >= limit:
            break
    for c in claims:                      # a few dates too: years are worth remembering
        if len(items) >= limit + 3:
            break
        if c.get("status") != "ok" or c.get("table") or "**" in c["text"] or c["text"].lstrip().startswith("|"):
            continue
        text = plain(c["text"])
        m = re.search(r"\b(1\d{3}|20\d\d)\b", text)
        if m and 40 <= len(text) <= 240 and m.group(0) not in used:
            used.add(m.group(0))
            items.append({"kind": "cloze", "prompt": "Uzupełnij rok", "before": text[:m.start()],
                          "after": text[m.end():], "answer": m.group(0), "cites": c["cites"], "explanation": text})
    return items


def match_items(markdown: str) -> list[dict]:
    """Term -> description pairs from bullet lists ("**Term:** description") and from cards."""
    items = []
    for heading, lines in _sections(markdown):
        if SKIP_SECTION.search(heading):
            continue
        groups, run = [], []
        for line in lines + [""]:
            # top-level bullets only: nested ones ("Zaleta:", "Mechanizm:") make sense only under their parent
            m = re.match(r"^ ?(?:[-*+]|\d+[.)])\s+\*\*(.{2,50}?)\*\*\s*[:–—-]?\s*(.{12,})$", line)
            if re.match(r"^\s{2,}[-*+]", line):
                continue                  # a nested bullet does not break its parent list
            if m and not _unverified(line):
                run.append((plain(m.group(1)).rstrip(":"), plain(m.group(2)), _cites(line)))
            else:
                if len(run) >= 3:
                    groups.append(run)
                run = []
        text = "\n".join(lines)
        for body in re.findall(r"```cards[ \t]*\n([\s\S]*?)```", text):
            pairs = []
            for card in re.split(r"\n\s*---+\s*\n", body):
                rows = [r.strip() for r in card.split("\n") if r.strip()]
                if not rows or any(_unverified(r) for r in rows):
                    continue
                title = re.sub(r"^\[[^\]]{1,40}\]\s*", "", rows[0])
                desc = next((r for r in rows[1:] if not r.startswith(("-", "*", "img:"))), "")
                if title and desc:
                    pairs.append((plain(title), plain(desc), _cites(desc)))
            if len(pairs) >= 3:
                groups.append(pairs)
        for g in groups:
            g = g[:5]
            if len({norm(t) for t, _, _ in g}) < len(g):
                continue
            items.append({"kind": "match", "prompt": f"Połącz w pary: {heading or 'pojęcia'}",
                          "pairs": [{"left": t, "right": d[:160]} for t, d, _ in g],
                          "cites": sorted({n for _, _, cs in g for n in cs}),
                          "explanation": "; ".join(f"{t}: {d[:80]}" for t, d, _ in g)})
    return items


def auto_items(sheet: dict) -> list[dict]:
    md, claims = sheet["markdown"], sheet.get("claims") or []
    return order_items(md) + match_items(md) + cloze_items(claims)


# ---------- storing and preparing ----------
def _latest_sheet(s, topic_id: int) -> Sheet | None:
    return (s.query(Sheet).filter(Sheet.topic_id == topic_id, Sheet.status == "ready")
            .order_by(Sheet.id.desc()).first())


def prepare(topic_id: int) -> dict:
    """Makes the auto questions for the newest sheet (once) and says what is there."""
    with session_scope() as s:
        sheet = _latest_sheet(s, topic_id)
        if not sheet:
            return {"error": "Ten temat nie ma jeszcze gotowego arkusza."}
        have = s.query(QuizItem).filter(QuizItem.sheet_id == sheet.id).all()
        stale = [i for i in have if i.source == "auto" and i.data.get("v") != AUTO_VERSION]
        for i in stale:                   # better generator since: make them again
            s.delete(i)
        if stale:
            s.flush()
            have = [i for i in have if i not in stale]
        if not any(i.source == "auto" for i in have):
            for data in auto_items({"markdown": sheet.markdown, "claims": sheet.claims}):
                s.add(QuizItem(topic_id=topic_id, sheet_id=sheet.id, kind=data["kind"], source="auto",
                               data={**data, "v": AUTO_VERSION}))
            s.flush()
            have = s.query(QuizItem).filter(QuizItem.sheet_id == sheet.id).all()
        kinds = {}
        for i in have:
            kinds[i.kind] = kinds.get(i.kind, 0) + 1
        return {"sheet_id": sheet.id, "total": len(have), "kinds": kinds,
                "has_model": any(i.source == "model" for i in have), "busy": _model_lock.locked()}


def _facts(sheet: Sheet, limit: int = 60) -> list[dict]:
    facts = [{"n": k, "text": plain(c["text"]), "cites": c.get("cites", [])}
             for k, c in enumerate((c for c in (sheet.claims or []) if c.get("status") == "ok"), 1)]
    return [f for f in facts if len(f["text"]) > 20][:limit]


def _support(option: str, question: str, facts: list[dict]) -> float:
    """How well the verified facts back this option as THE answer: the option's words must be in a fact, and
    that fact should be about what the question asks (shares its words)."""
    words, asked = stems(option), stems(question)
    best = 0.0
    for f in facts:
        fs = stems(f["text"])
        cover = len(words & fs) / len(words) if words else float(norm(option) in norm(f["text"]))
        best = max(best, cover * (1 + len(asked & fs)))
    return best


def validate_model_question(q: dict, facts: dict[int, dict]) -> tuple[dict | None, str]:
    """Keeps a model question only if the verified facts back it. Returns (question, reason it was dropped)."""
    used = [facts[n] for n in q.get("facts", []) if isinstance(n, int) and n in facts]
    question = " ".join((q.get("question") or "").split())
    if not used or len(question) < 10:
        return None, "no facts"
    cites = sorted({c for f in used for c in f["cites"]})
    base = {"prompt": question, "explanation": " ".join((q.get("explanation") or "").split()),
            "cites": cites, "facts": [f["text"] for f in used]}
    if q.get("type") == "choice":
        answer = " ".join(str(q.get("answer") or "").split()).rstrip(".")
        wrong = [" ".join(str(o).split()).rstrip(".") for o in q.get("wrong") or [] if str(o).strip()][:3]
        options = [answer] + wrong
        if not answer or len(wrong) < 3 or len({norm(o) for o in options}) < 4:
            return None, "options"
        if re.search(r"(?i)wszystkie (powyższe|odpowiedzi)|żadn[aey] z powyższych|all of the above", " ".join(options)):
            return None, "all/none of the above"
        if stems(answer) and stems(answer) <= stems(question):
            return None, "question gives the answer away"
        right = _support(answer, question, used)
        if right < 0.5:
            return None, "answer not in the facts"
        # a wrong option the facts back just as well: the key is ambiguous or simply wrong
        if any(_support(w, question, list(facts.values())) >= right for w in wrong):
            return None, "a distractor is backed as well"
        order = list(range(4))
        random.shuffle(order)
        return {**base, "kind": "choice", "options": [options[i] for i in order], "answer": order.index(0)}, ""
    if q.get("type") == "open":
        points = [p.strip() for p in q.get("key_points") or [] if p.strip()][:4]
        answer = " ".join((q.get("model_answer") or "").split())
        if len(points) < 2 or len(answer) < 15:
            return None, "open: too thin"
        return {**base, "kind": "open", "model_answer": answer, "key_points": points}, ""
    return None, "type"


def generate_model_questions(topic_id: int, emit=lambda kind, data: None) -> None:
    """Multiple choice + open questions from the verified facts (one model request, ~1 min)."""
    if not _model_lock.acquire(blocking=False):
        emit("error", {"text": "Pytania już się tworzą."})
        return
    try:
        with session_scope() as s:
            sheet = _latest_sheet(s, topic_id)
            topic = s.get(Topic, topic_id)
            if not sheet or not topic:
                emit("error", {"text": "Brak gotowego arkusza."})
                return
            sheet_id, lang, facts = sheet.id, topic.lang, _facts(sheet)
        if len(facts) < 5:
            emit("error", {"text": "Za mało sprawdzonych faktów, żeby ułożyć pytania."})
            return
        emit("status", {"text": "Układam pytania ze sprawdzonych faktów"})
        n_choice, n_open = (7, 3) if len(facts) >= 20 else (5, 2)
        system = prompts.QUIZ_SYSTEM.format(lang_name=prompts.LANG_NAME.get(lang, "polsku"),
                                            n_choice=n_choice, n_open=n_open)
        listing = "\n".join(f"{f['n']}. {f['text']}" for f in facts)
        with gentle.gentle():
            data = ollama.complete_json([{"role": "system", "content": system},
                                         {"role": "user", "content": f"FAKTY:\n{listing}"}],
                                        prompts.QUIZ_SCHEMA, temperature=0.3, max_tokens=3500)
        by_n = {f["n"]: f for f in facts}
        raw = [{**q, "type": kind, "facts": q.get("fact_numbers", []), "answer": q.get("correct_answer"),
                "wrong": q.get("wrong_answers")}
               for kind in ("choice", "open") for q in data.get(kind, []) if isinstance(q, dict)]
        kept = []
        for q in raw:
            v, why = validate_model_question(q, by_n)
            if v:
                kept.append(v)
            else:
                log.info("Quiz question dropped (%s): %s | %s | %s", why, (q.get("question") or "")[:120],
                         q.get("answer"), q.get("facts"))
        with session_scope() as s:
            s.query(QuizItem).filter(QuizItem.sheet_id == sheet_id, QuizItem.source == "model").delete()
            for q in kept:
                s.add(QuizItem(topic_id=topic_id, sheet_id=sheet_id, kind=q["kind"], source="model", data=q))
        log.info("Quiz for topic %s: %d of %d model questions kept", topic_id, len(kept), len(raw))
        emit("done", {"added": len(kept)})
    except Exception as exc:                # noqa: BLE001
        log.exception("Quiz generation failed")
        emit("error", {"text": f"Nie udało się ułożyć pytań: {exc}"[:300]})
    finally:
        _model_lock.release()


# ---------- a quiz session ----------
def _public(item: QuizItem) -> dict:
    """What the page gets: never the answer."""
    d = item.data
    out = {"id": item.id, "kind": item.kind, "prompt": d.get("prompt", ""), "source": item.source}
    if item.kind == "choice":
        out["options"] = d["options"]
    elif item.kind == "cloze":
        out.update(before=d["before"], after=d["after"], hint=d["answer"][0] + "…" + f" ({len(d['answer'])} znaków)")
    elif item.kind == "order":
        steps = [{"id": k, "text": st["text"]} for k, st in enumerate(d["steps"])]
        while len(steps) > 1 and [s["id"] for s in steps] == list(range(len(steps))):
            random.shuffle(steps)
        out["steps"] = steps
    elif item.kind == "match":
        left = [{"id": k, "text": p["left"]} for k, p in enumerate(d["pairs"])]
        right = [{"id": k, "text": p["right"]} for k, p in enumerate(d["pairs"])]
        random.shuffle(left)
        random.shuffle(right)
        out.update(left=left, right=right)
    return out


def session(topic_id: int, n: int = 10) -> dict:
    """n questions: the ones answered wrong last time first, then new ones, then the longest ago; kinds mixed."""
    info = prepare(topic_id)
    if "error" in info:
        return info
    with session_scope() as s:
        items = s.query(QuizItem).filter(QuizItem.sheet_id == info["sheet_id"]).all()
        last = dict(s.query(Attempt.item_id, func.max(Attempt.id)).filter(Attempt.topic_id == topic_id)
                    .group_by(Attempt.item_id).all())
        attempts = {a.id: a for a in s.query(Attempt).filter(Attempt.id.in_(list(last.values()) or [0])).all()}

        def rank(item: QuizItem):
            a = attempts.get(last.get(item.id))
            if a is None:
                return (1, random.random())
            if a.score < 1:
                return (0, a.score)
            return (2, a.created_at.timestamp())
        by_kind: dict[str, list] = {}
        for it in sorted(items, key=rank):
            by_kind.setdefault(it.kind, []).append(it)
        picked, kinds = [], list(by_kind)
        random.shuffle(kinds)
        while len(picked) < n and any(by_kind.values()):
            for k in kinds:                       # round robin over the kinds, best-ranked first
                if by_kind[k] and len(picked) < n:
                    picked.append(by_kind[k].pop(0))
        # due ones (wrong last time) stay at the front, the rest is shuffled
        due = [p for p in picked if rank(p)[0] == 0]
        rest = [p for p in picked if rank(p)[0] != 0]      # already alternating kinds
        return {**info, "items": [_public(i) for i in due + rest]}


def grade_open(data: dict, answer: str) -> dict:
    if len(answer.strip()) < 3 or re.fullmatch(r"(?i)\s*(nie wiem|nwm|\?+|-+|brak)\s*[.!]*\s*", answer):
        return {"score": 0, "hit": [], "missed": data["key_points"], "feedback": "Brak odpowiedzi."}
    user = (f"Pytanie: {data['prompt']}\nOdpowiedź wzorcowa: {data['model_answer']}\n"
            f"Kluczowe punkty: {'; '.join(data['key_points'])}\nSprawdzone fakty: {' '.join(data.get('facts', []))}\n\n"
            f"Odpowiedź ucznia: {answer.strip()[:1500]}")
    # no gentle mode here: a short request the learner is waiting for
    r = ollama.complete_json([{"role": "system", "content": prompts.GRADE_SYSTEM},
                              {"role": "user", "content": user}], prompts.GRADE_SCHEMA, max_tokens=400)
    r["score"] = max(0, min(100, int(r.get("score") or 0)))
    return r


def _lis(seq: list[int]) -> int:
    """Longest run of steps already in the right relative order: one step out of place costs one step, not all."""
    best: list[int] = []
    for x in seq:
        k = next((i for i, b in enumerate(best) if b >= x), len(best))
        best[k:k + 1] = [x]
    return len(best)


def check(item_id: int, answer) -> dict:
    with session_scope() as s:
        item = s.get(QuizItem, item_id)
        if not item:
            return {"error": "Nie ma takiego pytania."}
        d, kind, topic_id = item.data, item.kind, item.topic_id
    result: dict = {"explanation": d.get("explanation", ""), "cites": d.get("cites", [])}
    if kind == "choice":
        score = 1.0 if answer == d["answer"] else 0.0
        result["answer"] = d["answer"]
    elif kind == "cloze":
        score = 1.0 if close_enough(str(answer or ""), d["answer"]) else 0.0
        result["answer"] = d["answer"]
    elif kind == "order":
        got = [int(x) for x in (answer or [])]
        score = _lis(got) / len(d["steps"]) if got else 0
        result["answer"] = [{"id": k, "text": st["text"], "detail": st.get("detail", "")} for k, st in enumerate(d["steps"])]
    elif kind == "match":
        got = {int(k): int(v) for k, v in (answer or {}).items()}
        score = sum(1 for k in range(len(d["pairs"])) if got.get(k) == k) / len(d["pairs"])
        result["answer"] = d["pairs"]
    elif kind == "open":
        g = grade_open(d, str(answer or ""))
        score = g["score"] / 100
        result.update(answer=d["model_answer"], hit=g.get("hit", []), missed=g.get("missed", []),
                      feedback=g.get("feedback", ""), points=g["score"])
    else:
        return {"error": "Nieznany typ pytania."}
    result["score"] = round(score, 3)
    result["correct"] = score >= (0.7 if kind == "open" else 1.0)
    with session_scope() as s:
        s.add(Attempt(item_id=item_id, topic_id=topic_id, score=score, answer={"value": answer}))
    return result


def stats() -> list[dict]:
    """Per topic: questions, answers, accuracy of the last 30 answers, when last practised."""
    with session_scope() as s:
        topics = s.query(Topic).order_by(Topic.updated_at.desc()).all()
        out = []
        for t in topics:
            sheet = _latest_sheet(s, t.id)
            n_items = s.query(func.count(QuizItem.id)).filter(QuizItem.topic_id == t.id).scalar() if sheet else 0
            recent = (s.query(Attempt).filter(Attempt.topic_id == t.id).order_by(Attempt.id.desc()).limit(30).all())
            last_by_item = {}
            for item_id, score in (s.query(Attempt.item_id, Attempt.score).filter(Attempt.topic_id == t.id)
                                   .order_by(Attempt.id).all()):
                last_by_item[item_id] = score
            due = sum(1 for v in last_by_item.values() if v < 1)
            out.append({"id": t.id, "title": t.title, "section_id": t.section_id, "ready": bool(sheet), "items": n_items,
                        "answers": s.query(func.count(Attempt.id)).filter(Attempt.topic_id == t.id).scalar(),
                        "due": due, "accuracy": round(100 * sum(a.score for a in recent) / len(recent)) if recent else None,
                        "last": recent[0].created_at.astimezone(timezone.utc).isoformat() if recent else None})
        return out
