"""Predlog sudije za `summaries_review.csv`: tvrdnje koje izvor možda ne podržava (SPEC 13, F4).

Pokretanje (iz pipeline/):  uv run --env-file ../.env python ../eval/judge_summaries.py

Isti sudija, prompt i provera citata kao u blind testu (`judge_claims.py`). Izlaz je predlog,
ne oznaka: vlasnik i dalje upisuje `unsupported_claim` za svaki red (SPEC 0.6), a predlog vidi
tek posle svoje oznake. Rezultat je u `summaries_review_judge.json` (u .gitignore, jer citira
izvor); `summaries_review.py score` iz njega računa slaganje sudije sa vlasnikom.
"""

import argparse
import csv
import json
import sys
from collections.abc import Iterable
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from judge_claims import (
    JUDGE_MODEL,
    MAX_USD,
    PROMPTS,
    REASONING_EFFORT,
    Claim,
    DocOutputs,
    Judgement,
    judge_all,
)

from aitracker.budget import Budget
from aitracker.config import database_url, llm_settings
from aitracker.db import connect
from aitracker.llm.client import LLMClient

HERE = Path(__file__).parent
REVIEW_CSV = HERE / "summaries_review.csv"
REVIEW_META = HERE / "summaries_review_meta.json"
OUT = HERE / "summaries_review_judge.json"
LABEL = "A"  # prompt je pisan za više sažetaka; ovde je po jedan


def docs_for_review(rows: Iterable[dict[str, str]], texts: dict[str, str]) -> list[DocOutputs]:
    """Jedan sažetak po događaju, sa tekstom koji je model video."""
    return [DocOutputs(r["event_id"], texts[r["event_id"]],
                       {LABEL: f"{r['title_sr']}\n{r['summary_sr']}"}) for r in rows]


def by_event(rows: list[list[str]]) -> dict[str, list[dict[str, str]]]:
    """Redovi iz `judge_claims.verify` po događaju, bez kolone oznake."""
    claims: dict[str, list[dict[str, str]]] = {}
    for doc_id, _, claim, claim_ok, evidence, evidence_ok, reason in rows:
        claims.setdefault(doc_id, []).append({
            "claim": claim, "claim_verified": claim_ok, "evidence": evidence,
            "evidence_verified": evidence_ok, "reason": reason})
    return claims


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default=JUDGE_MODEL)
    parser.add_argument("--max-usd", type=Decimal, default=MAX_USD)
    args = parser.parse_args()
    if OUT.exists():
        print(f"{OUT.name} već postoji; obriši ručno.")
        return 1
    with REVIEW_CSV.open(encoding="utf-8", newline="") as handle:
        docs = docs_for_review(csv.DictReader(handle),
                               json.loads(REVIEW_META.read_text(encoding="utf-8")))
    _, api_key = llm_settings()
    now = datetime.now(UTC)
    with connect(database_url()) as conn:
        run_id = conn.execute(
            "INSERT INTO runs (started_at) VALUES (%s) RETURNING id", (now,)
        ).fetchone()[0]  # type: ignore[index]
        client = LLMClient(conn, Budget(conn, run_id, now), args.model, api_key, prompts=PROMPTS,
                           reasoning_effort=REASONING_EFFORT)

        def judge(doc: DocOutputs) -> list[Claim]:
            summaries = f'<sazetak oznaka="{LABEL}">\n{doc.outputs[LABEL]}\n</sazetak>'
            variables = {"source": doc.source, "summaries": summaries}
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
    # `judged` razlikuje „sudija nije našao ništa“ od „sudija nije ocenio“ (greška, budžet).
    OUT.write_text(json.dumps({
        "model": args.model, "status": result.status, "judged": result.judged,
        "claims": by_event(result.rows),
    }, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    flagged = len({r[0] for r in result.rows})
    print(f"Ocenjeno: {len(result.judged)}/{len(docs)}; sa predlogom: {flagged}; "
          f"neuspelih: {result.failed}; trošak {cost} USD")
    return 0


if __name__ == "__main__":
    sys.exit(main())
