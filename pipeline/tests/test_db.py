import psycopg
import pytest
from conftest import database_url, own_schema, writable_outside
from test_identity import SLUG_CASES

from aitracker.config import PIPELINE_ROOT
from aitracker.db import Conn, connect, migrate
from aitracker.identity import normalize, slugify

ALL_MIGRATIONS = [path.stem for path in sorted((PIPELINE_ROOT / "migrations").glob("*.sql"))]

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
    assert [row[0] for row in rows] == ALL_MIGRATIONS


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


def _rerun_004(conn: Conn, slugs: list[str]) -> dict[str, str]:
    """Upisuje modele sa datim starim slugovima, ponovo primenjuje 004; vraća stari → novi."""
    conn.execute("DELETE FROM schema_migrations WHERE version = '004_safe_slugs'")
    ids = {slug: conn.execute(
        "INSERT INTO models (slug, name, source_url) VALUES (%s, %s, 'u') RETURNING id",
        (slug, slug)).fetchone()[0] for slug in slugs}  # type: ignore[index]
    assert migrate(conn) == ["004_safe_slugs"]
    new: dict[int, str] = dict(conn.execute("SELECT id, slug FROM models").fetchall())
    return {slug: new[model_id] for slug, model_id in ids.items()}


@pytest.mark.db
def test_migracija_004_prevodi_slug_istim_pravilima_kao_slugify(conn: Conn) -> None:
    names = [str(case.values[0]) for case in SLUG_CASES]
    # Stari slug je bio `normalize(ime)`; bez sudara, SQL i Python moraju da se slože.
    old = {normalize(name): name for name in names if slugify(name) != "model"}

    fixed = _rerun_004(conn, list(old))

    assert fixed == {slug: slugify(name) for slug, name in old.items()}


@pytest.mark.db
def test_migracija_004_ne_dira_ispravan_slug_i_razresava_sudare(conn: Conn) -> None:
    fixed = _rerun_004(conn, ["model-free", "model:free", "model+free", "模型", "Ђ"])
    ids: dict[str, int] = dict(conn.execute("SELECT slug, id FROM models").fetchall())

    assert fixed["model-free"] == "model-free"  # postojeća adresa ostaje
    assert fixed["model:free"] == f"model-free-{ids[fixed['model:free']]}"
    assert fixed["model+free"] == f"model-free-{ids[fixed['model+free']]}"
    assert fixed["模型"] == "model"
    assert fixed["Ђ"] == f"model-{ids[fixed['Ђ']]}"


@pytest.mark.db
def test_migrate_ne_vidi_schema_migrations_iz_seme_dalje_u_search_path(conn: Conn) -> None:
    # Šema fixture-a je migrirana; nova šema ispred nje u search_path mora dobiti svoje tabele.
    # Pre ispravke je to_regclass nalazio tuđu schema_migrations, pa su upisi išli u tu šemu.
    outer = _current(conn)
    path = conn.execute("SHOW search_path").fetchone()
    assert path is not None
    inner = f"{outer}_unutra"
    own_schema(conn, inner)
    try:
        conn.execute(f"SET search_path TO {inner}, {path[0]}")  # noqa: S608
        assert migrate(conn) == ALL_MIGRATIONS
        rows = conn.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname = %s", (inner,)
        ).fetchall()
        assert {row[0] for row in rows} == TABLES
    finally:
        conn.execute(f"SET search_path TO {path[0]}")  # noqa: S608
        conn.execute(f"DROP SCHEMA {inner} CASCADE")  # noqa: S608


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
def test_conn_ne_moze_da_pise_u_public(conn: Conn) -> None:
    # Ništa se ne upisuje: Postgres odbija upit pre izvršenja.
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute("CREATE TABLE public.aitracker_guard_probe (x int)")


@pytest.mark.db
def test_conn_ne_moze_da_pise_u_tudju_tabelu(conn: Conn) -> None:
    # Tabela van test šeme koju ne poseduje uloga testa, kao produkciona tabela u `public`.
    schema = f"{_current(conn)}_tudja"
    with connect(database_url()) as admin:
        admin.execute(f"CREATE SCHEMA {schema}")  # noqa: S608 — ime izvedeno iz generisanog
        try:
            admin.execute(f"CREATE TABLE {schema}.events (x int)")  # noqa: S608
            admin.execute(f"GRANT USAGE ON SCHEMA {schema} TO {_role(conn)}")  # noqa: S608
            for statement in ("INSERT INTO {}.events VALUES (1)", "TRUNCATE {}.events",
                              "ALTER TABLE {}.events ADD COLUMN y int"):
                with pytest.raises(psycopg.errors.InsufficientPrivilege):
                    conn.execute(statement.format(schema))
        finally:
            admin.execute(f"DROP SCHEMA {schema} CASCADE")  # noqa: S608


@pytest.mark.db
def test_writable_outside_prijavljuje_pravo_dato_public_u(conn: Conn) -> None:
    # Ovo `test_role` proverava pre testova: pravo dato svima zaobilazi zaštitu.
    schema = f"{_current(conn)}_otvorena"
    with connect(database_url()) as admin:
        admin.execute(f"CREATE SCHEMA {schema}")  # noqa: S608
        try:
            admin.execute(f"CREATE TABLE {schema}.t (x int)")  # noqa: S608
            assert writable_outside(admin, _role(conn)) == []
            admin.execute(f"GRANT INSERT ON {schema}.t TO PUBLIC")  # noqa: S608
            admin.execute(f"GRANT CREATE ON SCHEMA {schema} TO PUBLIC")  # noqa: S608
            assert writable_outside(admin, _role(conn)) == [f"{schema}.t", f"šema {schema}"]
        finally:
            admin.execute(f"DROP SCHEMA {schema} CASCADE")  # noqa: S608


def _role(conn: Conn) -> str:
    row = conn.execute("SELECT current_user").fetchone()
    assert row is not None
    return str(row[0])


def _current(conn: Conn) -> str:
    row = conn.execute("SELECT current_schema()").fetchone()
    assert row is not None
    return str(row[0])
