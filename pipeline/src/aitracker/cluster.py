"""Klasterisanje dokumenata u događaje po kosinusnoj sličnosti embeddinga (SPEC 10.2)."""

import math
from datetime import timedelta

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


def _assign(conn: Conn, doc_id: int, embedding: str, params: ClusterConfig) -> int:
    """Dodeljuje dokument događaju ili otvara nov; vraća id događaja."""
    window = timedelta(hours=params.window_hours)
    # Vreme dokumenta, ne vreme pokretanja: i dokumenti stariji od prozora (prvi ingest,
    # pauza pipeline-a) se grupišu međusobno, umesto da svaki otvori svoj događaj.
    best = conn.execute(
        """
        SELECT e.id, 1 - (e.centroid <=> %(v)s::vector)
        FROM events e, documents d
        WHERE d.id = %(doc)s
          AND e.first_seen BETWEEN coalesce(d.published_at, d.fetched_at) - %(w)s
                               AND coalesce(d.published_at, d.fetched_at) + %(w)s
        ORDER BY e.centroid <=> %(v)s::vector, e.id
        LIMIT 1
        """,
        {"v": embedding, "doc": doc_id, "w": window},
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
        conn.execute(
            """
            UPDATE events SET centroid = %s::vector, updated_at = now(),
                first_seen = least(first_seen, (SELECT coalesce(published_at, fetched_at)
                                                FROM documents WHERE id = %s))
            WHERE id = %s
            """,
            (literal(centroid([parse(m[0]) for m in members])), doc_id, event_id),
        )
        return event_id
    row = conn.execute(
        "INSERT INTO events (centroid, first_seen) "
        "SELECT %s::vector, coalesce(published_at, fetched_at) FROM documents WHERE id = %s "
        "RETURNING id",
        (embedding, doc_id),
    ).fetchone()
    assert row is not None
    conn.execute("INSERT INTO event_documents (event_id, document_id) VALUES (%s, %s)",
                 (row[0], doc_id))
    return int(row[0])


def cluster_documents(conn: Conn, params: ClusterConfig) -> set[int]:
    """Grupiše dokumente sa embeddingom koji nisu ni u jednom događaju; vraća izmenjene događaje.

    Redom po vremenu dokumenta, svaki u svojoj transakciji: događaj koji otvori jedan dokument
    je kandidat za sledeće. Dokument dobija `processed_at`.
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
            touched.add(_assign(conn, doc_id, embedding, params))
            conn.execute("UPDATE documents SET processed_at = now() WHERE id = %s", (doc_id,))
    return touched
