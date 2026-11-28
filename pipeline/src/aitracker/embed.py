"""Embedding novih dokumenata za klasterisanje vesti (SPEC 10, korak 4.1)."""

import html
import re
from collections.abc import Callable, Sequence

from aitracker.db import Conn

# SPEC 4. Revizija je zakucana: nova verzija modela bi promenila vektore, a sa njima i prag
# sličnosti podešen na eval/cluster_pairs.csv.
MODEL = "intfloat/multilingual-e5-small"
REVISION = "614241f622f53c4eeff9890bdc4f31cfecc418b3"
DIM = 384  # documents.embedding vector(384)
# e5 je obučen sa prefiksima; za simetrično poređenje (dokument prema dokumentu) oba teksta
# dobijaju „query: “, kako preporučuje kartica modela.
PREFIX = "query: "
MAX_CHARS = 2000  # model ionako seče na 512 tokena; naslov i uvod nose događaj
BATCH = 64

Embedder = Callable[[Sequence[str]], list[list[float]]]
_TAG = re.compile(r"<[^>]+>")


class EmbedError(Exception):
    """Model nije mogao da se učita ili je vratio vektor pogrešne dimenzije."""


def embed_text(title: str, content: str | None) -> str:
    """Naslov i početak teksta bez HTML-a; tekst može biti obrisan posle 7 dana (NFR-L-001)."""
    body = " ".join(html.unescape(_TAG.sub(" ", content or "")).split())
    return f"{PREFIX}{title}\n{body}"[:MAX_CHARS]


def load_e5() -> Embedder:
    """Pravi embedder; uvoz je lenj jer `sentence-transformers` vuče PyTorch."""
    try:
        from sentence_transformers import SentenceTransformer

        model = SentenceTransformer(MODEL, revision=REVISION, device="cpu")
    except Exception as exc:  # mreža, keš, nekompatibilan paket: korak se preskače
        raise EmbedError(f"{MODEL} se ne učitava: {type(exc).__name__}") from exc

    def embed(texts: Sequence[str]) -> list[list[float]]:
        vectors = model.encode(list(texts), normalize_embeddings=True, batch_size=32)
        return [list(map(float, v)) for v in vectors]

    return embed


def _literal(vector: list[float]) -> str:
    if len(vector) != DIM:
        raise EmbedError(f"vektor dimenzije {len(vector)}, očekivano {DIM}")
    return "[" + ",".join(f"{x:.7g}" for x in vector) + "]"


def embed_documents(conn: Conn, embed: Embedder, batch: int = BATCH) -> int:
    """Upisuje embedding za svaki dokument koji ga nema; vraća broj upisanih."""
    rows = conn.execute(
        "SELECT id, title, content FROM documents WHERE embedding IS NULL ORDER BY id"
    ).fetchall()
    written = 0
    for start in range(0, len(rows), batch):
        chunk = rows[start:start + batch]
        vectors = embed([embed_text(title, content) for _, title, content in chunk])
        if len(vectors) != len(chunk):
            raise EmbedError(f"{len(vectors)} vektora za {len(chunk)} dokumenata")
        with conn.transaction():
            for (doc_id, _, _), vector in zip(chunk, vectors, strict=True):
                conn.execute("UPDATE documents SET embedding = %s::vector WHERE id = %s",
                             (_literal(vector), doc_id))
        written += len(chunk)
    return written
