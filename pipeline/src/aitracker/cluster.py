"""Klasterisanje dokumenata u događaje po kosinusnoj sličnosti embeddinga (SPEC 10.2)."""

import math
from datetime import datetime, timedelta

from aitracker.config import ClusterConfig
from aitracker.db import Conn

Vector = list[float]


def parse(text: str) -> Vector:
    """pgvector tekst `[0.1,0.2]` u listu; bez pgvector adaptera za psycopg."""
    return [float(x) for x in text.strip("[]").split(",")]


def literal(vector: Vector) -> str:
    return "[" + ",".join(f"{x:.7g}" for x in vector) + "]"


def centroid(vectors: list[Vector]) -> Vector:
    """Normalizovan prosek (SPEC 10.2). U Pythonu: `l2_normalize` postoji tek od pgvector 0.7."""
    mean = [sum(column) / len(vectors) for column in zip(*vectors, strict=True)]
    norm = math.sqrt(sum(x * x for x in mean))
    return [x / norm for x in mean] if norm else mean


def _assign(conn: Conn, doc_id: int, embedding: str, params: ClusterConfig,
            now: datetime) -> int:
    """Dodeljuje dokument događaju ili otvara nov; vraća id događaja."""
    # SPEC 10.2: kandidati su događaji sa `first_seen` u poslednjih `window_hours` pre
    # pokretanja. Dokumenti stariji od prozora (prvi ingest, pauza) otvaraju svoje događaje;
    # oni su ionako prestari za feed.
    best = conn.execute(
        """
        SELECT id, 1 - (centroid <=> %(v)s::vector) FROM events
        WHERE first_seen >= %(since)s
        ORDER BY centroid <=> %(v)s::vector, id
        LIMIT 1
        """,
        {"v": embedding, "since": now - timedelta(hours=params.window_hours)},
    ).fetchone()
    if best is not None and best[1] >= params.similarity:
        event_id: int = best[0]
        conn.execute("INSERT INTO event_documents (event_id, document_id) VALUES (%s, %s)",
                     (event_id, doc_id))
        members = conn.execute(
            "SELECT d.embedding::text FROM event_documents ed "
            "JOIN documents d ON d.id = ed.document_id WHERE ed.event_id = %s",
            (event_id,),
        ).fetchall()
        # `first_seen` se ne pomera unazad: dokument sa starim datumom objave koji se priključi
        # kasnije bi inače naglo ostario događaj i oborio mu skor (exp(-age/tau), SPEC 10.3).
        conn.execute("UPDATE events SET centroid = %s::vector, updated_at = %s WHERE id = %s",
                     (literal(centroid([parse(m[0]) for m in members])), now, event_id))
        return event_id
    row = conn.execute(
        "INSERT INTO events (centroid, first_seen, updated_at) "
        "SELECT %s::vector, coalesce(published_at, fetched_at), %s FROM documents WHERE id = %s "
        "RETURNING id",
        (embedding, now, doc_id),
    ).fetchone()
    assert row is not None
    conn.execute("INSERT INTO event_documents (event_id, document_id) VALUES (%s, %s)",
                 (row[0], doc_id))
    return int(row[0])


def cluster_documents(conn: Conn, params: ClusterConfig, now: datetime) -> set[int]:
    """Grupiše dokumente sa embeddingom koji nisu ni u jednom događaju; vraća izmenjene događaje.

    Redom po vremenu dokumenta, svaki u svojoj transakciji: događaj koji otvori jedan dokument
    je kandidat za sledeće. Dokument dobija `processed_at = now` (vreme pokretanja, kao rok za
    brisanje teksta u run.purge_content).
    """
    docs = conn.execute(
        """
        SELECT d.id, d.embedding::text FROM documents d
        WHERE d.embedding IS NOT NULL
          AND NOT EXISTS (SELECT 1 FROM event_documents ed WHERE ed.document_id = d.id)
        ORDER BY coalesce(d.published_at, d.fetched_at), d.id
        """
    ).fetchall()
    touched = set()
    for doc_id, embedding in docs:
        with conn.transaction():
            touched.add(_assign(conn, doc_id, embedding, params, now))
            conn.execute("UPDATE documents SET processed_at = %s WHERE id = %s", (now, doc_id))
    return touched
