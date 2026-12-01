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
from aitracker.config import LlmFile, RankingFile, SourcesFile
from aitracker.db import Conn
from aitracker.rank import WINDOW_HOURS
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
PASS = json.dumps({"claims": []})  # sudija: nema nepodržanih tvrdnji


def _verdict(kind: str, claim: str = "OpenAI objavio GPT-6 Luna") -> str:
    return json.dumps({"claims": [{"label": "A", "claim": claim, "evidence": None,
                                   "reason": "izvor to ne kaže", "type": kind}]})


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
    assert pending(conn, NOW) == [new, old]
    conn.execute("UPDATE events SET summarized_at = updated_at")
    assert pending(conn, NOW) == []
    conn.execute("UPDATE events SET updated_at = updated_at + interval '1 day' WHERE id = %s",
                 (old,))  # pridružen dokument posle sažetka (ADR-002)
    assert pending(conn, NOW) == [old]
    # Van prozora feeda sažetak bi bio plaćen uzalud.
    assert pending(conn, T0 + timedelta(hours=WINDOW_HOURS, minutes=1)) == []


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
    llm, calls = _llm(conn, _run_id(conn), [_reply(json.dumps(SUMMARY)), _reply(PASS)])

    assert summarize_events(conn, llm, llm, NOW) == []
    assert _event(conn, event) == (SUMMARY["title_sr"], SUMMARY["summary_sr"], "ai", NOW)
    links = conn.execute("SELECT model_id FROM model_events WHERE event_id = %s", (event,))
    assert links.fetchall() == [(luna,)]
    assert "GPT-6 Luna" in calls[0]["messages"][0]["content"]
    assert SUMMARY["summary_sr"] in calls[1]["messages"][0]["content"]  # sudija vidi sažetak
    assert pending(conn, NOW) == []


@pytest.mark.db
def test_neispravan_izlaz_oznacava_dogadjaj_i_ne_ponavlja_se(conn: Conn) -> None:
    event = _event_with_doc(conn, 1, "tekst")
    llm, calls = _llm(conn, _run_id(conn), [_reply("{}"), _reply("{}")])

    errors = summarize_events(conn, llm, llm, NOW)
    assert errors == [{"source": "summary", "kind": "invalid",
                       "message": f"događaj {event}: ValidationFailed"}]
    assert _event(conn, event) == (None, None, None, NOW)
    assert len(calls) == 2 and pending(conn, NOW) == []


@pytest.mark.db
@pytest.mark.parametrize(("feed_date", "kept"), [(None, False), ("2026-11-19", True)])
def test_neuspeo_nov_sazetak_izmenjenog_dogadjaja_brise_stari_osim_objavljenog(
    conn: Conn, feed_date: str | None, kept: bool
) -> None:
    luna = _model(conn, "GPT-6 Luna")
    event = _event_with_doc(conn, 1, "OpenAI objavljuje GPT-6 Luna, dostupan preko API-ja.")
    llm, _ = _llm(conn, _run_id(conn), [_reply(json.dumps(SUMMARY)), _reply(PASS)])
    summarize_events(conn, llm, llm, NOW)
    later = NOW + timedelta(days=1)
    joined = _doc(conn, 2, vec(1, 1), T0 + timedelta(hours=1))  # nov izvor, nov tekst
    conn.execute("UPDATE documents SET content = 'drugi izvor' WHERE id = %s", (joined,))
    conn.execute("INSERT INTO event_documents (event_id, document_id) VALUES (%s, %s)",
                 (event, joined))
    conn.execute("UPDATE events SET updated_at = %s, feed_date = %s", (later, feed_date))
    llm, _ = _llm(conn, _run_id(conn), [_reply("{}"), _reply("{}")])

    assert [e["kind"] for e in summarize_events(conn, llm, llm, later)] == ["invalid"]
    title, _, _, summarized_at = _event(conn, event)
    assert summarized_at == later and pending(conn, NOW) == []
    assert (title == SUMMARY["title_sr"]) is kept
    links = conn.execute("SELECT model_id FROM model_events").fetchall()
    assert links == ([(luna,)] if kept else [])


@pytest.mark.db
@pytest.mark.parametrize(("feed_date", "category"), [(None, None), ("2026-11-19", "ai")])
def test_nov_sazetak_objavljenog_dogadjaja_menja_tekst_ali_ne_kategoriju(
    conn: Conn, feed_date: str | None, category: str | None
) -> None:
    # ADR-002: objavljen događaj sa novim izvorom dobija nov sažetak, ali kategorija po kojoj je
    # izabran ostaje (v3 `null` bi ga ostavio u feedu bez kategorije).
    event = _event_with_doc(conn, 1, "OpenAI objavljuje GPT-6 Luna, dostupan preko API-ja.")
    conn.execute("UPDATE events SET title_sr = 'Stari naslov', category = 'ai', feed_date = %s, "
                 "summarized_at = updated_at - interval '1 hour' WHERE id = %s",
                 (feed_date, event))
    rewritten = {**SUMMARY, "category": None}
    llm, _ = _llm(conn, _run_id(conn), [_reply(json.dumps(rewritten)), _reply(PASS)])

    assert summarize_events(conn, llm, llm, NOW) == []
    title, _, saved_category, summarized_at = _event(conn, event)
    assert (title, saved_category, summarized_at) == (SUMMARY["title_sr"], category, NOW)


@pytest.mark.db
def test_uzastopne_greske_provajdera_prekidaju_korak(conn: Conn) -> None:
    for n in range(1, 5):
        _event_with_doc(conn, n, "tekst", T0 + timedelta(hours=n))
    llm, calls = _llm(conn, _run_id(conn), [httpx.Response(400)] * 3)

    errors = summarize_events(conn, llm, llm, NOW)
    assert len(calls) == 3
    assert errors[-1] == {"source": "summary", "kind": "error",
                          "message": "3 uzastopne greške provajdera; bez sažetka: 1 događaj"}


@pytest.mark.db
def test_greska_provajdera_ostavlja_dogadjaj_za_sutra(conn: Conn) -> None:
    event = _event_with_doc(conn, 1, "tekst")
    llm, _ = _llm(conn, _run_id(conn), [httpx.Response(400)])

    errors = summarize_events(conn, llm, llm, NOW)
    assert errors == [{"source": "summary", "kind": "error",
                       "message": f"događaj {event}: HTTP 400"}]
    assert pending(conn, NOW) == [event]


@pytest.mark.db
def test_limit_poziva_po_pokretanju(conn: Conn, monkeypatch: pytest.MonkeyPatch) -> None:
    # Prvi događaj troši 2 poziva; drugi ne počinje, jer 2 + CALLS_PER_EVENT > 5.
    monkeypatch.setattr(summarize, "MAX_CALLS", 5)
    _event_with_doc(conn, 1, "tekst")
    _event_with_doc(conn, 2, "tekst", T0 + timedelta(hours=1))
    llm, calls = _llm(conn, _run_id(conn), [_reply(json.dumps(SUMMARY)), _reply(PASS)])

    errors = summarize_events(conn, llm, llm, NOW)
    assert [e["kind"] for e in errors] == ["limit"]
    assert "nema mesta za još jedan događaj" in errors[0]["message"]
    assert errors[0]["message"].endswith("bez sažetka: 1 događaj")
    assert len(calls) == 2 and len(pending(conn, NOW)) == 1


@pytest.mark.db
def test_retry_usred_dogadjaja_ne_prelazi_limit(
    conn: Conn, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Događaj počinje (0 + 4 <= 4), ali retry neispravnog sažetka troši rezervu: posle 4 poziva
    # drugi sudija ne sme da bude pozvan, a događaj ostaje za sledeće pokretanje.
    monkeypatch.setattr(summarize, "MAX_CALLS", 4)
    _event_with_doc(conn, 1, "tekst")
    fixed = {**SUMMARY, "title_sr": "OpenAI navodno objavio GPT-6 Luna"}  # nije u kešu sudije
    llm, calls = _llm(conn, _run_id(conn), [
        _reply("{}"), _reply(json.dumps(SUMMARY)), _reply(_verdict("ograda")),
        _reply(json.dumps(fixed)), _reply(PASS)])

    errors = summarize_events(conn, llm, llm, NOW)
    assert [e["kind"] for e in errors] == ["limit"]
    # Druga poruka nego kad događaj ni ne počne: iz `runs.errors` se vidi koji limit je stao.
    assert errors[0]["message"].startswith("retry usred događaja dostigao limit od 4 poziva")
    assert len(calls) == 4 and len(pending(conn, NOW)) == 1
    assert llm.budget.call_limit is None  # limit važi samo za korak sažetaka


@pytest.mark.db
def test_potrosen_budzet_zaustavlja_sazetke(conn: Conn) -> None:
    _event_with_doc(conn, 1, "tekst")
    conn.execute("INSERT INTO runs (started_at, cost_usd) VALUES (%s, 5)", (NOW,))
    llm, calls = _llm(conn, _run_id(conn), [])

    assert [e["kind"] for e in summarize_events(conn, llm, llm, NOW)] == ["budget"]
    assert calls == []


def _ctx(llm: Any) -> Ctx:
    return Ctx(now=NOW, config=SourcesFile(sources=[]), client=None,  # type: ignore[arg-type]
               llm=llm, embedder=lambda: lambda texts: [],
               ranking=RankingFile(cluster=PARAMS))


@pytest.mark.db
def test_run_pravi_sazetke_posle_grupisanja_pre_brisanja_teksta(conn: Conn) -> None:
    doc = _doc(conn, 1, vec(1), T0)
    conn.execute("UPDATE documents SET content = 'GPT-6 Luna' WHERE id = %s", (doc,))
    replies = [_reply(json.dumps(SUMMARY)), _reply(PASS)]
    calls: list[Any] = []

    def llm(c: Conn, budget: Any) -> Any:
        client, sent = _llm(c, budget.run_id, replies)
        calls.append(sent)
        return client

    assert run(conn, _ctx(llm)) == "ok"
    assert conn.execute("SELECT title_sr FROM events").fetchone() == (SUMMARY["title_sr"],)
    # Sažetak i provera idu modelima iz config/llm.yaml (ADR-003), ne modelu za dopunu.
    models = LlmFile()
    assert [c["model"] for c in calls[0]] == [models.summary.model, models.judge.model]
    assert calls[0][1]["reasoning"] == {"effort": models.judge.reasoning_effort}


@pytest.mark.db
def test_greska_baze_u_sazecima_daje_partial(conn: Conn, monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(*args: object) -> list[dict[str, str]]:
        raise psycopg.errors.LockNotAvailable("lock")

    monkeypatch.setattr(run_module, "summarize_events", broken)
    llm = lambda c, budget: _llm(c, budget.run_id, [])[0]  # noqa: E731
    assert run(conn, _ctx(llm)) == "partial"
    errors = conn.execute("SELECT errors FROM runs ORDER BY id DESC").fetchone()[0]  # type: ignore[index]
    assert {"source": "summary", "kind": "error", "message": "LockNotAvailable"} in errors


@pytest.mark.db
def test_sazetak_sa_ozbiljnom_tvrdnjom_se_pise_ponovo_uz_spisak_tvrdnji(conn: Conn) -> None:
    event = _event_with_doc(conn, 1, "tekst")
    fixed = {**SUMMARY, "title_sr": "OpenAI navodno objavio GPT-6 Luna"}
    llm, calls = _llm(conn, _run_id(conn), [
        _reply(json.dumps(SUMMARY)), _reply(_verdict("ograda")),
        _reply(json.dumps(fixed)), _reply(PASS)])

    assert summarize_events(conn, llm, llm, NOW) == []
    assert _event(conn, event)[0] == fixed["title_sr"]
    retry = calls[2]["messages"][0]["content"]
    assert "„OpenAI objavio GPT-6 Luna“: izvor to ne kaže" in retry  # spisak tvrdnji
    assert SUMMARY["summary_sr"] in retry  # prethodna verzija


@pytest.mark.db
def test_sazetak_koji_ni_posle_ponovnog_pisanja_ne_prodje_se_ne_objavljuje(conn: Conn) -> None:
    event = _event_with_doc(conn, 1, "tekst")
    retry = {**SUMMARY, "title_sr": "OpenAI je sigurno objavio GPT-6 Luna"}
    llm, calls = _llm(conn, _run_id(conn), [
        _reply(json.dumps(SUMMARY)), _reply(_verdict("cinjenica")),
        _reply(json.dumps(retry)), _reply(_verdict("naslov"))])

    errors = summarize_events(conn, llm, llm, NOW)
    assert errors == [{"source": "summary", "kind": "withheld",
                       "message": f"događaj {event}: 1 ozbiljna tvrdnja i posle ponovnog pisanja"}]
    assert _event(conn, event) == (None, None, None, NOW)
    assert len(calls) == 4 and pending(conn, NOW) == []


@pytest.mark.db
def test_sitna_greska_ne_sprecava_objavu(conn: Conn) -> None:
    event = _event_with_doc(conn, 1, "tekst")
    llm, calls = _llm(conn, _run_id(conn), [_reply(json.dumps(SUMMARY)),
                                            _reply(_verdict("prevod"))])

    assert summarize_events(conn, llm, llm, NOW) == []
    assert _event(conn, event)[0] == SUMMARY["title_sr"] and len(calls) == 2


@pytest.mark.db
def test_neispravan_odgovor_sudije_ne_objavljuje_neproveren_sazetak(conn: Conn) -> None:
    event = _event_with_doc(conn, 1, "tekst")
    llm, _ = _llm(conn, _run_id(conn), [_reply(json.dumps(SUMMARY)), _reply("{}"),
                                        _reply("{}")])

    assert [e["kind"] for e in summarize_events(conn, llm, llm, NOW)] == ["invalid"]
    assert _event(conn, event) == (None, None, None, NOW)


# --- nalazi mutacionog testiranja (mutmut): ponašanja koja testovi gore ne proveravaju ------

SOURCE = "OpenAI objavljuje GPT-6 Luna, dostupan preko API-ja."


@pytest.mark.db
def test_sudija_proverava_sazetak_prema_izvornom_tekstu(conn: Conn) -> None:
    # Preživeo mutant `serious_claims(judge, None, summary)`: sudija bez izvora ne proverava
    # vernost, a nijedan test to nije primetio.
    _event_with_doc(conn, 1, SOURCE)
    llm, calls = _llm(conn, _run_id(conn), [_reply(json.dumps(SUMMARY)), _reply(PASS)])

    summarize_events(conn, llm, llm, NOW)

    assert SOURCE in calls[1]["messages"][0]["content"]


@pytest.mark.db
def test_limit_poziva_drugi_dogadjaj_pocinje_kad_najgori_slucaj_tacno_staje(
    conn: Conn, monkeypatch: pytest.MonkeyPatch
) -> None:
    # BVA: posle prvog događaja (2 poziva) 2 + CALLS_PER_EVENT = 6 = MAX_CALLS, pa drugi
    # počinje (`>`, ne `>=`); za MAX_CALLS = 5 ne počinje (test_limit_poziva_po_pokretanju).
    monkeypatch.setattr(summarize, "MAX_CALLS", 2 + summarize.CALLS_PER_EVENT)
    _event_with_doc(conn, 1, "tekst")
    _event_with_doc(conn, 2, "tekst", T0 + timedelta(hours=1))
    second = {**SUMMARY, "title_sr": "Drugi događaj"}  # drugačiji odgovor, da keš ne pomogne
    llm, calls = _llm(conn, _run_id(conn), [_reply(json.dumps(SUMMARY)), _reply(PASS),
                                            _reply(json.dumps(second)), _reply(PASS)])

    errors = summarize_events(conn, llm, llm, NOW)

    assert errors == []
    assert len(calls) == 4


@pytest.mark.db
def test_limit_poziva_ne_broji_pozive_ranijih_koraka_istog_pokretanja(
    conn: Conn, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(summarize, "MAX_CALLS", summarize.CALLS_PER_EVENT)
    event = _event_with_doc(conn, 1, "tekst")
    run_id = _run_id(conn)
    conn.execute("UPDATE runs SET llm_calls = 5 WHERE id = %s", (run_id,))  # npr. dopuna modela
    llm, _ = _llm(conn, run_id, [_reply(json.dumps(SUMMARY)), _reply(PASS)])

    errors = summarize_events(conn, llm, llm, NOW)

    assert errors == []
    assert _event(conn, event)[0] == SUMMARY["title_sr"]


def _five_events(conn: Conn) -> list[int]:
    """Pet događaja; `pending` ih vraća od najnovijeg, pa je redosled obrade ovaj spisak."""
    return [_event_with_doc(conn, n, "tekst", T0 + timedelta(hours=n)) for n in range(5, 0, -1)]


@pytest.mark.db
@pytest.mark.parametrize("middle", [
    pytest.param([_reply(json.dumps(SUMMARY)), _reply(PASS)], id="uspeh-prekida-niz"),
    pytest.param([_reply("{}")] * 2, id="neispravan-izlaz-prekida-niz"),
])
def test_niz_gresaka_provajdera_se_prekida_odgovorom_modela(
    conn: Conn, middle: list[httpx.Response]
) -> None:
    # greška, odgovor, greška, greška: najviše 2 uzastopne, pa se peti događaj obrađuje.
    *_, last = _five_events(conn)
    error = httpx.Response(400)
    replies = [error, *middle, error, error, _reply(json.dumps(SUMMARY)), _reply(PASS)]
    llm, _ = _llm(conn, _run_id(conn), replies)

    errors = summarize_events(conn, llm, llm, NOW)

    assert "uzastopne" not in " ".join(e["message"] for e in errors)
    assert _event(conn, last)[0] == SUMMARY["title_sr"]


@pytest.mark.db
def test_vrednost_koju_baza_odbija_je_greska_a_ne_neispravan_izlaz(conn: Conn) -> None:
    # DataError je `error` (daje partial), jer iz keša bi tiho blokirao svaki događaj.
    event = _event_with_doc(conn, 1, "tekst")
    nul = {**SUMMARY, "title_sr": "Naslov\u0000sa NUL znakom"}
    llm, _ = _llm(conn, _run_id(conn), [_reply(json.dumps(nul)), _reply(PASS)])

    errors = summarize_events(conn, llm, llm, NOW)

    # UntranslatableCharacter je podklasa psycopg.DataError (NUL u tekstu za Postgres).
    assert [(e["kind"], e["message"]) for e in errors] == [
        ("error", f"događaj {event}: UntranslatableCharacter")]
    assert _event(conn, event) == (None, None, None, NOW)


@pytest.mark.db
def test_potrosen_budzet_prekida_korak_bez_greske_za_svaki_dogadjaj(conn: Conn) -> None:
    _event_with_doc(conn, 1, "tekst")
    _event_with_doc(conn, 2, "tekst", T0 + timedelta(hours=1))
    conn.execute("INSERT INTO runs (started_at, cost_usd) VALUES (%s, 5)", (NOW,))
    llm, calls = _llm(conn, _run_id(conn), [])

    errors = summarize_events(conn, llm, llm, NOW)

    assert [(e["kind"], e["message"].endswith("bez sažetka ostaje 2 događaja")) for e in errors] \
        == [("budget", True)]
    assert calls == []
