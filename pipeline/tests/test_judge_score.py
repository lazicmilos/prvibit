from decimal import Decimal
from string import Template

import pytest
from judge_claims import (
    PROMPTS,
    Claim,
    DocOutputs,
    group,
    judge_all,
    render_summaries,
    verify,
)
from score_blind_test import (
    Agreement,
    agreement,
    first_docs,
    render,
    score,
    unjudged_docs,
    validate,
)

from aitracker.budget import BudgetExceeded
from aitracker.llm.client import LLMError

SOURCE = "OpenAI released GPT-6 Luna  with a 1M token context window."
DOC = DocOutputs("7", SOURCE, {
    "A": "OpenAI objavio GPT-6 Luna\nModel ima kontekstni prozor od 1M tokena.",
    "B": "OpenAI objavio GPT-6 Luna\nModel je najbolji na tržištu.",
})


def _row(doc: str, label: str, claim: str = "ne", quality: str = "4", error: str = "",
         **extra: str) -> dict[str, str]:
    return {"doc_id": doc, "label": label, "source_text": SOURCE, "title_sr": "T",
            "summary_sr": "S", "error": error, "unsupported_claim": claim,
            "serbian_quality": quality, **extra}


def test_preprican_tvrdnja_ostaje_oznacena_a_tudja_oznaka_se_odbacuje() -> None:
    claims = [
        Claim(label="B", claim="Model je  najbolji na tržištu.",  # razmaci se normalizuju
              evidence="OpenAI released GPT-6 Luna with", reason="ocena"),
        # Nalaz 2 iz pregleda #14: prepričana tvrdnja ne sme da učini sažetak vernim.
        Claim(label="A", claim="Model je najbolji na tržištu.", evidence=None, reason="x"),
        Claim(label="C", claim="OpenAI", evidence=None, reason="nema oznake"),
    ]
    rows, dropped = verify(DOC, claims)
    assert [(r[1], r[3]) for r in rows] == [("B", "da"), ("A", "ne")]
    assert rows[0][4:6] == ["OpenAI released GPT-6 Luna with", "da"]
    assert dropped == 1


def test_izmisljen_citat_se_brise_a_tvrdnja_ostaje() -> None:
    claim = Claim(label="B", claim="najbolji na tržištu", evidence="the best model", reason="r")
    rows, dropped = verify(DOC, [claim])
    assert (rows[0][4], rows[0][5], dropped) == ("", "ne", 0)


def test_group_izostavlja_neuspele_pozive_i_prazne_dokumente() -> None:
    rows = [_row("1", "A"), _row("1", "B", error="LLMError"), _row("2", "A", error="izbačen")]
    docs = group(rows)
    assert [(d.doc_id, sorted(d.outputs)) for d in docs] == [("1", ["A"])]


def test_prompt_sudije_se_popunjava() -> None:
    text = Template((PROMPTS / "judge_claims_v1.md").read_text(encoding="utf-8")).substitute(
        source=SOURCE, summaries=render_summaries(DOC), glossary="")
    assert SOURCE in text and '<sazetak oznaka="B">' in text


def test_judge_all_nastavlja_posle_greske_i_staje_na_budzetu() -> None:
    docs = [DocOutputs(str(i), SOURCE, DOC.outputs) for i in range(4)]
    seen: list[str] = []

    def judge(doc: DocOutputs) -> list[Claim]:
        seen.append(doc.doc_id)
        if doc.doc_id == "1":
            raise LLMError("x")
        if doc.doc_id == "2":
            raise BudgetExceeded("y")
        return [Claim(label="B", claim="najbolji", evidence=None, reason="r")]

    result = judge_all(docs, judge, lambda: Decimal(0))
    assert seen == ["0", "1", "2"]
    assert (len(result.rows), result.failed, result.status) == (1, 1, "partial")
    assert result.judged == ["0"]  # 1 je pao, 2 je prekinut budžetom, 3 nije ni stigao


def test_neocenjen_dokument_se_ne_racuna_kao_veran() -> None:
    # Nalaz 1: dokument bez oznaka koji sudija nije ocenio blokira rezultat.
    rows = [_row("1", "A"), _row("2", "A"), _row("3", "A", error="LLMError")]
    assert unjudged_docs(rows, {"1"}) == {"2"}
    assert unjudged_docs(rows, {"1", "2"}) == set()


def test_judge_all_postuje_granicu_troska() -> None:
    spent = iter([Decimal(0), Decimal(0), Decimal("0.6")])
    result = judge_all([DOC, DOC], lambda _: [], lambda: next(spent), Decimal("0.5"))
    assert (len(result.rows), result.status) == (0, "partial")


def test_validate_trazi_svaku_ocenu() -> None:
    rows = [_row("1", "A"), _row("1", "B", claim=""), _row("1", "C", quality="6"),
            _row("2", "A", claim="", quality="", error="LLMError")]
    problems = validate(rows)
    assert len(problems) == 2
    assert "1, B" in problems[0] and "1, C" in problems[1]


STATS = {m: {"ok": "2", "failed": "0", "cost_usd": c}
         for m, c in [("m/x", "0.01"), ("m/y", "0.02")]}


def test_score_koristi_mapiranje_po_dokumentu() -> None:
    # Isto slovo je u svakom dokumentu drugi model: rezultat mora da prati ključ, ne slovo.
    mapping = {"1": {"A": "m/x", "B": "m/y"}, "2": {"A": "m/y", "B": "m/x"}}
    rows = [_row("1", "A", "ne", "5"), _row("1", "B", "da", "3"),
            _row("2", "A", "da", "2"), _row("2", "B", "ne", "4")]
    scores = score(rows, mapping, STATS)
    assert [(s.model, s.faithful, s.graded, s.quality) for s in scores] == [
        ("m/x", 2, 2, 4.5), ("m/y", 0, 2, 2.5)]


def test_score_ne_racuna_neuspele_pozive_kao_verne() -> None:
    mapping = {"1": {"A": "m/x", "B": "m/y"}}
    stats = STATS | {"m/y": {"ok": "0", "failed": "1", "cost_usd": "0"}}
    rows = [_row("1", "A", "da", "3"), _row("1", "B", "", "", error="LLMError")]
    by_model = {s.model: s for s in score(rows, mapping, stats)}
    assert (by_model["m/y"].graded, by_model["m/y"].failed) == (0, 1)
    assert "| `m/y` ✗ | — |" in render(list(by_model.values()), None)


def test_agreement_i_render() -> None:
    rows = [_row("1", "A", "da"), _row("1", "B", "da"), _row("1", "C", "ne"),
            _row("2", "A", "ne")]
    agree = agreement(rows, {("1", "A"), ("1", "C")})
    assert agree == Agreement(tp=1, fp=1, fn=1, tn=1)
    scores = score(rows, {"1": dict.fromkeys("ABC", "m/x"), "2": {"A": "m/x"}}, STATS)
    text = render(scores, agree)
    assert "odziv: 50% (1/2)" in text and "preciznost: 50% (1/2)" in text


@pytest.mark.parametrize(("faithful", "quality", "mark"), [
    (9, "4", "✓"), (8, "5", "✗"), (10, "3", "✗")])
def test_oznaka_cilja(faithful: int, quality: str, mark: str) -> None:
    rows = [_row(str(i), "A", "ne" if i < faithful else "da", quality) for i in range(10)]
    scores = score(rows, {str(i): {"A": "m/x"} for i in range(10)}, STATS)
    assert f"`m/x` {mark}" in render(scores[:1], None)


def test_skraceni_postupak_vernost_od_sudije_srpski_za_prve_dokumente() -> None:
    # Vlasnik je ocenio samo srpski, i samo za dokument 1; vernost daje sudija.
    rows = [_row("1", "A", "", "5"), _row("1", "B", "", "3"),
            _row("2", "A", "", ""), _row("2", "B", "", "")]
    quality_docs = first_docs(rows, 1)
    assert quality_docs == {"1"}
    assert validate(rows, quality_docs, owner_claims=False) == []
    assert validate(rows, None, owner_claims=False)  # bez skraćenja fali srpski za dok. 2

    mapping = {"1": {"A": "m/x", "B": "m/y"}, "2": {"A": "m/y", "B": "m/x"}}
    scores = score(rows, mapping, STATS, judge_flags={("2", "B")}, quality_docs=quality_docs)
    by_model = {s.model: s for s in scores}
    # m/x: dok. 1 A veran, dok. 2 B označen; srpski samo iz dok. 1.
    assert (by_model["m/x"].faithful, by_model["m/x"].graded) == (1, 2)
    assert (by_model["m/x"].quality, by_model["m/x"].rated) == (5.0, 1)
    assert (by_model["m/y"].faithful, by_model["m/y"].quality) == (2, 3.0)
    text = render(scores, None, "g/judge")
    assert "Verni sažeci (sudija `g/judge`)" in text and "bez provere čoveka" in text
    assert "5.00 (n=1)" in text
