from backend.services import quiz_service as qs

SHEET = """# Fotosynteza

## 1. Etapy fotosyntezy
```flow
Pochłanianie światła | chlorofil łapie fotony [1]
-> energia
Faza jasna | powstaje ATP i NADPH [1]
Cykl Calvina | wiązanie CO2 [2]
```

## 2. Pojęcia
- **Chlorofil:** zielony barwnik, który pochłania światło [1]
- **Stroma:** płynne wnętrze chloroplastu, gdzie zachodzi cykl Calvina [2]
- **Tylakoid:** błona, w której zachodzi faza jasna [1]

## 3. Historia
1. Jan Ingenhousz odkrył rolę światła w 1779 [3]
2. Melvin Calvin opisał cykl w 1950 [2]
3. Odkrycie struktury fotosystemu w 2001 [3]

## 4. Niepewne
```flow
A | <mark class="unsure" data-note="x">coś</mark>
B | b
C | c
```

## Najważniejsze do zapamiętania
1. Pierwsze
2. Drugie
3. Trzecie
"""


def test_order_items_from_flow_and_dated_list():
    items = qs.order_items(SHEET)
    texts = [[s["text"] for s in i["steps"]] for i in items]
    assert ["Pochłanianie światła", "Faza jasna", "Cykl Calvina"] in texts
    assert any(t[0].startswith("Jan Ingenhousz") for t in texts)       # years ascend -> a sequence
    assert not any(t[0] == "A" for t in texts)                         # unsure flow skipped
    assert not any(t[0] == "Pierwsze" for t in texts)                  # takeaways skipped
    flow = next(i for i in items if i["steps"][0]["text"] == "Pochłanianie światła")
    assert flow["cites"] == [1, 2] and flow["steps"][1]["detail"] == "powstaje ATP i NADPH"


def test_match_items():
    items = qs.match_items(SHEET)
    assert len(items) == 1
    pairs = items[0]["pairs"]
    assert pairs[0] == {"left": "Chlorofil", "right": "zielony barwnik, który pochłania światło"}
    assert len(pairs) == 3


def test_cloze_items():
    claims = [
        {"text": "W **chloroplastach** zachodzi cały proces fotosyntezy u roślin [1]", "status": "ok", "cites": [1]},
        {"text": "Tu **coś** niepewnego, co nie powinno trafić do quizu w żadnym razie [1]", "status": "unsure", "cites": [1]},
        {"text": "Melvin Calvin otrzymał Nagrodę Nobla w 1961 roku za opis cyklu [2]", "status": "ok", "cites": [2]},
    ]
    items = qs.cloze_items(claims)
    assert [i["answer"] for i in items] == ["chloroplastach", "1961"]
    assert items[0]["before"] == "W " and items[0]["after"].startswith(" zachodzi")


def test_close_enough():
    assert qs.close_enough("Chloroplastach", "chloroplastach")
    assert qs.close_enough("zrodlo", "źródło")
    assert qs.close_enough("chloroplasty", "chloroplastach")
    assert qs.close_enough("fotosyntza", "fotosynteza")
    assert not qs.close_enough("mitochondria", "chloroplasty")
    assert not qs.close_enough("1960", "1961")
    assert not qs.close_enough("", "x")


def test_validate_model_question():
    facts = {1: {"n": 1, "text": "Cykl Calvina zachodzi w stromie chloroplastu", "cites": [2]},
             2: {"n": 2, "text": "Faza jasna zachodzi w błonach tylakoidów", "cites": [1]},
             3: {"n": 3, "text": "Fotosynteza to proces anaboliczny, czyli budujący", "cites": [1]}}
    good = {"type": "choice", "question": "Gdzie zachodzi cykl Calvina?", "facts": [1], "answer": "W stromie chloroplastu",
            "wrong": ["W jądrze komórkowym", "W mitochondrium", "W cytoplazmie"], "explanation": "x"}
    v, _ = qs.validate_model_question(good, facts)
    assert v and v["options"][v["answer"]] == "W stromie chloroplastu" and v["cites"] == [2]
    # the key says stroma, but the facts put the light phase in the thylakoids
    swapped = {**good, "question": "Gdzie zachodzi faza jasna?", "facts": [2], "answer": "W stromie chloroplastu",
               "wrong": ["W błonach tylakoidów", "W jądrze", "W cytoplazmie"]}
    assert qs.validate_model_question(swapped, facts)[0] is None
    giveaway = {**good, "question": "Fotosynteza jest procesem anabolicznym, co oznacza, że jest:", "facts": [3],
                "answer": "Proces anaboliczny", "wrong": ["Proces rozkładu", "Kataboliczny", "Chemiczny"]}
    assert qs.validate_model_question(giveaway, facts)[0] is None
    assert qs.validate_model_question({**good, "facts": [9]}, facts)[0] is None
    assert qs.validate_model_question({**good, "wrong": good["wrong"][:2]}, facts)[0] is None
    op = {"type": "open", "question": "Porównaj fazę jasną i cykl Calvina.", "facts": [1, 2],
          "model_answer": "Faza jasna w tylakoidach, cykl Calvina w stromie.", "key_points": ["tylakoidy", "stroma"]}
    assert qs.validate_model_question(op, facts)[0]["kind"] == "open"


def test_plain():
    assert qs.plain('**Faza** <mark class="unsure" data-note="x">jasna</mark> [1].') == "Faza jasna"


def test_order_score_and_nested_bullets():
    assert qs._lis([0, 3, 1, 2]) == 3 and qs._lis([0, 1, 2]) == 3 and qs._lis([2, 1, 0]) == 1
    md = "## Typy\n- **C3:** pierwszym produktem jest PGA w cyklu\n  - **Zaleta:** coś tam ważnego dla rośliny\n" \
         "- **C4:** wiążą CO2 najpierw w mezofilu liścia\n- **CAM:** otwierają aparaty szparkowe nocą\n"
    pairs = qs.match_items(md)[0]["pairs"]
    assert [p["left"] for p in pairs] == ["C3", "C4", "CAM"]
