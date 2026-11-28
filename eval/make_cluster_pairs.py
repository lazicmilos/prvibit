"""Šablon `cluster_pairs.csv`: 100 parova dokumenata za oznaku isti/različit događaj (SPEC 13).

Pokretanje (iz pipeline/):  uv run --env-file ../.env python ../eval/make_cluster_pairs.py

Parovi su dokumenti sa embeddingom **različitih izvora** objavljeni u razmaku do 72 h (prozor
klasterisanja), raspoređeni po slojevima kosinusne sličnosti oko verovatnog praga, da skup ne
bude trivijalan: oko pola iznad podrazumevanog praga 0,85 iz SPEC-a. Isti događaj sa dva
sajta je ono što grupisanje treba da spoji; parovi istog izvora su skoro uvek ista tema, pa
ih uzima samo `--isti-izvor` (tako je napravljen skup od 28. 11. 2026). Oznake upisuje
vlasnik (SPEC 0.6).

Uzorak po slojevima bira baza, pa u memoriju ulazi najviše 100 parova po sloju, a ne svi
mogući parovi.

Sličnost ne ide u CSV, da ne sugeriše oznaku: ona je, sa odlomcima teksta za panel, u
`cluster_pairs_meta.json` (u .gitignore, jer sadrži tekst članaka, NFR-L-001).
"""

import argparse
import csv
import json
import random
import sys
from collections.abc import Sequence
from datetime import timedelta
from pathlib import Path
from typing import Any

from aitracker.config import database_url
from aitracker.db import Conn, connect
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


def candidate_pairs(conn: Conn, same_source: bool = False) -> tuple[list[Pair], int]:
    """Do SIZE parova iz svakog sloja (deterministički, po heš redosledu) i broj parova u slojevima.

    SIZE po sloju je dovoljno da `stratify` dopuni manjak bilo kog sloja.
    """
    edges = [lo for lo, _ in BINS] + [BINS[-1][1]]
    rows = conn.execute(
        """
        WITH pairs AS (
          SELECT a.id AS a, b.id AS b, 1 - (a.embedding <=> b.embedding) AS sim
          FROM documents a JOIN documents b ON a.id < b.id
           AND abs(extract(epoch FROM coalesce(a.published_at, a.fetched_at)
                                   - coalesce(b.published_at, b.fetched_at))) <= %(window)s
           AND (%(same_source)s OR a.source_id <> b.source_id)
          WHERE a.embedding IS NOT NULL AND b.embedding IS NOT NULL
        ), binned AS (
          SELECT a, b, sim, width_bucket(sim, %(edges)s::float8[]) AS bin FROM pairs
        ), ranked AS (
          SELECT *, row_number() OVER (
            PARTITION BY bin ORDER BY md5(a || '-' || b || %(seed)s), a, b) AS rn,
            count(*) OVER () AS n
          FROM binned WHERE bin BETWEEN 1 AND %(bins)s
        )
        SELECT a, b, sim, n FROM ranked WHERE rn <= %(size)s ORDER BY bin, rn
        """,
        {"window": WINDOW.total_seconds(), "same_source": same_source, "edges": edges,
         "seed": str(SEED), "bins": len(BINS), "size": SIZE},
    ).fetchall()
    return [(a, b, float(sim)) for a, b, sim, _ in rows], int(rows[0][3]) if rows else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--isti-izvor", action="store_true",
                        help="uzima i parove dokumenata istog izvora")
    args = parser.parse_args()
    if OUT_CSV.exists() or OUT_META.exists():
        print(f"{OUT_CSV.name} ili {OUT_META.name} već postoji; obriši ručno.")
        return 1
    with connect(database_url()) as conn:
        candidates, total = candidate_pairs(conn, args.isti_izvor)
        picked = stratify(candidates, SIZE, random.Random(SEED))
        ids = sorted({d for a, b, _ in picked for d in (a, b)})
        docs: dict[int, dict[str, Any]] = {
            r[0]: {"source": r[1], "published": r[2], "title": r[3], "url": r[4],
                   "purged": r[5], "text": embed_text(r[3], r[6])}
            for r in conn.execute(
                "SELECT d.id, s.name, coalesce(d.published_at, d.fetched_at)::date::text, "
                "d.title, d.url_canonical, d.content IS NULL, d.content FROM documents d "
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
    print(f"{len(rows)} parova od {total} mogućih u slojevima.")
    if purged := sum(d["purged"] for d in docs.values()):
        # NFR-L-001: tekst se briše 7 dana posle obrade, pa je odlomak tada samo naslov.
        print(f"{purged} od {len(docs)} dokumenata nema tekst (obrisan); za njih je odlomak "
              "samo naslov, pa par treba proveriti preko URL-a.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
