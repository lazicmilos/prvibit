from datetime import UTC, datetime

import pytest
from test_cluster import vec

from aitracker.cluster import literal
from aitracker.db import Conn
from aitracker.link import link_event
from aitracker.tracker import add_aliases

pytestmark = pytest.mark.db


def _model(conn: Conn, name: str, *aliases: str) -> int:
    row = conn.execute("INSERT INTO models (slug, name, source_url) VALUES (%s, %s, 'u') "
                       "RETURNING id", (name.lower(), name)).fetchone()
    assert row is not None
    add_aliases(conn, row[0], [name, *aliases])
    return int(row[0])


def _event(conn: Conn) -> int:
    row = conn.execute("INSERT INTO events (centroid, first_seen) VALUES (%s::vector, %s) "
                       "RETURNING id", (literal(vec(1)), datetime(2026, 11, 20, tzinfo=UTC)))
    return int(row.fetchone()[0])  # type: ignore[index]


def _links(conn: Conn, event_id: int) -> list[int]:
    return [r[0] for r in conn.execute(
        "SELECT model_id FROM model_events WHERE event_id = %s ORDER BY model_id", (event_id,))]


def test_tacno_poklapanje_posle_normalizacije(conn: Conn) -> None:
    luna = _model(conn, "GPT-6 Luna", "openai/gpt-6-luna")
    carbon = _model(conn, "Gemini 4 Carbon")
    event = _event(conn)
    # Prefiks organizacije, datumski sufiks i razmaci se normalizuju kao u 10.1.
    linked = link_event(conn, event, ["openai/GPT-6 Luna", "gemini-4-carbon-2026-11-01"])
    assert linked == {luna, carbon}
    assert _links(conn, event) == sorted([luna, carbon])


def test_slican_ili_nepoznat_pomen_ne_pravi_vezu_ni_model(conn: Conn) -> None:
    _model(conn, "GPT-6 Luna")
    event = _event(conn)
    assert link_event(conn, event, ["GPT-6 Luna Mini", "GPT-6", "Llama 9", "", "  "]) == set()
    assert _links(conn, event) == []
    assert conn.execute("SELECT count(*) FROM models").fetchone() == (1,)


def test_pomen_prazan_posle_normalizacije_ne_trazi_se(conn: Conn) -> None:
    _model(conn, "Bez imena", "lab/")  # alias koji se normalizuje u ""
    event = _event(conn)
    assert link_event(conn, event, ["openai/", "/"]) == set()
    assert _links(conn, event) == []


def test_vise_pomena_istog_modela_daje_jednu_vezu(conn: Conn) -> None:
    luna = _model(conn, "GPT-6 Luna", "gpt-6-luna-latest")
    event = _event(conn)
    assert link_event(conn, event, ["GPT-6 Luna", "gpt-6-luna-latest", "GPT-6 LUNA"]) == {luna}
    assert _links(conn, event) == [luna]


def test_novi_sazetak_zamenjuje_veze_samo_svog_dogadjaja(conn: Conn) -> None:
    luna = _model(conn, "GPT-6 Luna")
    carbon = _model(conn, "Gemini 4 Carbon")
    event, other = _event(conn), _event(conn)
    link_event(conn, event, ["GPT-6 Luna"])
    link_event(conn, other, ["GPT-6 Luna"])
    assert link_event(conn, event, ["Gemini 4 Carbon"]) == {carbon}
    assert _links(conn, event) == [carbon]
    assert _links(conn, other) == [luna]
    assert link_event(conn, event, []) == set()
    assert _links(conn, event) == []
