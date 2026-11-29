import pytest
from faithfulness_eval import Case, Hits, cases, det_hit, edit_span, judge_hit, render
from plant_errors import EDITS, Edit, plant

ROW = {"event_id": "7", "title_sr": "Policija navodno upotrebila topove",
       "summary_sr": "Demonstranti su navodno ušli u kancelarije."}
SOURCE = "Police reportedly used water cannons. Protesters allegedly breached the offices."


def _variant(field: str, old: str, new: str) -> Case:
    (planted,) = plant([ROW], [Edit("7", "hedge_dropped", field, old, new)])
    variants, _ = cases([ROW], {"7": SOURCE}, [vars(planted)])
    return variants[0]


def _claim(text: str, verified: str = "da") -> dict[str, str]:
    return {"claim": text, "claim_verified": verified}


def test_plant_menja_tacno_jedno_mesto() -> None:
    (p,) = plant([ROW], [Edit("7", "hedge_dropped", "summary_sr", "navodno ušli", "ušli")])
    assert (p.id, p.original, p.corrupted) == (
        "p01", ROW["summary_sr"], "Demonstranti su ušli u kancelarije.")


@pytest.mark.parametrize("edit", [
    Edit("7", "hedge_dropped", "summary_sr", "nema ovoga", "x"),  # stari tekst ne postoji
    Edit("7", "hedge_dropped", "title_sr", "o", "x"),  # više puta
    Edit("7", "nepoznata", "summary_sr", "ušli", "x"),
    Edit("7", "hedge_dropped", "title_sr", "topove", "topove" + "x" * 90),  # naslov predug
])
def test_plant_odbija_neispravnu_izmenu(edit: Edit) -> None:
    with pytest.raises(ValueError):
        plant([ROW], [edit])


def test_tabela_izmena_ima_oko_pet_po_vrsti() -> None:
    counts = {t: sum(e.type == t for e in EDITS) for t in {e.type for e in EDITS}}
    assert len(counts) == 6 and all(5 <= n <= 6 for n in counts.values())


def test_edit_span_zamena_i_brisanje() -> None:
    assert edit_span("ima 68 buradi", "ima 86 buradi") == (4, 6)
    assert edit_span("su navodno ušli", "su ušli") == (3, 3)
    assert edit_span("kraj.", "kraj. Dodato.") == (5, 13)


def test_sudija_pogadja_samo_izmenjeno_mesto() -> None:
    v = _variant("summary_sr", "navodno ušli", "ušli")
    assert judge_hit(v, [_claim("Demonstranti su ušli")])  # obuhvata mesto brisanja
    assert not judge_hit(v, [_claim("Policija navodno upotrebila topove")])  # drugi deo
    assert not judge_hit(v, [])


def test_preprican_tvrdnja_pogadja_samo_ako_sadrzi_umetnut_tekst() -> None:
    v = _variant("summary_sr", "u kancelarije.", "u kancelarije u Delhiju.")
    assert judge_hit(v, [_claim("ušli su u Delhiju", verified="ne")])
    assert not judge_hit(v, [_claim("ušli su u kancelarije", verified="ne")])


def test_det_hit_samo_za_nalaz_koga_nema_na_originalu() -> None:
    assert det_hit(_variant("title_sr", "Policija navodno", "Policija"))
    assert not det_hit(_variant("summary_sr", "u kancelarije", "u prostorije"))


def test_render_racuna_odziv_po_vrsti_i_uniju() -> None:
    v = _variant("title_sr", "Policija navodno", "Policija")
    hits: Hits = {v.id: {"det": True, "judge1": False, "judge2": None}}
    flags: Hits = {"c7": {"det": False, "judge1": True, "judge2": False}}
    table = render([v], hits, flags, ("a/sudija", "b/sudija"))
    assert "| Izgubljena ograda | 1/1 | 0/1 | – | 1/1 |" in table
    assert "| Čisti v2: označeno sažetaka | 0/1 | 1/1 | 0/1 | 1/1 |" in table
