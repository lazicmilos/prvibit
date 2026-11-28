import math
from datetime import UTC, datetime, timedelta

import pytest

from aitracker.cluster import centroid, cluster_documents, literal, parse
from aitracker.config import ClusterConfig, load_ranking
from aitracker.db import Conn

T0 = datetime(2026, 11, 20, 8, tzinfo=UTC)
PARAMS = ClusterConfig(window_hours=72, similarity=0.85)


def vec(*components: float) -> list[float]:
    """Jedinični vektor od 384 dimenzije iz prvih nekoliko komponenti."""
    v = list(components) + [0.0] * (384 - len(components))
    norm = math.sqrt(sum(x * x for x in v))
    return [x / norm for x in v]


def _doc(conn: Conn, n: int, vector: list[float] | None, at: datetime) -> int:
    source = conn.execute(
        "INSERT INTO sources (name, kind, role, url) VALUES ('s', 'rss', 'news', 'u') "
        "ON CONFLICT (name) DO UPDATE SET url = 'u' RETURNING id").fetchone()[0]  # type: ignore[index]
    row = conn.execute(
        "INSERT INTO documents (source_id, url_canonical, title, content_hash, published_at, "
        "embedding) VALUES (%s, %s, %s, %s, %s, %s::vector) RETURNING id",
        (source, f"https://e.com/{n}", f"d{n}", f"{n:064d}", at,
         literal(vector) if vector else None)).fetchone()
    assert row is not None
    return int(row[0])


def _events(conn: Conn) -> list[list[int]]:
    rows = conn.execute(
        "SELECT event_id, array_agg(document_id ORDER BY document_id) FROM event_documents "
        "GROUP BY event_id ORDER BY event_id").fetchall()
    return [list(r[1]) for r in rows]


def test_centroid_je_normalizovan_prosek() -> None:
    c = centroid([vec(1), vec(0, 1)])
    assert c[:2] == pytest.approx([math.sqrt(0.5)] * 2)
    assert math.isclose(sum(x * x for x in c), 1.0)
    assert parse(literal(c))[:2] == pytest.approx(c[:2], rel=1e-6)


def test_ranking_yaml_je_ispravan() -> None:
    assert load_ranking().cluster == PARAMS


@pytest.mark.db
def test_slicni_u_isti_dogadjaj_razliciti_u_nov(conn: Conn) -> None:
    a = _doc(conn, 1, vec(1, 0.1), T0)
    b = _doc(conn, 2, vec(1, 0.2), T0 + timedelta(hours=1))  # sličnost ~0,995
    c = _doc(conn, 3, vec(0, 1), T0 + timedelta(hours=2))  # sličnost ~0,1
    touched = cluster_documents(conn, PARAMS)
    assert _events(conn) == [[a, b], [c]]
    assert len(touched) == 2
    assert conn.execute("SELECT count(*) FROM documents WHERE processed_at IS NULL"
                        ).fetchone() == (0,)


@pytest.mark.db
def test_prag_je_ukljucen_i_granica_vazi(conn: Conn) -> None:
    # cos = 0.85 tačno na pragu ide u događaj; ispod praga otvara nov.
    a = _doc(conn, 1, vec(1), T0)
    b = _doc(conn, 2, vec(0.86, math.sqrt(1 - 0.86**2)), T0)
    c = _doc(conn, 3, vec(0.80, 0, 0.6), T0)
    cluster_documents(conn, PARAMS)
    assert _events(conn) == [[a, b], [c]]


@pytest.mark.db
def test_dokument_ide_u_najslicniji_dogadjaj(conn: Conn) -> None:
    a = _doc(conn, 1, vec(1, 0, 0), T0)
    b = _doc(conn, 2, vec(0, 1, 0), T0)
    c = _doc(conn, 3, vec(0.2, 1, 0), T0 + timedelta(hours=1))  # bliži b
    cluster_documents(conn, ClusterConfig(window_hours=72, similarity=0.1))
    assert _events(conn) == [[a], [b, c]] or _events(conn) == [[a, b, c]]
    # Sa pragom 0,1 i a i b bi prošli; bira se najveća sličnost.
    event_of_c = conn.execute("SELECT event_id FROM event_documents WHERE document_id = %s",
                              (c,)).fetchone()
    event_of_b = conn.execute("SELECT event_id FROM event_documents WHERE document_id = %s",
                              (b,)).fetchone()
    assert event_of_c == event_of_b


@pytest.mark.db
def test_dogadjaj_van_prozora_nije_kandidat(conn: Conn) -> None:
    a = _doc(conn, 1, vec(1), T0)
    b = _doc(conn, 2, vec(1), T0 + timedelta(hours=73))
    cluster_documents(conn, PARAMS)
    assert _events(conn) == [[a], [b]]


@pytest.mark.db
def test_centroid_i_first_seen_se_azuriraju(conn: Conn) -> None:
    _doc(conn, 1, vec(1, 0.2), T0 + timedelta(hours=5))
    cluster_documents(conn, PARAMS)
    _doc(conn, 2, vec(1, -0.2), T0)  # sličnost 0,92; stigao kasnije, objavljen ranije
    cluster_documents(conn, PARAMS)
    assert conn.execute("SELECT count(*) FROM events").fetchone() == (1,)
    row = conn.execute("SELECT centroid::text, first_seen FROM events").fetchone()
    assert row is not None
    assert parse(row[0])[:2] == pytest.approx([1.0, 0.0], abs=1e-6)
    assert row[1] == T0


@pytest.mark.db
def test_ponovno_pokretanje_ne_menja_nista_a_bez_vektora_se_preskace(conn: Conn) -> None:
    _doc(conn, 1, vec(1), T0)
    skipped = _doc(conn, 2, None, T0)
    cluster_documents(conn, PARAMS)
    assert cluster_documents(conn, PARAMS) == set()
    assert conn.execute("SELECT count(*) FROM event_documents WHERE document_id = %s",
                        (skipped,)).fetchone() == (0,)
