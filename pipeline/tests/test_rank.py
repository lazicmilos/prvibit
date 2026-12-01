import math
import os
from datetime import UTC, date, datetime, timedelta

import psycopg
import pytest
from test_cluster import _doc, vec
from test_summarize import NOW, T0, _event_with_doc

from aitracker.config import FeedConfig, RankingFile, SourcesFile, load_ranking, load_sources
from aitracker.db import Conn, connect
from aitracker.rank import WINDOW_HOURS, score, score_events, select_feed
from aitracker.run import Ctx, run

PARAMS = FeedConfig(tau_hours=24, max_per_day=10, max_per_category=4, min_score=0)
DAY = date(2026, 11, 20)


def test_score_po_formuli_iz_specifikacije() -> None:
    assert score(1, 1.0, 0, 0, 24) == 1
    assert score(2, 1.25, 9, 0, 24) == pytest.approx(2 * 1.25 * 2)  # 1 + log10(10)
    assert score(1, 1.0, 0, 24, 24) == pytest.approx(math.exp(-1))
    assert score(1, 1.0, 0, -3, 24) == 1  # događaj „iz budućnosti“ (sat izvora) nije svežiji


def _source(conn: Conn, name: str, weight: float) -> int:
    row = conn.execute("INSERT INTO sources (name, kind, role, url, weight) "
                       "VALUES (%s, 'rss', 'news', 'u', %s) RETURNING id", (name, weight))
    return int(row.fetchone()[0])  # type: ignore[index]


def _event(conn: Conn, n: int, category: str | None = "ai", title: str | None = "Naslov",
           at: datetime = T0) -> int:
    event = _event_with_doc(conn, n, "tekst", at)
    conn.execute("UPDATE events SET category = %s, title_sr = %s, summarized_at = updated_at "
                 "WHERE id = %s", (category, title, event))
    return event


@pytest.mark.db
def test_score_events_broji_izvore_a_ne_dokumente_i_uzima_najvise_hn_poena(conn: Conn) -> None:
    event = _event(conn, 1, at=NOW)
    lab = _source(conn, "lab", 1.5)
    for n, source, points in ((2, None, 40), (3, lab, 9)):
        doc = _doc(conn, n, vec(1, n), NOW)
        if source:
            conn.execute("UPDATE documents SET source_id = %s WHERE id = %s", (source, doc))
        conn.execute("UPDATE documents SET hn_points = %s WHERE id = %s", (points, doc))
        conn.execute("INSERT INTO event_documents VALUES (%s, %s)", (event, doc))

    assert score_events(conn, PARAMS, NOW) == 1
    # Izvori: „s“ (dva dokumenta) i „lab“; prosek težina (1 + 1,5) / 2; HN max 40.
    expected = score(2, 1.25, 40, 0, 24)
    assert conn.execute("SELECT score FROM events").fetchone()[0] == pytest.approx(expected)  # type: ignore[index]


@pytest.mark.db
def test_score_events_ne_menja_skor_objavljenog_dogadjaja(conn: Conn) -> None:
    event = _event(conn, 1)
    conn.execute("UPDATE events SET score = 7, feed_date = %s WHERE id = %s", (DAY, event))
    assert score_events(conn, PARAMS, NOW) == 0
    assert conn.execute("SELECT score FROM events").fetchone() == (7,)


@pytest.mark.db
def test_score_events_dogadjaj_bez_dokumenata_dobija_nulu(conn: Conn) -> None:
    event = _event(conn, 1, at=NOW)
    conn.execute("UPDATE events SET score = 2 WHERE id = %s", (event,))
    conn.execute("DELETE FROM event_documents WHERE event_id = %s", (event,))

    assert score_events(conn, PARAMS, NOW) == 1
    assert conn.execute("SELECT score FROM events").fetchone() == (0,)


@pytest.mark.db
def test_score_events_dogadjaj_van_prozora_dobija_nulu_bez_racunanja(conn: Conn) -> None:
    recent = _event(conn, 1, at=NOW)
    old = _event(conn, 2, at=NOW - timedelta(hours=WINDOW_HOURS, minutes=1))
    conn.execute("UPDATE events SET score = 3 WHERE id = %s", (old,))

    assert score_events(conn, PARAMS, NOW) == 1  # samo `recent` se računa
    scores: dict[int, float] = dict(conn.execute("SELECT id, score FROM events").fetchall())
    assert scores == {recent: 1, old: 0}


def _scored(conn: Conn, rows: list[tuple[str | None, float]]) -> list[int]:
    ids = []
    for n, (category, value) in enumerate(rows, 1):
        event = _event(conn, n, category)
        conn.execute("UPDATE events SET score = %s WHERE id = %s", (value, event))
        ids.append(event)
    return ids


@pytest.mark.db
def test_select_feed_po_skoru_sa_ogranicenjem_po_danu_i_kategoriji(conn: Conn) -> None:
    ids = _scored(conn, [("ai", 5), ("ai", 4), ("ai", 3), ("security", 2), (None, 9), ("ai", 1)])
    params = PARAMS.model_copy(update={"max_per_day": 3, "max_per_category": 2})

    assert select_feed(conn, params, NOW) == [ids[0], ids[1], ids[3]]  # treći „ai“ ne staje
    assert conn.execute("SELECT count(*) FROM events WHERE feed_date = %s",
                        (DAY,)).fetchone() == (3,)


@pytest.mark.db
def test_select_feed_bez_sazetka_ili_ispod_min_score_ne_ulazi(conn: Conn) -> None:
    low, ok = _scored(conn, [("ai", 0.2), ("ai", 0.5)])
    no_title = _event(conn, 3, title=None)
    conn.execute("UPDATE events SET score = 9 WHERE id = %s", (no_title,))

    assert select_feed(conn, PARAMS.model_copy(update={"min_score": 0.3}), NOW) == [ok]
    assert conn.execute("SELECT feed_date FROM events WHERE id = %s", (low,)).fetchone() == (None,)


@pytest.mark.db
def test_select_feed_preskace_dogadjaj_izmenjen_posle_sazetka(conn: Conn) -> None:
    stale, fresh = _scored(conn, [("ai", 5), ("ai", 4)])
    # Posle sažetka mu je pridružen dokument, a run nije stigao da ga sažme ponovo.
    conn.execute("UPDATE events SET updated_at = summarized_at + interval '1 hour' "
                 "WHERE id = %s", (stale,))
    no_summary_time = _event(conn, 3)
    conn.execute("UPDATE events SET score = 9, summarized_at = NULL WHERE id = %s",
                 (no_summary_time,))

    assert select_feed(conn, PARAMS, NOW) == [fresh]


@pytest.mark.db
def test_select_feed_dogadjaj_van_prozora_ne_ulazi_ni_uz_min_score_nula(conn: Conn) -> None:
    # Stariji od prozora zadržava v2 kategoriju (migracija 003), pa ga ne sme pustiti ni
    # `min_score` 0, ni zastareo skor koji `score_events` još nije oborio.
    old = _event(conn, 1, at=NOW - timedelta(hours=WINDOW_HOURS, minutes=1))
    recent = _event(conn, 2, at=NOW)
    conn.execute("UPDATE events SET score = 5 WHERE id = %s", (old,))

    assert select_feed(conn, PARAMS, NOW) == [recent]


def test_prozor_feeda_je_prozor_ingesta_i_klasterisanja() -> None:
    # Jedno pravilo za kandidate: migracija 003 (72 h u SQL-u), `pending`, skor i izbor feeda.
    assert load_ranking().cluster.window_hours == WINDOW_HOURS
    assert load_sources().lookback_hours == WINDOW_HOURS


def test_ranking_yaml_ima_parametre_feeda() -> None:
    assert load_ranking().feed == FeedConfig(tau_hours=24, max_per_day=10, max_per_category=4,
                                             min_score=0.3)
    assert FeedConfig() == load_ranking().feed  # podrazumevano = yaml, i bez `feed:` sekcije


@pytest.mark.db
def test_ponovno_pokretanje_istog_dana_dopunjuje_feed(conn: Conn) -> None:
    first, second, third = _scored(conn, [("ai", 5), ("ai", 4), ("security", 3)])
    params = PARAMS.model_copy(update={"max_per_day": 2, "max_per_category": 1})
    assert select_feed(conn, params, NOW) == [first, third]
    assert select_feed(conn, params, NOW) == []  # pun dan
    assert select_feed(conn, params, NOW + timedelta(days=1)) == [second]


@pytest.mark.db
def test_select_feed_drugo_pokretanje_ceka_prvo(conn: Conn) -> None:
    first, _ = _scored(conn, [("ai", 5), ("ai", 4)])
    params = PARAMS.model_copy(update={"max_per_day": 1})
    schema = conn.execute("SELECT current_schema()").fetchone()[0]  # type: ignore[index]

    with connect(os.environ["TEST_DATABASE_URL"]) as other:
        other.execute(f"SET search_path TO {schema}, public")  # noqa: S608 — ime iz fixture-a
        other.execute("SET lock_timeout = '200ms'")
        with conn.transaction():  # prvo pokretanje još nije završilo izbor
            assert select_feed(conn, params, NOW) == [first]
            with pytest.raises(psycopg.errors.LockNotAvailable):
                select_feed(other, params, NOW)
        assert select_feed(other, params, NOW) == []  # vidi pun dan, ne bira još jedan


@pytest.mark.db
def test_run_bira_feed_za_dan_pokretanja(conn: Conn) -> None:
    event = _event(conn, 1, at=NOW - timedelta(hours=2))
    ctx = Ctx(now=NOW, config=SourcesFile(sources=[]), client=None,  # type: ignore[arg-type]
              ranking=RankingFile())
    assert run(conn, ctx) == "ok"
    assert conn.execute("SELECT feed_date FROM events WHERE id = %s",
                        (event,)).fetchone() == (NOW.astimezone(UTC).date(),)
