"""Deterministične provere vernosti sažetka prema izvoru, bez LLM-a (eval/README, kapija F4).

Tri provere hvataju vrste grešaka nađene u merenju v1: izgubljenu ogradu, broj kog nema u
izvoru i uzročnu ili vremensku vezu koju izvor ne pravi. Provere su grube (rečnik, ne smisao):
nalaz znači „proveri ovo“, a izostanak nalaza ne znači da je sažetak veran. Čiste funkcije, da
bi kasnije mogle da postanu ograda u pipeline-u; za sada ih koristi samo `eval/`.
"""

import re
from dataclasses import dataclass
from decimal import Decimal

# Ograda koja tvrdnju ostavlja neproverenom („navodno“); broji se, jer je v1 izgubio jednu od dve.
_REPORTIVE_EN = re.compile(
    r"\b(allegedly|alleged|reportedly|purportedly|supposedly|rumou?red)\b", re.IGNORECASE)
_REPORTIVE_SR = re.compile(
    r"\b(navodn\w*|navodi se|kako se navodi|tvrdi se|prema navodima|nezvanično)\b",
    re.IGNORECASE)
# Pripisivanje tvrdnje nekome („prema“, „kaže“); dovoljno je da sažetak ima bilo koju ogradu.
_ATTRIBUTION_EN = re.compile(
    r"\b(according to|claims?|claimed|claiming|accus(?:e|es|ed|ing|ations?)|said|says|told)\b",
    re.IGNORECASE)
_ANY_HEDGE_SR = re.compile(
    r"\b(navod\w*|prema|tvrd\w*|optuž\w*|rekao|rekla|rekli|kaže|kažu|izjavi\w*|saopšt\w*|"
    r"naveo|navela|naveli|navelo|smatra\w*)\b", re.IGNORECASE)

# Uzrok i sled se proveravaju odvojeno: „zbog“ ne opravdava engleski „after“ i obrnuto.
_CAUSAL_SR = re.compile(
    r"\b(zbog|usled|jer|stoga|zato|kao rezultat|kao posledic\w*|uzrokova\w*|prouzrokova\w*|"
    r"dovel\w*|doveo|doveli)\b", re.IGNORECASE)
_CAUSAL_EN = re.compile(
    r"\b(because|due to|owing to|as a result|result(?:s|ed)? (?:in|from)|therefore|thus|hence|"
    r"consequently|caus(?:e|es|ed|ing)|led to|leads? to|stems? from|thanks to|since|why|"
    r"reasons?)\b", re.IGNORECASE)
_SEQUENCE_SR = re.compile(
    r"\b(nakon (?:što|toga|čega)|posle (?:što|toga|čega)|usledi\w*|kao odgovor\w*|"
    r"kao reakcij\w*)\b", re.IGNORECASE)
_SEQUENCE_EN = re.compile(
    r"\b(after|following|in response|in reaction|in the wake|then|later|since|prompted|"
    r"subsequent(?:ly)?)\b", re.IGNORECASE)

_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
_EN_WORDS = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve".split())}
_EN_WORD = re.compile(r"\b(" + "|".join(_EN_WORDS) + r")\b", re.IGNORECASE)
_SENTENCE = re.compile(r"(?<=[.!?])\s+|\n+")


@dataclass(frozen=True)
class Finding:
    kind: str  # "hedge", "number" ili "connective"
    fragment: str  # deo sažetka ili naslova; kod ograde prazno, jer nedostaje upravo ograda
    reason: str  # kratko, na srpskom


def hedges(source: str, text: str) -> list[Finding]:
    """Ograda iz izvora koje nema u sažetku i naslovu (`text`)."""
    findings = []
    reportive = _REPORTIVE_EN.findall(source)
    kept = len(_REPORTIVE_SR.findall(text))
    if len(reportive) > kept:
        words = ", ".join(sorted({w.lower() for w in reportive}))
        findings.append(Finding("hedge", "", f"izvor ima ogradu tipa „navodno“ ({words}) "
                                f"{len(reportive)}×, sažetak {kept}×"))
    attributed = _ATTRIBUTION_EN.search(source)
    if attributed and not _ANY_HEDGE_SR.search(text):
        findings.append(Finding("hedge", "", f"izvor pripisuje tvrdnju („{attributed[0]}“), "
                                "a sažetak nema nijednu ogradu ni pripisivanje"))
    return findings


def _values(token: str) -> set[Decimal]:
    """Moguće vrednosti broja: „9.700“ i „9,700“ su 9700 (ili 9,7), „4,4“ i „4.4“ su 4,4."""
    parts = re.split(r"[.,]", token)
    if len(parts) == 1:
        return {Decimal(token)}
    values = set()
    if all(len(p) == 3 for p in parts[1:]):
        values.add(Decimal("".join(parts)))  # separator hiljada
    if len(set(re.findall(r"[.,]", token))) == 2 or len(parts) == 2:
        values.add(Decimal("".join(parts[:-1]) + "." + parts[-1]))  # poslednji je decimalni
    if not values:  # npr. verzija „3.1.4“: isti zapis u izvoru daje istu vrednost
        values.add(Decimal("".join(parts)))
    return {v.normalize() for v in values}


def _source_values(source: str) -> set[Decimal]:
    values = {v for token in _NUMBER.findall(source) for v in _values(token)}
    return values | {Decimal(_EN_WORDS[w.lower()]) for w in _EN_WORD.findall(source)}


def numbers(source: str, text: str) -> list[Finding]:
    """Svaki broj iz sažetka i naslova mora postojati u izvoru, i godina."""
    known = _source_values(source)
    missing = dict.fromkeys(t for t in _NUMBER.findall(text) if not _values(t) & known)
    return [Finding("number", token, f"broja {token} nema u izvoru") for token in missing]


def _sentences(text: str) -> list[str]:
    return [s for s in _SENTENCE.split(text) if s.strip()]


def connectives(source: str, text: str) -> list[Finding]:
    """Uzročna ili vremenska veza u sažetku kad izvor nema nijedan veznik te vrste."""
    findings = []
    for serbian, english, name in ((_CAUSAL_SR, _CAUSAL_EN, "uzročnu"),
                                   (_SEQUENCE_SR, _SEQUENCE_EN, "vremensku")):
        if english.search(source):
            continue
        for sentence in _sentences(text):
            if marker := serbian.search(sentence):
                findings.append(Finding("connective", sentence, f"„{marker[0]}“ uvodi {name} "
                                        "vezu, a izvor nema nijedan veznik te vrste"))
    return findings


def check(source: str, title: str, summary: str) -> list[Finding]:
    """Sve tri provere nad naslovom i sažetkom."""
    text = f"{title}\n{summary}"
    return hedges(source, text) + numbers(source, text) + connectives(source, text)
