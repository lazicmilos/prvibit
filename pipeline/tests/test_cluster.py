import math
from datetime import UTC, datetime, timedelta

import psycopg
import pytest

from aitracker import run as run_module
from aitracker.cluster import centroid, cluster_documents, literal, parse
from aitracker.config import ClusterConfig, RankingFile, SourcesFile, load_ranking
from aitracker.db import Conn
from aitracker.run import Ctx, run

T0 = datetime(2026, 11, 20, 8, tzinfo=UTC)
PARAMS = ClusterConfig(enabled=True, window_hours=72, similarity=0.85)
NOW = T0 + timedelta(hours=6)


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


def test_centroid_suprotnih_vektora_je_nula_vektor_bez_deljenja_nulom() -> None:
    # EG iz mutacionog testiranja: grana `if norm` nije bila proverena.
    c = centroid([vec(1), vec(-1)])

    assert c == [0.0] * len(c)


def test_ranking_yaml_je_ispravan() -> None:
    # SPEC 14: 0,95 do merenja u F6; promena praga je odluka vlasnika, ne usputna izmena.
    assert load_ranking().cluster == PARAMS.model_copy(update={"similarity": 0.95})


@pytest.mark.db
def test_slicni_u_isti_dogadjaj_razliciti_u_nov(conn: Conn) -> None:
    a = _doc(conn, 1, vec(1, 0.1), T0)
    b = _doc(conn, 2, vec(1, 0.2), T0 + timedelta(hours=1))  # sličnost ~0,995
    c = _doc(conn, 3, vec(0, 1), T0 + timedelta(hours=2))  # sličnost ~0,1
    touched = cluster_documents(conn, PARAMS, NOW)
    assert _events(conn) == [[a, b], [c]]
    assert len(touched) == 2
    assert conn.execute("SELECT count(*) FROM documents WHERE processed_at IS NULL"
                        ).fetchone() == (0,)


@pytest.mark.db
@pytest.mark.parametrize("above", [False, True])
def test_prag_je_ukljucen(conn: Conn, above: bool) -> None:
    # Nalaz 7 iz pregleda #16: prag tačno jednak sličnosti (kako je pgvector računa) spaja.
    a = _doc(conn, 1, vec(1, 0.3), T0)
    b = _doc(conn, 2, vec(1, 0.5), T0)
    sim = conn.execute("SELECT 1 - (x.embedding <=> y.embedding) FROM documents x, documents y "
                       "WHERE x.id = %s AND y.id = %s", (a, b)).fetchone()[0]  # type: ignore[index]
    threshold = math.nextafter(sim, 1.0) if above else sim
    cluster_documents(conn, ClusterConfig(similarity=threshold), NOW)
    assert _events(conn) == ([[a], [b]] if above else [[a, b]])


@pytest.mark.db
def test_dokument_ide_u_najslicniji_dogadjaj(conn: Conn) -> None:
    a = _doc(conn, 1, vec(1, 0, 0), T0)
    b = _doc(conn, 2, vec(0, 1, 0), T0)  # sličnost 0 prema a: mora otvoriti svoj događaj
    c = _doc(conn, 3, vec(0.2, 1, 0), T0 + timedelta(hours=1))  # bliži b
    cluster_documents(conn, ClusterConfig(similarity=0.1), NOW)
    assert _events(conn) == [[a], [b, c]]


@pytest.mark.db
def test_dogadjaj_van_prozora_pokretanja_nije_kandidat(conn: Conn) -> None:
    # SPEC 10.2: prozor se računa od pokretanja, ne od vremena dokumenta (nalaz 2).
    a = _doc(conn, 1, vec(1), T0)
    cluster_documents(conn, PARAMS, T0)
    b = _doc(conn, 2, vec(1), T0 + timedelta(hours=1))
    cluster_documents(conn, PARAMS, T0 + timedelta(hours=73))
    assert _events(conn) == [[a], [b]]


@pytest.mark.db
def test_kasni_dokument_ne_pomera_first_seen_unazad(conn: Conn) -> None:
    # Nalaz 2: dokument sa starim datumom objave bi inače ostario događaj i oborio mu skor.
    _doc(conn, 1, vec(1, 0.2), T0)
    cluster_documents(conn, PARAMS, NOW)
    _doc(conn, 2, vec(1, -0.2), T0 - timedelta(hours=70))  # sličnost 0,92
    cluster_documents(conn, PARAMS, NOW)
    assert conn.execute("SELECT count(*) FROM events").fetchone() == (1,)
    row = conn.execute("SELECT centroid::text, first_seen, updated_at FROM events").fetchone()
    assert row is not None
    assert parse(row[0])[:2] == pytest.approx([1.0, 0.0], abs=1e-6)
    assert (row[1], row[2]) == (T0, NOW)
    # processed_at je vreme pokretanja (nalaz 3), kao i rok za brisanje teksta.
    assert conn.execute("SELECT DISTINCT processed_at FROM documents").fetchall() == [(NOW,)]


@pytest.mark.db
def test_ponovno_pokretanje_ne_menja_nista_a_bez_vektora_se_preskace(conn: Conn) -> None:
    _doc(conn, 1, vec(1), T0)
    skipped = _doc(conn, 2, None, T0)
    cluster_documents(conn, PARAMS, NOW)
    assert cluster_documents(conn, PARAMS, NOW) == set()
    assert conn.execute("SELECT count(*) FROM event_documents WHERE document_id = %s",
                        (skipped,)).fetchone() == (0,)


def _ctx(enabled: bool, embedder: bool = True) -> Ctx:
    return Ctx(now=NOW, config=SourcesFile(sources=[]), client=None,  # type: ignore[arg-type]
               embedder=(lambda: lambda texts: []) if embedder else None,
               ranking=RankingFile(cluster=PARAMS.model_copy(update={"enabled": enabled})))


@pytest.mark.db
@pytest.mark.parametrize(("enabled", "embedder"), [(False, True), (True, False)])
def test_grupisanje_ne_radi_kad_je_iskljuceno_ili_bez_toka_vesti(
    conn: Conn, enabled: bool, embedder: bool
) -> None:
    # Nalazi 4 i 6: isključeno do podešavanja praga; bez embeddera nema toka vesti.
    _doc(conn, 1, vec(1), T0)
    assert run(conn, _ctx(enabled, embedder)) == "ok"
    assert _events(conn) == []


@pytest.mark.db
def test_greska_grupisanja_daje_partial_a_tekst_se_brise(
    conn: Conn, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Nalaz 1: greška baze u grupisanju ne obara run i ne preskače brisanje teksta.
    _doc(conn, 1, vec(1), T0)
    conn.execute("UPDATE documents SET content = 'x', fetched_at = %s",
                 (NOW - timedelta(days=8),))

    def broken(*args: object) -> set[int]:
        raise psycopg.errors.LockNotAvailable("lock")

    monkeypatch.setattr(run_module, "cluster_documents", broken)
    assert run(conn, _ctx(enabled=True)) == "partial"
    errors = conn.execute("SELECT errors FROM runs ORDER BY id DESC").fetchone()[0]  # type: ignore[index]
    assert {"source": "cluster", "kind": "error", "message": "LockNotAvailable"} in errors
    assert conn.execute("SELECT content FROM documents").fetchone() == (None,)
