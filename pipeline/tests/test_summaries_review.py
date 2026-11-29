from datetime import timedelta
from pathlib import Path

import pytest
import summaries_review
from summaries_review import HEADER, Result, review_rows, score
from test_cluster import _doc, vec
from test_summarize import NOW, T0, _event_with_doc

from aitracker.db import Conn


def _row(event_id: str, claim: str, quality: str) -> dict[str, str]:
    return {"event_id": event_id, "unsupported_claim": claim, "serbian_quality": quality}


def test_score_racuna_udeo_vernih_i_prosek_srpskog() -> None:
    rows = [_row(str(i), "ne", "4") for i in range(9)] + [_row("9", "da", "5")]
    result = score(rows)
    assert result == Result(n=10, faithful=9, serbian_mean=4.1)
    assert result.passes
    assert not score([_row("1", "ne", "3")]).passes  # srpski ispod 4,0
    assert not score([_row("1", "da", "5")]).passes  # vernost ispod 90%


@pytest.mark.parametrize("row", [_row("7", "", "4"), _row("7", "ne", ""), _row("7", "Da", "6")])
def test_score_odbija_neocenjen_ili_neispravan_red(row: dict[str, str]) -> None:
    with pytest.raises(ValueError, match="7"):
        score([_row("1", "ne", "4"), row])


@pytest.mark.db
def test_review_rows_redom_kao_header_samo_aktuelni_sazeci_sa_tekstom(conn: Conn) -> None:
    current = _event_with_doc(conn, 1, "<p>tekst</p>")
    stale = _event_with_doc(conn, 2, "tekst", T0 + timedelta(hours=1))
    purged = _event_with_doc(conn, 3, None, T0 + timedelta(hours=2))
    partly = _event_with_doc(conn, 4, "tekst", T0 + timedelta(hours=3))
    conn.execute("INSERT INTO event_documents (event_id, document_id) VALUES (%s, %s)",
                 (partly, _doc(conn, 5, vec(1, 5), T0)))  # jedan dokument bez teksta
    conn.execute("UPDATE events SET title_sr = 'Naslov', summary_sr = 'Sažetak', category = 'ai', "
                 "summarized_at = %s", (NOW,))
    conn.execute("UPDATE events SET updated_at = %s WHERE id = %s",
                 (NOW + timedelta(days=1), stale))  # izmenjen posle sažetka

    rows, texts, total = review_rows(conn)
    assert total == 1 and str(purged) not in texts and str(partly) not in texts
    assert dict(zip(HEADER, rows[0], strict=True)) == {
        "event_id": str(current), "source_urls": "https://e.com/1", "title_sr": "Naslov",
        "summary_sr": "Sažetak", "category": "ai", "unsupported_claim": "",
        "serbian_quality": "", "notes": ""}
    assert texts == {str(current): "d1\n\ntekst"}


def test_score_bez_sablona_daje_poruku(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(summaries_review, "OUT_CSV", tmp_path / "nema.csv")
    monkeypatch.setattr("sys.argv", ["summaries_review.py", "score"])
    assert summaries_review.main() == 1


def test_agreement_racuna_samo_ocenjene_dogadjaje() -> None:
    rows = [_row("1", "da", "4"), _row("2", "ne", "4"), _row("3", "da", "4"),
            _row("4", "ne", "4"), _row("5", "da", "4")]
    judge = {"judged": ["1", "2", "3", "4"], "claims": {"1": [{}], "2": [{}]}}
    # 1: oba; 2: samo sudija; 3: samo vlasnik; 4: nijedan; 5: sudija nije ocenio.
    assert summaries_review.agreement(rows, judge) == summaries_review.Agreement(1, 1, 1, 1)


def test_docs_for_review_jedan_sazetak_po_dogadjaju() -> None:
    from judge_summaries import docs_for_review
    row = {"event_id": "7", "title_sr": "Naslov", "summary_sr": "Sažetak"}
    (doc,) = docs_for_review([row], {"7": "izvor"})
    assert (doc.doc_id, doc.source, doc.outputs) == ("7", "izvor", {"A": "Naslov\nSažetak"})
