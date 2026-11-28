"""Povezivanje događaja sa modelima iz trackera (SPEC 10, korak 5; FR-015)."""

from collections.abc import Iterable

from aitracker.db import Conn
from aitracker.identity import normalize


def link_event(conn: Conn, event_id: int, mentioned: Iterable[str]) -> set[int]:
    """Postavlja veze događaja sa modelima iz `mentioned_models` sažetka; vraća id-jeve modela.

    Pomen se normalizuje kao ime modela (SPEC 10.1) i traži samo tačno u `model_aliases`.
    Sličan pomen („GPT-6 Luna Mini“ za alias `gpt-6-luna`) ne pravi vezu, a nepoznat model se
    ne kreira. Veze se zamenjuju, ne dopunjuju: posle novog sažetka izmenjenog događaja važe
    samo pomeni iz tog sažetka.
    """
    names = sorted({normalize(name) for name in mentioned if name.strip()})
    with conn.transaction():
        conn.execute("DELETE FROM model_events WHERE event_id = %s", (event_id,))
        rows = conn.execute(
            "INSERT INTO model_events (model_id, event_id) "
            "SELECT DISTINCT model_id, %s FROM model_aliases WHERE alias_norm = ANY(%s) "
            "RETURNING model_id",
            (event_id, names),
        ).fetchall()
    return {int(row[0]) for row in rows}
