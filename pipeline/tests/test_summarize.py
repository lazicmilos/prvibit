import json
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import psycopg
import pytest
from test_cluster import PARAMS, _doc, vec
from test_enrich import _llm, _reply
from test_link import _model

from aitracker import run as run_module
from aitracker import summarize
from aitracker.cluster import cluster_documents
from aitracker.config import RankingFile, SourcesFile
from aitracker.db import Conn
from aitracker.run import Ctx, run
from aitracker.summarize import event_text, named_in, pending, plain_text, summarize_events

T0 = datetime(2026, 11, 20, 8, tzinfo=UTC)
NOW = T0 + timedelta(hours=6)
SUMMARY = {
    "title_sr": "OpenAI objavio GPT-6 Luna",
    "summary_sr": "OpenAI je objavio model GPT-6 Luna. Prema najavi, model je dostupan preko "
                  "API-ja od danas.",
    "category": "ai",
    "mentioned_models": ["GPT-6 Luna", "Gemini 4 Carbon"],  # drugi nije u tekstu
}


def _event_with_doc(conn: Conn, n: int, content: str | None, at: datetime = T0) -> int:
    doc = _doc(conn, n, vec(1, n), at)
    conn.execute("UPDATE documents SET content = %s WHERE id = %s", (content, doc))
    events = cluster_documents(conn, PARAMS.model_copy(update={"similarity": 0.999}), NOW)
    (event,) = events
    return event


def _run_id(conn: Conn) -> int:
    row = conn.execute("INSERT INTO runs (started_at) VALUES (%s) RETURNING id", (NOW,))
    return int(row.fetchone()[0])  # type: ignore[index]


def _event(conn: Conn, event_id: int) -> tuple[Any, ...]:
    row = conn.execute("SELECT title_sr, summary_sr, category, summarized_at FROM events "
                       "WHERE id = %s", (event_id,)).fetchone()
    assert row is not None
    return row


def test_plain_text_i_tekst_dogadjaja_po_vremenu_sa_jednakim_delom() -> None:
    assert plain_text("Naslov", "<p>Prvi&nbsp;red</p>\n\n  drugi") == "Naslov\n\nPrvi red drugi"


@pytest.mark.db
def test_event_text_spaja_dokumente_po_vremenu(conn: Conn) -> None:
    first = _event_with_doc(conn, 1, "a" * 10_000)
    later = _doc(conn, 2, vec(1, 1), T0 + timedelta(hours=1))
    conn.execute("INSERT INTO event_documents (event_id, document_id) VALUES (%s, %s)",
                 (first, later))  # drugi dokument istog događaja, bez teksta
    text = event_text(conn, first)
    head, tail = text.split(summarize.SEPARATOR)
    # Obrisan dokument daje samo naslov; ostatak ide dokumentu sa tekstom, ukupno MAX_CHARS.
    assert head.startswith("d1\n\naaa") and tail == "d2"
    assert len(text) == summarize.MAX_CHARS


@pytest.mark.db
def test_pending_novi_i_izmenjeni_najnoviji_prvi_bez_obrisanog_teksta(conn: Conn) -> None:
    old = _event_with_doc(conn, 1, "tekst", T0)
    new = _event_with_doc(conn, 2, "tekst", T0 + timedelta(hours=2))
    _event_with_doc(conn, 3, None, T0 + timedelta(hours=3))  # tekst obrisan (NFR-L-001)
    assert pending(conn) == [new, old]
    conn.execute("UPDATE events SET summarized_at = updated_at")
    assert pending(conn) == []
    conn.execute("UPDATE events SET updated_at = updated_at + interval '1 day' WHERE id = %s",
                 (old,))  # pridružen dokument posle sažetka (ADR-002)
    assert pending(conn) == [old]


def test_named_in_propusta_samo_cela_imena_iz_teksta() -> None:
    text = "OpenAI objavljuje GPT-6 Luna, o3-mini i GPT-7 Mini."
    assert named_in(text, ["gpt-6 luna", "openai/GPT-6-Luna", "Gemini 4", " ", "/"]) == [
        "gpt-6 luna", "openai/GPT-6-Luna"]
    # Nastavak crticom ili poznatim sufiksom nije pomen kraćeg modela (pravilo enrich.mentions).
    assert named_in(text, ["o3", "GPT-7"]) == []
    # Granica: nastavak proizvoljnom rečju („Luna“) pravilo ne vidi bez aliasa iz trackera.
    assert named_in(text, ["GPT-6"]) == ["GPT-6"]


@pytest.mark.db
def test_sazetak_se_upisuje_i_povezuje_samo_modele_iz_teksta(conn: Conn) -> None:
    luna = _model(conn, "GPT-6 Luna")
    _model(conn, "Gemini 4 Carbon")
    event = _event_with_doc(conn, 1, "OpenAI objavljuje GPT-6 Luna, dostupan preko API-ja.")
    llm, calls = _llm(conn, _run_id(conn), [_reply(json.dumps(SUMMARY))])

    assert summarize_events(conn, llm, NOW) == []
    assert _event(conn, event) == (SUMMARY["title_sr"], SUMMARY["summary_sr"], "ai", NOW)
    links = conn.execute("SELECT model_id FROM model_events WHERE event_id = %s", (event,))
    assert links.fetchall() == [(luna,)]
    assert "GPT-6 Luna" in calls[0]["messages"][0]["content"]
    assert pending(conn) == []


@pytest.mark.db
def test_neispravan_izlaz_oznacava_dogadjaj_i_ne_ponavlja_se(conn: Conn) -> None:
    event = _event_with_doc(conn, 1, "tekst")
    llm, calls = _llm(conn, _run_id(conn), [_reply("{}"), _reply("{}")])

    errors = summarize_events(conn, llm, NOW)
    assert errors == [{"source": "summary", "kind": "invalid",
                       "message": f"događaj {event}: ValidationFailed"}]
    assert _event(conn, event) == (None, None, None, NOW)
    assert len(calls) == 2 and pending(conn) == []


@pytest.mark.db
@pytest.mark.parametrize(("feed_date", "kept"), [(None, False), ("2026-11-19", True)])
def test_neuspeo_nov_sazetak_izmenjenog_dogadjaja_brise_stari_osim_objavljenog(
    conn: Conn, feed_date: str | None, kept: bool
) -> None:
    luna = _model(conn, "GPT-6 Luna")
    event = _event_with_doc(conn, 1, "OpenAI objavljuje GPT-6 Luna, dostupan preko API-ja.")
    llm, _ = _llm(conn, _run_id(conn), [_reply(json.dumps(SUMMARY))])
    summarize_events(conn, llm, NOW)
    later = NOW + timedelta(days=1)
    joined = _doc(conn, 2, vec(1, 1), T0 + timedelta(hours=1))  # nov izvor, nov tekst
    conn.execute("UPDATE documents SET content = 'drugi izvor' WHERE id = %s", (joined,))
    conn.execute("INSERT INTO event_documents (event_id, document_id) VALUES (%s, %s)",
                 (event, joined))
    conn.execute("UPDATE events SET updated_at = %s, feed_date = %s", (later, feed_date))
    llm, _ = _llm(conn, _run_id(conn), [_reply("{}"), _reply("{}")])

    assert [e["kind"] for e in summarize_events(conn, llm, later)] == ["invalid"]
    title, _, _, summarized_at = _event(conn, event)
    assert summarized_at == later and pending(conn) == []
    assert (title == SUMMARY["title_sr"]) is kept
    links = conn.execute("SELECT model_id FROM model_events").fetchall()
    assert links == ([(luna,)] if kept else [])


@pytest.mark.db
def test_uzastopne_greske_provajdera_prekidaju_korak(conn: Conn) -> None:
    for n in range(1, 5):
        _event_with_doc(conn, n, "tekst", T0 + timedelta(hours=n))
    llm, calls = _llm(conn, _run_id(conn), [httpx.Response(400)] * 3)

    errors = summarize_events(conn, llm, NOW)
    assert len(calls) == 3
    assert errors[-1] == {"source": "summary", "kind": "error",
                          "message": "3 uzastopne greške provajdera; bez sažetka ostaje 1 događaja"}


@pytest.mark.db
def test_greska_provajdera_ostavlja_dogadjaj_za_sutra(conn: Conn) -> None:
    event = _event_with_doc(conn, 1, "tekst")
    llm, _ = _llm(conn, _run_id(conn), [httpx.Response(400)])

    errors = summarize_events(conn, llm, NOW)
    assert errors == [{"source": "summary", "kind": "error",
                       "message": f"događaj {event}: HTTP 400"}]
    assert pending(conn) == [event]


@pytest.mark.db
def test_limit_poziva_po_pokretanju(conn: Conn, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(summarize, "MAX_CALLS", 1)
    _event_with_doc(conn, 1, "tekst")
    _event_with_doc(conn, 2, "tekst", T0 + timedelta(hours=1))
    llm, calls = _llm(conn, _run_id(conn), [_reply(json.dumps(SUMMARY))])

    errors = summarize_events(conn, llm, NOW)
    assert [e["kind"] for e in errors] == ["limit"]
    assert errors[0]["message"].endswith("bez sažetka ostaje 1 događaja")
    assert len(calls) == 1 and len(pending(conn)) == 1


@pytest.mark.db
def test_potrosen_budzet_zaustavlja_sazetke(conn: Conn) -> None:
    _event_with_doc(conn, 1, "tekst")
    conn.execute("INSERT INTO runs (started_at, cost_usd) VALUES (%s, 5)", (NOW,))
    llm, calls = _llm(conn, _run_id(conn), [])

    assert [e["kind"] for e in summarize_events(conn, llm, NOW)] == ["budget"]
    assert calls == []


def _ctx(llm: Any) -> Ctx:
    return Ctx(now=NOW, config=SourcesFile(sources=[]), client=None,  # type: ignore[arg-type]
               llm=llm, embedder=lambda: lambda texts: [],
               ranking=RankingFile(cluster=PARAMS))


@pytest.mark.db
def test_run_pravi_sazetke_posle_grupisanja_pre_brisanja_teksta(conn: Conn) -> None:
    doc = _doc(conn, 1, vec(1), T0)
    conn.execute("UPDATE documents SET content = 'GPT-6 Luna' WHERE id = %s", (doc,))
    replies = [_reply(json.dumps(SUMMARY))]

    def llm(c: Conn, budget: Any) -> Any:
        return _llm(c, budget.run_id, replies)[0]

    assert run(conn, _ctx(llm)) == "ok"
    assert conn.execute("SELECT title_sr FROM events").fetchone() == (SUMMARY["title_sr"],)


@pytest.mark.db
def test_greska_baze_u_sazecima_daje_partial(conn: Conn, monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(*args: object) -> list[dict[str, str]]:
        raise psycopg.errors.LockNotAvailable("lock")

    monkeypatch.setattr(run_module, "summarize_events", broken)
    llm = lambda c, budget: _llm(c, budget.run_id, [])[0]  # noqa: E731
    assert run(conn, _ctx(llm)) == "partial"
    errors = conn.execute("SELECT errors FROM runs ORDER BY id DESC").fetchone()[0]  # type: ignore[index]
    assert {"source": "summary", "kind": "error", "message": "LockNotAvailable"} in errors
