"""CLI orkestrator dnevnog pipeline-a: `python -m aitracker.run`."""

import functools
import logging
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal

import psycopg
from psycopg.types.json import Jsonb

from aitracker.budget import Budget
from aitracker.cluster import cluster_documents
from aitracker.config import (
    ConfigError,
    LlmFile,
    RankingFile,
    SourceConfig,
    SourcesFile,
    database_url,
    llm_settings,
    load_llm,
    load_ranking,
    load_sources,
    setup_logging,
)
from aitracker.db import Conn, connect, migrate
from aitracker.dedup import insert_new, update_hn_points
from aitracker.embed import Embedder, EmbedError, embed_documents, load_e5, pending
from aitracker.enrich import enrich_models
from aitracker.export import EXPORT_DIR, ExportError, export
from aitracker.llm.client import LLMClient
from aitracker.rank import score_events, select_feed
from aitracker.sources.base import (
    EmptySource,
    ModelSource,
    PoliteClient,
    Source,
    SourceError,
)
from aitracker.sources.fulltext import fill_fulltext
from aitracker.sources.hackernews import HackerNewsSource
from aitracker.sources.huggingface import HuggingFaceSource
from aitracker.sources.openrouter import OpenRouterSource
from aitracker.sources.rss import RssSource
from aitracker.summarize import summarize_events
from aitracker.tracker import upsert_models

log = logging.getLogger("aitracker.run")
EMPTY_DAYS_LIMIT = 3  # NFR-R-003
CONTENT_DAYS = 7  # NFR-L-001
# Vrste grešaka koje označavaju pokretanje kao `partial`; ostale su obaveštenja.
PARTIAL_KINDS = {"error", "budget"}


@dataclass
class Ctx:
    now: datetime
    config: SourcesFile
    client: PoliteClient
    # Pravi LLM klijent za dati budžet; None kad LLM_MODEL ili ključ nisu postavljeni.
    llm: Callable[[Conn, Budget], LLMClient] | None = None
    # Učitava embedder (sporo, mreža pri prvom pokretanju); None preskače tok vesti.
    embedder: Callable[[], Embedder] | None = None
    ranking: RankingFile = field(default_factory=RankingFile)
    # Modeli za sažetke i sudiju (config/llm.yaml, ADR-003); LLM_MODEL ostaje za dopunu.
    models: LlmFile = field(default_factory=LlmFile)
    # Direktorijum JSON izvoza (SPEC 12.1); None preskače izvoz (testovi drugih koraka).
    export_dir: Path | None = None


@dataclass
class StepResult:
    new_docs: int = 0
    new_models: int = 0
    errors: list[dict[str, str]] = field(default_factory=list)


def build_source(cfg: SourceConfig, client: PoliteClient) -> Source:
    if cfg.kind == "rss":
        return RssSource(cfg.name, cfg.url, client)
    if cfg.name == "hackernews":
        return HackerNewsSource(cfg.name, cfg.url, client, cfg.min_points)
    raise SourceError(f"nema klijenta za izvor {cfg.name}")


def build_model_source(cfg: SourceConfig, client: PoliteClient) -> ModelSource:
    if cfg.name == "openrouter":
        return OpenRouterSource(cfg.name, cfg.url, client)
    if cfg.name == "huggingface":
        return HuggingFaceSource(cfg.name, cfg.url, client, cfg.min_likes)
    raise SourceError(f"nema klijenta za izvor {cfg.name}")


def sync_sources(conn: Conn, config: SourcesFile) -> dict[str, int]:
    """Usklađuje tabelu `sources` sa sources.yaml; vraća mapu ime → id."""
    ids = {}
    for cfg in config.sources:
        row = conn.execute(
            """
            INSERT INTO sources (name, kind, role, url, weight, enabled)
            VALUES (%s, %s, %s, %s, %s, %s)
            ON CONFLICT (name) DO UPDATE SET kind = EXCLUDED.kind, role = EXCLUDED.role,
                url = EXCLUDED.url, weight = EXCLUDED.weight, enabled = EXCLUDED.enabled
            RETURNING id
            """,
            (cfg.name, cfg.kind, cfg.role, cfg.url, cfg.weight, cfg.enabled),
        ).fetchone()
        assert row is not None
        ids[cfg.name] = row[0]
    return ids


def ingest(conn: Conn, ctx: Ctx) -> StepResult:
    """Preuzimanje po izvoru (izolovano), upis dokumenata bez duplikata i upis modela."""
    result = StepResult()
    ids = sync_sources(conn, ctx.config)
    since = ctx.now - timedelta(hours=ctx.config.lookback_hours)
    # Signal izvori idu poslednji da bi videli i dokumente upisane u ovom pokretanju.
    enabled = sorted((c for c in ctx.config.sources if c.enabled), key=lambda c: c.role == "signal")
    for cfg in enabled:
        try:
            if cfg.role == "tracker":
                models = build_model_source(cfg, ctx.client).fetch_models()
                with conn.transaction():
                    count, queued = upsert_models(
                        conn, cfg.name, ids[cfg.name], models, ctx.config.org_aliases
                    )
                result.new_models += count
                fetched, extra = len(models), {"review_queue": queued}
            else:
                items = build_source(cfg, ctx.client).fetch(since)
                with conn.transaction():
                    if cfg.role == "signal":
                        count = update_hn_points(conn, items)
                    else:
                        count = insert_new(conn, ids[cfg.name], items)
                        result.new_docs += count
                        # now() je vreme početka transakcije, isto kao fetched_at novih redova.
                        inserted_at = conn.execute("SELECT now()").fetchone()[0]  # type: ignore[index]
                # Posle commita: mrežni pozivi ne drže transakciju otvorenom.
                if cfg.fulltext and cfg.role != "signal" and count:
                    result.errors += fill_fulltext(
                        conn, ctx.client, cfg.name, ids[cfg.name], inserted_at
                    )
                fetched, extra = len(items), {}
        except EmptySource as exc:
            result.errors.append({"source": cfg.name, "kind": "empty", "message": str(exc)})
        except SourceError as exc:
            result.errors.append({"source": cfg.name, "kind": "error", "message": str(exc)})
        else:
            log.info("izvor obrađen", extra={"data": {
                "source": cfg.name, "items": fetched, "written": count, **extra}})
    return result


def empty_streak(conn: Conn, run_id: int, source: str, now: datetime) -> bool:
    """Da li je izvor bio prazan i u svakom od prethodnih dana do granice NFR-R-003."""
    today = now.astimezone(UTC).date()
    row = conn.execute(
        """
        SELECT count(DISTINCT (started_at AT TIME ZONE 'UTC')::date) FROM runs
        WHERE id <> %s
          AND (started_at AT TIME ZONE 'UTC')::date >= %s
          AND (started_at AT TIME ZONE 'UTC')::date < %s
          AND errors @> %s
        """,
        (run_id, today - timedelta(days=EMPTY_DAYS_LIMIT - 1), today,
         Jsonb([{"source": source, "kind": "empty"}])),
    ).fetchone()
    assert row is not None
    return bool(row[0] == EMPTY_DAYS_LIMIT - 1)


def purge_content(conn: Conn, now: datetime) -> int:
    """Briše interni tekst dokumenata starijih od 7 dana od obrade (NFR-L-001, SPEC 10 korak 6).

    Rok se računa od grupisanja (`processed_at`), a za dokument koji nije grupisan (nema
    vektor, grupisanje isključeno) od preuzimanja, da tekst nikad ne ostane neograničeno.
    """
    cursor = conn.execute(
        "UPDATE documents SET content = NULL WHERE content IS NOT NULL "
        "AND coalesce(processed_at, fetched_at) < %s",
        (now - timedelta(days=CONTENT_DAYS),),
    )
    return cursor.rowcount


def embed_step(conn: Conn, load: Callable[[], Embedder]) -> list[dict[str, str]]:
    """Embedding novih dokumenata; kvar modela preskače tok vesti, ne i ostatak (NFR-R-002)."""
    if not pending(conn):
        return []  # model od ~470 MB se ne učitava kad nema šta da se računa
    try:
        count = embed_documents(conn, load())
    except EmbedError as exc:
        return [{"source": "embed", "kind": "error", "message": str(exc)}]
    log.info("embedding", extra={"data": {"documents": count}})
    return []


def cluster_step(conn: Conn, ctx: Ctx) -> list[dict[str, str]]:
    """Grupisanje u događaje; greška baze ne obara run i ne preskače brisanje (NFR-R-002)."""
    try:
        events = cluster_documents(conn, ctx.ranking.cluster, ctx.now)
    except psycopg.Error as exc:
        return [{"source": "cluster", "kind": "error", "message": type(exc).__name__}]
    log.info("klasterisanje", extra={"data": {"events": len(events)}})
    return []


def summary_step(conn: Conn, llm: LLMClient, ctx: Ctx) -> list[dict[str, str]]:
    """Sažeci, provera i veze sa modelima; greška baze ne obara run ni brisanje (NFR-R-002)."""
    models = ctx.models
    writer = llm.with_model(models.summary.model, models.summary.reasoning_effort)
    judge = llm.with_model(models.judge.model, models.judge.reasoning_effort)
    try:
        return summarize_events(conn, writer, judge, ctx.now)
    except psycopg.Error as exc:
        return [{"source": "summary", "kind": "error", "message": type(exc).__name__}]


def rank_step(conn: Conn, ctx: Ctx) -> list[dict[str, str]]:
    """Skor i feed za današnji dan (SPEC 10.3); greška baze ne obara run (NFR-R-002)."""
    params = ctx.ranking.feed
    try:
        scored = score_events(conn, params, ctx.now)
        picked = select_feed(conn, params, ctx.now)
    except psycopg.Error as exc:
        return [{"source": "rank", "kind": "error", "message": type(exc).__name__}]
    log.info("feed", extra={"data": {"scored": scored, "picked": len(picked)}})
    return []


def export_step(conn: Conn, ctx: Ctx, status: Literal["ok", "partial"]) -> list[dict[str, str]]:
    """JSON izvoz za sajt (SPEC 10 korak 7); neuspeh ostavlja prethodni izvoz i daje `partial`."""
    assert ctx.export_dir is not None
    try:
        # Vreme izvoza, ne početka pokretanja: koraci pre izvoza traju i desetine minuta.
        written, removed, skipped = export(conn, ctx.export_dir, datetime.now(UTC), status)
    except ExportError as exc:
        return [{"source": "export", "kind": "error", "message": str(exc)}]
    log.info("izvoz", extra={"data": {"written": written, "removed": removed}})
    # Izostavljen model nije neuspeh izvoza (ostatak sajta je ažuran), pa ne daje `partial`.
    return [{"source": "export", "kind": "skipped", "message": f"neispravan slug: {slug}"}
            for slug in skipped]


def run_status(conn: Conn, run_id: int, errors: list[dict[str, str]],
               now: datetime) -> Literal["ok", "partial"]:
    """`partial` za greške iz PARTIAL_KINDS i izvor prazan treći dan zaredom (NFR-R-003)."""
    partial = False
    for error in errors:
        if error["kind"] in PARTIAL_KINDS:
            partial = True
        elif error["kind"] == "empty" and empty_streak(conn, run_id, error["source"], now):
            partial = True
            error["message"] += f" ({EMPTY_DAYS_LIMIT} dana zaredom)"
    return "partial" if partial else "ok"


def run(conn: Conn, ctx: Ctx) -> str:
    """Izvršava pipeline, upisuje red u `runs` (NFR-O-001) i vraća status."""
    migrate(conn)
    row = conn.execute("INSERT INTO runs (started_at) VALUES (%s) RETURNING id", (ctx.now,))
    run_id: int = row.fetchone()[0]  # type: ignore[index]
    try:
        result = ingest(conn, ctx)
        llm = ctx.llm(conn, Budget(conn, run_id, ctx.now)) if ctx.llm else None
        if llm is None:
            result.errors.append({"source": "llm", "kind": "disabled",
                                  "message": "LLM nije podešen; dopuna i sažeci preskočeni"})
        else:
            result.errors += enrich_models(conn, llm)
        if ctx.embedder is not None:
            result.errors += embed_step(conn, ctx.embedder)
            # I kad embedding padne: dokumenti sa vektorom iz ranijih dana se grupišu.
            if ctx.ranking.cluster.enabled:
                result.errors += cluster_step(conn, ctx)
        if llm is not None:
            result.errors += summary_step(conn, llm, ctx)
        result.errors += rank_step(conn, ctx)  # i bez LLM-a: događaji sa ranijim sažecima
        purge_content(conn, ctx.now)  # posle dopune, embeddinga i sažetaka, kojima treba tekst
    except Exception as exc:
        _fail_run(conn, run_id, exc)
        raise
    # Status pre izvoza, da `meta.json` nosi status ovog pokretanja (SPEC 12.1).
    status = run_status(conn, run_id, result.errors, ctx.now)
    if ctx.export_dir is not None:
        try:
            export_errors = export_step(conn, ctx, status)
        except Exception as exc:
            _fail_run(conn, run_id, exc)
            raise
        result.errors += export_errors
        if any(error["kind"] in PARTIAL_KINDS for error in export_errors):
            status = "partial"
    _close_run(conn, run_id, status, result, result.errors)
    log.info("pokretanje završeno", extra={"data": {
        "run_id": run_id, "status": status, "new_docs": result.new_docs,
        "new_models": result.new_models, "errors": result.errors}})
    return status


def _fail_run(conn: Conn, run_id: int, exc: Exception) -> None:
    fatal = [{"kind": "fatal", "message": type(exc).__name__}]
    _close_run(conn, run_id, "failed", StepResult(), fatal)


def _close_run(
    conn: Conn, run_id: int, status: str, result: StepResult, errors: list[dict[str, str]]
) -> None:
    conn.execute(
        "UPDATE runs SET finished_at = now(), status = %s, new_docs = %s, new_models = %s, "
        "errors = %s WHERE id = %s",
        (status, result.new_docs, result.new_models, Jsonb(errors), run_id),
    )


def main() -> int:
    setup_logging()
    llm: Callable[[Conn, Budget], LLMClient] | None = None
    try:
        model, api_key = llm_settings()
        llm = functools.partial(LLMClient, model=model, api_key=api_key)
    except ConfigError as exc:
        log.warning("LLM nije podešen", extra={"data": {"message": str(exc)}})
    with connect(database_url()) as conn:
        ctx = Ctx(now=datetime.now(UTC), config=load_sources(), client=PoliteClient(), llm=llm,
                  embedder=load_e5, ranking=load_ranking(), models=load_llm(),
                  export_dir=EXPORT_DIR)
        run(conn, ctx)
    # `partial` je ispravan ishod (izlaz 0); `failed` izlazi kroz izuzetak.
    return 0


if __name__ == "__main__":
    sys.exit(main())
