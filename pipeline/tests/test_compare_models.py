from decimal import Decimal

from compare_models import (
    Generated,
    Verdicts,
    calibration,
    checked,
    model_row,
    serious,
    union,
)
from faithfulness_eval import Case

from aitracker.llm.schemas import JudgedClaim

SOURCE = "The regulator reportedly approved the plan after a review."
ORIGINAL = "Regulator odobrio plan\nRegulator je navodno odobrio plan."
DROPPED = "Regulator odobrio plan\nRegulator je odobrio plan."


def _claim(text: str, kind: str, label: str = "A") -> JudgedClaim:
    return JudgedClaim(label=label, claim=text, evidence="reportedly approved", reason="r",
                      type=kind)  # type: ignore[arg-type]


def test_samo_prevod_je_sitna_greska() -> None:
    assert not serious({"type": "prevod"})
    assert all(serious({"type": t}) for t in ("ograda", "uzrok", "cinjenica", "broj", "naslov"))


def test_checked_proverava_citate_i_odbacuje_tudju_oznaku() -> None:
    case = Case("x", "1", SOURCE, DROPPED, *DROPPED.split("\n"))
    rows = checked(case, [_claim("Regulator je odobrio plan", "ograda"),
                          _claim("izmišljeno", "broj"), _claim("x", "uzrok", label="B")])
    assert [(r["claim_verified"], r["evidence"]) for r in rows] == [
        ("da", "reportedly approved"), ("ne", "reportedly approved")]


def test_calibration_broji_ozbiljnu_tvrdnju_na_izmenjenom_mestu_i_vrstu() -> None:
    title, summary = DROPPED.split("\n")
    variant = Case("p1", "1", SOURCE, DROPPED, title, summary, type="hedge_dropped",
                   original=ORIGINAL)
    hit = {"claim": "Regulator je odobrio plan", "type": "ograda", "claim_verified": "da",
           "evidence": "", "reason": ""}
    minor = {**hit, "type": "prevod"}
    assert calibration([variant], {"j1": {"p1": [hit]}, "j2": {"p1": None}}) == {
        "hedge_dropped": [1, 1, 1]}
    # Sitna vrsta na istom mestu nije uhvaćena ozbiljna greška.
    assert calibration([variant], {"j1": {"p1": [minor]}}) == {"hedge_dropped": [1, 0, 0]}


def test_union_i_red_modela_razlikuju_neocenjeno_od_bez_nalaza() -> None:
    verdicts: Verdicts = {"j1": {"a": [], "b": None}, "j2": {"a": [{"type": "prevod"}], "b": None}}
    assert union(verdicts, "a") == [{"type": "prevod"}] and union(verdicts, "b") is None
    gen = Generated("m", "none", [Case("a", "1", "", "", "", ""), Case("b", "2", "", "", "", "")],
                    cost=Decimal("0.003"))
    row = model_row(gen, verdicts, total=30)
    assert (row["judged"], row["serious"], row["any"], row["usd_month"]) == (1, 0, 1, "1.50")
