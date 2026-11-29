"""Šablon `summaries_review.csv` i rezultat ocena sažetaka (SPEC 13, kapija F4).

Pokretanje (iz pipeline/):
    uv run --env-file ../.env python ../eval/summaries_review.py make   # 30 sažetaka iz baze
    uv run --env-file ../.env python ../eval/summaries_review.py score  # posle ocena vlasnika

`make` bira nasumično 30 događaja sa sažetkom čiji tekst još postoji ceo (briše se 7 dana posle
obrade, NFR-L-001), pa se pušta pre isteka tog roka. U CSV ide sažetak i URL-ovi izvora; tekst
koji je model video ide u `summaries_review_meta.json` (u .gitignore). Kolone
`unsupported_claim` (`da` / `ne`) i `serbian_quality` (1–5) popunjava vlasnik (SPEC 0.6).
"""

import argparse
import csv
import json
import random
import sys
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from aitracker.config import database_url
from aitracker.db import Conn, connect
from aitracker.summarize import event_text

HERE = Path(__file__).parent
OUT_CSV = HERE / "summaries_review.csv"
OUT_META = HERE / "summaries_review_meta.json"
JUDGE = HERE / "summaries_review_judge.json"  # predlog sudije (judge_summaries.py), ako postoji
SIZE = 30
SEED = 20261128
FAITHFUL_TARGET, SERBIAN_TARGET = 0.90, 4.0
HEADER = ["event_id", "source_urls", "title_sr", "summary_sr", "category",
          "unsupported_claim", "serbian_quality", "notes"]


def review_rows(conn: Conn) -> tuple[list[list[str]], dict[str, str], int]:
    """Redovi CSV-a redom kao HEADER, tekst koji je model video po događaju i broj mogućih."""
    # Samo sažetak koji odgovara trenutnom skupu dokumenata (ADR-002) i čiji je ceo tekst
    # sačuvan: tada je `event_text` tačno ono što je model video. Sa delimično obrisanim tekstom
    # bi tvrdnja iz obrisanog dokumenta izgledala nepodržano.
    events = conn.execute(
        """
        SELECT e.id, string_agg(d.url_canonical, ' ' ORDER BY d.id), e.title_sr,
               e.summary_sr, coalesce(e.category, '')
        FROM events e
        JOIN event_documents ed ON ed.event_id = e.id
        JOIN documents d ON d.id = ed.document_id
        WHERE e.title_sr IS NOT NULL AND e.summarized_at >= e.updated_at
        GROUP BY e.id HAVING bool_and(d.content IS NOT NULL)
        ORDER BY e.id
        """
    ).fetchall()
    picked = random.Random(SEED).sample(events, min(SIZE, len(events)))
    texts = {str(row[0]): event_text(conn, row[0]) for row in picked}
    return [[*map(str, row), "", "", ""] for row in picked], texts, len(events)


def make() -> int:
    if OUT_CSV.exists() or OUT_META.exists():
        print(f"{OUT_CSV.name} ili {OUT_META.name} već postoji; obriši ručno.")
        return 1
    with connect(database_url()) as conn:
        rows, texts, total = review_rows(conn)
    with OUT_CSV.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(HEADER)
        writer.writerows(rows)
    OUT_META.write_text(json.dumps(texts, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"{len(rows)} sažetaka od {total} mogućih.")
    return 0


@dataclass(frozen=True)
class Result:
    n: int
    faithful: int
    serbian_mean: float

    @property
    def passes(self) -> bool:
        return self.faithful / self.n >= FAITHFUL_TARGET and self.serbian_mean >= SERBIAN_TARGET


def score(rows: Iterable[dict[str, str]]) -> Result:
    """Udeo vernih (bez nepodržane tvrdnje) i prosek ocena srpskog; svaki red mora biti ocenjen."""
    rows = list(rows)
    bad = [r["event_id"] for r in rows if r["unsupported_claim"] not in ("da", "ne")
           or r["serbian_quality"] not in ("1", "2", "3", "4", "5")]
    if bad or not rows:
        raise ValueError(f"neocenjeni ili neispravni redovi: {', '.join(bad) or 'nema redova'}")
    faithful = sum(r["unsupported_claim"] == "ne" for r in rows)
    mean = sum(int(r["serbian_quality"]) for r in rows) / len(rows)
    return Result(len(rows), faithful, mean)


@dataclass(frozen=True)
class Agreement:
    """Sudija (označio bar jednu tvrdnju) prema konačnoj oznaci vlasnika (`da`)."""

    both: int  # oba kažu da sažetak ima nepodržanu tvrdnju
    judge_only: int
    owner_only: int
    neither: int

    def line(self) -> str:
        flagged, owner = self.both + self.judge_only, self.both + self.owner_only
        return (f"Sudija prema vlasniku: označio {flagged}, od toga vlasnik `da` {self.both}; "
                f"vlasnik `da` {owner}, od toga sudija označio {self.both}; "
                f"slaganje {self.both + self.neither}/{sum(vars(self).values())}.")


def agreement(rows: Iterable[dict[str, str]], judge: dict[str, Any]) -> Agreement:
    """Samo događaji koje je sudija ocenio: neocenjen nije isto što i „bez nalaza“."""
    judged, claims = set(judge["judged"]), judge["claims"]
    counts = [0, 0, 0, 0]
    for r in rows:
        if r["event_id"] in judged:
            j, o = bool(claims.get(r["event_id"])), r["unsupported_claim"] == "da"
            counts[(0 if o else 1) if j else (2 if o else 3)] += 1
    return Agreement(*counts)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("make", "score"))
    if parser.parse_args().command == "make":
        return make()
    if not OUT_CSV.exists():
        print(f"{OUT_CSV.name} ne postoji; prvo `make`.")
        return 1
    with OUT_CSV.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    try:
        r = score(rows)
    except ValueError as exc:
        print(exc)
        return 1
    print("| Metrika | Rezultat | Cilj |\n| --- | --- | --- |")
    share = f"{r.faithful / r.n:.0%} ({r.faithful}/{r.n})"
    print(f"| Verni sažeci | {share} | ≥ {FAITHFUL_TARGET:.0%} |")
    print(f"| Ocena srpskog | {r.serbian_mean:.2f} | ≥ {SERBIAN_TARGET:.1f} |")
    print(f"\nKapija F4 (sažeci): {'prolazi' if r.passes else 'ne prolazi'}.")
    if JUDGE.exists():
        print(agreement(rows, json.loads(JUDGE.read_text(encoding="utf-8"))).line())
    return 0


if __name__ == "__main__":
    sys.exit(main())
