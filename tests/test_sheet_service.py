from backend.services import sheet_service as ss

MD = """# Tytuł

> **W skrócie:** Bitwa pod Grunwaldem odbyła się w 1410 roku [1]. To było ważne.

## 1. Przebieg
1. Wojska starły się 15 lipca [1][2].
- **Zakon** przegrał bitwę [2].

| Strona | Dowódca |
| --- | --- |
| Polska | Władysław Jagiełło [1] |
| Zakon | Ulrich von Jungingen |

```mermaid
graph TD
  A["1410"] --> B["Bitwa"]
```
"""


def test_extract_claims_finds_facts_not_headings_or_diagrams():
    claims = ss.extract_claims(MD)
    texts = [c["text"] for c in claims]
    assert any("1410 roku [1]" in t for t in texts)
    assert any(t.startswith("Wojska starły się 15 lipca") for t in texts)
    assert any("**Zakon** przegrał" in t for t in texts)
    assert all("graph TD" not in t and not t.startswith("#") for t in texts)
    rows = [c for c in claims if c["table"]]
    assert len(rows) == 2                      # body rows only, the uncited one too; not the header
    assert claims[1]["cites"] == [1, 2] or any(c["cites"] == [1, 2] for c in claims)


def test_numbers_and_stems():
    assert ss.numbers_in("W 1410 roku [3] zginęło 8 000 ludzi") == ["1410", "8000"]
    assert ss.stems("chloroplastach") == ss.stems("chloroplasty")


def test_apply_verification_marks_and_fixes():
    claims = ss.extract_claims(MD)
    for c in claims:
        c.update(verdict="supported", note="", fix="")
    year = next(c for c in claims if "1410 roku" in c["text"])
    year.update(verdict="contradicted", note="Inny rok.", fix="Bitwa pod Grunwaldem odbyła się w 1410 roku [2].")
    zakon = next(c for c in claims if "Zakon** przegrał" in c["text"])
    zakon.update(verdict="unsupported", note="Brak w źródle.")
    row = next(c for c in claims if c["table"] and "Ulrich" in c["text"])
    row.update(verdict="unsupported", note="Brak w źródle.")
    out = ss.apply_verification(MD, claims)
    assert '<mark class="fixed"' in out and "odbyła się w 1410 roku [2].</mark>" in out
    assert "<mark" not in out.split("**Zakon**")[0][-30:]      # short bold phrase: listed, not highlighted
    assert "| Zakon | Ulrich von Jungingen" in out and 'badge-only' in out
    assert year["status"] == "fixed" and zakon["status"] == "unsure"


def test_clean_markdown_drops_bibliography_and_fences():
    text = "```markdown\n# A\n\nTekst [1].\n\n## Źródła\n1. coś\n```"
    assert ss.clean_markdown(text) == "# A\n\nTekst [1]."


def test_evidence_prefers_matching_passage():
    sources = {1: {"n": 1, "text": "Kot jest ssakiem.\nBitwa pod Grunwaldem odbyła się 15 lipca 1410.\nPies szczeka."}}
    claim = {"text": "Bitwa pod Grunwaldem była w 1410 roku [1].", "cites": [1]}
    assert "Grunwaldem odbyła" in ss.evidence_for(claim, sources)


def test_diagram_labels_and_check():
    code = 'graph TD\n  A["Skóra"] --> B["Odłamki drewna"]\n'
    assert ss.diagram_labels(code) == ["Skóra", "Odłamki drewna"]
    mind = "mindmap\n  root((Układ))\n    Cele\n      Wirusy, bakterie\n"
    assert "Wirusy, bakterie" in ss.diagram_labels(mind) and "Cele" in ss.diagram_labels(mind)
    md = "Tekst.\n\n```mermaid\n" + code + "```\n"
    out, flags = ss.check_diagrams(md, [{"text": "Skóra chroni ciało."}])
    assert flags == ["Odłamki drewna"] and "Niepotwierdzone w źródłach: Odłamki drewna" in out


def test_flow_and_cards_are_checked_and_images_resolved():
    md = ("```flow\nFaza jasna | Powstaje ATP i tlen [1]\n-> energia\nFaza ciemna | Z CO2 powstaje glukoza [2]\n```\n\n"
          "```cards\n[Ważne] Wrodzona\nDziała od razu i nieswoiście [1].\n- Bariery: skóra i śluz [1]\nimg: 2\n---\n"
          "[Uczy się] Nabyta\nMa pamięć immunologiczną [2].\n```\n\n![Schemat](img:2)\n![Zły](img:9)\n")
    texts = [c["text"] for c in ss.extract_claims(md)]
    assert "Powstaje ATP i tlen [1]" in texts and "Z CO2 powstaje glukoza [2]" in texts
    assert "Bariery: skóra i śluz [1]" in texts and "Ma pamięć immunologiczną [2]." in texts
    assert not any(t.startswith(("[Ważne]", "->", "img")) for t in texts)
    out = ss.resolve_images(md, [{"n": 2, "url": "https://x/a.png"}])
    assert "![Schemat](https://x/a.png)" in out and "img: https://x/a.png" in out and "img:9" not in out


def test_parse_verdicts():
    text = ("1 | S | „The war began in 1618”\n2 | P | rok się nie zgadza\n**3** | C | inna data | Wojna trwała do 1648 [1].\n"
            "4 | U | brak\nśmieci\n")
    r = ss.parse_verdicts(text)
    assert r[1] == {"verdict": "supported", "quote": "The war began in 1618", "note": "", "fix": ""}
    assert r[2]["verdict"] == "partial" and r[2]["note"] == "rok się nie zgadza"
    assert r[3]["verdict"] == "contradicted" and r[3]["fix"] == "Wojna trwała do 1648 [1]."
    assert r[4]["verdict"] == "unsupported" and len(r) == 4


def test_formulas_are_not_claims_and_notes_escape_math():
    from backend.services.sheet_service import _attr, _same_topic, extract_claims
    md = "Tekst.\n    $$6CO_2 + 6H_2O \\rightarrow C_6H_{12}O_6$$\nW 1779 Ingenhousz odkrył rolę światła [1]."
    texts = [c["text"] for c in extract_claims(md)]
    assert texts == ["W 1779 Ingenhousz odkrył rolę światła [1]."]
    assert "$" not in _attr("Było: $x^2$")
    assert not _same_topic("Fotosynteza zachodzi w dwóch etapach [1]", "$$6CO_2 + 6H_2O$$")
    assert _same_topic("Cykl Calvina zachodzi w stromie [2]", "Cykl Calvina zachodzi w tylakoidach [2]")
