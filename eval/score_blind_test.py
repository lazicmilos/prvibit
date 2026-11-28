"""Zbirni rezultati blind testa po modelu, iz ocena vlasnika i ključa (SPEC 13, kapija F3).

Pokretanje (iz pipeline/):  uv run python ../eval/score_blind_test.py

Čita `blind_test.csv` (ocene vlasnika) i `blind_test_key.json`, i ispisuje Markdown tabelu za
README. Odbija da računa dok bilo koji sažetak nije ocenjen: delimičan rezultat bi se čitao kao
konačan. Ako postoji `blind_test_judge.csv`, ispisuje i koliko se sudija slaže sa vlasnikom.

Skraćen postupak (odluka vlasnika, SPEC 13):  ... score_blind_test.py --vernost sudija --srpski 10
vernost daju oznake sudije za sve redove, a srpski vlasnik za prvih N dokumenata u fajlu.
"""

import argparse
import csv
import json
import sys
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal

from blind_test import OUT_CSV, OUT_KEY
from judge_claims import OUT_JUDGE, OUT_META

FAITHFUL_TARGET = 0.90  # SPEC 13
QUALITY_TARGET = 4.0

Row = dict[str, str]


def first_docs(rows: Iterable[Row], n: int) -> set[str]:
    """Prvih `n` dokumenata redom iz fajla; redosled je nasumičan (blind_test.anonymize)."""
    return set(list(dict.fromkeys(r["doc_id"] for r in rows))[:n])


def unjudged_docs(rows: Iterable[Row], judged: set[str]) -> set[str]:
    """Dokumenti sa bar jednim izlazom koje sudija nije ocenio."""
    return {r["doc_id"] for r in rows if not r["error"]} - judged


def validate(rows: Iterable[Row], quality_docs: set[str] | None = None,
             owner_claims: bool = True) -> list[str]:
    """Problemi u ocenama; prazna lista znači da je ocenjeno sve što postupak traži.

    `quality_docs`: dokumenti za koje se traži ocena srpskog (None = svi). `owner_claims`:
    da li vlasnik daje i `unsupported_claim` (inače ih daje sudija).
    """
    problems = []
    for r in rows:
        where = f"dokument {r['doc_id']}, {r['label']}"
        if r["error"]:
            continue  # neuspeo poziv nema šta da se oceni; ulazi u kolonu neuspelih poziva
        if owner_claims and r["unsupported_claim"].strip().lower() not in ("da", "ne"):
            problems.append(f"{where}: unsupported_claim mora biti da/ne")
        rated = quality_docs is None or r["doc_id"] in quality_docs
        if rated and r["serbian_quality"].strip() not in ("1", "2", "3", "4", "5"):
            problems.append(f"{where}: serbian_quality mora biti 1–5")
    return problems


@dataclass
class ModelScore:
    model: str
    graded: int = 0
    faithful: int = 0
    rated: int = 0  # redovi sa ocenom srpskog; u skraćenom postupku manje od `graded`
    quality_sum: int = 0
    failed: int = 0
    cost: Decimal = Decimal(0)

    @property
    def faithful_share(self) -> float:
        return self.faithful / self.graded if self.graded else 0.0

    @property
    def quality(self) -> float:
        return self.quality_sum / self.rated if self.rated else 0.0


def score(rows: Iterable[Row], mapping: dict[str, dict[str, str]],
          stats: dict[str, dict[str, str]], judge_flags: set[tuple[str, str]] | None = None,
          quality_docs: set[str] | None = None) -> list[ModelScore]:
    """Rezultat po modelu, najbolji prvi (udeo vernih, pa ocena srpskog, pa trošak).

    Sa `judge_flags` vernost daje sudija (označen red = nepodržana tvrdnja), a ne vlasnik.
    """
    scores = {m: ModelScore(m, failed=int(s["failed"]), cost=Decimal(s["cost_usd"]))
              for m, s in stats.items()}
    for r in rows:
        if r["error"]:
            continue
        s = scores[mapping[r["doc_id"]][r["label"]]]
        s.graded += 1
        if judge_flags is None:
            s.faithful += r["unsupported_claim"].strip().lower() == "ne"
        else:
            s.faithful += (r["doc_id"], r["label"]) not in judge_flags
        if quality_docs is None or r["doc_id"] in quality_docs:
            s.rated += 1
            s.quality_sum += int(r["serbian_quality"])
    return sorted(scores.values(), key=lambda s: (-s.faithful_share, -s.quality, s.cost))


@dataclass(frozen=True)
class Agreement:
    """Sudija prema vlasniku; „pozitivno“ = sažetak ima nepodržanu tvrdnju."""

    tp: int
    fp: int
    fn: int
    tn: int


def agreement(rows: Iterable[Row], flagged: set[tuple[str, str]]) -> Agreement:
    tp = fp = fn = tn = 0
    for r in rows:
        if r["error"]:
            continue
        owner = r["unsupported_claim"].strip().lower() == "da"
        judge = (r["doc_id"], r["label"]) in flagged
        tp += owner and judge
        fp += judge and not owner
        fn += owner and not judge
        tn += not owner and not judge
    return Agreement(tp, fp, fn, tn)


def _ratio(num: int, den: int) -> str:
    return f"{num / den:.0%} ({num}/{den})" if den else "—"


def render(scores: list[ModelScore], agree: Agreement | None, judge_model: str = "") -> str:
    faithful_by = f"sudija `{judge_model}`" if judge_model else "vlasnik"
    lines = [
        f"| Model | Verni sažeci ({faithful_by}) | Srpski, prosek 1–5 (vlasnik) "
        "| Neuspeli pozivi | Trošak (USD) |",
        "| --- | --- | --- | --- | --- |",
    ]
    for s in scores:
        ok = "✓" if s.faithful_share >= FAITHFUL_TARGET and s.quality >= QUALITY_TARGET else "✗"
        lines.append(f"| `{s.model}` {ok} | {_ratio(s.faithful, s.graded)} "
                     f"| {s.quality:.2f} (n={s.rated}) | {s.failed} | {s.cost:.4f} |")
    lines.append("")
    lines.append(f"✓ = ispunjava cilj iz SPEC 13 (verni ≥ {FAITHFUL_TARGET:.0%}, "
                 f"srpski ≥ {QUALITY_TARGET}).")
    if judge_model:
        lines.append("Vernost je procena modela sudije bez provere čoveka: sudija je strog, pa "
                     "apsolutni udeo potcenjuje vernost; poređenje modela je pouzdanije od broja.")
    if agree is not None:
        lines += [
            "",
            "Sudija prema vlasniku (nepodržana tvrdnja):",
            f"- odziv: {_ratio(agree.tp, agree.tp + agree.fn)} sažetaka koje je vlasnik "
            "označio, sudija je našao",
            f"- preciznost: {_ratio(agree.tp, agree.tp + agree.fp)} oznaka sudije je vlasnik "
            "potvrdio",
        ]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vernost", choices=("vlasnik", "sudija"), default="vlasnik",
                        help="ko daje unsupported_claim")
    parser.add_argument("--srpski", type=int, default=0,
                        help="srpski je ocenjen samo za prvih N dokumenata (0 = svi)")
    args = parser.parse_args()
    with OUT_CSV.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    quality_docs = first_docs(rows, args.srpski) if args.srpski else None
    by_judge = args.vernost == "sudija"
    meta = json.loads(OUT_META.read_text(encoding="utf-8")) if OUT_META.exists() else None
    if OUT_JUDGE.exists() and meta is None:
        print(f"{OUT_JUDGE.name} nema {OUT_META.name}; pokreni judge_claims.py ponovo.")
        return 1
    if by_judge and meta is None:
        print(f"--vernost sudija traži {OUT_JUDGE.name}; pokreni judge_claims.py.")
        return 1
    judged = set(meta["judged"]) if meta else set()
    if by_judge and (unjudged := unjudged_docs(rows, judged)):
        # Dokument bez oznaka koji sudija nije ocenio bi se računao kao veran.
        print(f"Sudija nije ocenio {len(unjudged)} dokumenata sa izlazom: "
              f"{', '.join(sorted(unjudged))}. Pokreni judge_claims.py ponovo.")
        return 1
    if problems := validate(rows, quality_docs, owner_claims=not by_judge):
        print(f"Nije sve ocenjeno ({len(problems)}):")
        print("\n".join(f"  {p}" for p in problems[:20]))
        return 1
    key = json.loads(OUT_KEY.read_text(encoding="utf-8"))
    flagged = None
    if OUT_JUDGE.exists():
        with OUT_JUDGE.open(encoding="utf-8", newline="") as handle:
            flagged = {(r["doc_id"], r["label"]) for r in csv.DictReader(handle)}
    # Slaganje sa vlasnikom ima smisla samo kad je vlasnik davao oznake vernosti, i samo na
    # dokumentima koje je sudija ocenio.
    agree = (agreement([r for r in rows if r["doc_id"] in judged], flagged)
             if flagged is not None and not by_judge else None)
    scores = score(rows, key["mapping"], key["stats"], flagged if by_judge else None,
                   quality_docs)
    print(render(scores, agree, meta["model"] if by_judge and meta else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
