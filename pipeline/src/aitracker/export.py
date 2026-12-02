"""Deterministički JSON izvoz za statički sajt (SPEC 12.1, ADR-001)."""

import json
from collections import defaultdict
from collections.abc import Sequence
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Annotated, Literal

import psycopg
from pydantic import AfterValidator, AwareDatetime, BaseModel, ConfigDict, Field, ValidationError

from aitracker.config import PIPELINE_ROOT
from aitracker.db import Conn
from aitracker.llm.schemas import Category

EXPORT_DIR = PIPELINE_ROOT.parent / "web" / "public" / "data"
# Fajlovi koje izvoz poseduje: samo oni se brišu kad zastare, ništa drugo u direktorijumu.
# Privremeni fajlovi prekinutog upisa (`write_tree`) su takođe njegovi i uvek zastareli.
MANAGED = ("meta.json", "models.json", "models/*.json", "feed/*.json",
           ".*.json.tmp", "models/.*.json.tmp", "feed/.*.json.tmp")
# `slug` je ime fajla i deo URL-a (`/modeli/[slug]`); `identity.normalize` ga pravi od ID-ja
# izvora, pa može da sadrži `:`, `+` i sl. Takav model se izostavlja iz izvoza i prijavljuje,
# umesto da jedan loš slug zaustavi ceo izvoz. Šablon važi i u Postgresu (`~`) i u Pythonu.
SLUG_PATTERN = r"^[a-z0-9][a-z0-9._-]*$"


class ExportError(Exception):
    """Izvoz nije napravljen ili nije upisan do kraja."""


def _utc(value: datetime) -> datetime:
    # psycopg vraća vreme u zoni sesije baze; izvoz ne sme da zavisi od nje.
    return value.astimezone(UTC)


UtcDatetime = Annotated[AwareDatetime, AfterValidator(_utc)]


class _Record(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ModelListItem(_Record):
    """Stavka `models.json`: polja za listu i filtere (FR-007)."""

    slug: str = Field(pattern=SLUG_PATTERN)
    name: str
    org: str | None
    released_at: date | None
    params_b: float | None
    context_window: int | None
    price_in: float | None
    price_out: float | None
    license: str | None
    open_weights: bool | None
    verified: bool


class PricePoint(_Record):
    observed_at: UtcDatetime
    price_in: float | None
    price_out: float | None


class EventRef(_Record):
    """Događaj na stranici modela; `date` je dan feeda, pa vodi na `/arhiva/[datum]`."""

    id: int
    date: date
    title: str


class ModelFile(ModelListItem):
    """`models/{slug}.json`: pun zapis modela (FR-008)."""

    summary_sr: str | None
    source_url: str
    field_sources: dict[str, str]
    price_history: list[PricePoint]
    events: list[EventRef]


class SourceRef(_Record):
    """Izvorni dokument događaja: samo naslov, metapodaci i link (NFR-L-001)."""

    source: str
    url: str
    title: str
    published_at: UtcDatetime | None


class ModelRef(_Record):
    slug: str
    name: str


class FeedEvent(_Record):
    """Stavka `feed/{datum}.json`, redom kojim je feed izabran (skor, pa id)."""

    id: int
    title: str
    summary: str
    category: Category
    sources: list[SourceRef]
    models: list[ModelRef]


class Meta(_Record):
    generated_at: UtcDatetime
    model_count: int
    # Status ovog pokretanja posle svih koraka pre izvoza; `failed` run ne stiže do izvoza.
    last_run_status: Literal["ok", "partial"]


def _dump(data: BaseModel | Sequence[BaseModel] | Sequence[str]) -> bytes:
    if isinstance(data, BaseModel):
        plain: object = data.model_dump(mode="json")
    else:
        plain = [x.model_dump(mode="json") if isinstance(x, BaseModel) else x for x in data]
    try:
        # NUMERIC dozvoljava 'NaN', a `NaN` nije JSON: sajt ga ne bi parsirao.
        text = json.dumps(plain, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False)
    except ValueError as exc:
        raise ExportError(f"vrednost koja nije JSON: {exc}") from exc
    return (text + "\n").encode()


def _models(conn: Conn) -> list[ModelFile]:
    history: defaultdict[int, list[PricePoint]] = defaultdict(list)
    for model_id, observed_at, price_in, price_out in conn.execute(
        "SELECT model_id, observed_at, price_in, price_out FROM model_price_history "
        "ORDER BY model_id, observed_at, id"
    ):
        history[model_id].append(
            PricePoint(observed_at=observed_at, price_in=price_in, price_out=price_out))
    # Samo objavljeni događaji: neobjavljen nema stranicu, a sažetak mu nije proveren za objavu.
    events: defaultdict[int, list[EventRef]] = defaultdict(list)
    for model_id, event_id, feed_date, title in conn.execute(
        "SELECT me.model_id, e.id, e.feed_date, e.title_sr FROM model_events me "
        "JOIN events e ON e.id = me.event_id WHERE e.feed_date IS NOT NULL "
        "ORDER BY me.model_id, e.feed_date DESC, e.id DESC"
    ):
        events[model_id].append(EventRef(id=event_id, date=feed_date, title=title))
    rows = conn.execute(
        "SELECT id, slug, name, org, released_at, params_b, context_window, price_in, price_out, "
        "license, open_weights, verified, summary_sr, source_url, field_sources "
        "FROM models WHERE slug ~ %s ORDER BY slug", (SLUG_PATTERN,)
    ).fetchall()
    return [
        ModelFile(
            slug=slug, name=name, org=org, released_at=released_at, params_b=params_b,
            context_window=context_window, price_in=price_in, price_out=price_out,
            license=license_, open_weights=open_weights, verified=verified,
            summary_sr=summary_sr, source_url=source_url, field_sources=field_sources,
            price_history=history[model_id], events=events[model_id],
        )
        for (model_id, slug, name, org, released_at, params_b, context_window, price_in,
             price_out, license_, open_weights, verified, summary_sr, source_url,
             field_sources) in rows
    ]


def _feeds(conn: Conn) -> dict[date, list[FeedEvent]]:
    sources: defaultdict[int, list[SourceRef]] = defaultdict(list)
    for event_id, source, url, title, published_at in conn.execute(
        "SELECT ed.event_id, s.name, d.url_canonical, d.title, d.published_at "
        "FROM event_documents ed JOIN events e ON e.id = ed.event_id "
        "JOIN documents d ON d.id = ed.document_id JOIN sources s ON s.id = d.source_id "
        "WHERE e.feed_date IS NOT NULL "
        "ORDER BY ed.event_id, d.published_at NULLS LAST, d.id"
    ):
        sources[event_id].append(
            SourceRef(source=source, url=url, title=title, published_at=published_at))
    models: defaultdict[int, list[ModelRef]] = defaultdict(list)
    for event_id, slug, name in conn.execute(
        "SELECT me.event_id, m.slug, m.name FROM model_events me "
        "JOIN events e ON e.id = me.event_id JOIN models m ON m.id = me.model_id "
        "WHERE e.feed_date IS NOT NULL AND m.slug ~ %s ORDER BY me.event_id, m.slug",
        (SLUG_PATTERN,),
    ):
        models[event_id].append(ModelRef(slug=slug, name=name))
    feeds: defaultdict[date, list[FeedEvent]] = defaultdict(list)
    for event_id, feed_date, title, summary, category in conn.execute(
        "SELECT id, feed_date, title_sr, summary_sr, category FROM events "
        "WHERE feed_date IS NOT NULL ORDER BY feed_date, score DESC, id"
    ):
        feeds[feed_date].append(FeedEvent(
            id=event_id, title=title, summary=summary, category=category,
            sources=sources[event_id], models=models[event_id]))
    return feeds


def build(conn: Conn, now: datetime, status: Literal["ok", "partial"]) -> dict[str, bytes]:
    """Svi fajlovi izvoza (putanja → sadržaj) iz jednog snimka baze."""
    try:
        with conn.transaction():
            # Jedan snimak za sve upite: pokretanje koje istovremeno piše ne sme da napravi
            # feed čiji događaj nema izvore ili model čiji događaj nije u feedu.
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            models = _models(conn)
            feeds = _feeds(conn)
    except psycopg.Error as exc:
        raise ExportError(f"čitanje baze: {type(exc).__name__}") from exc
    except ValidationError as exc:
        raise ExportError(f"neispravan zapis za izvoz: {exc.error_count()} grešaka") from exc
    files = {
        "models.json": _dump(
            [ModelListItem.model_validate(m.model_dump(include=set(ModelListItem.model_fields)))
             for m in models]),
        "feed/index.json": _dump(sorted((d.isoformat() for d in feeds), reverse=True)),
        "meta.json": _dump(Meta(generated_at=now, model_count=len(models),
                                last_run_status=status)),
    }
    files |= {f"models/{m.slug}.json": _dump(m) for m in models}
    files |= {f"feed/{d.isoformat()}.json": _dump(events) for d, events in feeds.items()}
    return files


def write_tree(root: Path, files: dict[str, bytes]) -> tuple[int, int]:
    """Upisuje izmenjene fajlove i briše zastarele; vraća (upisano, obrisano).

    Neizmenjen fajl se ne dira (ni vreme izmene). Svaki fajl se menja atomično, a `meta.json`
    poslednji, pa prekinut upis ne ostavlja nov `meta.json` uz stare podatke.
    """
    written = 0
    try:
        for name, content in sorted(files.items(), key=lambda item: (item[0] == "meta.json",
                                                                       item[0])):
            path = root / name
            if path.is_file() and path.read_bytes() == content:
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_name(f".{path.name}.tmp")
            tmp.write_bytes(content)
            tmp.replace(path)
            written += 1
        stale = [path for pattern in MANAGED for path in root.glob(pattern)
                 if path.relative_to(root).as_posix() not in files]
        for path in stale:
            path.unlink()
    except OSError as exc:
        raise ExportError(f"upis u {root}: {exc.strerror or type(exc).__name__}") from exc
    return written, len(stale)


def skipped_slugs(conn: Conn) -> list[str]:
    """Slugovi modela koje izvoz izostavlja jer nisu bezbedni za ime fajla i URL."""
    try:
        rows = conn.execute("SELECT slug FROM models WHERE slug !~ %s ORDER BY slug",
                            (SLUG_PATTERN,)).fetchall()
    except psycopg.Error as exc:
        raise ExportError(f"čitanje baze: {type(exc).__name__}") from exc
    return [row[0] for row in rows]


def export(conn: Conn, root: Path, now: datetime,
           status: Literal["ok", "partial"]) -> tuple[int, int, list[str]]:
    """Pravi izvoz i upisuje ga u `root`; vraća (upisano, obrisano, izostavljeni slugovi)."""
    written, removed = write_tree(root, build(conn, now, status))
    return written, removed, skipped_slugs(conn)
