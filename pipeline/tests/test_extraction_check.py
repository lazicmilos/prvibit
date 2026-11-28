from datetime import date

import pytest
from extraction_check import ground, render, rows_for, score

from aitracker.llm.schemas import ModelFields

TEXT = ("Introducing Gemini 4 Hydrogen Nov 12, 2026. It is priced at $1.50 per million input "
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


def test_score_i_kapija() -> None:
    def row(field: str, verdict: str) -> dict[str, str]:
        return {"model": "m", "url": "u", "field": field, "value": "1", "verdict": verdict}

    counts, missing = score([row("org", "podržano"), row("org", "izmišljeno"), row("org", "")])
    assert counts["org"] == {"podržano": 1, "netačno": 0, "izmišljeno": 1}
    assert missing == ["m / org = 1"]
    assert "ne prolazi" in render(counts, 1)
    counts, _ = score([row("price_in", "podržano")] * 19 + [row("price_in", "netačno")])
    assert "Kapija F3 (≥ 95% tačnih, 0 izmišljenih): prolazi" in render(counts, 2)
