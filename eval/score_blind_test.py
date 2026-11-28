"""Zbirni rezultati blind testa po modelu, iz ocena vlasnika i ključa (SPEC 13, kapija F3).

Pokretanje (iz pipeline/):  uv run python ../eval/score_blind_test.py

Čita `blind_test.csv` (ocene vlasnika) i `blind_test_key.json`, i ispisuje Markdown tabelu za
README. Odbija da računa dok bilo koji sažetak nije ocenjen: delimičan rezultat bi se čitao kao
konačan. Ako postoji `blind_test_judge.csv`, ispisuje i koliko se sudija slaže sa vlasnikom.
"""

import csv
import json
import sys
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal

from blind_test import OUT_CSV, OUT_KEY
from judge_claims import OUT_JUDGE

FAITHFUL_TARGET = 0.90  # SPEC 13
QUALITY_TARGET = 4.0

Row = dict[str, str]


def validate(rows: Iterable[Row]) -> list[str]:
    """Problemi u ocenama; prazna lista znači da je sve ocenjeno."""
    problems = []
    for r in rows:
        where = f"dokument {r['doc_id']}, {r['label']}"
        if r["error"]:
            continue  # neuspeo poziv nema šta da se oceni; ulazi u kolonu neuspelih poziva
        if r["unsupported_claim"].strip().lower() not in ("da", "ne"):
            problems.append(f"{where}: unsupported_claim mora biti da/ne")
        if r["serbian_quality"].strip() not in ("1", "2", "3", "4", "5"):
            problems.append(f"{where}: serbian_quality mora biti 1–5")
    return problems


@dataclass
class ModelScore:
    model: str
    graded: int = 0
    faithful: int = 0
    quality_sum: int = 0
    failed: int = 0
    cost: Decimal = Decimal(0)

    @property
    def faithful_share(self) -> float:
        return self.faithful / self.graded if self.graded else 0.0

    @property
    def quality(self) -> float:
        return self.quality_sum / self.graded if self.graded else 0.0


def score(rows: Iterable[Row], mapping: dict[str, dict[str, str]],
          stats: dict[str, dict[str, str]]) -> list[ModelScore]:
    """Rezultat po modelu, najbolji prvi (udeo vernih, pa ocena srpskog, pa trošak)."""
    scores = {m: ModelScore(m, failed=int(s["failed"]), cost=Decimal(s["cost_usd"]))
              for m, s in stats.items()}
    for r in rows:
        if r["error"]:
            continue
        s = scores[mapping[r["doc_id"]][r["label"]]]
        s.graded += 1
        s.faithful += r["unsupported_claim"].strip().lower() == "ne"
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


def render(scores: list[ModelScore], agree: Agreement | None) -> str:
    lines = [
        "| Model | Verni sažeci | Srpski (prosek 1–5) | Neuspeli pozivi | Trošak (USD) |",
        "| --- | --- | --- | --- | --- |",
    ]
    for s in scores:
        ok = "✓" if s.faithful_share >= FAITHFUL_TARGET and s.quality >= QUALITY_TARGET else "✗"
        lines.append(f"| `{s.model}` {ok} | {_ratio(s.faithful, s.graded)} | {s.quality:.2f} "
                     f"| {s.failed} | {s.cost:.4f} |")
    lines.append("")
    lines.append(f"✓ = ispunjava cilj iz SPEC 13 (verni ≥ {FAITHFUL_TARGET:.0%}, "
                 f"srpski ≥ {QUALITY_TARGET}).")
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
    with OUT_CSV.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    if problems := validate(rows):
        print(f"Nije sve ocenjeno ({len(problems)}):")
        print("\n".join(f"  {p}" for p in problems[:20]))
        return 1
    key = json.loads(OUT_KEY.read_text(encoding="utf-8"))
    agree = None
    if OUT_JUDGE.exists():
        with OUT_JUDGE.open(encoding="utf-8", newline="") as handle:
            agree = agreement(rows, {(r["doc_id"], r["label"]) for r in csv.DictReader(handle)})
    print(render(score(rows, key["mapping"], key["stats"]), agree))
    return 0


if __name__ == "__main__":
    sys.exit(main())
