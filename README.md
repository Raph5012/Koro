# LearningApp

Study any topic from verified sources, then test yourself. Same stack as English Coach: Python 3.13 + Eel
(Edge app window), Ollama (local model), PostgreSQL (the portable server English Coach already runs, own
database `learning_app`; SQLite when DATABASE_URL is empty), SQLAlchemy + Alembic, plain JS frontend.

    .venv\Scripts\python main.py              # window
    .venv\Scripts\python main.py --no-browser # server only, http://localhost:8790
    .venv\Scripts\python scripts\try_sheet.py "temat" [model]   # one sheet from the command line
    .venv\Scripts\python -m pytest

## How a sheet is made (backend/services/sheet_service.py)
1. Plan (JSON): title, sections, search queries PL/EN, Wikipedia titles, whether the topic changes over time.
2. Sources (backend/research/gather.py): Wikipedia PL + EN (last edit date) and web pages found by ddgs
   (publication date), only the passages relevant to the topic, within the model's context budget. No
   sources = no sheet.
3. Writing: only from the numbered sources, every fact with [n]; tables, Mermaid diagrams, KaTeX formulas,
   "Zapamiętaj" boxes, numbered summary.
4. Verification, two passes: each claim (sentence with a citation or a number, every table row) against
   the best passages of its sources; doubtful ones again with much more text and the other sources. Numbers
   must literally appear in the cited source. Contradicted claims are rewritten from the sources (marked
   "poprawione"), unsupported/partial ones are underlined as uncertain with the reason on hover.

Data and logs: %LOCALAPPDATA%\LearningApp (logs\app.log, browser-profile). Frontend libraries are vendored
in frontend/vendor (marked, DOMPurify, KaTeX, Mermaid), so the page works offline.

## Milestones
1. Verified study sheets (done)
2. Tests: multiple choice, open questions with grading, ordering (drag), matching pairs, gap fill
3. Flashcards with spaced repetition, progress
4. Shortcut/icon polish, phone access
