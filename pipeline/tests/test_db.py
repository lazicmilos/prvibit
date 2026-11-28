import pytest
from conftest import write_snapshot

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
    assert conn.execute("SELECT version FROM schema_migrations").fetchall() == [("001_init",)]


@pytest.mark.db
def test_migrate_ne_preskace_semu_kad_je_kasnija_sema_vec_migrirana(conn: Conn) -> None:
    # Regresija: sa search_path `test_x, public` i migriranim `public`, migrate je našao
    # public.schema_migrations, ništa nije napravio u test_x i svi upiti su išli u public.
    tmp, migrated = f"{_current(conn)}_tmp", f"{_current(conn)}_public"
    path = conn.execute("SHOW search_path").fetchone()
    assert path is not None
    try:
        conn.execute(f"CREATE SCHEMA {migrated}")  # noqa: S608 — ime je generisano ovde
        conn.execute(f"SET search_path TO {migrated}, {path[0]}")  # noqa: S608
        migrate(conn)
        conn.execute(f"CREATE SCHEMA {tmp}")  # noqa: S608
        conn.execute(f"SET search_path TO {tmp}, {migrated}, {path[0]}")  # noqa: S608

        assert migrate(conn) == ["001_init"]
        conn.execute("INSERT INTO sources (name, kind, role, url) VALUES ('x', 'rss', 'news', 'u')")
        counts = [
            conn.execute(f"SELECT count(*) FROM {schema}.sources").fetchone()  # noqa: S608
            for schema in (tmp, migrated)
        ]
        assert counts == [(1,), (0,)]
    finally:
        conn.execute(f"SET search_path TO {path[0]}")  # noqa: S608
        conn.execute(f"DROP SCHEMA IF EXISTS {tmp}, {migrated} CASCADE")  # noqa: S608


@pytest.mark.db
def test_conn_radi_samo_u_privremenoj_semi(conn: Conn) -> None:
    schema = _current(conn)
    assert schema.startswith("test_")
    # Nijedna tabela aplikacije se ne razrešava van privremene šeme.
    for table in TABLES:
        row = conn.execute(
            "SELECT relnamespace::regnamespace::text FROM pg_class WHERE oid = %s::regclass",
            (table,),
        ).fetchone()
        assert row == (schema,), table


@pytest.mark.db
def test_write_snapshot_hvata_upis_i_novu_tabelu(conn: Conn) -> None:
    # Isti detektor koji fixture `conn` primenjuje na `public` posle svakog testa.
    schema = f"{_current(conn)}_guard"
    try:
        conn.execute(f"CREATE SCHEMA {schema}")  # noqa: S608
        empty = write_snapshot(conn, schema)
        conn.execute(f"CREATE TABLE {schema}.t (x int)")  # noqa: S608
        created = write_snapshot(conn, schema)
        conn.execute(f"INSERT INTO {schema}.t VALUES (1)")  # noqa: S608
        written = write_snapshot(conn, schema)

        assert empty == [] and created == [("t", 0)] and written == [("t", 1)]
    finally:
        conn.execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE")  # noqa: S608


def _current(conn: Conn) -> str:
    row = conn.execute("SELECT current_schema()").fetchone()
    assert row is not None
    return str(row[0])
