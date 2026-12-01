import pytest

from aitracker.db import Conn, migrate

TABLES = {
    "schema_migrations", "sources", "documents", "events", "event_documents", "models",
    "model_aliases", "model_price_history", "model_events", "review_queue", "llm_cache", "runs",
}


@pytest.mark.db
def test_migrate_pravi_sve_tabele_iz_specifikacije(conn: Conn) -> None:
    rows = conn.execute(
        "SELECT tablename FROM pg_tables WHERE schemaname = current_schema()"
    ).fetchall()

    assert {row[0] for row in rows} == TABLES


@pytest.mark.db
def test_migrate_ponovno_pokretanje_ne_primenjuje_nista(conn: Conn) -> None:
    # fixture je već primenio migracije
    assert migrate(conn) == []
    rows = conn.execute("SELECT version FROM schema_migrations ORDER BY version").fetchall()
    assert rows == [("001_init",), ("002_events_summarized_at",), ("003_resummarize_v3",)]


@pytest.mark.db
def test_migracija_003_salje_neobjavljene_sazetke_na_ponovno_sazimanje(conn: Conn) -> None:
    conn.execute("DELETE FROM schema_migrations WHERE version = '003_resummarize_v3'")
    rows = conn.execute(
        "INSERT INTO events (title_sr, centroid, first_seen, summarized_at, feed_date) VALUES "
        "('objavljen', array_fill(0, ARRAY[384])::vector, now(), now(), current_date), "
        "('neobjavljen', array_fill(0, ARRAY[384])::vector, now(), now(), NULL), "
        "(NULL, array_fill(0, ARRAY[384])::vector, now(), now(), NULL), "
        "('rub', array_fill(0, ARRAY[384])::vector, now() - interval '72 hours 30 minutes', "
        "now(), NULL), "
        "('star', array_fill(0, ARRAY[384])::vector, now() - interval '74 hours', now(), NULL) "
        "RETURNING id").fetchall()
    published, unpublished, withheld, edge, old = (row[0] for row in rows)

    assert migrate(conn) == ["003_resummarize_v3"]
    summarized: dict[int, bool] = dict(
        conn.execute("SELECT id, summarized_at IS NOT NULL FROM events").fetchall())
    # Uskraćen (bez naslova) ne plaća novi pokušaj; objavljen zadržava sažetak za arhivu;
    # star događaj ne može da dostigne `min_score`, pa se ne sažima ponovo. Rub prozora (sat
    # rezerve preko 72 h) se resetuje, jer `now()` migracije kasni za `ctx.now` pokretanja.
    assert summarized == {published: True, unpublished: False, withheld: True, edge: False,
                          old: True}
