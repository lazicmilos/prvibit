from collections.abc import Sequence
from datetime import UTC, datetime

import pytest

from aitracker.config import SourcesFile
from aitracker.db import Conn
from aitracker.embed import DIM, PREFIX, EmbedError, embed_documents, embed_text
from aitracker.run import Ctx, run

NOW = datetime(2026, 11, 28, 5, tzinfo=UTC)


def test_embed_text_skida_html_i_dodaje_prefiks() -> None:
    text = embed_text("Naslov", "<p>Prvi&nbsp;red</p>\n<p>drugi   red</p>")
    assert text == f"{PREFIX}Naslov\nPrvi red drugi red"
    # Tekst obrisan posle 7 dana (NFR-L-001): ostaje naslov.
    assert embed_text("Naslov", None) == f"{PREFIX}Naslov\n"
    assert len(embed_text("x", "a" * 10_000)) == 2000


class FakeEmbedder:
    """Vektor iz dužine teksta; beleži pozive, da test vidi pakete i preskočene redove."""

    def __init__(self, dim: int = DIM) -> None:
        self.calls: list[list[str]] = []
        self.dim = dim

    def __call__(self, texts: Sequence[str]) -> list[list[float]]:
        self.calls.append(list(texts))
        return [[len(t) / 1000] + [0.0] * (self.dim - 1) for t in texts]


def _docs(conn: Conn, n: int) -> None:
    source = conn.execute(
        "INSERT INTO sources (name, kind, role, url) VALUES ('s', 'rss', 'news', 'u') "
        "RETURNING id").fetchone()[0]  # type: ignore[index]
    for i in range(n):
        conn.execute(
            "INSERT INTO documents (source_id, url_canonical, title, content_hash, content) "
            "VALUES (%s, %s, %s, %s, %s)",
            (source, f"https://e.com/{i}", f"Naslov {i}", f"{i:064d}", "tekst" * i or None))


@pytest.mark.db
def test_embed_upisuje_samo_dokumente_bez_vektora(conn: Conn) -> None:
    _docs(conn, 5)
    embed = FakeEmbedder()

    assert embed_documents(conn, embed, batch=2) == 5
    assert [len(c) for c in embed.calls] == [2, 2, 1]
    assert embed_documents(conn, embed) == 0  # ponovno pokretanje ne računa ništa
    dims = conn.execute("SELECT DISTINCT vector_dims(embedding) FROM documents").fetchall()
    assert dims == [(DIM,)]


@pytest.mark.db
def test_pogresna_dimenzija_ne_upisuje_paket(conn: Conn) -> None:
    _docs(conn, 2)
    with pytest.raises(EmbedError, match="dimenzije 3"):
        embed_documents(conn, FakeEmbedder(dim=3))
    assert conn.execute("SELECT count(*) FROM documents WHERE embedding IS NOT NULL"
                        ).fetchone() == (0,)


@pytest.mark.db
def test_kvar_modela_daje_partial_a_tekst_se_i_dalje_brise(conn: Conn) -> None:
    _docs(conn, 1)
    conn.execute("UPDATE documents SET fetched_at = %s", (datetime(2026, 11, 1, tzinfo=UTC),))

    def broken() -> FakeEmbedder:
        raise EmbedError("model se ne učitava")

    ctx = Ctx(now=NOW, config=SourcesFile(sources=[]), client=None,  # type: ignore[arg-type]
              embedder=broken)
    assert run(conn, ctx) == "partial"
    errors = conn.execute("SELECT errors FROM runs ORDER BY id DESC").fetchone()[0]  # type: ignore[index]
    assert {"source": "embed", "kind": "error", "message": "model se ne učitava"} in errors
    assert conn.execute("SELECT content FROM documents").fetchone() == (None,)


@pytest.mark.db
def test_run_upisuje_vektore_pre_brisanja_teksta(conn: Conn) -> None:
    _docs(conn, 3)
    embed = FakeEmbedder()
    ctx = Ctx(now=NOW, config=SourcesFile(sources=[]), client=None,  # type: ignore[arg-type]
              embedder=lambda: embed)
    run(conn, ctx)
    # Embedding je dobio tekst: korak ide pre brisanja sadržaja (SPEC 10, korak 6).
    assert any("tekst" in t for t in embed.calls[0])
    assert conn.execute("SELECT count(*) FROM documents WHERE embedding IS NULL"
                        ).fetchone() == (0,)
