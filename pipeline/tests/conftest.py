"""Zajedničke fixture: fixture fajlovi, HTTP klijent bez mreže i baza u privremenoj šemi."""

import os
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

import httpx
import pytest
from psycopg import sql

from aitracker.db import Conn, connect, migrate
from aitracker.sources.base import PoliteClient

FIXTURES = Path(__file__).parent / "fixtures"
Handler = Callable[[httpx.Request], httpx.Response]


def fixture_bytes(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def offline_client(handler: Handler, sleeps: list[float] | None = None) -> PoliteClient:
    """Klijent čiji zahtevi idu u `handler`; pauze se beleže umesto da se čekaju."""
    record = sleeps if sleeps is not None else []
    return PoliteClient(transport=httpx.MockTransport(handler), sleep=record.append)


@pytest.fixture(scope="session")
def test_role() -> Iterator[str]:
    """Uloga bez prava van svojih šema: DB testovi rade pod njom (`SET ROLE`).

    Upis u `public` ili bilo koju tuđu šemu tako pada odmah, u samom upitu, umesto da ga
    traži naknadna provera. Pre testova se proverava da baza toj ulozi ne daje prava za
    upis preko `PUBLIC`; ako daje, testovi padaju umesto da rade bez zaštite.
    """
    url = database_url()
    role = f"aitracker_test_{uuid.uuid4().hex}"
    with connect(url) as admin:
        admin.execute(sql.SQL("CREATE ROLE {} NOLOGIN").format(sql.Identifier(role)))
        try:
            admin.execute(sql.SQL("GRANT {} TO current_user").format(sql.Identifier(role)))
            leaks = writable_outside(admin, role)
            if leaks:
                pytest.fail(
                    f"uloga {role} bez ijednog dodeljenog prava ipak može da piše van test"
                    f" šema (prava date PUBLIC-u): {leaks}"
                )
            yield role
        finally:
            admin.execute(sql.SQL("DROP OWNED BY {}").format(sql.Identifier(role)))
            admin.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(role)))


def writable_outside(connection: Conn, role: str) -> list[str]:
    """Relacije i šeme van uloginih šema u koje `role` može da upisuje ili pravi objekte."""
    rows = connection.execute(
        """
        WITH foreign_ns AS (
            SELECT oid, nspname FROM pg_namespace
            WHERE nspowner <> %(role)s::regrole
              AND nspname <> 'information_schema' AND nspname NOT LIKE 'pg\\_%%'
        )
        SELECT format('%%I.%%I', n.nspname, c.relname)
        FROM pg_class c JOIN foreign_ns n ON n.oid = c.relnamespace
        WHERE CASE WHEN c.relkind = 'S'
                   THEN has_sequence_privilege(%(role)s, c.oid, 'UPDATE')
                   WHEN c.relkind IN ('r', 'p', 'v', 'f')
                   THEN has_table_privilege(%(role)s, c.oid, 'INSERT, UPDATE, DELETE, TRUNCATE')
                   ELSE false END
        UNION ALL
        SELECT format('šema %%I', nspname) FROM foreign_ns
        WHERE has_schema_privilege(%(role)s, oid, 'CREATE')
        ORDER BY 1
        """,
        {"role": role},
    ).fetchall()
    return [row[0] for row in rows]


def database_url() -> str:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL nije postavljen")
    return url


def enter(connection: Conn, role: str, search_path: str) -> None:
    connection.execute(sql.SQL("SET ROLE {}").format(sql.Identifier(role)))
    connection.execute(sql.SQL("SET search_path TO {}").format(sql.SQL(search_path)))


def own_schema(conn: Conn, name: str) -> None:
    """Pravi šemu koju poseduje trenutna uloga testa (uloga sama nema CREATE na bazi)."""
    role = _one(conn, "SELECT current_user")
    conn.execute("RESET ROLE")
    try:
        conn.execute(
            sql.SQL("CREATE SCHEMA {} AUTHORIZATION {}").format(
                sql.Identifier(name), sql.Identifier(role)
            )
        )
    finally:
        conn.execute(sql.SQL("SET ROLE {}").format(sql.Identifier(role)))


@contextmanager
def second_connection(conn: Conn) -> Iterator[Conn]:
    """Nova konekcija sa istom ulogom i search_path kao `conn` (za testove konkurentnosti)."""
    role = _one(conn, "SELECT current_user")
    path = _one(conn, "SHOW search_path")
    with connect(database_url()) as other:
        enter(other, role, path)
        yield other


@pytest.fixture
def conn(test_role: str) -> Iterator[Conn]:
    """Konekcija pod `test_role`, sa search_path samo privremena šema i šema `vector`-a.

    Tabele se prave u privremenoj šemi koju uloga poseduje; svaki upis van nje (u `public`,
    šemu ekstenzije ili bilo koju drugu) Postgres odbija greškom o pravima.
    """
    schema = f"test_{uuid.uuid4().hex}"
    with connect(database_url()) as connection:
        connection.execute("CREATE EXTENSION IF NOT EXISTS vector")
        extension = _one(
            connection,
            "SELECT n.nspname FROM pg_extension e"
            " JOIN pg_namespace n ON n.oid = e.extnamespace WHERE e.extname = 'vector'",
        )
        connection.execute(
            sql.SQL("CREATE SCHEMA {} AUTHORIZATION {}").format(
                sql.Identifier(schema), sql.Identifier(test_role)
            )
        )
        try:
            # Bez USAGE se tip `vector` i operatori ne vide. Dodeljuje se samo kad ga uloga
            # nema (u `public` ga obično ima preko PUBLIC); DROP OWNED ga na kraju opoziva.
            usage = connection.execute(
                "SELECT has_schema_privilege(%s, %s, 'USAGE')", (test_role, extension)
            ).fetchone()
            if not (usage and usage[0]):
                connection.execute(
                    sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(
                        sql.Identifier(extension), sql.Identifier(test_role)
                    )
                )
            path = sql.SQL(", ").join([sql.Identifier(schema), sql.Identifier(extension)])
            enter(connection, test_role, path.as_string(connection))
            migrate(connection)
            yield connection
        finally:
            connection.execute("RESET ROLE")
            connection.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


def _one(connection: Conn, query: str) -> str:
    row = connection.execute(query).fetchone()
    assert row is not None
    return str(row[0])
