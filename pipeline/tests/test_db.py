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
    assert rows == [("001_init",), ("002_events_summarized_at",)]


@pytest.mark.db
def test_migrate_ne_vidi_schema_migrations_iz_seme_dalje_u_search_path(conn: Conn) -> None:
    # Šema fixture-a je migrirana; nova šema ispred nje u search_path mora dobiti svoje tabele.
    # Pre ispravke je to_regclass nalazio tuđu schema_migrations, pa su upisi išli u tu šemu.
    outer = conn.execute("SELECT current_schema()").fetchone()
    assert outer is not None
    inner = f"{outer[0]}_unutra"
    conn.execute(f"CREATE SCHEMA {inner}")  # noqa: S608 — ime je izvedeno iz generisanog
    try:
        conn.execute(f"SET search_path TO {inner}, {outer[0]}, public")  # noqa: S608
        assert migrate(conn) == ["001_init", "002_events_summarized_at"]
        rows = conn.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname = %s", (inner,)
        ).fetchall()
        assert {row[0] for row in rows} == TABLES
    finally:
        conn.execute(f"SET search_path TO {outer[0]}, public")  # noqa: S608
        conn.execute(f"DROP SCHEMA {inner} CASCADE")  # noqa: S608
