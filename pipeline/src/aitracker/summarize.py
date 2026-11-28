"""LLM sažeci događaja (SPEC 10, korak 4.3; FR-013) i veze sa modelima (korak 5, FR-015)."""

import html
import logging
import re
from datetime import datetime

import psycopg

from aitracker.budget import BudgetExceeded
from aitracker.db import Conn
from aitracker.link import link_event
from aitracker.llm.client import LLMClient, LLMError, ValidationFailed
from aitracker.llm.schemas import EventSummary

log = logging.getLogger(__name__)
PROMPT = "event_summary_v1"
MAX_CALLS = 50  # plaćenih poziva po pokretanju; dodatna ograda uz mesečni budžet
MAX_CHARS = 8000  # ceo ulaz; isto kao u blind testu, gde je Luna izabrana (eval/blind_test.py)
SEPARATOR = "\n\n---\n\n"
_TAG = re.compile(r"<[^>]+>")


def plain_text(title: str, content: str) -> str:
    """Naslov i tekst bez HTML oznaka, sa sažetim razmacima."""
    text = html.unescape(_TAG.sub(" ", content))
    return f"{title}\n\n{' '.join(text.split())}"


def pending(conn: Conn) -> list[int]:
    """Događaji bez sažetka ili izmenjeni posle njega (ADR-002), najnoviji prvi.

    Samo događaji sa bar jednim tekstom: posle brisanja teksta (NFR-L-001) ostaje samo naslov,
    a sažetak iz naslova bi bio nagađanje.
    """
    rows = conn.execute(
        """
        SELECT e.id FROM events e
        WHERE (e.summarized_at IS NULL OR e.summarized_at < e.updated_at)
          AND EXISTS (SELECT 1 FROM event_documents ed JOIN documents d ON d.id = ed.document_id
                      WHERE ed.event_id = e.id AND d.content IS NOT NULL)
        ORDER BY e.first_seen DESC, e.id
        """
    ).fetchall()
    return [int(row[0]) for row in rows]


def event_text(conn: Conn, event_id: int) -> str:
    """Tekstovi dokumenata događaja redom po vremenu; svaki dobija jednak deo od MAX_CHARS."""
    docs = conn.execute(
        "SELECT d.title, d.content FROM event_documents ed "
        "JOIN documents d ON d.id = ed.document_id WHERE ed.event_id = %s "
        "ORDER BY coalesce(d.published_at, d.fetched_at), d.id",
        (event_id,),
    ).fetchall()
    share = MAX_CHARS // max(len(docs), 1)
    return SEPARATOR.join(plain_text(title, content or "")[:share] for title, content in docs)


def named_in(text: str, mentioned: list[str]) -> list[str]:
    """Pomeni koji se zaista nalaze u tekstu; izmišljen model ne sme da dobije vezu."""
    lowered = text.lower()
    return [name for name in mentioned if name.strip() and name.strip().lower() in lowered]


def _save(conn: Conn, event_id: int, summary: EventSummary, text: str, now: datetime) -> None:
    with conn.transaction():
        conn.execute(
            "UPDATE events SET title_sr = %s, summary_sr = %s, category = %s, summarized_at = %s "
            "WHERE id = %s",
            (summary.title_sr, summary.summary_sr, summary.category, now, event_id),
        )
        link_event(conn, event_id, named_in(text, summary.mentioned_models))


def _mark(conn: Conn, event_id: int, now: datetime) -> None:
    """Plaćen neuspeh: ponavljanje istog teksta bi palo isto, pa čeka promenu događaja."""
    conn.execute("UPDATE events SET summarized_at = %s WHERE id = %s", (now, event_id))


def summarize_events(conn: Conn, llm: LLMClient, now: datetime) -> list[dict[str, str]]:
    """Sažetak i veze za svaki događaj iz `pending`; vraća greške za `runs.errors`."""
    errors: list[dict[str, str]] = []
    start = llm.budget.calls()
    done = 0
    for event_id in pending(conn):
        # Iz `runs.llm_calls`: broji i retry i plaćene neuspele pokušaje.
        if llm.budget.calls() - start >= MAX_CALLS:
            errors.append({"source": "summary", "kind": "limit",
                           "message": f"dostignut limit od {MAX_CALLS} poziva po pokretanju"})
            break
        text = event_text(conn, event_id)
        try:
            summary, _ = llm.complete_json(PROMPT, {"text": text}, EventSummary)
            _save(conn, event_id, summary, text, now)
            done += 1
        except BudgetExceeded as exc:  # FR-019
            errors.append({"source": "summary", "kind": "budget", "message": str(exc)})
            break
        # Odsečen ili neispravan izlaz i vrednost koju baza ne prima (NUL u tekstu) su plaćeni.
        # Neispravan izlaz je obaveštenje (kao `review_queue` u dopuni); DataError je greška,
        # jer može doći i iz keša, a tada bi tiho blokirao svaki događaj.
        except (ValidationFailed, psycopg.DataError) as exc:
            _mark(conn, event_id, now)
            kind = "error" if isinstance(exc, psycopg.DataError) else "invalid"
            errors.append({"source": "summary", "kind": kind,
                           "message": f"događaj {event_id}: {type(exc).__name__}"})
        except LLMError as exc:  # mreža ili provajder: pokušava se sutra
            errors.append({"source": "summary", "kind": "error",
                           "message": f"događaj {event_id}: {exc}"})
    log.info("sažeci", extra={"data": {"events": done}})
    return errors
