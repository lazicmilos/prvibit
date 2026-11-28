"""Provera LLM ekstrakcije polja modela nad svim parovima dopune (SPEC 13, kapija F3).

Popis, ne uzorak: dopuna nalazi nekoliko parova (model, najava) mesečno, pa se proverava
svaka vrednost koju LLM izvuče. Vrednost je tačna kad je zvanična najava navodi za taj model
i taj trenutak; skripta predlaže doslovan citat, a presudu za svaku vrednost upisuje
proverilac (kolona `checked_by`).

    uv run --env-file ../.env python ../eval/extraction_check.py extract
    uv run python ../eval/extraction_check.py score

`extract` piše `models_extraction.csv` (odbija da pregazi postojeći), `score` ispisuje
Markdown tabelu. Presude: `podržano` (vrednost je u tekstu), `netačno` (tekst navodi drugu
vrednost), `izmišljeno` (tekst ne navodi vrednost; po pravilu 2 prompta trebalo je `null`).
"""

import argparse
import csv
import re
import sys
from collections.abc import Iterable
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from aitracker.budget import Budget
from aitracker.config import database_url, llm_settings
from aitracker.db import connect
from aitracker.enrich import PROMPT, find_pairs
from aitracker.llm.client import LLMClient, LLMError
from aitracker.llm.schemas import ModelFields

HERE = Path(__file__).parent
OUT = HERE / "models_extraction.csv"
FIELDS = ("org", "released_at", "params_b", "context_window", "price_in", "price_out",
          "license", "open_weights")
HEADER = ["model", "url", "field", "value", "verdict", "quote", "checked_by", "notes"]
# `quote` je predlog skripte (prazno = nije nađen); `verdict` i `checked_by` upisuje proverilac.
VERDICTS = ("podržano", "netačno", "izmišljeno")
CONTEXT = 90  # znakova citata sa svake strane pogotka
MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august",
          "september", "october", "november", "december")


def _num(x: float) -> str:
    """Broj kako ga tekst piše: bez suvišnih nula (1.0 → 1, 0.50 → 0.5)."""
    return f"{x:.6f}".rstrip("0").rstrip(".")


def forms(field: str, value: Any) -> list[str]:
    """Regularni izrazi za načine na koje najava piše vrednost; prazno = samo ručno."""
    if field in ("org", "license"):
        return [re.escape(str(value).lower())]
    if field == "open_weights":
        # Samo `true` ima prepoznatljiv izraz; `false` traži rečenicu, pa ide ručno.
        return [r"open[\s-]weights?", r"weights (?:are|is) (?:now )?(?:available|open)",
                r"download (?:the )?weights"] if value is True else []
    if field == "released_at":
        d = value if isinstance(value, date) else date.fromisoformat(str(value))
        month = MONTHS[d.month - 1]
        return [re.escape(d.isoformat()),
                rf"{month[:3]}[a-z]*\.? {d.day},? {d.year}",
                rf"{d.day} {month[:3]}[a-z]* {d.year}"]
    n = float(value)
    unit = r"[\s-]?"
    out: list[str] = []
    if field == "context_window":
        out.append(re.escape(f"{int(n):,}"))
        out.append(rf"(?<![\d.,]){int(n)}(?![\d,])")
        for k in (1000, 1024):
            if n % k == 0:
                out.append(rf"(?<![\d.]){_num(n / k)}{unit}k\b")
        for m in (1_000_000, 1_048_576):
            if n % (m / 4) == 0:  # 1M, 1.25M, 1.5M, 2M …
                out.append(rf"(?<![\d.]){_num(n / m)}{unit}(?:m\b|million)")
    elif field == "params_b":
        out.append(rf"(?<![\d.]){_num(n)}{unit}(?:b\b|billion)")
        if n >= 1000:
            out.append(rf"(?<![\d.]){_num(n / 1000)}{unit}(?:t\b|trillion)")
        if n < 1:
            out.append(rf"(?<![\d.]){_num(n * 1000)}{unit}(?:m\b|million)")
    else:  # cene u USD po 1M tokena
        # „$1“ ne sme da pogodi „$1.50“: iza broja ne sme cifra ni decimalni deo.
        out.append(rf"\$\s?{re.escape(_num(n))}(?![\d]|[.,]\d)")
        out.append(rf"\$\s?{re.escape(f'{n:.2f}')}(?![\d])")
    return out


def ground(field: str, value: Any, text: str) -> str:
    """Doslovan citat iz teksta koji navodi vrednost, ili prazno ako ga skripta ne nađe."""
    flat = " ".join(text.split())
    low = flat.lower()
    for pattern in forms(field, value):
        if m := re.search(pattern, low):
            start, end = max(m.start() - CONTEXT, 0), min(m.end() + CONTEXT, len(flat))
            return flat[start:end]
    return ""


def rows_for(model: str, url: str, fields: ModelFields, text: str) -> list[list[str]]:
    rows = []
    for f in FIELDS:
        value = getattr(fields, f)
        if value is None:
            continue
        quote = ground(f, value, text)
        # Citat je predlog: broj u tekstu ne znači da važi za ovaj model i ovaj trenutak
        # (izmereno: uvodna i kasnija cena). Presudu upisuje onaj ko proveri.
        rows.append([model, url, f, str(value).lower() if isinstance(value, bool) else str(value),
                     "", quote, "", ""])
    return rows


def score(rows: Iterable[dict[str, str]]) -> tuple[dict[str, dict[str, int]], list[str]]:
    """Broj presuda po polju i spisak neproverenih redova."""
    counts: dict[str, dict[str, int]] = {}
    missing = []
    for r in rows:
        if r["verdict"] not in VERDICTS:
            missing.append(f"{r['model']} / {r['field']} = {r['value']}")
            continue
        per = counts.setdefault(r["field"], dict.fromkeys(VERDICTS, 0))
        per[r["verdict"]] += 1
    return counts, missing


def render(counts: dict[str, dict[str, int]], pairs: int) -> str:
    lines = ["| Polje | Vrednosti | Tačno | Netačno | Izmišljeno |",
             "| --- | --- | --- | --- | --- |"]
    total = dict.fromkeys(VERDICTS, 0)
    for f in FIELDS:
        if f not in counts:
            continue
        c = counts[f]
        n = sum(c.values())
        for v in VERDICTS:
            total[v] += c[v]
        lines.append(f"| `{f}` | {n} | {c['podržano']} | {c['netačno']} | {c['izmišljeno']} |")
    n = sum(total.values())
    share = f"{total['podržano'] / n:.0%}" if n else "—"
    lines.append(f"| **ukupno** | {n} | {total['podržano']} ({share}) | {total['netačno']} "
                 f"| {total['izmišljeno']} |")
    gate = n > 0 and total["podržano"] / n >= 0.95 and total["izmišljeno"] == 0
    lines += ["", f"Parova (model, najava): {pairs}. Kapija F3 (≥ 95% tačnih, 0 izmišljenih): "
              f"{'prolazi' if gate else 'ne prolazi'}."]
    return "\n".join(lines)


def extract() -> int:
    if OUT.exists():
        print(f"{OUT.name} već postoji; obriši ručno za novo pokretanje.")
        return 1
    model, api_key = llm_settings()
    now = datetime.now(UTC)
    rows: list[list[str]] = []
    with connect(database_url()) as conn:
        run_id = conn.execute(
            "INSERT INTO runs (started_at) VALUES (%s) RETURNING id", (now,)
        ).fetchone()[0]  # type: ignore[index]
        client = LLMClient(conn, Budget(conn, run_id, now), model, api_key)
        status = "failed"
        try:
            pairs = find_pairs(conn)
            for _, name, _, url, text in pairs:
                print(f"{name} | {url}")
                try:
                    fields, _ = client.complete_json(
                        PROMPT, {"name": name, "text": text}, ModelFields)
                except LLMError as exc:
                    print(f"  greška: {type(exc).__name__}")
                    rows.append([name, url, "*", "", "", "", "", type(exc).__name__])
                    continue
                rows += rows_for(name, url, fields, text)
            status = "ok"
        finally:
            conn.execute("UPDATE runs SET finished_at = now(), status = %s WHERE id = %s",
                         (status, run_id))
    with OUT.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(HEADER)
        writer.writerows(rows)
    quoted = sum(1 for r in rows if r[5])
    print(f"{len(pairs)} parova, {len(rows)} vrednosti; citat predložen za {quoted}. "
          "Presude upisuje proverilac.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("extract", "score"))
    args = parser.parse_args()
    if args.command == "extract":
        return extract()
    with OUT.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    counts, missing = score(r for r in rows if r["field"] != "*")
    if missing:
        print(f"Neprovereno ({len(missing)}):")
        print("\n".join(f"  {m}" for m in missing))
        return 1
    print(render(counts, len({(r["model"], r["url"]) for r in rows})))
    return 0


if __name__ == "__main__":
    sys.exit(main())
