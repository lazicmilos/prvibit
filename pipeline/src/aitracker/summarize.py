"""LLM sažeci događaja (SPEC 10, korak 4.3; FR-013) i veze sa modelima (korak 5, FR-015).

Svaki sažetak pre objave proverava sudija (ADR-003, `verify.py`). Sažetak sa ozbiljnom
tvrdnjom se piše još jednom, uz spisak tih tvrdnji; ako ni tada ne prođe, događaj se ne
objavljuje.
"""

import html
import logging
import re
from datetime import datetime

import psycopg

from aitracker.budget import BudgetExceeded, CallLimitReached
from aitracker.db import Conn
from aitracker.enrich import mentions
from aitracker.identity import normalize
from aitracker.link import link_event
from aitracker.llm.client import LLMClient, LLMError, ValidationFailed
from aitracker.llm.schemas import EventSummary
from aitracker.plural import plural
from aitracker.rank import window_start
from aitracker.verify import describe, serious_claims

log = logging.getLogger(__name__)
# v2: pravila za ogradu, uzročnu vezu, preciziranje, naslov i odsečen tekst (eval/README).
# v3: iste reči kao v2, uže kategorije za uzak AI feed (SPEC 1.9); `null` ne ulazi u feed.
PROMPT = "event_summary_v3"
FIX_PROMPT = "event_summary_fix_v2"  # ponovno pisanje uz tvrdnje koje je sudija odbio
# Plaćenih poziva po pokretanju, uz mesečni budžet. Događaj troši 2 poziva (sažetak, sudija), a
# do 4 kad se piše ponovo; lokalni run je dao ~7 novih događaja dnevno.
MAX_CALLS = 100
# Pozivi događaja bez retry-ja: sažetak, sudija, ponovno pisanje, sudija. Retry neispravnog
# izlaza je plaćen poziv više (do 8 ukupno); taj višak zaustavlja `call_limit` u budžetu.
CALLS_PER_EVENT = 4
# Greška provajdera (429, 5xx, veza) se ne naplaćuje, pa je MAX_CALLS ne broji; posle ovoliko
# uzastopnih korak staje, umesto da svaki preostali događaj plati tri pokušaja i pauze.
MAX_ERROR_STREAK = 3
MAX_CHARS = 8000  # ceo ulaz; isto kao u blind testu, gde je Luna izabrana (eval/blind_test.py)
SEPARATOR = "\n\n---\n\n"
_TAG = re.compile(r"<[^>]+>")


def plain_text(title: str, content: str) -> str:
    """Naslov i tekst bez HTML oznaka, sa sažetim razmacima."""
    text = html.unescape(_TAG.sub(" ", content))
    return f"{title}\n\n{' '.join(text.split())}"


def pending(conn: Conn, now: datetime) -> list[int]:
    """Događaji bez sažetka ili izmenjeni posle njega (ADR-002), najnoviji prvi.

    Samo događaji u prozoru feeda (`rank.WINDOW_HOURS`): stariji ne može da uđe u feed, pa bi
    sažetak bio plaćen uzalud (npr. posle pauze, kad ingest vrati dokumente stare do 72 h).
    Samo događaji sa bar jednim tekstom: posle brisanja teksta (NFR-L-001) ostaje samo naslov,
    a sažetak iz naslova bi bio nagađanje. Najnoviji prvi, jer feed bira sveže događaje. Koliko
    ih ostane bez sažetka posle limita ili prekida, piše u `runs.errors`.
    """
    rows = conn.execute(
        """
        SELECT e.id FROM events e
        WHERE (e.summarized_at IS NULL OR e.summarized_at < e.updated_at)
          AND e.first_seen >= %s
          AND EXISTS (SELECT 1 FROM event_documents ed JOIN documents d ON d.id = ed.document_id
                      WHERE ed.event_id = e.id AND d.content IS NOT NULL)
        ORDER BY e.first_seen DESC, e.id
        """,
        (window_start(now),),
    ).fetchall()
    return [int(row[0]) for row in rows]


def event_text(conn: Conn, event_id: int) -> str:
    """Tekstovi dokumenata događaja redom po vremenu, ukupno najviše MAX_CHARS znakova.

    Dokument bez teksta (obrisan) daje samo naslov; ostatak se deli na jednake delove među
    dokumentima sa tekstom. Jedan dokument dobija ceo MAX_CHARS, kao u blind testu.
    """
    docs = conn.execute(
        "SELECT d.title, d.content FROM event_documents ed "
        "JOIN documents d ON d.id = ed.document_id WHERE ed.event_id = %s "
        "ORDER BY coalesce(d.published_at, d.fetched_at), d.id",
        (event_id,),
    ).fetchall()
    with_text = sum(content is not None for _, content in docs)
    budget = (MAX_CHARS - len(SEPARATOR) * (len(docs) - 1)
              - sum(len(title) for title, content in docs if content is None))
    share = max(budget, 0) // max(with_text, 1)
    return SEPARATOR.join(title if content is None else plain_text(title, content)[:share]
                          for title, content in docs)


def named_in(text: str, mentioned: list[str]) -> list[str]:
    """Pomeni koji su u tekstu kao celo ime; izmišljen model ne sme da dobije vezu.

    Isto pravilo kao za naslove najava (`enrich.mentions`): normalizovano ime, razmak i crtica
    su isti, a nastavak („o3“ u „o3-mini“, „GPT-6“ u „GPT-6 Luna“) nije pomen kraćeg imena.
    """
    lowered = text.lower()
    return [name for name in mentioned if (alias := normalize(name)) and mentions(lowered, alias)]


def _save(conn: Conn, event_id: int, summary: EventSummary, text: str, now: datetime) -> None:
    """Upisuje sažetak i veze. Objavljen događaj dobija nov tekst (ADR-002), ali zadržava
    kategoriju po kojoj je izabran: `null` ili puna kategorija bi naknadno pokvarili feed tog dana.
    """
    with conn.transaction():
        conn.execute(
            "UPDATE events SET title_sr = %s, summary_sr = %s, summarized_at = %s, "
            "category = CASE WHEN feed_date IS NULL THEN %s ELSE category END "
            "WHERE id = %s",
            (summary.title_sr, summary.summary_sr, now, summary.category, event_id),
        )
        link_event(conn, event_id, named_in(text, summary.mentioned_models))


def _mark(conn: Conn, event_id: int, now: datetime) -> None:
    """Plaćen neuspeh: ponavljanje istog teksta bi palo isto, pa čeka promenu događaja.

    Stari sažetak izmenjenog događaja se briše, jer ne opisuje nove dokumente (ADR-002); ostaje
    samo kad je događaj već objavljen u feedu, da arhiva pokazuje ono što je objavljeno.
    """
    with conn.transaction():
        cleared = conn.execute(
            "UPDATE events SET title_sr = NULL, summary_sr = NULL, category = NULL "
            "WHERE id = %s AND feed_date IS NULL AND title_sr IS NOT NULL", (event_id,))
        if cleared.rowcount:
            link_event(conn, event_id, [])
        conn.execute("UPDATE events SET summarized_at = %s WHERE id = %s", (now, event_id))


def _write(writer: LLMClient, judge: LLMClient, text: str) -> tuple[EventSummary, int]:
    """Sažetak koji je prošao proveru i broj ozbiljnih tvrdnji (0 = sme da se objavi)."""
    summary, _ = writer.complete_json(PROMPT, {"text": text}, EventSummary)
    problems = serious_claims(judge, text, summary)
    if not problems:
        return summary, 0
    previous = f"{summary.title_sr}\n{summary.summary_sr}"
    summary, _ = writer.complete_json(
        FIX_PROMPT, {"text": text, "previous": previous, "problems": describe(problems)},
        EventSummary)
    return summary, len(serious_claims(judge, text, summary))


def summarize_events(conn: Conn, writer: LLMClient, judge: LLMClient,
                     now: datetime) -> list[dict[str, str]]:
    """Proveren sažetak i veze za svaki događaj iz `pending`; vraća greške za `runs.errors`.

    `writer` i `judge` dele budžet (`LLMClient.with_model`), pa MAX_CALLS broji oba. Limit je
    i u budžetu (`call_limit`), pa ga ne prelazi ni retry klijenta usred događaja.
    """
    budget = writer.budget
    budget.call_limit = budget.calls() + MAX_CALLS
    try:
        return _summarize(conn, writer, judge, now)
    finally:
        budget.call_limit = None


def _summarize(conn: Conn, writer: LLMClient, judge: LLMClient,
               now: datetime) -> list[dict[str, str]]:
    errors: list[dict[str, str]] = []
    start = writer.budget.calls()
    events = pending(conn, now)
    done = withheld = streak = 0
    for i, event_id in enumerate(events):
        # Bez glagola: „ostaje“ bi se slagalo sa brojem („ostaju 2 događaja“).
        left = f"; bez sažetka: {plural(len(events) - i, 'događaj', 'događaja', 'događaja')}"
        # Iz `runs.llm_calls`: broji i retry i plaćene neuspele pokušaje. Događaj počinje samo
        # ako staje i njegov najgori slučaj, da se plaćeni pozivi ne prekidaju usred događaja.
        if writer.budget.calls() - start + CALLS_PER_EVENT > MAX_CALLS:
            errors.append({"source": "summary", "kind": "limit",
                           "message": f"limit od {MAX_CALLS} poziva po pokretanju nema mesta za "
                                      f"još jedan događaj ({CALLS_PER_EVENT} poziva){left}"})
            break
        if streak >= MAX_ERROR_STREAK:
            errors.append({"source": "summary", "kind": "error",
                           "message": plural(streak, "uzastopna greška", "uzastopne greške",
                                             "uzastopnih grešaka") + f" provajdera{left}"})
            break
        text = event_text(conn, event_id)
        try:
            summary, problems = _write(writer, judge, text)
            streak = 0
            if problems:
                # Neobjavljen događaj je ispravan ishod (SPEC 10.3: kratak feed je u redu).
                _mark(conn, event_id, now)
                withheld += 1
                errors.append({"source": "summary", "kind": "withheld",
                               "message": f"događaj {event_id}: "
                                          + plural(problems, "ozbiljna tvrdnja", "ozbiljne tvrdnje",
                                                   "ozbiljnih tvrdnji")
                                          + " i posle ponovnog pisanja"})
            else:
                _save(conn, event_id, summary, text, now)
                done += 1
        except CallLimitReached:
            # Retry klijenta je potrošio rezervu: događaj ostaje u `pending` za sledeće pokretanje.
            errors.append({"source": "summary", "kind": "limit",
                           "message": f"retry usred događaja dostigao limit od {MAX_CALLS} "
                                      f"poziva po pokretanju{left}"})
            break
        except BudgetExceeded as exc:  # FR-019
            errors.append({"source": "summary", "kind": "budget", "message": f"{exc}{left}"})
            break
        # Odsečen ili neispravan izlaz (sažetka ili sudije) i vrednost koju baza ne prima su
        # plaćeni; bez proverenog sažetka događaj se ne objavljuje. DataError je greška, jer
        # može doći i iz keša, a tada bi tiho blokirao svaki događaj.
        except (ValidationFailed, psycopg.DataError) as exc:
            _mark(conn, event_id, now)
            streak = 0
            kind = "error" if isinstance(exc, psycopg.DataError) else "invalid"
            errors.append({"source": "summary", "kind": kind,
                           "message": f"događaj {event_id}: {type(exc).__name__}"})
        except LLMError as exc:  # mreža ili provajder: pokušava se sutra
            streak += 1
            errors.append({"source": "summary", "kind": "error",
                           "message": f"događaj {event_id}: {exc}"})
    log.info("sažeci", extra={"data": {"events": done, "withheld": withheld}})
    return errors
