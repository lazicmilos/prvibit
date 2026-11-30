"""Poređenje modela za sažetke po broju ozbiljnih grešaka (SPEC 13, kapija F4).

Pokretanje (iz pipeline/):  uv run --env-file ../.env python ../eval/compare_models.py

Svaki model piše sažetke istih tekstova (`summaries_review_meta.json`) promptom pipeline-a;
dva sudije (`judge_claims_v2`) označavaju tvrdnje koje izvor ne podržava i svakoj daju vrstu.
Ozbiljnost određuje tabela `SEVERITY`, ne model: sitna je samo `prevod`. Isti sudije prvo idu
preko podmetnutih grešaka (`planted_errors.json`), čije mesto i vrsta su poznati po
konstrukciji: to meri koliko ozbiljnih grešaka sudije hvataju (odziv). Rezultat je u
`model_compare.json` (u .gitignore, jer citira izvor).
"""

import argparse
import csv
import json
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Literal

import psycopg
from faithfulness_eval import JUDGE2_EFFORT, JUDGE2_MODEL, Case, cases, judge_hit
from judge_claims import JUDGE_MODEL, PROMPTS, REASONING_EFFORT
from judge_summaries import LABEL, REVIEW_CSV, REVIEW_META
from plant_errors import OUT as PLANTED
from pydantic import BaseModel, ConfigDict, Field

from aitracker.budget import Budget, BudgetExceeded
from aitracker.config import database_url, llm_settings
from aitracker.db import Conn, connect
from aitracker.llm.client import LLMClient, LLMError, OutputTruncated
from aitracker.llm.schemas import EventSummary
from aitracker.summarize import PROMPT

HERE = Path(__file__).parent
OUT = HERE / "model_compare.json"
JUDGE_PROMPT = "judge_claims_v2"
MAX_USD = Decimal("2.00")
CALLS_PER_MONTH = 1000  # ~25–50 događaja dnevno (lokalni run: 69 događaja za 10 dana ingest-a)
# Kandidati do ~5 USD mesečno za sažetke (SPEC 3: budžet 5 USD za sve LLM korake). Bez modela
# iz porodica sudija (Google, Alibaba). `gpt-6.1-terra` je gornja referenca: staje u budžet
# samo uz malo dopune, ali kaže da li skuplji model uopšte smanjuje greške.
GENERATORS = (
    "openai/gpt-6-luna", "openai/gpt-6-luna-pro", "anthropic/claude-haiku-5.5",
    "deepseek/deepseek-v4.1-flash", "z-ai/glm-5.3-flashx", "openai/gpt-6.1-terra",
)
EFFORTS = ("none", "minimal", "low")  # prvi koji model prihvati
ErrorType = Literal["ograda", "uzrok", "cinjenica", "broj", "naslov", "prevod"]
SEVERITY: dict[str, str] = {"prevod": "sitna"}  # sve ostale vrste su ozbiljne
EXPECTED = {  # vrsta podmetnute greške → vrsta u `judge_claims_v2`
    "hedge_dropped": "ograda", "causal_invented": "uzrok", "world_knowledge": "cinjenica",
    "interpretive_title": "naslov", "truncation_completed": "cinjenica",
    "quantity_changed": "broj",
}


class TypedClaim(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: str = Field(min_length=1, max_length=1)
    claim: str = Field(min_length=1)
    evidence: str | None
    reason: str
    type: ErrorType


class TypedJudgement(BaseModel):
    model_config = ConfigDict(extra="forbid")
    claims: list[TypedClaim]


def serious(claim: dict[str, str]) -> bool:
    return SEVERITY.get(claim["type"], "ozbiljna") == "ozbiljna"


def _norm(text: str) -> str:
    return " ".join(text.split())


def checked(case: Case, claims: list[TypedClaim]) -> list[dict[str, str]]:
    """Tvrdnje sa mašinskom proverom citata, kao `judge_claims.verify`; tuđa oznaka otpada."""
    source = _norm(case.source)
    return [{"claim": c.claim, "type": c.type, "reason": c.reason,
             "claim_verified": "da" if _norm(c.claim) in _norm(case.text) else "ne",
             "evidence": c.evidence if c.evidence and _norm(c.evidence) in source else ""}
            for c in claims if c.label == LABEL]


@dataclass
class Spend:
    conn: Conn
    run_id: int

    def __call__(self) -> Decimal:
        row = self.conn.execute("SELECT cost_usd FROM runs WHERE id = %s",
                                (self.run_id,)).fetchone()
        assert row is not None
        return Decimal(row[0])


@dataclass
class Generated:
    model: str
    effort: str = ""
    cases: list[Case] = field(default_factory=list)
    failed: int = 0
    cost: Decimal = Decimal(0)  # samo nivo koji je prihvaćen, za procenu mesečnog troška
    probe_cost: Decimal = Decimal(0)  # odbijeni nivoi rezonovanja


def _effort_rejected(exc: LLMError) -> bool:
    """Greška zbog nivoa rezonovanja: provajder odbija parametar (HTTP 400) ili rezonovanje
    potroši MAX_TOKENS. Ostale greške (429, 5xx, šema) nisu razlog za drugi nivo."""
    return isinstance(exc, OutputTruncated) or str(exc) == "HTTP 400"


def generate(make: Callable[[str], LLMClient], model: str, clean: list[Case],
             spent: Callable[[], Decimal], over: Callable[[], bool]) -> Generated:
    """Sažeci modela za tekstove čistih slučajeva; prvi prihvaćen nivo rezonovanja važi za sve."""
    out = Generated(model)
    if not clean:
        return out
    probe_start = start = spent()
    for effort in EFFORTS:
        client = make(effort)
        start = spent()
        try:
            first, _ = client.complete_json(PROMPT, {"text": clean[0].source}, EventSummary)
        except LLMError as exc:
            print(f"  {model} / {effort}: {exc}")
            if _effort_rejected(exc):
                continue
        else:
            out.effort = effort
        break
    out.probe_cost = start - probe_start
    if not out.effort:
        out.failed = len(clean)
        out.probe_cost = spent() - probe_start
        return out
    for i, case in enumerate(clean):
        if i and over():
            print(f"  {model}: granica troška, napisano {len(out.cases)}")
            break
        try:
            s = first if i == 0 else client.complete_json(
                PROMPT, {"text": case.source}, EventSummary)[0]
        except (LLMError, psycopg.DataError) as exc:
            print(f"  {model} {case.event_id}: {type(exc).__name__}")
            out.failed += 1
            continue
        out.cases.append(Case(f"{model}:{case.event_id}", case.event_id, case.source,
                              f"{s.title_sr}\n{s.summary_sr}", s.title_sr, s.summary_sr))
    out.cost = spent() - start
    return out


def judge(client: LLMClient, docs: list[Case],
          over: Callable[[], bool]) -> dict[str, list[dict[str, str]] | None]:
    """Tvrdnje po slučaju; None kad sudija nije odgovorio (nije isto što i „bez nalaza“)."""
    result: dict[str, list[dict[str, str]] | None] = {}
    for doc in docs:
        if over():
            print(f"  sudija {client.model}: granica troška")
            break
        summaries = f'<sazetak oznaka="{LABEL}">\n{doc.text}\n</sazetak>'
        try:
            claims = client.complete_json(JUDGE_PROMPT, {"source": doc.source,
                                                         "summaries": summaries},
                                          TypedJudgement)[0].claims
        # DataError: vrednost koju baza (keš) ne prima, npr. NUL u tekstu (kao `judge_all`).
        except (LLMError, psycopg.DataError) as exc:
            print(f"  sudija {client.model}, {doc.id}: {type(exc).__name__}")
            result[doc.id] = None
            continue
        result[doc.id] = checked(doc, claims)
    return result


Verdicts = dict[str, dict[str, list[dict[str, str]] | None]]  # sudija → slučaj → tvrdnje


def union(verdicts: Verdicts, case_id: str) -> list[dict[str, str]] | None:
    # Slučaj koji sudija nije stigao da oceni (granica troška) je isto što i „nije odgovorio“.
    found = [v.get(case_id) for v in verdicts.values()]
    if all(f is None for f in found):
        return None
    return [c for f in found if f for c in f]


def calibration(variants: list[Case], verdicts: Verdicts) -> dict[str, list[int]]:
    """Po vrsti podmetnute greške: [ukupno, uhvaćeno ozbiljnom tvrdnjom, vrsta pogođena]."""
    table: dict[str, list[int]] = {}
    for case in variants:
        row = table.setdefault(case.type, [0, 0, 0])
        row[0] += 1
        claims = union(verdicts, case.id) or []
        hits = [c for c in claims if judge_hit(case, [c])]
        row[1] += any(serious(c) for c in hits)
        row[2] += any(c["type"] == EXPECTED[case.type] for c in hits)
    return table


def model_row(gen: Generated, verdicts: Verdicts, total: int) -> dict[str, object]:
    judged = [c for c in gen.cases if union(verdicts, c.id) is not None]
    claims = {c.id: union(verdicts, c.id) or [] for c in judged}
    monthly = (gen.cost / max(len(gen.cases), 1)) * CALLS_PER_MONTH
    return {
        "model": gen.model, "effort": gen.effort, "written": len(gen.cases), "total": total,
        "judged": len(judged),
        "serious": sum(any(serious(x) for x in v) for v in claims.values()),
        "any": sum(bool(v) for v in claims.values()),
        "usd_30": str(gen.cost.quantize(Decimal("0.0001"))),
        "usd_probe": str(gen.probe_cost.quantize(Decimal("0.0001"))),
        "usd_month": str(monthly.quantize(Decimal("0.01"))),
    }


def render(cal: dict[str, list[int]], rows: list[dict[str, object]]) -> str:
    lines = ["Sudije na podmetnutim greškama (ozbiljna tvrdnja na izmenjenom mestu; vrsta tačna):",
             "", "| Vrsta | Uhvaćeno | Vrsta tačna |", "| --- | --- | --- |"]
    for t, (n, hit, typed) in cal.items():
        lines.append(f"| {t} | {hit}/{n} | {typed}/{n} |")
    n_all, hit_all = sum(v[0] for v in cal.values()), sum(v[1] for v in cal.values())
    lines += [f"| **ukupno** | **{hit_all}/{n_all}** | |", "",
              "| Model | Sa ozbiljnom greškom | Sa bilo kojom | Napisano | USD/30 | USD/mesec |",
              "| --- | --- | --- | --- | --- | --- |"]
    for r in sorted(rows, key=lambda r: (int(str(r["serious"])), Decimal(str(r["usd_month"])))):
        lines.append(f"| {r['model']} | {r['serious']}/{r['judged']} | {r['any']}/{r['judged']} | "
                     f"{r['written']}/{r['total']} | {r['usd_30']} | {r['usd_month']} |")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models", nargs="*", default=list(GENERATORS))
    parser.add_argument("--max-usd", type=Decimal, default=MAX_USD)
    args = parser.parse_args()
    if OUT.exists():
        print(f"{OUT.name} već postoji; obriši ručno.")
        return 1
    if not PLANTED.exists():
        print(f"{PLANTED.name} ne postoji; prvo plant_errors.py.")
        return 1
    with REVIEW_CSV.open(encoding="utf-8", newline="") as handle:
        variants, clean = cases(csv.DictReader(handle),
                                json.loads(REVIEW_META.read_text(encoding="utf-8")),
                                json.loads(PLANTED.read_text(encoding="utf-8")))
    _, api_key = llm_settings()
    now = datetime.now(UTC)
    with connect(database_url()) as conn:
        run_id = conn.execute(
            "INSERT INTO runs (started_at) VALUES (%s) RETURNING id", (now,)
        ).fetchone()[0]  # type: ignore[index]
        budget, spent = Budget(conn, run_id, now), Spend(conn, run_id)
        judges = {
            "judge1": LLMClient(conn, budget, JUDGE_MODEL, api_key, prompts=PROMPTS,
                                reasoning_effort=REASONING_EFFORT),
            "judge2": LLMClient(conn, budget, JUDGE2_MODEL, api_key, prompts=PROMPTS,
                                reasoning_effort=JUDGE2_EFFORT),
        }
        status, generated = "failed", list[Generated]()
        verdicts: Verdicts = {k: {} for k in judges}

        def over() -> bool:
            return bool(spent() >= args.max_usd)

        def maker(model: str) -> Callable[[str], LLMClient]:
            return lambda effort: LLMClient(conn, budget, model, api_key, reasoning_effort=effort)

        try:
            for name, client in judges.items():
                print(f"{name}: podmetnute greške")
                verdicts[name] |= judge(client, variants, over)
            for model in args.models:
                if over():
                    break
                print(f"{model}: sažeci")
                gen = generate(maker(model), model, clean, spent, over)
                generated.append(gen)
                for name, client in judges.items():
                    verdicts[name] |= judge(client, gen.cases, over)
            status = "partial" if over() else "ok"
            if over():
                print(f"Prekinuto: granica od {args.max_usd} USD")
        except BudgetExceeded as exc:
            print(f"Prekinuto: {exc}")
            status = "partial"
        finally:
            conn.execute("UPDATE runs SET finished_at = now(), status = %s WHERE id = %s",
                         (status, run_id))
        cost = spent()
    cal = calibration(variants, verdicts)
    rows = [model_row(g, verdicts, len(clean)) for g in generated]
    OUT.write_text(json.dumps({
        "status": status, "cost_usd": str(cost), "judges": [JUDGE_MODEL, JUDGE2_MODEL],
        "calibration": cal, "models": rows,
        "summaries": {c.id: {"title": c.title, "summary": c.summary,
                             "claims": union(verdicts, c.id)}
                      for g in generated for c in g.cases},
        "planted": {c.id: union(verdicts, c.id) for c in variants},
    }, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print()
    print(render(cal, rows))
    print(f"\nStatus: {status}; trošak {cost} USD")
    return 0


if __name__ == "__main__":
    sys.exit(main())
