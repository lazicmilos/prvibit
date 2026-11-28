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

    Prefiks organizacije se odbacuje kao u identitetu modela: alias je jedinstven u celom
    trackeru (`model_aliases.alias_norm`), pa „mistral/large-4“ vodi do modela čiji je alias
    `large-4`, ma čiji da je.
    """
    names = sorted({alias for alias in map(normalize, mentioned) if alias})
    with conn.transaction():
        # Zaključavanje događaja: dva istovremena poziva bi oba obrisala, pa oba upisala iste
        # veze i drugi bi pao na primarnom ključu.
        conn.execute("SELECT 1 FROM events WHERE id = %s FOR UPDATE", (event_id,))
        conn.execute("DELETE FROM model_events WHERE event_id = %s", (event_id,))
        rows = conn.execute(
            "INSERT INTO model_events (model_id, event_id) "
            "SELECT DISTINCT model_id, %s FROM model_aliases WHERE alias_norm = ANY(%s) "
            "RETURNING model_id",
            (event_id, names),
        ).fetchall()
    return {int(row[0]) for row in rows}
