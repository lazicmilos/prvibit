import random
from datetime import UTC, datetime, timedelta

import pytest
from cluster_eval import Counts, count, end_to_end, run_at, suggest
from make_cluster_pairs import BINS, candidate_pairs, stratify
from test_cluster import _doc, vec

from aitracker.cluster import literal
from aitracker.db import Conn


def test_count_i_metrike() -> None:
    c = count([(True, True), (True, False), (False, True), (False, False)])
    assert c == Counts(tp=1, fp=1, fn=1)
    assert (c.precision, c.recall) == (0.5, 0.5)
    assert Counts().precision is None


def test_suggest_bira_najveci_odziv_uz_preciznost_od_90() -> None:
    labels = [True, True, True, False, False]
    sims = [0.95, 0.92, 0.86, 0.88, 0.80]
    # 0,86: P = 3/4; od 0,89 naviše: P = 1, R = 2/3; najniži takav prag je 0,89.
    assert suggest(labels, sims) == 0.89
    assert suggest([False, False], [0.99, 0.98]) is None


def test_stratify_uzima_iz_svih_slojeva_i_dopunjuje_manjak() -> None:
    rng = random.Random(1)
    pairs = [(i, i + 1, 0.76 + 0.002 * i) for i in range(120)]  # 0,76 … 0,998
    picked = stratify(pairs, 30, rng)
    assert len(picked) == len(set(picked)) == 30
    for lo, hi in BINS:
        assert any(lo <= p[2] < hi for p in picked)
    assert len(stratify(pairs[:10], 30, rng)) == 10  # manje parova nego što se traži


def test_run_at_je_prvi_dnevni_run_posle_objave() -> None:
    day = datetime(2026, 11, 20, tzinfo=UTC)
    assert run_at(day + timedelta(hours=4, minutes=59)) == day + timedelta(hours=5)
    assert run_at(day + timedelta(hours=5)) == day + timedelta(days=1, hours=5)


@pytest.mark.db
def test_end_to_end_meri_stvarno_grupisanje_i_ne_menja_prave_tabele(conn: Conn) -> None:
    t0 = datetime(2026, 11, 20, tzinfo=UTC)
    a = _doc(conn, 1, vec(1, 0.1), t0)
    b = _doc(conn, 2, vec(1, 0.2), t0 + timedelta(hours=1))
    c = _doc(conn, 3, vec(0, 1), t0 + timedelta(hours=2))
    # Postojeći događaj u pravoj bazi ostaje netaknut.
    conn.execute("INSERT INTO events (centroid, first_seen) VALUES (%s::vector, %s)",
                 (literal(vec(1)), t0))
    counts = end_to_end(conn, [(a, b, True), (a, c, False), (b, c, True)], 0.9)
    assert counts == Counts(tp=1, fp=0, fn=1)
    assert conn.execute("SELECT count(*) FROM events").fetchone() == (1,)
    assert conn.execute("SELECT count(*) FROM event_documents").fetchone() == (0,)
    assert conn.execute(
        "SELECT count(*) FROM documents WHERE processed_at IS NOT NULL").fetchone() == (0,)
    assert conn.execute("SELECT to_regclass('pg_temp.eval_docs')").fetchone() == (None,)


@pytest.mark.db
def test_end_to_end_spaja_i_dokumente_starije_od_prozora_pred_najnovijim(conn: Conn) -> None:
    # Sa jednim „sada“ (najnoviji dokument, 10 dana kasnije) a i b ne bi bili spojeni:
    # događaj koji otvori a bio bi van prozora od 72 h kad dođe b.
    t0 = datetime(2026, 11, 10, 12, tzinfo=UTC)
    a = _doc(conn, 1, vec(1, 0.1), t0)
    b = _doc(conn, 2, vec(1, 0.2), t0 + timedelta(hours=1))
    _doc(conn, 3, vec(0, 1), t0 + timedelta(days=10))
    assert end_to_end(conn, [(a, b, True)], 0.9) == Counts(tp=1)


@pytest.mark.db
def test_candidate_pairs_bira_razlicite_izvore(conn: Conn) -> None:
    t0 = datetime(2026, 11, 20, tzinfo=UTC)
    a = _doc(conn, 1, vec(1, 0.1), t0)
    b = _doc(conn, 2, vec(1, 0.2), t0)
    other = conn.execute("INSERT INTO sources (name, kind, role, url) "
                         "VALUES ('drugi', 'rss', 'news', 'u2') RETURNING id").fetchone()
    assert other is not None
    c = _doc(conn, 3, vec(1, 0.3), t0)
    conn.execute("UPDATE documents SET source_id = %s WHERE id = %s", (other[0], c))
    _doc(conn, 4, vec(1, 0.3), t0 + timedelta(hours=80))  # van prozora od 72 h

    pairs, total = candidate_pairs(conn)
    assert sorted((x, y) for x, y, _ in pairs) == [(a, c), (b, c)]
    assert total == 2
    pairs, total = candidate_pairs(conn, same_source=True)
    assert sorted((x, y) for x, y, _ in pairs) == [(a, b), (a, c), (b, c)]


@pytest.mark.db
def test_end_to_end_odbija_kad_privremene_tabele_ne_zaklanjaju_prave(conn: Conn) -> None:
    a = _doc(conn, 1, vec(1), datetime(2026, 11, 20, tzinfo=UTC))
    path = conn.execute("SHOW search_path").fetchone()
    assert path is not None
    conn.execute(f"SET search_path TO {path[0]}, pg_temp")
    with pytest.raises(RuntimeError, match="search_path"):
        end_to_end(conn, [(a, a, True)], 0.9)
    assert conn.execute("SELECT count(*) FROM events").fetchone() == (0,)
