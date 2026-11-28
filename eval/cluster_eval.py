"""Preciznost i odziv klasterisanja na `cluster_pairs.csv` i izbor praga (SPEC 13, kapija F4).

Pokretanje (iz pipeline/):  uv run --env-file ../.env python ../eval/cluster_eval.py

Pozitivno = vlasnik je označio par kao `isti` događaj. Dva merenja:

1. Po parovima, za niz pragova: par je „spojen“ kad je kosinusna sličnost embeddinga ≥ prag.
   Brzo, ali nije ono što pipeline radi: on poredi dokument sa centroidom događaja.
2. Stvarno grupisanje sa izabranim pragom: `cluster_documents` nad svim dokumentima u bazi,
   u transakciji koja se poništava; par je spojen kad su oba dokumenta u istom događaju.
   Ovo je metrika kapije (P ≥ 0,90, R ≥ 0,80).

Predlog praga: najniži prag po parovima koji daje P ≥ 0,90; među njima najveći odziv.
"""

import argparse
import csv
import sys
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from aitracker.cluster import cluster_documents
from aitracker.config import ClusterConfig, database_url, load_ranking
from aitracker.db import Conn, connect

HERE = Path(__file__).parent
PAIRS = HERE / "cluster_pairs.csv"
P_TARGET, R_TARGET = 0.90, 0.80
THRESHOLDS = [round(0.80 + 0.01 * i, 2) for i in range(18)]  # 0,80 … 0,97


@dataclass(frozen=True)
class Counts:
    tp: int = 0
    fp: int = 0
    fn: int = 0

    @property
    def precision(self) -> float | None:
        return self.tp / (self.tp + self.fp) if self.tp + self.fp else None

    @property
    def recall(self) -> float | None:
        return self.tp / (self.tp + self.fn) if self.tp + self.fn else None


def count(decisions: Iterable[tuple[bool, bool]]) -> Counts:
    """(oznaka vlasnika `isti`, odluka sistema `spojen`) → TP, FP, FN."""
    tp = fp = fn = 0
    for same, merged in decisions:
        tp += same and merged
        fp += merged and not same
        fn += same and not merged
    return Counts(tp, fp, fn)


def suggest(labels: list[bool], sims: list[float]) -> float | None:
    """Prag sa najvećim odzivom među onima sa P ≥ 0,90; pri istom odzivu niži prag."""
    best: tuple[float, float] | None = None  # (odziv, -prag)
    for t in THRESHOLDS:
        c = count(zip(labels, (s >= t for s in sims), strict=True))
        if c.precision is not None and c.precision >= P_TARGET and c.recall is not None:
            key = (c.recall, -t)
            best = key if best is None or key > best else best
    return -best[1] if best else None


def _pct(x: float | None, c: Counts, positive: str) -> str:
    den = c.tp + (c.fp if positive == "p" else c.fn)
    return f"{x:.0%} ({c.tp}/{den})" if x is not None else "—"


def pairwise_table(labels: list[bool], sims: list[float]) -> str:
    lines = ["| Prag | Preciznost | Odziv |", "| --- | --- | --- |"]
    for t in THRESHOLDS:
        c = count(zip(labels, (s >= t for s in sims), strict=True))
        lines.append(f"| {t:.2f} | {_pct(c.precision, c, 'p')} | {_pct(c.recall, c, 'r')} |")
    return "\n".join(lines)


def end_to_end(conn: Conn, pairs: list[tuple[int, int, bool]], threshold: float) -> Counts:
    """Stvarno grupisanje svih dokumenata sa pragom; izmene u bazi se poništavaju."""
    params = ClusterConfig(enabled=True, window_hours=load_ranking().cluster.window_hours,
                           similarity=threshold)
    try:
        with conn.transaction():
            conn.execute("DELETE FROM event_documents")
            conn.execute("DELETE FROM events")
            # Najkasnije vreme dokumenta kao „sada“: svi događaji su u prozoru kao u
            # dnevnom radu, gde dokument stiže u roku od dana od objave.
            row = conn.execute(
                "SELECT max(coalesce(published_at, fetched_at)) FROM documents").fetchone()
            now = row[0] if row and row[0] else datetime.now(UTC)
            cluster_documents(conn, params, now)
            event: dict[int, int] = {doc: ev for doc, ev in conn.execute(
                "SELECT document_id, event_id FROM event_documents").fetchall()}
            result = count((same, event.get(a) is not None and event.get(a) == event.get(b))
                           for a, b, same in pairs)
            raise _Rollback(result)
    except _Rollback as done:
        return done.counts


class _Rollback(Exception):
    def __init__(self, counts: Counts) -> None:
        self.counts = counts


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prag", type=float, help="prag za stvarno grupisanje (inače predlog)")
    args = parser.parse_args()
    with PAIRS.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    if missing := [r["pair_id"] for r in rows if r["label"] not in ("isti", "razlicit")]:
        print(f"Neoznačeno {len(missing)} parova: {', '.join(missing[:20])}")
        return 1
    pairs = [(int(r["doc_a"]), int(r["doc_b"]), r["label"] == "isti") for r in rows]
    with connect(database_url()) as conn:
        sims = []
        for a, b, _ in pairs:
            row = conn.execute(
                "SELECT 1 - (x.embedding <=> y.embedding) FROM documents x, documents y "
                "WHERE x.id = %s AND y.id = %s", (a, b)).fetchone()
            if row is None or row[0] is None:
                print(f"Par {a}-{b}: dokument ili embedding ne postoji u ovoj bazi.")
                return 1
            sims.append(float(row[0]))
        labels = [same for _, _, same in pairs]
        print(f"Parova: {len(pairs)}, od toga `isti`: {sum(labels)}.\n")
        print("Po parovima (sličnost dokument–dokument):\n")
        print(pairwise_table(labels, sims))
        threshold = args.prag if args.prag is not None else suggest(labels, sims)
        if threshold is None:
            print(f"\nNijedan prag ne daje preciznost ≥ {P_TARGET:.0%}.")
            return 1
        c = end_to_end(conn, pairs, threshold)
    gate = (c.precision or 0) >= P_TARGET and (c.recall or 0) >= R_TARGET
    print(f"\nStvarno grupisanje, prag {threshold:.2f}: preciznost {_pct(c.precision, c, 'p')}, "
          f"odziv {_pct(c.recall, c, 'r')}. Kapija F4 (P ≥ {P_TARGET:.2f}, R ≥ {R_TARGET:.2f}): "
          f"{'prolazi' if gate else 'ne prolazi'}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
