import functools
import json
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from conftest import fixture_bytes, offline_client

from aitracker import run as run_module
from aitracker.budget import Budget
from aitracker.config import (
    ConfigError,
    SourceConfig,
    SourcesFile,
    load_llm,
    load_ranking,
    load_sources,
)
from aitracker.db import Conn
from aitracker.embed import load_e5
from aitracker.export import EXPORT_DIR
from aitracker.llm.client import LLMClient
from aitracker.run import Ctx, build_model_source, build_source, run
from aitracker.sources.base import SourceError

NOW = datetime(2026, 11, 10, 12, 0, tzinfo=UTC)
EMPTY_FEED = b'<rss version="2.0"><channel><title>x</title></channel></rss>'
HN_BODY = (b'{"hits": [{"title": "t", "points": 300, "created_at_i": 1794300000, "url": '
           b'"https://www.openai.com/index/closing-ai-guidance-gap-education/?ref=hn"}]}')

CONFIG = SourcesFile(sources=[
    SourceConfig(name="openai-blog", kind="rss", role="both", weight=1.5,
                 url="https://openai.example/rss.xml"),
    SourceConfig(name="techcrunch", kind="rss", role="news", url="https://tc.example/feed"),
    SourceConfig(name="iskljucen", kind="rss", role="news", enabled=False,
                 url="https://off.example/feed"),
    SourceConfig(name="hackernews", kind="api", role="signal", url="https://hn.example/search"),
])


def _ctx(overrides: dict[str, httpx.Response] | None = None) -> Ctx:
    responses = {
        "openai.example": httpx.Response(200, content=fixture_bytes("openai.xml")),
        "tc.example": httpx.Response(200, content=fixture_bytes("techcrunch.xml")),
        "hn.example": httpx.Response(200, content=HN_BODY),
        **(overrides or {}),
    }

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        return responses[request.url.host]

    return Ctx(now=NOW, config=CONFIG, client=offline_client(handler), llm=_no_calls_llm)


def _no_calls_llm(conn: Conn, budget: Budget) -> LLMClient:
    """LLM klijent koji pada na svaki poziv; ovi testovi nemaju modele za dopunu."""
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("neočekivan LLM poziv")
    return LLMClient(conn, budget, "m", "k", transport=httpx.MockTransport(handler))


def _last_run(conn: Conn) -> tuple[Any, ...]:
    row = conn.execute(
        "SELECT status, new_docs, errors, finished_at IS NOT NULL FROM runs ORDER BY id DESC"
    ).fetchone()
    assert row is not None
    return row


def test_sources_yaml_je_ispravan_i_ima_omogucene_izvore() -> None:
    config = load_sources()

    assert {s.name for s in config.sources if s.enabled} >= {"openai-blog", "hackernews"}
    assert not any(s.enabled for s in config.sources if s.name in {"anthropic-blog",
                                                                   "meta-ai-blog"})


@pytest.mark.db
def test_run_svi_izvori_rade_status_ok_i_dokumenti_upisani(conn: Conn) -> None:
    status = run(conn, _ctx())

    assert status == "ok"
    assert _last_run(conn) == ("ok", 6, [], True)


@pytest.mark.db
def test_run_hn_poeni_se_upisuju_u_dokument_sa_istim_urlom(conn: Conn) -> None:
    run(conn, _ctx())

    rows = conn.execute("SELECT url_canonical FROM documents WHERE hn_points = 300").fetchall()
    assert rows == [("https://openai.com/index/closing-ai-guidance-gap-education",)]


@pytest.mark.db
def test_run_ponovno_pokretanje_ne_pravi_duplikate(conn: Conn) -> None:
    run(conn, _ctx())

    run(conn, _ctx())

    assert _last_run(conn)[:2] == ("ok", 0)
    assert conn.execute("SELECT count(*) FROM documents").fetchone() == (6,)
    assert conn.execute("SELECT count(*) FROM sources").fetchone() == (4,)


@pytest.mark.db
@pytest.mark.parametrize(
    "broken",
    [
        pytest.param(httpx.Response(500), id="izvor-ne-odgovara"),
        pytest.param(httpx.Response(200, content=b"<html>greska"), id="neispravan-odgovor"),
    ],
)
def test_run_jedan_izvor_otkaze_ostali_obradjeni_status_partial(
    conn: Conn, broken: httpx.Response
) -> None:
    status = run(conn, _ctx({"openai.example": broken}))

    run_status, new_docs, errors, _ = _last_run(conn)
    assert status == run_status == "partial"
    assert new_docs == 3
    assert [(e["source"], e["kind"]) for e in errors] == [("openai-blog", "error")]


@pytest.mark.db
def test_run_iskljucen_izvor_se_ne_poziva(conn: Conn) -> None:
    # handler nema odgovor za off.example: poziv bi bacio KeyError
    assert run(conn, _ctx()) == "ok"


def _insert_empty_run(conn: Conn, days_ago: int, source: str = "techcrunch") -> None:
    conn.execute(
        "INSERT INTO runs (started_at, status, errors) VALUES (%s, 'ok', %s::jsonb)",
        (NOW - timedelta(days=days_ago),
         f'[{{"source": "{source}", "kind": "empty", "message": "m"}}]'),
    )


@pytest.mark.db
@pytest.mark.parametrize(
    ("previous_empty_days", "expected"),
    [
        pytest.param([], "ok", id="bva-prvi-prazan-dan"),
        pytest.param([1], "ok", id="bva-drugi-prazan-dan"),
        pytest.param([1, 2], "partial", id="bva-treci-prazan-dan"),
        pytest.param([2, 3], "ok", id="pogadjanje-juce-nije-bio-prazan"),
    ],
)
def test_run_prazan_izvor_tek_treci_dan_zaredom_daje_partial(
    conn: Conn, previous_empty_days: list[int], expected: str
) -> None:
    for days_ago in previous_empty_days:
        _insert_empty_run(conn, days_ago)

    status = run(conn, _ctx({"tc.example": httpx.Response(200, content=EMPTY_FEED)}))

    assert status == expected
    errors = _last_run(conn)[2]
    assert [(e["source"], e["kind"]) for e in errors] == [("techcrunch", "empty")]


@pytest.mark.db
def test_run_poruka_o_trodnevnoj_praznini_imenuje_izvor(conn: Conn) -> None:
    _insert_empty_run(conn, 1)
    _insert_empty_run(conn, 2)

    run(conn, _ctx({"tc.example": httpx.Response(200, content=EMPTY_FEED)}))

    message = _last_run(conn)[2][0]["message"]
    assert "techcrunch" in message and "3 dana zaredom" in message


@pytest.mark.db
def test_run_tudji_prazni_dani_se_ne_racunaju(conn: Conn) -> None:
    _insert_empty_run(conn, 1, source="drugi-izvor")
    _insert_empty_run(conn, 2, source="drugi-izvor")

    status = run(conn, _ctx({"tc.example": httpx.Response(200, content=EMPTY_FEED)}))

    assert status == "ok"


@pytest.mark.db
def test_run_tracker_izvori_upisuju_modele_i_broje_se_u_runs(conn: Conn) -> None:
    config = SourcesFile(sources=[
        SourceConfig(name="openrouter", kind="api", role="tracker",
                     url="https://or.example/models"),
        SourceConfig(name="huggingface", kind="api", role="tracker",
                     url="https://hf.example/api/models"),
    ])
    bodies = {"or.example": fixture_bytes("openrouter.json"),
              "hf.example": fixture_bytes("huggingface.json")}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(200, content=bodies[request.url.host])

    status = run(conn, Ctx(now=NOW, config=config, client=offline_client(handler)))

    # OpenRouter: 9 stavki, od toga claude-sonnet-5.5 liči na claude-sonnet-5 → pregled.
    # Hugging Face: 5 novih modela.
    assert status == "ok"
    assert conn.execute("SELECT new_models FROM runs ORDER BY id DESC").fetchone() == (13,)
    assert conn.execute("SELECT raw_name FROM review_queue").fetchall() == [
        ("anthropic/claude-sonnet-5.5",)]


@pytest.mark.db
def test_run_neocekivan_izuzetak_oznacava_run_kao_failed(conn: Conn) -> None:
    ctx = _ctx()
    del ctx.config  # izaziva AttributeError usred ingest-a

    with pytest.raises(AttributeError):
        run(conn, ctx)

    assert _last_run(conn)[0] == "failed"


@pytest.mark.db
def test_run_bez_llm_podesavanja_belezi_obavestenje_a_status_ostaje_ok(conn: Conn) -> None:
    ctx = _ctx()
    ctx.llm = None

    assert run(conn, ctx) == "ok"
    assert [(e["source"], e["kind"]) for e in _last_run(conn)[2]] == [("llm", "disabled")]


@pytest.mark.parametrize(("overrides", "expected"), [
    ({}, "ok"),
    ({"openai.example": httpx.Response(500)}, "partial"),
])
@pytest.mark.db
def test_run_izvoz_nosi_status_ovog_pokretanja(
    conn: Conn, tmp_path: Path, overrides: dict[str, httpx.Response], expected: str
) -> None:
    ctx = _ctx(overrides)
    ctx.export_dir = tmp_path

    before = datetime.now(UTC)
    assert run(conn, ctx) == expected
    meta = json.loads((tmp_path / "meta.json").read_text())
    # Vreme izvoza, ne `ctx.now` (početak pokretanja).
    assert datetime.fromisoformat(meta.pop("generated_at")) >= before.replace(microsecond=0)
    assert meta == {"model_count": 0, "last_run_status": _last_run(conn)[0]}


@pytest.mark.db
def test_run_neuspeo_izvoz_daje_partial_i_belezi_gresku(conn: Conn, tmp_path: Path) -> None:
    ctx = _ctx()
    ctx.export_dir = tmp_path / "fajl"
    ctx.export_dir.write_text("nije direktorijum")

    assert run(conn, ctx) == "partial"
    status, _, errors, finished = _last_run(conn)
    assert (status, finished) == ("partial", True)
    assert [(e["source"], e["kind"]) for e in errors] == [("export", "error")]


# --- izbor klijenta izvora (EP: poznata vrsta / poznato ime / nepoznato ime) ----------------


def test_build_source_api_izvor_bez_klijenta_baca_source_error() -> None:
    cfg = SourceConfig(name="nepoznat-api", kind="api", role="news", url="https://x.example")

    with pytest.raises(SourceError, match="nema klijenta za izvor nepoznat-api"):
        build_source(cfg, offline_client(lambda r: httpx.Response(404)))


def test_build_model_source_nepoznat_tracker_izvor_baca_source_error() -> None:
    cfg = SourceConfig(name="nepoznat", kind="api", role="tracker", url="https://x.example")

    with pytest.raises(SourceError, match="nema klijenta za izvor nepoznat"):
        build_model_source(cfg, offline_client(lambda r: httpx.Response(404)))


# --- main(): sklapanje Ctx iz okruženja i repo konfiguracije --------------------------------


@pytest.fixture
def captured(monkeypatch: pytest.MonkeyPatch) -> list[Ctx]:
    """main() bez baze i mreže: `run` beleži Ctx umesto da pokrene pipeline."""
    ctxs: list[Ctx] = []
    monkeypatch.setattr(run_module, "setup_logging", lambda: None)
    monkeypatch.setattr(run_module, "connect", lambda _url: nullcontext(None))

    def fake_run(_conn: object, ctx: Ctx) -> str:
        ctxs.append(ctx)
        return "ok"

    monkeypatch.setattr(run_module, "run", fake_run)
    monkeypatch.setenv("DATABASE_URL", "postgresql://test")
    for name in ("LLM_PROVIDER", "LLM_MODEL", "OPENROUTER_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    return ctxs


def test_main_sa_llm_podesavanjima_pravi_klijent_za_model_iz_okruzenja(
    captured: list[Ctx], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LLM_MODEL", "openai/gpt-6-luna")
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test")

    exit_code = run_module.main()

    [ctx] = captured
    assert exit_code == 0
    assert isinstance(ctx.llm, functools.partial)
    assert ctx.llm.keywords == {"model": "openai/gpt-6-luna", "api_key": "sk-or-test"}
    assert ctx.embedder is load_e5
    assert (ctx.config, ctx.ranking, ctx.models) == (load_sources(), load_ranking(), load_llm())
    assert ctx.export_dir == EXPORT_DIR


def test_main_bez_llm_podesavanja_upozorava_i_pokrece_bez_llm(
    captured: list[Ctx], caplog: pytest.LogCaptureFixture
) -> None:
    exit_code = run_module.main()

    [ctx] = captured
    assert exit_code == 0
    assert ctx.llm is None
    assert "LLM nije podešen" in caplog.messages


def test_main_bez_database_url_pada_pre_pokretanja(
    captured: list[Ctx], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("DATABASE_URL")

    with pytest.raises(ConfigError, match="DATABASE_URL"):
        run_module.main()

    assert captured == []
