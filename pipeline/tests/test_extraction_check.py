from datetime import date

import psycopg
import pytest
from extraction_check import extract_pairs, ground, render, rows_for, score

from aitracker.budget import BudgetExceeded
from aitracker.llm.client import LLMError
from aitracker.llm.schemas import ModelFields

TEXT = ("A 105B model. Introducing Gemini 4 Hydrogen Nov 12, 2026. "
        "It is priced at $1.50 per million input "
        "tokens and $7.50 per million output tokens, with a 1 million-token context window. "
        "Mistral Small has 24B parameters and a 128K context; weights are available under "
        "Apache 2.0.")


@pytest.mark.parametrize(("field", "value"), [
    ("context_window", 1_000_000), ("context_window", 128_000), ("context_window", 131_072),
    ("price_in", 1.5), ("price_out", 7.5), ("params_b", 24.0),
    ("released_at", date(2026, 11, 12)), ("license", "Apache 2.0"), ("open_weights", True),
])
def test_ground_nalazi_uobicajene_zapise(field: str, value: object) -> None:
    assert ground(field, value, TEXT)


@pytest.mark.parametrize(("field", "value"), [
    ("context_window", 200_000), ("price_in", 1.0), ("price_in", 0.5), ("params_b", 4.0),
    ("released_at", date(2026, 11, 2)), ("open_weights", False), ("license", "MIT"),
    ("params_b", 1.5),  # „.“ u 1.5 ne sme da pogodi bilo koji znak (nalaz 8)
])
def test_ground_ne_izmislja_citat(field: str, value: object) -> None:
    assert ground(field, value, TEXT) == ""


def test_rows_for_ne_daje_presudu_ni_za_nadjen_citat() -> None:
    fields = ModelFields(org="Google", released_at=None, params_b=None, context_window=999,
                         price_in=1.5, price_out=None, license=None, open_weights=None,
                         summary_sr="x" * 40)
    rows = rows_for("Gemini 4 Hydrogen", "u", fields, TEXT)
    assert [(r[2], r[4], bool(r[5])) for r in rows] == [
        ("org", "", False), ("context_window", "", False), ("price_in", "", True)]


def _row(field: str, verdict: str, model: str = "m", notes: str = "") -> dict[str, str]:
    return {"model": model, "url": "u", "field": field, "value": "1", "verdict": verdict,
            "notes": notes}


def test_score_i_kapija() -> None:
    result = score([_row("org", "podržano"), _row("org", "izmišljeno"), _row("org", "")])
    assert result.counts["org"] == {"podržano": 1, "netačno": 0, "izmišljeno": 1}
    assert result.missing == ["m / org = 1"]
    assert "ne prolazi" in render(result)
    result = score([_row("price_in", "podržano")] * 19 + [_row("price_in", "netačno")])
    assert render(result).endswith("svi parovi obrađeni): prolazi.")


def test_par_bez_izlaza_blokira_kapiju_i_broji_se() -> None:
    # Nalaz 4: par sa greškom ne sme tiho da nestane, a par bez vrednosti se broji.
    result = score([_row("org", "podržano"), _row("*", "", "b", "LLMError"),
                    _row("-", "", "c")])
    assert (result.pairs, len(result.failed)) == (3, 1)
    assert "ne prolazi" in render(result) and "b | u: LLMError" in render(result)


FIELDS_OK = ModelFields(org="Google", released_at=None, params_b=None, context_window=None,
                        price_in=None, price_out=None, license=None, open_weights=None,
                        summary_sr="x" * 40)
EMPTY = FIELDS_OK.model_copy(update={"org": None})


def test_extract_pairs_belezi_svaki_par_i_staje_na_budzetu() -> None:
    pairs = [(i, f"m{i}", i, f"u{i}", "Google", True) for i in range(5)]

    def call(name: str, text: str) -> ModelFields:
        if name == "m1":
            raise LLMError("x")
        if name == "m2":
            raise psycopg.DataError("NUL")  # nalaz 5: ne ruši pokretanje
        if name == "m3":
            raise BudgetExceeded("y")
        return FIELDS_OK

    rows, status = extract_pairs(pairs, call)
    assert [(r[0], r[2]) for r in rows] == [
        ("m0", "org"), ("m1", "*"), ("m2", "*"), ("m3", "*"), ("m4", "*")]
    assert rows[-1][7].startswith("budžet") and status == "partial"
    rows, status = extract_pairs(pairs[:1], lambda n, t: EMPTY)
    assert ([r[2] for r in rows], status) == (["-"], "ok")
