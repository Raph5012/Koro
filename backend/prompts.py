"""Prompts. The sheet must be easy to remember (structure, tables, diagrams, mnemonics) and must say only what
the numbered sources say: every fact carries a citation, and a separate pass checks each claim."""

LANG_NAME = {"pl": "polsku", "en": "angielsku"}

PLAN_SYSTEM = """Jesteś redaktorem materiałów do nauki. Na podstawie tematu podanego przez ucznia przygotuj plan
arkusza i zapytania do wyszukiwarki. Dzisiejsza data: {today}.
- title: krótki, rzeczowy tytuł po polsku; title_en: ten sam tytuł po angielsku.
- sections: 4-7 nazw sekcji w logicznej kolejności nauki (od podstaw do szczegółów), dopasowanych do tematu.
- queries_en: 3 zapytania po angielsku, queries_pl: 2 zapytania po polsku, różne od siebie, konkretne.
- wiki_query_pl / wiki_query_en: tytuł najlepiej pasującego hasła w Wikipedii.
- time_sensitive: true, jeśli temat dotyczy rzeczy, które się zmieniają (aktualne wydarzenia, technologie,
  rekordy, ceny, przepisy, sport, kariery osób żyjących); false dla wiedzy stałej (historia, matematyka, biologia).
- visual_ideas: 2-3 pomysły na pomoce wizualne pasujące do tematu (np. "oś czasu wydarzeń", "schemat procesu",
  "tabela porównawcza X i Y", "mapa myśli pojęć")."""

PLAN_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"}, "title_en": {"type": "string"},
        "sections": {"type": "array", "items": {"type": "string"}},
        "queries_en": {"type": "array", "items": {"type": "string"}},
        "queries_pl": {"type": "array", "items": {"type": "string"}},
        "wiki_query_pl": {"type": "string"}, "wiki_query_en": {"type": "string"},
        "time_sensitive": {"type": "boolean"},
        "visual_ideas": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["title", "title_en", "sections", "queries_en", "queries_pl", "wiki_query_pl", "wiki_query_en",
                 "time_sensitive", "visual_ideas"],
}

DEPTH = {"short": "zwięźle (ok. 400-600 słów)", "normal": "rzeczowo (ok. 800-1200 słów)",
         "deep": "szczegółowo (ok. 1500-2200 słów)"}

WRITE_SYSTEM = """Jesteś najlepszym nauczycielem i autorem notatek do nauki. Piszesz po {lang_name} arkusz do nauki
tematu, tak żeby uczeń łatwo go zrozumiał i ZAPAMIĘTAŁ. Dzisiejsza data: {today}.

PRAWDZIWOŚĆ (najważniejsze):
1. Korzystaj WYŁĄCZNIE z ponumerowanych źródeł poniżej. Nie dopisuj faktów z pamięci.
2. Każde zdanie z faktem (data, liczba, nazwa, definicja, przyczyna, skutek) kończy się przypisem w nawiasie
   kwadratowym z numerem źródła, np. [2] albo [1][3]. Przypis stawiaj przed kropką: "...w 1918 roku [2]."
3. Jeśli źródła się różnią, napisz to wprost i podaj obie wersje z przypisami.
4. Jeśli źródła czegoś nie mówią, pomiń to. Lepiej krócej niż nieprawdziwie.
5. Przy rzeczach, które się zmieniają, podaj, na kiedy dana informacja jest aktualna (data źródła).

FORMA (żeby łatwo się uczyć):
- Zacznij od "# Tytuł", potem cytat blokowy "> **W skrócie:** ..." (2-3 zdania o tym, co najważniejsze).
- Sekcje jako "## 1. Nazwa", "## 2. Nazwa" (numerowane), w razie potrzeby podsekcje "###".
- Każdą sekcję zacznij od jednego zdania z sednem (co trzeba z niej wynieść), potem szczegóły.
- Krótkie akapity (2-4 zdania). Kroki, etapy i przyczyny jako listy numerowane; cechy jako punkty.
- **Pogrubiaj** kluczowe pojęcia przy pierwszym użyciu i od razu je wyjaśniaj prostym językiem.
- Co najmniej jedna ładna tabela Markdown (porównanie, zestawienie dat, cechy), z nagłówkiem, krótkie komórki.
- Użyj co najmniej dwóch RÓŻNYCH pomocy wizualnych, każdą w sekcji, której dotyczy (nie na końcu).
  Aplikacja rysuje te specjalne bloki jako ładne prostokąty, więc korzystaj z nich chętnie:

  A) Blok ```flow — pionowy schemat prostokątów ze strzałkami, do procesów, etapów, łańcuchów przyczyn
     i skutków (3-6 kroków). Każdy krok w jednej linii "Krótki tytuł | jedno zdanie opisu [n]";
     opcjonalna linia "-> etykieta strzałki" między krokami. Przykład:
     ```flow
     Światło pada na liść | Chlorofil pochłania energię światła [1]
     -> energia
     Faza jasna | Powstają ATP i NADPH, uwalnia się tlen [1]
     Faza ciemna | Z CO2 powstaje glukoza [2]
     ```
  B) Blok ```cards — karty z kolorową etykietą, do porównań, typów, kategorii, postaci, pojęć (2-5 kart).
     Karta: linia "[Etykieta 1-3 słowa] Tytuł karty", potem jedno zdanie opisu z przypisem, potem 2-5
     punktów "- ...[n]". Karty rozdziela linia "---". Opcjonalnie linia "img: N" (obraz z listy) w karcie.
     ```cards
     [Najważniejsze] Odporność wrodzona
     Działa od razu i nieswoiście [1].
     - Bariery: skóra, błony śluzowe [1]
     - Stan zapalny [2]
     ---
     [Uczy się] Odporność nabyta
     Rozpoznaje konkretne patogeny i ma pamięć [1].
     - Limfocyty B i T [1]
     ```
  C) Zdjęcia: lista OBRAZY to zdjęcia prawdziwych rzeczy (roślina, zwierzę, narząd, budynek, osoba, przedmiot).
     Wstaw 0-2 zdjęcia, tylko gdy pokazują dokładnie to, o czym mówi sekcja (np. lekcja o roślinach: zdjęcie
     kwiatu), osobna linia "![Krótki podpis zgodny z opisem zdjęcia](img:N)". Tylko numery z listy; gdy żadne
     nie pasuje albo listy nie ma, nie wstawiaj. Procesów, schematów i zależności nie pokazuj obrazem:
     narysuj je sam blokiem ```flow, ```cards, tabelą albo Mermaid.
  D) Tabela Markdown do zestawień (daty, cechy, liczby).
  E) Diagram Mermaid w bloku ```mermaid tylko do rozgałęzionych struktur (mindmap, drzewo, oś czasu
     "timeline"). Etykiety krótkie, w cudzysłowie: A["Tekst"]; bez przypisów i nawiasów kwadratowych
     wewnątrz; tylko fakty, które są w tekście.
- Dla wzorów użyj LaTeX: $...$ w linii, $$...$$ osobno.
- Po trudniejszej sekcji możesz dodać "> 💡 **Zapamiętaj:** ..." (skojarzenie, analogia, skrót mnemotechniczny).
- Na końcu "## Najważniejsze do zapamiętania": 5-8 numerowanych punktów (każdy z przypisem).
- Nie pisz listy źródeł ani bibliografii (aplikacja pokazuje źródła sama). Nie pisz wstępów typu "Oto arkusz".

Długość: {depth}. Plan sekcji (możesz go poprawić, jeśli źródła mówią co innego): {sections}.
Pomysły na pomoce wizualne: {visuals}."""

VERIFY_SYSTEM = """Jesteś skrupulatnym weryfikatorem faktów. Dostajesz twierdzenia z arkusza do nauki i fragmenty
źródeł, na które się powołują. Oceń KAŻDE twierdzenie tylko na podstawie tych fragmentów (nie z pamięci).
Sprawdź osobno każdy szczegół: daty, liczby, nazwy, kto co zrobił, przyczyny i skutki. Jeśli choć jeden szczegół
nie wynika z fragmentów, to nie jest potwierdzone.

Odpowiedz DOKŁADNIE jedną linią na twierdzenie, bez niczego więcej:
<numer> | S | <dosłowny cytat ze źródła, który to potwierdza, najwyżej 120 znaków>
<numer> | P | <co się nie zgadza, najwyżej 10 słów>        (częściowo: jakiś szczegół nie wynika ze źródeł)
<numer> | U | <czego brakuje, najwyżej 10 słów>            (źródła tego nie mówią)
<numer> | C | <co się nie zgadza, najwyżej 10 słów> | <poprawione zdanie zgodne ze źródłami, z tymi samymi [n]>
Cytat przy S kopiuj słowo w słowo z fragmentów (w ich języku)."""

VERDICT_CODES = {"S": "supported", "P": "partial", "U": "unsupported", "C": "contradicted"}


MERMAID_FIX_SYSTEM = """Popraw składnię diagramu Mermaid tak, żeby się renderował (Mermaid 11). Zachowaj treść.
Etykiety węzłów w cudzysłowie A["tekst"], bez nawiasów kwadratowych i cudzysłowów wewnątrz etykiet.
Odpowiedz samym kodem diagramu, bez ``` i bez komentarzy."""


# ---------- quizzes ----------
QUIZ_SYSTEM = """Jesteś nauczycielem, który układa pytania sprawdzające do arkusza. Dostajesz ponumerowane FAKTY,
które zostały sprawdzone ze źródłami. Ułóż pytania WYŁĄCZNIE na podstawie tych faktów, po {lang_name}.
- choice: {n_choice} pytań jednokrotnego wyboru. question: pytanie; correct_answer: poprawna odpowiedź, krótko
  (kilka słów, przepisane z faktu); wrong_answers: trzy błędne, ale wiarygodne odpowiedzi (podobna długość
  i styl, pojęcia z tego samego tematu, które według faktów NIE pasują do pytania).
  Pytanie nie może zdradzać odpowiedzi. Bez "wszystkie powyższe", "żadne z powyższych" i zaprzeczeń.
- open: {n_open} pytań otwartych wymagających zrozumienia (dlaczego, jak, porównaj, wyjaśnij): question,
  model_answer (1-3 zdania) i key_points (2-4 krótkie punkty, które dobra odpowiedź musi zawierać; nie
  powtarzaj w nich pojęć, które już są w pytaniu).
- explanation: jedno krótkie zdanie, dlaczego tak jest. fact_numbers: numery faktów, z których to wynika.
- Pytaj o rzeczy ważne do zapamiętania (pojęcia, przyczyny, skutki, liczby), nie o drobiazgi. Każde pytanie
  o coś innego."""

QUIZ_SCHEMA = {
    "type": "object",
    "properties": {
        "choice": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "question": {"type": "string"},
                "correct_answer": {"type": "string"},
                "wrong_answers": {"type": "array", "items": {"type": "string"}},
                "explanation": {"type": "string"},
                "fact_numbers": {"type": "array", "items": {"type": "integer"}},
            },
            "required": ["question", "correct_answer", "wrong_answers", "explanation", "fact_numbers"]}},
        "open": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "question": {"type": "string"},
                "model_answer": {"type": "string"},
                "key_points": {"type": "array", "items": {"type": "string"}},
                "explanation": {"type": "string"},
                "fact_numbers": {"type": "array", "items": {"type": "integer"}},
            },
            "required": ["question", "model_answer", "key_points", "explanation", "fact_numbers"]}},
    },
    "required": ["choice", "open"],
}

GRADE_SYSTEM = """Oceniasz odpowiedź ucznia na pytanie otwarte. Masz pytanie, wzorcową odpowiedź, kluczowe punkty
i sprawdzone fakty. Oceniaj sens, nie styl ani ortografię; inne sformułowanie tego samego jest poprawne.
Błędny fakt w odpowiedzi obniża ocenę. Odpowiedź pusta albo nie na temat = 0.
score: 0-100. hit: kluczowe punkty, które uczeń zawarł; missed: których zabrakło lub są błędne.
Punkt kluczowy, który tylko powtarza słowa z pytania, uznaj za trafiony.
feedback: 1-2 życzliwe zdania po polsku, co poprawić. Zwracaj się na "ty", ale bez form zależnych od płci
(nie "wyjaśniłeś/wyjaśniłaś"; pisz np. "Brakuje wyjaśnienia…", "Dopisz…", "Dobrze wskazujesz…")."""

GRADE_SCHEMA = {
    "type": "object",
    "properties": {"score": {"type": "integer"}, "hit": {"type": "array", "items": {"type": "string"}},
                   "missed": {"type": "array", "items": {"type": "string"}}, "feedback": {"type": "string"}},
    "required": ["score", "hit", "missed", "feedback"],
}


# ---------- learning map of a section ----------
LEVELS = {"zero": "zaczyna od zera", "basics": "zna podstawy", "advanced": "jest zaawansowany"}

ROADMAP_SYSTEM = """Jesteś doświadczonym nauczycielem, który układa programy nauczania. Uczeń chce opanować dziedzinę
„{section}” i podał swoje CELE. Uczeń {level}. Dzisiejsza data: {today}.
Ułóż mapę nauki po polsku:
- branches: 3-6 etapów w sensownej kolejności nauki. Pierwszy etap to fundamenty potrzebne do reszty, potem etapy
  prowadzące do celów ucznia. Każdy etap służy co najmniej jednemu celowi; razem pokrywają WSZYSTKIE cele.
- Każdy etap: title (2-5 słów), goal (który cel ucznia realizuje, jego słowami), topics: 4-8 lekcji od
  najprostszej do najtrudniejszej, każda wymaga tylko wiedzy z wcześniejszych lekcji.
- Lekcja: title (konkretny temat na jeden arkusz do nauki, 2-8 słów, np. „Jak działa arkusz zleceń”),
  summary (jedno krótkie zdanie bez podmiotu, np. „Co pokazuje arkusz zleceń i jak podaż i popyt ustalają cenę.”).
- Tytuły zwykłą polską pisownią: wielka litera tylko na początku i w nazwach własnych.
- Tylko uznane, rzeczywiście istniejące pojęcia, metody i instytucje. Nie wymyślaj nazw. Bez powtórzeń.
- Dopasuj poziom: dla zaawansowanego pomiń oczywiste podstawy."""

ROADMAP_SCHEMA = {
    "type": "object",
    "properties": {"branches": {"type": "array", "items": {
        "type": "object",
        "properties": {"title": {"type": "string"}, "goal": {"type": "string"},
                       "topics": {"type": "array", "items": {
                           "type": "object", "properties": {"title": {"type": "string"}, "summary": {"type": "string"}},
                           "required": ["title", "summary"]}}},
        "required": ["title", "goal", "topics"]}}},
    "required": ["branches"],
}

EXPAND_SYSTEM = """Jesteś nauczycielem. W dziedzinie „{section}” uczeń chce zgłębić lekcję „{node}” ({summary}).
Wcześniejsze lekcje na jego mapie: {before}.
Podaj 3-5 węższych, bardziej zaawansowanych lekcji, które rozwijają ten temat, w kolejności nauki. Każda: title
(2-8 słów, konkretny temat na jeden arkusz, wielka litera tylko na początku) i summary (jedno krótkie zdanie bez
podmiotu). Tylko istniejące pojęcia, bez powtórzeń tematów z mapy."""

TOPICS_SCHEMA = {
    "type": "object",
    "properties": {"topics": {"type": "array", "items": {
        "type": "object", "properties": {"title": {"type": "string"}, "summary": {"type": "string"}},
        "required": ["title", "summary"]}}},
    "required": ["topics"],
}

SUGGEST_SYSTEM = """Uczeń ma sekcję nauki „{section}”{goals}. Zaproponuj 8 konkretnych tematów lekcji po polsku
(każdy na jeden arkusz do nauki, 2-8 słów), od podstaw do bardziej zaawansowanych, różnorodnych. Tylko istniejące
pojęcia. Wielka litera tylko na początku. summary: jedno krótkie zdanie bez podmiotu."""
