import json
import os
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from test_cluster import vec

from aitracker.cluster import literal
from aitracker.db import Conn
from aitracker.export import (
    EXPORT_DIR,
    ExportError,
    ModelListItem,
    build,
    export,
    write_tree,
)

NOW = datetime(2026, 12, 1, 5, 0, tzinfo=UTC)
DAY1, DAY2 = date(2026, 11, 30), date(2026, 12, 1)
# Polja iz primera stavke `models.json` u SPEC 12.1.
SPEC_LIST_FIELDS = {"slug", "name", "org", "released_at", "params_b", "context_window",
                    "price_in", "price_out", "license", "open_weights", "verified"}
SECRET_TEXT = "PUN TEKST ČLANKA KOJI NE SME NAPOLJE"


def _json(files: dict[str, bytes], name: str) -> Any:
    return json.loads(files[name])


def _source(conn: Conn, name: str) -> int:
    row = conn.execute("INSERT INTO sources (name, kind, role, url) VALUES (%s, 'rss', 'news', "
                       "'https://s.example') RETURNING id", (name,)).fetchone()
    assert row is not None
    return int(row[0])


def _model(conn: Conn, slug: str, **fields: Any) -> int:
    values = {"name": slug.upper(), "source_url": f"https://openrouter.ai/x/{slug}", **fields}
    columns = ", ".join(["slug", *values])
    placeholders = ", ".join(["%s"] * (len(values) + 1))
    row = conn.execute(f"INSERT INTO models ({columns}) VALUES ({placeholders}) RETURNING id",  # noqa: S608
                       (slug, *values.values())).fetchone()
    assert row is not None
    return int(row[0])


def _event(conn: Conn, title: str | None, feed_date: date | None, score: float = 1.0,
           category: str | None = "ai") -> int:
    row = conn.execute(
        "INSERT INTO events (title_sr, summary_sr, category, score, centroid, first_seen, "
        "feed_date) VALUES (%s, %s, %s, %s, %s::vector, %s, %s) RETURNING id",
        (title, f"Sažetak: {title}" if title else None, category, score, literal(vec(1)),
         NOW - timedelta(hours=3), feed_date)).fetchone()
    assert row is not None
    return int(row[0])


def _doc(conn: Conn, event: int, source: int, n: int, published: datetime | None) -> None:
    row = conn.execute(
        "INSERT INTO documents (source_id, url_canonical, title, content_hash, published_at, "
        "content) VALUES (%s, %s, %s, %s, %s, %s) RETURNING id",
        (source, f"https://news.example/{n}", f"Original title {n}", f"{n:064d}", published,
         SECRET_TEXT)).fetchone()
    assert row is not None
    conn.execute("INSERT INTO event_documents VALUES (%s, %s)", (event, row[0]))


@pytest.fixture
def data(conn: Conn) -> dict[str, int]:
    """Dva modela, dva dana feeda, neobjavljen i uskraćen događaj, istorija cena."""
    verge, ars = _source(conn, "the-verge"), _source(conn, "ars-technica")
    luna = _model(conn, "gpt-6-luna", org="OpenAI", released_at=date(2026, 11, 1),
                  context_window=400000, price_in=1.25, price_out=10, license="proprietary",
                  open_weights=False, verified=True, summary_sr="Model OpenAI-ja.",
                  field_sources='{"price_in": "openrouter", "params_b": "llm:https://o.example"}',
                  params_b=None)
    qwen = _model(conn, "qwen3-coder-480b-a35b", org="Qwen", params_b=480, open_weights=True)
    conn.execute(
        "INSERT INTO model_price_history (model_id, price_in, price_out, observed_at) VALUES "
        "(%s, 1.5, 12, %s), (%s, 1.25, 10, %s)",
        (luna, NOW - timedelta(days=5), luna, NOW - timedelta(days=1)))
    low = _event(conn, "Manji događaj", DAY2, score=0.5)
    top = _event(conn, "Glavni događaj", DAY2, score=3.0, category="hardware")
    old = _event(conn, "Jučerašnji događaj", DAY1)
    unpublished = _event(conn, "Neobjavljen", None)
    withheld = _event(conn, None, None, category=None)
    _doc(conn, top, ars, 1, NOW - timedelta(hours=2))
    _doc(conn, top, verge, 2, NOW - timedelta(hours=4))
    _doc(conn, top, verge, 3, None)
    _doc(conn, low, verge, 4, NOW - timedelta(hours=1))
    _doc(conn, old, ars, 5, NOW - timedelta(days=1))
    _doc(conn, unpublished, ars, 6, NOW)
    _doc(conn, withheld, ars, 7, NOW)
    for model, event in ((luna, top), (qwen, top), (luna, old), (luna, unpublished)):
        conn.execute("INSERT INTO model_events VALUES (%s, %s)", (model, event))
    return {"luna": luna, "qwen": qwen, "top": top, "low": low, "old": old,
            "unpublished": unpublished}


@pytest.mark.db
def test_build_pravi_tacno_fajlove_iz_specifikacije(conn: Conn, data: dict[str, int]) -> None:
    files = build(conn, NOW, "ok")

    assert set(files) == {
        "meta.json", "models.json", "feed/index.json",
        "models/gpt-6-luna.json", "models/qwen3-coder-480b-a35b.json",
        "feed/2026-11-30.json", "feed/2026-12-01.json",
    }


@pytest.mark.db
def test_models_json_ima_polja_iz_primera_i_redosled_po_slugu(
    conn: Conn, data: dict[str, int]
) -> None:
    items = _json(build(conn, NOW, "ok"), "models.json")

    assert [item["slug"] for item in items] == ["gpt-6-luna", "qwen3-coder-480b-a35b"]
    assert all(set(item) == SPEC_LIST_FIELDS for item in items)
    assert items[0] == {
        "slug": "gpt-6-luna", "name": "GPT-6-LUNA", "org": "OpenAI",
        "released_at": "2026-11-01", "params_b": None, "context_window": 400000,
        "price_in": 1.25, "price_out": 10.0, "license": "proprietary", "open_weights": False,
        "verified": True,
    }
    assert items[1]["params_b"] == 480.0  # NUMERIC iz baze je broj, ne string


@pytest.mark.db
def test_stranica_modela_ima_istoriju_cena_i_samo_objavljene_dogadjaje(
    conn: Conn, data: dict[str, int]
) -> None:
    model = _json(build(conn, NOW, "ok"), "models/gpt-6-luna.json")

    assert set(model) == SPEC_LIST_FIELDS | {"summary_sr", "source_url", "field_sources",
                                             "price_history", "events"}
    assert model["field_sources"] == {"price_in": "openrouter",
                                      "params_b": "llm:https://o.example"}
    assert model["price_history"] == [
        {"observed_at": "2026-11-26T05:00:00Z", "price_in": 1.5, "price_out": 12.0},
        {"observed_at": "2026-11-30T05:00:00Z", "price_in": 1.25, "price_out": 10.0},
    ]
    # Najnoviji prvi; neobjavljen događaj nema stranicu i nije prošao objavu.
    assert model["events"] == [
        {"id": data["top"], "date": "2026-12-01", "title": "Glavni događaj"},
        {"id": data["old"], "date": "2026-11-30", "title": "Jučerašnji događaj"},
    ]


@pytest.mark.db
def test_feed_dana_po_skoru_sa_izvorima_i_modelima(conn: Conn, data: dict[str, int]) -> None:
    feed = _json(build(conn, NOW, "ok"), "feed/2026-12-01.json")

    assert [event["id"] for event in feed] == [data["top"], data["low"]]
    top = feed[0]
    assert (top["title"], top["summary"], top["category"]) == (
        "Glavni događaj", "Sažetak: Glavni događaj", "hardware")
    # Izvori po vremenu objave, dokument bez datuma poslednji.
    assert top["sources"] == [
        {"source": "the-verge", "url": "https://news.example/2", "title": "Original title 2",
         "published_at": "2026-12-01T01:00:00Z"},
        {"source": "ars-technica", "url": "https://news.example/1", "title": "Original title 1",
         "published_at": "2026-12-01T03:00:00Z"},
        {"source": "the-verge", "url": "https://news.example/3", "title": "Original title 3",
         "published_at": None},
    ]
    assert top["models"] == [{"slug": "gpt-6-luna", "name": "GPT-6-LUNA"},
                             {"slug": "qwen3-coder-480b-a35b", "name": "QWEN3-CODER-480B-A35B"}]


@pytest.mark.db
def test_index_najnoviji_prvi_i_meta(conn: Conn, data: dict[str, int]) -> None:
    files = build(conn, NOW, "partial")

    assert _json(files, "feed/index.json") == ["2026-12-01", "2026-11-30"]
    assert _json(files, "meta.json") == {"generated_at": "2026-12-01T05:00:00Z",
                                         "model_count": 2, "last_run_status": "partial"}


@pytest.mark.db
def test_izvoz_nikad_ne_sadrzi_tekst_dokumenta_ni_neobjavljene_dogadjaje(
    conn: Conn, data: dict[str, int]
) -> None:
    everything = b"".join(build(conn, NOW, "ok").values()).decode()

    assert SECRET_TEXT not in everything  # NFR-L-001
    assert "Neobjavljen" not in everything
    assert "news.example/6" not in everything and "news.example/7" not in everything


@pytest.mark.db
def test_izvoz_je_deterministicki_i_ne_zavisi_od_zone_sesije(
    conn: Conn, data: dict[str, int]
) -> None:
    first = build(conn, NOW, "ok")
    conn.execute("SET TIME ZONE 'Europe/Belgrade'")

    assert build(conn, NOW, "ok") == first


@pytest.mark.db
def test_format_fajla_sortirani_kljucevi_utf8_i_nov_red_na_kraju(
    conn: Conn, data: dict[str, int]
) -> None:
    raw = build(conn, NOW, "ok")["feed/2026-11-30.json"]

    assert raw.endswith(b"}\n]\n")
    assert "Jučerašnji".encode() in raw  # bez \u escape-a: čitljiv diff
    first = json.loads(raw)[0]
    assert list(first) == sorted(first)
    assert raw.decode().splitlines()[2] == '    "category": "ai",'  # uvlačenje 2


@pytest.mark.db
def test_bez_podataka_izvoz_je_prazan_ali_ispravan(conn: Conn) -> None:
    files = build(conn, NOW, "ok")

    assert set(files) == {"meta.json", "models.json", "feed/index.json"}
    assert _json(files, "models.json") == [] and _json(files, "feed/index.json") == []


@pytest.mark.db
@pytest.mark.parametrize("slug", ["Veliko", "a/b", "a:free", "-crtica", "..", ""])
def test_slug_koji_nije_bezbedan_za_fajl_i_url_se_izostavlja_i_prijavljuje(
    conn: Conn, slug: str, tmp_path: Path
) -> None:
    bad = _model(conn, slug)
    good = _model(conn, "dobar")
    event = _event(conn, "Događaj", DAY2)
    for model in (bad, good):
        conn.execute("INSERT INTO model_events VALUES (%s, %s)", (model, event))

    assert export(conn, tmp_path, NOW, "ok")[2] == [slug]
    assert sorted(p.name for p in (tmp_path / "models").iterdir()) == ["dobar.json"]
    assert [m["slug"] for m in json.loads((tmp_path / "models.json").read_bytes())] == ["dobar"]
    feed = json.loads((tmp_path / "feed/2026-12-01.json").read_bytes())
    assert feed[0]["models"] == [{"slug": "dobar", "name": "DOBAR"}]


@pytest.mark.db
def test_nan_iz_numeric_obara_izvoz_umesto_neispravnog_json(conn: Conn) -> None:
    _model(conn, "nan-model", price_in="NaN")

    with pytest.raises(ExportError, match="nije JSON"):
        build(conn, NOW, "ok")


@pytest.mark.db
def test_objavljen_dogadjaj_bez_naslova_obara_izvoz_umesto_praznog_naslova(conn: Conn) -> None:
    # Invarijanta iz summarize._mark: objavljen događaj zadržava sažetak. Ako se prekrši,
    # izvoz staje, a sajt ostaje na poslednjem ispravnom izvozu.
    _event(conn, None, DAY2)

    with pytest.raises(ExportError, match="neispravan zapis"):
        build(conn, NOW, "ok")


@pytest.mark.db
def test_greska_baze_je_export_error(conn: Conn) -> None:
    # Preimenovana kolona, ne obrisana tabela: upit bi se kroz search_path razrešio na public.
    conn.execute("ALTER TABLE model_price_history RENAME COLUMN price_in TO cena")

    with pytest.raises(ExportError, match="čitanje baze: UndefinedColumn"):
        build(conn, NOW, "ok")


def test_lista_modela_je_podskup_punog_zapisa() -> None:
    assert set(ModelListItem.model_fields) == SPEC_LIST_FIELDS


def test_izvoz_ide_u_web_public_data() -> None:
    assert EXPORT_DIR.parts[-3:] == ("web", "public", "data")
    assert (EXPORT_DIR.parents[2] / "SPEC.md").is_file()


# --- write_tree: upis bez nepotrebnih izmena ---------------------------------------------------


def test_write_tree_ne_dira_neizmenjen_fajl_i_brise_zastarele(tmp_path: Path) -> None:
    write_tree(tmp_path, {"meta.json": b"1", "models/a.json": b"a", "models/b.json": b"b",
                          "feed/2026-11-30.json": b"f"})
    os.utime(tmp_path / "models/a.json", (0, 0))
    (tmp_path / "README.md").write_text("ručno")  # nije fajl izvoza
    (tmp_path / "models/beleska.txt").write_text("x")

    assert write_tree(tmp_path, {"meta.json": b"2", "models/a.json": b"a"}) == (1, 2)
    assert (tmp_path / "models/a.json").stat().st_mtime == 0
    assert (tmp_path / "meta.json").read_bytes() == b"2"
    assert not (tmp_path / "models/b.json").exists()
    assert not (tmp_path / "feed/2026-11-30.json").exists()
    assert (tmp_path / "README.md").exists() and (tmp_path / "models/beleska.txt").exists()
    assert sorted(p.name for p in tmp_path.rglob(".*")) == []  # bez privremenih fajlova


def test_write_tree_brise_privremene_fajlove_prekinutog_upisa(tmp_path: Path) -> None:
    (tmp_path / "models").mkdir()
    (tmp_path / "models/.x.json.tmp").write_bytes(b"pola")
    (tmp_path / ".models.json.tmp").write_bytes(b"pola")

    assert write_tree(tmp_path, {"meta.json": b"1"}) == (1, 2)
    assert sorted(p.name for p in tmp_path.rglob(".*")) == []


def test_write_tree_prekinut_upis_ne_menja_meta(tmp_path: Path) -> None:
    (tmp_path / "meta.json").write_bytes(b"star")
    (tmp_path / "models" / "x.json").mkdir(parents=True)  # direktorijum umesto fajla: OSError

    with pytest.raises(ExportError, match="upis u"):
        write_tree(tmp_path, {"meta.json": b"nov", "models/x.json": b"x"})
    assert (tmp_path / "meta.json").read_bytes() == b"star"
