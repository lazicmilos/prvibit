"""Odziv automatske provere vernosti na podmetnutim greškama i nalazi nad čistim sažecima v2.

Pokretanje (iz pipeline/):
    uv run python ../eval/plant_errors.py
    uv run --env-file ../.env python ../eval/faithfulness_eval.py

Tri proverivača: deterministične provere (`aitracker.faithfulness`), sudija 1
(`judge_claims.JUDGE_MODEL`) i sudija 2 iz treće porodice (ni OpenAI, autor sažetaka, ni Google,
sudija 1, ni Anthropic, autor koda). Oba sudije dobijaju isti prompt `judge_claims_v1` i istu
proveru citata (`judge_claims.verify`). Pogodak na varijanti iz `planted_errors.json`:

- deterministične provere: nalaz koga nema na originalu (izmena je jedina razlika);
- sudija: doslovna tvrdnja koja preklapa izmenjeno mesto (kod brisanja, koja ga obuhvata);
  tvrdnja koja nije doslovna računa se samo ako sadrži umetnut tekst. Tvrdnja o drugom delu
  sažetka nije pogodak, jer sudija možda prijavljuje grešku koja je bila i u originalu.

Ispisuje Markdown tabelu za eval/README; tvrdnje i citati idu u `faithfulness_eval.json` (u
.gitignore, citira izvor). Granica troška za celo pokretanje je MAX_USD, preko reda u `runs`.
"""

import argparse
import csv
import json
import sys
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from judge_claims import (
    JUDGE_MODEL,
    PROMPTS,
    REASONING_EFFORT,
    Claim,
    DocOutputs,
    Judgement,
    JudgeResult,
    judge_all,
)
from judge_summaries import LABEL, REVIEW_CSV, REVIEW_META
from plant_errors import OUT as PLANTED
from plant_errors import TYPES

from aitracker.budget import Budget
from aitracker.config import database_url, llm_settings
from aitracker.db import connect
from aitracker.faithfulness import Finding, check
from aitracker.llm.client import LLMClient

HERE = Path(__file__).parent
OUT = HERE / "faithfulness_eval.json"
# Qwen4 Max (Alibaba): najjači model treće porodice koji dozvoljava isključeno rezonovanje, cena
# po tokenu ~0,7× sudije 1, podržava `response_format`. Prvi izbor, `mistralai/mistral-large-4-0`,
# odbija `none` (HTTP 400), a sa `low` i `minimal` rezonovanje potroši ceo MAX_TOKENS
# (OutputTruncated na 5 od 6 proba poziva). DeepSeek je izostavljen jer je bio kandidat u blind
# testu.
JUDGE2_MODEL = "qwen/qwen4-max"
JUDGE2_EFFORT = "none"
MAX_USD = Decimal("1.00")
CHECKERS = ("det", "judge1", "judge2")


@dataclass(frozen=True)
class Case:
    """Jedan sažetak za proveru: podmetnuta varijanta ili čist sažetak v2."""

    id: str
    event_id: str
    source: str
    text: str  # „naslov\nsažetak“, tačno kako ga vidi sudija
    title: str
    summary: str
    type: str = ""  # vrsta podmetnute greške; prazno za čist sažetak
    original: str = ""  # „naslov\nsažetak“ pre izmene


def _norm(text: str) -> str:
    return " ".join(text.split())


def cases(rows: Iterable[dict[str, str]], texts: dict[str, str],
          planted: list[dict[str, str]]) -> tuple[list[Case], list[Case]]:
    """Podmetnute varijante i čisti sažeci, sa tekstom izvora koji je model video."""
    by_id = {r["event_id"]: r for r in rows}
    clean = [Case(f"c{e}", e, texts[e], f"{r['title_sr']}\n{r['summary_sr']}", r["title_sr"],
                  r["summary_sr"]) for e, r in by_id.items()]
    variants = []
    for p in planted:
        fields = {**by_id[p["event_id"]], p["field"]: p["corrupted"]}
        base = by_id[p["event_id"]]
        variants.append(Case(p["id"], p["event_id"], texts[p["event_id"]],
                             f"{fields['title_sr']}\n{fields['summary_sr']}", fields["title_sr"],
                             fields["summary_sr"], p["type"],
                             f"{base['title_sr']}\n{base['summary_sr']}"))
    return variants, clean


def edit_span(original: str, corrupted: str) -> tuple[int, int]:
    """Izmenjen deo `corrupted` (posle `_norm`) kao [početak, kraj); prazan kod brisanja."""
    a, b = _norm(original), _norm(corrupted)
    start = 0
    while start < min(len(a), len(b)) and a[start] == b[start]:
        start += 1
    end = 0
    while end < min(len(a), len(b)) - start and a[-1 - end] == b[-1 - end]:
        end += 1
    return start, len(b) - end


def judge_hit(case: Case, claims: list[dict[str, str]]) -> bool:
    """Da li neka tvrdnja sudije pogađa izmenjeno mesto varijante."""
    text = _norm(case.text)
    start, end = edit_span(case.original, case.text)
    inserted = text[start:end]
    for c in claims:
        claim = _norm(c["claim"])
        at = text.find(claim) if c["claim_verified"] == "da" else -1
        if at < 0:
            if len(inserted) >= 3 and inserted in claim:
                return True
            continue
        if end > start:
            overlaps = at < end and at + len(claim) > start
        else:
            overlaps = at <= start <= at + len(claim)  # brisanje: tvrdnja obuhvata mesto
        if overlaps:
            return True
    return False


def findings_of(case: Case) -> list[Finding]:
    return check(case.source, case.title, case.summary)


def det_hit(case: Case) -> bool:
    """Nalaz koga nema na originalu: nastao je zbog izmene, jer je ona jedina razlika."""
    title, summary = case.original.split("\n", 1)
    before = set(check(case.source, title, summary))
    return bool(set(findings_of(case)) - before)


def by_doc(result: JudgeResult) -> dict[str, list[dict[str, str]]]:
    """Tvrdnje iz `judge_claims.verify` po slučaju; ocenjen slučaj bez tvrdnji ima praznu listu."""
    claims: dict[str, list[dict[str, str]]] = {d: [] for d in result.judged}
    for doc_id, _, claim, claim_ok, evidence, evidence_ok, reason in result.rows:
        claims.setdefault(doc_id, []).append({
            "claim": claim, "claim_verified": claim_ok, "evidence": evidence,
            "evidence_verified": evidence_ok, "reason": reason})
    return claims


Hits = dict[str, dict[str, bool | None]]  # slučaj → proverivač → pogodak (None = nije ocenjen)


def planted_hits(variants: list[Case], judged: dict[str, dict[str, list[dict[str, str]]]]) -> Hits:
    hits: Hits = {}
    for v in variants:
        row: dict[str, bool | None] = {"det": det_hit(v)}
        for name in ("judge1", "judge2"):
            claims = judged[name].get(v.id)
            row[name] = None if claims is None else judge_hit(v, claims)
        hits[v.id] = row
    return hits


def clean_flags(clean: list[Case], judged: dict[str, dict[str, list[dict[str, str]]]]) -> Hits:
    flags: Hits = {}
    for c in clean:
        row: dict[str, bool | None] = {"det": bool(findings_of(c))}
        for name in ("judge1", "judge2"):
            claims = judged[name].get(c.id)
            row[name] = None if claims is None else bool(claims)
        flags[c.id] = row
    return flags


def _cell(values: list[bool | None]) -> str:
    rated = [v for v in values if v is not None]
    return f"{sum(rated)}/{len(rated)}" if rated else "–"


def _union(row: dict[str, bool | None]) -> bool:
    return any(row[c] for c in CHECKERS)


def render(variants: list[Case], hits: Hits, flags: Hits, models: tuple[str, str]) -> str:
    """Markdown: odziv po vrsti i proverivaču, pa broj označenih čistih sažetaka."""
    lines = [f"| Vrsta greške | Determ. | Sudija 1 (`{models[0]}`) | Sudija 2 (`{models[1]}`) "
             "| Unija |", "| --- | --- | --- | --- | --- |"]
    groups = [(TYPES[t], [v.id for v in variants if v.type == t]) for t in TYPES]
    for name, ids in [*groups, ("**Ukupno**", [v.id for v in variants])]:
        if ids:
            cells = [_cell([hits[i][c] for i in ids]) for c in CHECKERS]
            lines.append(f"| {name} | " + " | ".join(cells)
                         + f" | {_cell([_union(hits[i]) for i in ids])} |")
    ids = list(flags)
    cells = [_cell([flags[i][c] for i in ids]) for c in CHECKERS]
    lines.append("| Čisti v2: označeno sažetaka | " + " | ".join(cells)
                 + f" | {_cell([_union(flags[i]) for i in ids])} |")
    return "\n".join(lines)


def run_judges(client: LLMClient, docs: list[Case], spent: Callable[[], Decimal],
               max_usd: Decimal) -> JudgeResult:
    def judge(doc: DocOutputs) -> list[Claim]:
        # Isti zapis kao judge_summaries.py, pa čisti sažeci kod sudije 1 dolaze iz keša.
        summaries = f'<sazetak oznaka="{LABEL}">\n{doc.outputs[LABEL]}\n</sazetak>'
        variables = {"source": doc.source, "summaries": summaries}
        return client.complete_json("judge_claims_v1", variables, Judgement)[0].claims

    outputs = [DocOutputs(c.id, c.source, {LABEL: c.text}) for c in docs]
    return judge_all(outputs, judge, spent, max_usd)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--judge2", default=JUDGE2_MODEL)
    parser.add_argument("--judge2-effort", default=JUDGE2_EFFORT)
    parser.add_argument("--docs", type=int, default=0, help="samo prvih N iz oba skupa (proba)")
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
    if args.docs:
        variants, clean = variants[:args.docs], clean[:args.docs]
    models = (JUDGE_MODEL, args.judge2)
    _, api_key = llm_settings()
    now = datetime.now(UTC)
    results: dict[str, list[JudgeResult]] = {"judge1": [], "judge2": []}
    with connect(database_url()) as conn:
        run_id = conn.execute(
            "INSERT INTO runs (started_at) VALUES (%s) RETURNING id", (now,)
        ).fetchone()[0]  # type: ignore[index]
        budget = Budget(conn, run_id, now)
        clients = {
            "judge1": LLMClient(conn, budget, models[0], api_key, prompts=PROMPTS,
                                reasoning_effort=REASONING_EFFORT),
            "judge2": LLMClient(conn, budget, models[1], api_key, prompts=PROMPTS,
                                reasoning_effort=args.judge2_effort),
        }

        def spent() -> Decimal:
            row = conn.execute("SELECT cost_usd FROM runs WHERE id = %s", (run_id,)).fetchone()
            assert row is not None
            return Decimal(row[0])

        status = "failed"
        try:
            # Granica važi za celo pokretanje: svaki korak dobija ono što je ostalo.
            for label, docs in (("podmetnute", variants), ("čisti", clean)):
                for name, client in clients.items():
                    print(f"{name} ({client.model}), {label}")
                    results[name].append(run_judges(client, docs, spent, args.max_usd - spent()))
            status = ("ok" if all(r.status == "ok" for rs in results.values() for r in rs)
                      else "partial")
        finally:
            conn.execute("UPDATE runs SET finished_at = now(), status = %s WHERE id = %s",
                         (status, run_id))
        cost = spent()
    judged = {name: {k: v for r in rs for k, v in by_doc(r).items()}
              for name, rs in results.items()}
    hits, flags = planted_hits(variants, judged), clean_flags(clean, judged)
    OUT.write_text(json.dumps(_report(variants + clean, hits | flags, judged, models, status,
                                      cost), ensure_ascii=False, indent=1) + "\n",
                   encoding="utf-8")
    print()
    print(render(variants, hits, flags, models))
    failed = {name: sum(r.failed for r in rs) for name, rs in results.items()}
    print(f"\nStatus: {status}; neuspelih poziva: {failed}; trošak {cost} USD")
    for c in CHECKERS:
        missed = [v.id for v in variants if hits[v.id][c] is False]
        unrated = [v.id for v in variants if hits[v.id][c] is None]
        print(f"Promašeno ({c}): {', '.join(missed) or 'ništa'}"
              + (f"; nije ocenjeno: {', '.join(unrated)}" if unrated else ""))
    return 0


def _report(all_cases: list[Case], hits: Hits, judged: dict[str, dict[str, list[dict[str, str]]]],
            models: tuple[str, str], status: str, cost: Decimal) -> dict[str, Any]:
    """Sadržaj `faithfulness_eval.json`: po slučaju nalazi svih proverivača i pogodak."""
    return {
        "judges": {"judge1": models[0], "judge2": models[1]}, "status": status,
        "cost_usd": str(cost),
        "cases": {c.id: {
            "event_id": c.event_id, "type": c.type, "hit": hits[c.id],
            "det": [asdict(f) for f in findings_of(c)],
            "judge1": judged["judge1"].get(c.id), "judge2": judged["judge2"].get(c.id),
        } for c in all_cases},
    }


if __name__ == "__main__":
    sys.exit(main())
