"""Pred-provera vernosti blind testa: sudija označava tvrdnje koje izvor ne podržava (SPEC 13).

Pokretanje (iz pipeline/):  uv run --env-file ../.env python ../eval/judge_claims.py

Sudija je model koji nije kandidat ni iz porodice autora koda, i ne vidi ključ. Njegov izlaz je
predlog, ne oznaka: skripta piše poseban fajl `blind_test_judge.csv` i nikad ne dira kolone
koje popunjava vlasnik (SPEC 0.6). Svaka tvrdnja mora biti doslovan deo sažetka, a citat iz
izvora doslovan deo izvora; to proverava skripta, ne sudija.
"""

import argparse
import csv
import json
import sys
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import psycopg
from blind_test import OUT_CSV
from pydantic import BaseModel, ConfigDict, Field

from aitracker.budget import Budget, BudgetExceeded
from aitracker.config import database_url, llm_settings
from aitracker.db import connect
from aitracker.llm.client import LLMClient, LLMError

HERE = Path(__file__).parent
OUT_JUDGE = HERE / "blind_test_judge.csv"
PROMPTS = HERE / "prompts"
JUDGE_MODEL = "google/gemini-4-carbon"
MAX_USD = Decimal("0.50")
# Sudija ne dozvoljava isključeno rezonovanje; `low` ostavlja dovoljno od MAX_TOKENS za izlaz.
REASONING_EFFORT = "low"
OUT_META = HERE / "blind_test_judge_meta.json"  # sudija, status i dokumenti koje je ocenio
JUDGE_HEADER = ["doc_id", "label", "claim", "claim_verified", "evidence", "evidence_verified",
                "reason"]


class Claim(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: str = Field(min_length=1, max_length=1)
    claim: str = Field(min_length=1)
    evidence: str | None
    reason: str


class Judgement(BaseModel):
    model_config = ConfigDict(extra="forbid")
    claims: list[Claim]


@dataclass(frozen=True)
class DocOutputs:
    doc_id: str
    source: str
    outputs: dict[str, str]  # oznaka → „naslov\nsažetak“; neuspeli pozivi se izostavljaju


def _norm(text: str) -> str:
    return " ".join(text.split())


def group(rows: Iterable[dict[str, str]]) -> list[DocOutputs]:
    """Redovi blind_test.csv po dokumentu, redom kojim se pojavljuju."""
    docs: dict[str, DocOutputs] = {}
    for row in rows:
        doc = docs.setdefault(row["doc_id"], DocOutputs(row["doc_id"], row["source_text"], {}))
        if not row["error"]:
            doc.outputs[row["label"]] = f"{row['title_sr']}\n{row['summary_sr']}"
    return [d for d in docs.values() if d.outputs]


def render_summaries(doc: DocOutputs) -> str:
    return "\n\n".join(f'<sazetak oznaka="{label}">\n{text}\n</sazetak>'
                       for label, text in sorted(doc.outputs.items()))


def verify(doc: DocOutputs, claims: list[Claim]) -> tuple[list[list[str]], int]:
    """Redovi za izlazni CSV i broj tvrdnji bez oznake koja postoji.

    Tvrdnja koja nije doslovan deo sažetka ostaje, sa `claim_verified = ne`: sudija ju je
    prepričao, ali ju je prijavio, pa se sažetak i dalje računa kao označen. Citat koji nije
    doslovan deo izvora se briše. Odbacuje se samo tvrdnja čija oznaka ne postoji, jer je
    nije moguće pripisati nijednom sažetku.
    """
    rows, dropped = [], 0
    source = _norm(doc.source)
    for c in claims:
        output = doc.outputs.get(c.label)
        if output is None:
            dropped += 1
            continue
        verified = _norm(c.claim) in _norm(output)
        evidence = c.evidence if c.evidence and _norm(c.evidence) in source else ""
        rows.append([doc.doc_id, c.label, c.claim, "da" if verified else "ne", evidence,
                     "da" if evidence else "ne", c.reason])
    return rows, dropped


Judge = Callable[[DocOutputs], list[Claim]]


@dataclass
class JudgeResult:
    rows: list[list[str]]
    judged: list[str] = field(default_factory=list)  # dokumenti za koje sudija ima odgovor
    dropped: int = 0
    failed: int = 0
    status: str = "ok"


def judge_all(docs: list[DocOutputs], judge: Judge, spent: Callable[[], Decimal],
              max_usd: Decimal = MAX_USD) -> JudgeResult:
    result = JudgeResult(rows=[])
    start = spent()
    try:
        for i, doc in enumerate(docs, 1):
            if spent() - start >= max_usd:
                result.status = "partial"
                print(f"Prekinuto: dostignuta granica od {max_usd} USD")
                break
            print(f"[{i}/{len(docs)}] dokument {doc.doc_id}")
            try:
                rows, dropped = verify(doc, judge(doc))
            # DataError: vrednost koju baza (keš) ne prima, npr. NUL u tekstu.
            except (LLMError, psycopg.DataError) as exc:
                print(f"  greška: {type(exc).__name__}")
                result.failed += 1
                result.status = "partial"
                continue
            result.rows += rows
            result.judged.append(doc.doc_id)
            result.dropped += dropped
    except BudgetExceeded as exc:
        result.status = "partial"
        print(f"Prekinuto: {exc}")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default=JUDGE_MODEL)
    parser.add_argument("--docs", type=int, default=0, help="samo prvih N dokumenata (proba)")
    parser.add_argument("--max-usd", type=Decimal, default=MAX_USD)
    args = parser.parse_args()
    if OUT_JUDGE.exists() or OUT_META.exists():
        print(f"{OUT_JUDGE.name} ili {OUT_META.name} već postoji; obriši ručno.")
        return 1
    with OUT_CSV.open(encoding="utf-8", newline="") as handle:
        docs = group(csv.DictReader(handle))
    if args.docs:
        docs = docs[:args.docs]
    _, api_key = llm_settings()
    now = datetime.now(UTC)
    with connect(database_url()) as conn:
        run_id = conn.execute(
            "INSERT INTO runs (started_at) VALUES (%s) RETURNING id", (now,)
        ).fetchone()[0]  # type: ignore[index]
        client = LLMClient(conn, Budget(conn, run_id, now), args.model, api_key, prompts=PROMPTS,
                           reasoning_effort=REASONING_EFFORT)

        def judge(doc: DocOutputs) -> list[Claim]:
            variables = {"source": doc.source, "summaries": render_summaries(doc)}
            return client.complete_json("judge_claims_v1", variables, Judgement)[0].claims

        def spent() -> Decimal:
            row = conn.execute("SELECT cost_usd FROM runs WHERE id = %s", (run_id,)).fetchone()
            assert row is not None
            return Decimal(row[0])

        status = "failed"
        try:
            result = judge_all(docs, judge, spent, args.max_usd)
            status = result.status
        finally:
            conn.execute("UPDATE runs SET finished_at = now(), status = %s WHERE id = %s",
                         (status, run_id))
        cost = spent()
    with OUT_JUDGE.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(JUDGE_HEADER)
        writer.writerows(result.rows)
    # Bez spiska ocenjenih dokumenata rezultat ne bi znao da je dokument bez oznaka zapravo
    # neocenjen (greška, budžet, --docs), pa bi ga računao kao veran.
    OUT_META.write_text(json.dumps({
        "model": args.model, "status": result.status, "judged": result.judged,
        "dropped_unattributed": result.dropped,
    }, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    flagged = {(r[0], r[1]) for r in result.rows}
    unverified = sum(r[3] == "ne" for r in result.rows)
    print(f"Ocenjeno dokumenata: {len(result.judged)}/{len(docs)}; sažetaka sa bar jednom "
          f"tvrdnjom: {len(flagged)}; tvrdnji: {len(result.rows)} (nije doslovan citat: "
          f"{unverified}); bez postojeće oznake: {result.dropped}; neuspelih poziva: "
          f"{result.failed}; trošak {cost} USD")
    return 0


if __name__ == "__main__":
    sys.exit(main())
