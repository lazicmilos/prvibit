"""Provera sažetka pre objave: sudija označava tvrdnje koje izvor ne podržava (ADR-003).

Sudija svakoj tvrdnji daje vrstu greške, a ozbiljnost određuje tabela `SEVERITY`, ne model:
sitna je samo `prevod` (neodređena reč ili količina prevedena nepreciznije). Odziv sudije je
izmeren na podmetnutim greškama poznate vrste (eval/README: 31/32 sam, 32/32 unija dva sudije).
"""

from aitracker.llm.client import LLMClient, ValidationFailed
from aitracker.llm.schemas import EventSummary, JudgedClaim, Verdict

PROMPT = "judge_claims_v2"
LABEL = "A"  # prompt je pisan za više sažetaka; ovde je uvek jedan
SEVERITY = {"prevod": "sitna"}  # sve ostale vrste su ozbiljne


def is_serious(claim: JudgedClaim) -> bool:
    return SEVERITY.get(claim.type, "ozbiljna") == "ozbiljna"


def serious_claims(judge: LLMClient, text: str, summary: EventSummary) -> list[JudgedClaim]:
    """Ozbiljne tvrdnje u naslovu i sažetku; prazna lista znači da sažetak sme da se objavi."""
    summaries = f'<sazetak oznaka="{LABEL}">\n{summary.title_sr}\n{summary.summary_sr}\n</sazetak>'
    verdict, _ = judge.complete_json(PROMPT, {"source": text, "summaries": summaries}, Verdict)
    # Tvrdnja sa tuđom oznakom ne sme tiho da otpadne: to bi objavilo neproveren sažetak.
    if any(c.label != LABEL for c in verdict.claims):
        raise ValidationFailed(f"sudija je vratio oznaku koja nije „{LABEL}“")
    return [c for c in verdict.claims if is_serious(c)]


def describe(claims: list[JudgedClaim]) -> str:
    """Spisak za prompt ponovnog pisanja: tvrdnja i razlog, bez citata izvora."""
    return "\n".join(f"- „{c.claim}“: {c.reason}" for c in claims)
