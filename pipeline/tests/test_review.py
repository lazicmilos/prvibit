"""CLI za review_queue i grane `resolve_item` koje test_tracker.py ne pokriva.

`main()` ima čvrstu zavisnost od `connect(database_url())` i `input`, pa se ovde zamenjuju
kroz monkeypatch; baza je prava (privremena šema iz conftest-a), kao i u test_tracker.py.
Tehnike: EP nad tasterima (s/n/o/Enter/k/nepoznat), EG (razmaci i veliko slovo, prazan red),
negativni test (spajanje bez kandidata se ne sme delimično primeniti).
"""

from collections.abc import Iterator
from contextlib import nullcontext

import pytest
from psycopg.types.json import Jsonb

from aitracker import review
from aitracker.db import Conn
from aitracker.review import ReviewError, pending, resolve_item
from aitracker.sources.base import ModelItem
from aitracker.tracker import upsert_models

pytestmark = pytest.mark.db

BASE = "anthropic/claude-sonnet-5"
SIMILAR = ("anthropic/claude-sonnet-5.5", "anthropic/claude-sonnet-5.1")


def _item(raw_name: str) -> ModelItem:
    return ModelItem(raw_name=raw_name, name=raw_name.split("/")[-1], org="Anthropic",
                     source_url=f"https://example.com/{raw_name}")


def _source_id(conn: Conn) -> int:
    row = conn.execute(
        "INSERT INTO sources (name, kind, role, url) VALUES ('openrouter', 'api', 'tracker', 'u') "
        "ON CONFLICT (name) DO UPDATE SET url = 'u' RETURNING id"
    ).fetchone()
    assert row is not None
    return int(row[0])


def _queue(conn: Conn, *names: str) -> list[int]:
    """Pravi model BASE i stavke review_queue za imena koja liče na njega."""
    upsert_models(conn, "openrouter", _source_id(conn), [_item(BASE), *map(_item, names)], {})
    return [int(row[0]) for row in pending(conn)]


def _count(conn: Conn, query: str) -> int:
    row = conn.execute(query.encode()).fetchone()
    assert row is not None
    return int(row[0])


def _resolved(conn: Conn, item_id: int) -> bool:
    row = conn.execute("SELECT resolved_at IS NOT NULL FROM review_queue WHERE id = %s",
                       (item_id,)).fetchone()
    assert row is not None
    return bool(row[0])


# --- resolve_item: spajanje bez kandidata ---------------------------------------------------


def test_resolve_item_merge_bez_kandidata_baca_gresku_i_stavka_ostaje_neresena(
    conn: Conn,
) -> None:
    row = conn.execute(
        "INSERT INTO review_queue (raw_name, reason, payload) VALUES (%s, 'similar_name', %s) "
        "RETURNING id", (SIMILAR[0], Jsonb(_item(SIMILAR[0]).model_dump(mode="json")))
    ).fetchone()
    assert row is not None
    item_id = int(row[0])

    with pytest.raises(ReviewError, match="nema kandidata za spajanje"):
        resolve_item(conn, item_id, "merge")

    assert _resolved(conn, item_id) is False
    assert _count(conn, "SELECT count(*) FROM model_aliases") == 0


# --- main(): interaktivni CLI ---------------------------------------------------------------


@pytest.fixture
def cli(conn: Conn, monkeypatch: pytest.MonkeyPatch) -> Iterator[list[str]]:
    """Povezuje main() sa test bazom; u vraćenu listu test upisuje odgovore korisnika."""
    answers: list[str] = []
    prompts: list[str] = []

    def fake_input(prompt: str) -> str:
        prompts.append(prompt)
        return answers.pop(0)

    # nullcontext: main() ne sme da zatvori konekciju fixture-a na izlasku iz `with`.
    monkeypatch.setattr(review, "connect", lambda _url: nullcontext(conn))
    monkeypatch.setattr(review, "database_url", lambda: "postgresql://test")
    monkeypatch.setattr("builtins.input", fake_input)
    yield answers
    assert answers == [], "test je pripremio odgovore koje CLI nije pročitao"


def test_main_prazan_red_ne_pita_nista_i_vraca_nulu(
    cli: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code = review.main()

    assert exit_code == 0
    assert capsys.readouterr().out == "Nerešenih stavki: 0\n"


def test_main_prikazuje_ime_izvor_url_i_kandidata(
    conn: Conn, cli: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    _queue(conn, SIMILAR[0])
    cli.append("")

    review.main()

    out = capsys.readouterr().out
    assert "Nerešenih stavki: 1" in out
    assert f"{SIMILAR[0]}  (openrouter)" in out
    assert f"https://example.com/{SIMILAR[0]}" in out
    assert "liči na: claude-sonnet-5" in out


@pytest.mark.parametrize("key, models, aliases", [
    pytest.param("s", 1, 2, id="EP-spoji-dodaje-alias-kandidatu"),
    pytest.param("n", 2, 2, id="EP-novi-model"),
    pytest.param("o", 1, 1, id="EP-odbaci"),
    pytest.param(" S \n", 1, 2, id="EG-razmaci-i-veliko-slovo"),
])
def test_main_taster_resava_stavku_odgovarajucom_akcijom(
    conn: Conn, cli: list[str], key: str, models: int, aliases: int
) -> None:
    [item_id] = _queue(conn, SIMILAR[0])
    cli.append(key)

    review.main()

    assert _resolved(conn, item_id) is True
    assert _count(conn, "SELECT count(*) FROM models") == models
    assert _count(conn, "SELECT count(*) FROM model_aliases") == aliases


@pytest.mark.parametrize("key", [
    pytest.param("", id="EP-enter-preskace"),
    pytest.param("x", id="EP-nepoznat-taster-preskace"),
])
def test_main_preskocena_stavka_ostaje_u_redu_bez_izmena(
    conn: Conn, cli: list[str], key: str
) -> None:
    [item_id] = _queue(conn, SIMILAR[0])
    cli.append(key)

    review.main()

    assert _resolved(conn, item_id) is False
    assert _count(conn, "SELECT count(*) FROM models") == 1


def test_main_kraj_prekida_pre_sledece_stavke(conn: Conn, cli: list[str]) -> None:
    first, second = _queue(conn, *SIMILAR)
    cli.extend(["o", "k"])

    review.main()

    assert (_resolved(conn, first), _resolved(conn, second)) == (True, False)


def test_main_kraj_na_prvoj_stavci_ne_pita_za_ostale(conn: Conn, cli: list[str]) -> None:
    _queue(conn, *SIMILAR)
    cli.append("k")

    review.main()

    assert len(pending(conn)) == len(SIMILAR)

