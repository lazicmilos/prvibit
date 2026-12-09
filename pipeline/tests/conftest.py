"""Zajedničke fixture: fixture fajlovi, HTTP klijent bez mreže i baza u privremenoj šemi."""

import os
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path

import httpx
import pytest

from aitracker.db import Conn, connect, migrate
from aitracker.sources.base import PoliteClient

FIXTURES = Path(__file__).parent / "fixtures"
Handler = Callable[[httpx.Request], httpx.Response]
Snapshot = list[tuple[str, int]]


def fixture_bytes(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def offline_client(handler: Handler, sleeps: list[float] | None = None) -> PoliteClient:
    """Klijent čiji zahtevi idu u `handler`; pauze se beleže umesto da se čekaju."""
    record = sleeps if sleeps is not None else []
    return PoliteClient(transport=httpx.MockTransport(handler), sleep=record.append)


def vector_schema(connection: Conn) -> str:
    """Šema u kojoj živi ekstenzija `vector`; pravi je (u podrazumevanoj šemi) ako je nema.

    Ekstenzija postoji jednom po bazi, pa je ne selimo: u zajedničkoj bazi to bi bila
    izmena produkcione šeme (SPEC 0.4).
    """
    connection.execute("CREATE EXTENSION IF NOT EXISTS vector")
    row = connection.execute(
        "SELECT extnamespace::regnamespace::text FROM pg_extension WHERE extname = 'vector'"
    ).fetchone()
    assert row is not None
    return str(row[0])


def write_snapshot(connection: Conn, schema: str) -> Snapshot:
    """Relacije šeme i zbir upisanih/izmenjenih/obrisanih redova po tabeli.

    Brojači su iz `pg_stat_user_tables` i važe za celu bazu, pa upis drugog procesa u istu
    šemu (npr. pravo pokretanje pipeline-a usred testova) takođe menja snimak.
    """
    connection.execute("SELECT pg_stat_force_next_flush()")  # sopstveni brojači odmah
    rows = connection.execute(
        "SELECT c.relname, coalesce(s.n_tup_ins + s.n_tup_upd + s.n_tup_del, 0)"
        " FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace"
        " LEFT JOIN pg_stat_user_tables s ON s.relid = c.oid"
        " WHERE n.nspname = %s ORDER BY c.relname",
        (schema,),
    ).fetchall()
    return [(name, int(count)) for name, count in rows]


@pytest.fixture
def conn() -> Iterator[Conn]:
    """Konekcija čiji je search_path samo privremena šema i šema ekstenzije `vector`.

    Sve tabele se prave u privremenoj šemi, pa nijedan nekvalifikovan upit ne može da
    padne u tabelu iz `public`. `public` je na putu samo ako je `vector` tamo (tip i
    operatori se drugačije ne vide); posle testa se proverava da u njoj ništa nije upisano.
    """
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL nije postavljen")
    schema = f"test_{uuid.uuid4().hex}"
    with connect(url) as connection:
        before = write_snapshot(connection, "public")
        extension = vector_schema(connection)
        connection.execute(f"CREATE SCHEMA {schema}")  # noqa: S608 — ime je generisano ovde
        connection.execute(f'SET search_path TO {schema}, "{extension}"')  # noqa: S608
        try:
            migrate(connection)
            yield connection
        finally:
            connection.execute(f"DROP SCHEMA {schema} CASCADE")  # noqa: S608
            after = write_snapshot(connection, "public")
        if after != before:
            changed = sorted(set(after) ^ set(before))
            pytest.fail(f"test je pisao u šemu public (relacija, broj upisa): {changed}")
