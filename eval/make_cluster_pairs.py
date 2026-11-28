"""Šablon `cluster_pairs.csv`: 100 parova dokumenata za oznaku isti/različit događaj (SPEC 13).

Pokretanje (iz pipeline/):  uv run --env-file ../.env python ../eval/make_cluster_pairs.py

Parovi su dokumenti sa embeddingom objavljeni u razmaku do 72 h (prozor klasterisanja),
raspoređeni po slojevima kosinusne sličnosti oko verovatnog praga, da skup ne bude
trivijalan: oko pola iznad podrazumevanog praga 0,85 iz SPEC-a. Oznake upisuje vlasnik
(SPEC 0.6).

Sličnost ne ide u CSV, da ne sugeriše oznaku: ona je, sa odlomcima teksta za panel, u
`cluster_pairs_meta.json` (u .gitignore, jer sadrži tekst članaka, NFR-L-001).
"""

import csv
import json
import random
import sys
from collections.abc import Sequence
from datetime import timedelta
from pathlib import Path
from typing import Any

from aitracker.config import database_url
from aitracker.db import connect
from aitracker.embed import embed_text

HERE = Path(__file__).parent
OUT_CSV = HERE / "cluster_pairs.csv"
OUT_META = HERE / "cluster_pairs_meta.json"
SIZE = 100
SEED = 20261128
WINDOW = timedelta(hours=72)
# Slojevi sličnosti [donja, gornja), gušći oko verovatnog praga (README: šum je oko 0,80).
# Visokih sličnosti je malo, pa manjak tih slojeva dopunjuju niži.
BINS = ((0.75, 0.85), (0.85, 0.88), (0.88, 0.90), (0.90, 0.92), (0.92, 0.95), (0.95, 1.01))
EXCERPT = 400
HEADER = ["pair_id", "doc_a", "doc_b", "source_a", "source_b", "published_a", "published_b",
          "title_a", "title_b", "url_a", "url_b", "label", "notes"]
LABELS = ("isti", "razlicit")

Pair = tuple[int, int, float]


def stratify(pairs: Sequence[Pair], size: int, rng: random.Random) -> list[Pair]:
    """Isti broj parova iz svakog sloja; manjak jednog sloja dopunjuju ostali, redom."""
    buckets = [[p for p in pairs if lo <= p[2] < hi] for lo, hi in BINS]
    for bucket in buckets:
        rng.shuffle(bucket)
    picked: list[Pair] = []
    share = size // len(BINS)
    for bucket in buckets:
        picked += bucket[:share]
        del bucket[:share]
    rest = [p for bucket in buckets for p in bucket]
    rng.shuffle(rest)
    picked += rest[:size - len(picked)]
    rng.shuffle(picked)  # redosled ne otkriva sloj
    return picked


def main() -> int:
    if OUT_CSV.exists() or OUT_META.exists():
        print(f"{OUT_CSV.name} ili {OUT_META.name} već postoji; obriši ručno.")
        return 1
    with connect(database_url()) as conn:
        pairs: list[Pair] = conn.execute(
            """
            SELECT a.id, b.id, 1 - (a.embedding <=> b.embedding) FROM documents a
            JOIN documents b ON a.id < b.id
             AND abs(extract(epoch FROM coalesce(a.published_at, a.fetched_at)
                                     - coalesce(b.published_at, b.fetched_at))) <= %s
            WHERE a.embedding IS NOT NULL AND b.embedding IS NOT NULL
            """,
            (WINDOW.total_seconds(),),
        ).fetchall()
        picked = stratify(pairs, SIZE, random.Random(SEED))
        ids = sorted({d for a, b, _ in picked for d in (a, b)})
        docs: dict[int, dict[str, Any]] = {
            r[0]: {"source": r[1], "published": r[2], "title": r[3], "url": r[4],
                   "text": embed_text(r[3], r[5])}
            for r in conn.execute(
                "SELECT d.id, s.name, coalesce(d.published_at, d.fetched_at)::date::text, "
                "d.title, d.url_canonical, d.content FROM documents d "
                "JOIN sources s ON s.id = d.source_id WHERE d.id = ANY(%s)", (ids,))
        }
    rows, meta = [], {}
    for i, (a, b, sim) in enumerate(picked, 1):
        da, db = docs[a], docs[b]
        rows.append([str(i), str(a), str(b), da["source"], db["source"], da["published"],
                     db["published"], da["title"], db["title"], da["url"], db["url"], "", ""])
        meta[str(i)] = {"similarity": round(sim, 4),
                        "text_a": da["text"][:EXCERPT], "text_b": db["text"][:EXCERPT]}
    with OUT_CSV.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(HEADER)
        writer.writerows(rows)
    OUT_META.write_text(json.dumps(meta, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    for threshold in (0.85, 0.90):
        above = sum(sim >= threshold for _, _, sim in picked)
        print(f"iznad {threshold}: {above}, ispod: {len(rows) - above}")
    print(f"{len(rows)} parova od {len(pairs)} mogućih.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
