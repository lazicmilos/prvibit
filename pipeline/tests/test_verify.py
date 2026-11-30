from typing import Any, cast

import pytest

from aitracker.llm.client import LLMClient, ValidationFailed
from aitracker.llm.schemas import EventSummary, Verdict
from aitracker.verify import serious_claims

SUMMARY = EventSummary(title_sr="Naslov", summary_sr="x" * 80, category=None,
                       mentioned_models=[])


class _Judge:
    def __init__(self, claims: list[dict[str, Any]]) -> None:
        self.verdict = Verdict.model_validate({"claims": claims})

    def complete_json(self, *_: object) -> tuple[Verdict, None]:
        return self.verdict, None


def _claim(label: str, kind: str) -> dict[str, Any]:
    return {"label": label, "claim": "c", "evidence": None, "reason": "r", "type": kind}


def _serious(claims: list[dict[str, Any]]) -> list[str]:
    judge = cast(LLMClient, _Judge(claims))
    return [c.type for c in serious_claims(judge, "izvor", SUMMARY)]


def test_samo_ozbiljne_tvrdnje() -> None:
    assert _serious([_claim("A", "prevod"), _claim("A", "ograda")]) == ["ograda"]
    assert _serious([]) == []


def test_tudja_oznaka_nije_proveren_sazetak() -> None:
    with pytest.raises(ValidationFailed):
        _serious([_claim("a", "ograda")])
