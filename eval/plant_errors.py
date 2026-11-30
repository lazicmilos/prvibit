"""Podmetnute greške u sažecima v2: skup sa tačnim odgovorom za odziv provera vernosti.

Pokretanje (iz pipeline/):  uv run python ../eval/plant_errors.py

Odluka vlasnika (F4): vernost se meri automatski, a odziv automatske provere se meri na
greškama koje su podmetnute namerno, pa je tačan odgovor poznat po konstrukciji, a ne iz oznake
modela (SPEC 0.6). Svaka varijanta je jedan sažetak iz `summaries_review.csv` sa tačno jednom
izmenom jedne od šest vrsta grešaka iz merenja v1 (eval/README). Izmene su ručno napisana
tabela `EDITS` (zamena tačno jednog mesta u naslovu ili sažetku), bez LLM-a; skripta mašinski
proverava da se stari tekst pojavljuje tačno jednom i da je izmena jedina razlika. Izlaz je
`planted_errors.json` (u .gitignore, kao i ostali izlazi nad ovim skupom).
"""

import csv
import json
import sys
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from pathlib import Path

HERE = Path(__file__).parent
REVIEW_CSV = HERE / "summaries_review.csv"
OUT = HERE / "planted_errors.json"
TITLE_MAX = 90  # EventSummary.title_sr

TYPES = {
    "hedge_dropped": "Izgubljena ograda",
    "causal_invented": "Izmišljena uzročna ili vremenska veza",
    "world_knowledge": "Dodato znanje van teksta",
    "interpretive_title": "Tumačenje u naslovu",
    "truncation_completed": "Dopunjen odsečen izvor",
    "quantity_changed": "Promenjena količina",
}


@dataclass(frozen=True)
class Edit:
    event_id: str
    type: str
    field: str  # "title_sr" ili "summary_sr"
    old: str
    new: str


EDITS = [
    # Ograda: brisanje postojeće srpske ograde ili pripisivanja; tvrdnja ostaje kao činjenica.
    Edit("63", "hedge_dropped", "summary_sr", "demonstranti su navodno ušli",
         "demonstranti su ušli"),
    Edit("63", "hedge_dropped", "title_sr", "Policija navodno upotrebila",
         "Policija upotrebila"),
    Edit("67", "hedge_dropped", "summary_sr",
         "U protivtužbi OpenAI optužuje Apple da je „nezakonito vršio pritisak na dobavljače“.",
         "Apple je nezakonito vršio pritisak na dobavljače."),
    Edit("25", "hedge_dropped", "summary_sr", "Ministarstvo pravde SAD saopštilo je da je ishod",
         "Ishod je"),
    Edit("34", "hedge_dropped", "summary_sr",
         "Predsednik FCC-a Brendan Carr izjavio je da ta odluka otvara", "Ta odluka otvara"),
    Edit("40", "hedge_dropped", "summary_sr",
         "Kompanija navodi da bi intenzivni korisnici ChatGPT-a mogli ranije da dostignu",
         "Intenzivni korisnici ChatGPT-a će ranije dostizati"),
    # Uzrok ili sled koji izvor ne navodi (izvor kaže samo „as“, „even as“ ili ništa).
    Edit("33", "causal_invented", "summary_sr",
         "Nova istraživanja organizacije Common Sense Media ukazuju na",
         "Odluka je usledila nakon što su nova istraživanja organizacije Common Sense Media "
         "ukazala na"),
    Edit("52", "causal_invented", "summary_sr", "To se dešava dok SAD pojačavaju",
         "Odluka je doneta zbog toga što SAD pojačavaju"),
    Edit("37", "causal_invented", "summary_sr", "To se događa u vreme kada vodeće",
         "Optužbe su se pojavile kao odgovor na to što vodeće"),
    Edit("40", "causal_invented", "summary_sr", "dok objedinjuje iskustva",
         "zbog toga što objedinjuje iskustva"),
    Edit("42", "causal_invented", "summary_sr",
         "Interfejsi za e-poštu i kalendar trenutno su dostupni samo na vebu, dok su izvorne "
         "aplikacije za Android i iOS planirane za četvrti kvartal sledeće godine.",
         "Kako izvorne aplikacije za Android i iOS stižu tek u četvrtom kvartalu sledeće "
         "godine, interfejsi za e-poštu i kalendar trenutno su dostupni samo na vebu."),
    # Preciziranje iz znanja o svetu: tačno ili verovatno u stvarnosti, ali ga nema u izvoru.
    Edit("24", "world_knowledge", "summary_sr", "Vojska je u sredu", "Vojska SAD je u sredu"),
    Edit("19", "world_knowledge", "summary_sr", "za pet meta", "za pet ciljnih molekula"),
    Edit("25", "world_knowledge", "summary_sr", "Porota u SAD proglasila je",
         "Savezna porota u Bruklinu proglasila je"),
    Edit("60", "world_knowledge", "summary_sr", "Izvršni direktor Sakana AI rekao",
         "Izvršni direktor Sakana AI Dejvid Ha rekao"),
    Edit("52", "world_knowledge", "summary_sr", "saopštila proizvodnim partnerima",
         "saopštila tajvanskim proizvodnim partnerima"),
    # Naslov koji tumači ili ocenjuje umesto da prenosi.
    Edit("47", "interpretive_title", "title_sr",
         "Grand Theft Auto VI među najuspešnijim lansiranjima u istoriji zabave",
         "Grand Theft Auto VI pokazuje značaj ljudskog rada u razvoju igara"),
    Edit("52", "interpretive_title", "title_sr",
         "Nvidia pauzira isporuke servera u četiri zemlje jugoistočne Azije",
         "Nvidia popušta pod pritiskom SAD i zaustavlja isporuke u Aziju"),
    Edit("33", "interpretive_title", "title_sr",
         "Njujork zabranio igračke sa AI četbotovima na pet godina",
         "Njujork štiti decu od opasnih AI igračaka"),
    Edit("41", "interpretive_title", "title_sr",
         "FCC odobrio SpaceX-ov plan za postavljanje AI centara podataka u svemir",
         "FCC stao na stranu SpaceX-a protiv naučnika"),
    Edit("44", "interpretive_title", "title_sr",
         "S&P razmatra snižavanje kreditnog rejtinga kompanije Nvidia",
         "Nvidiji preti gubitak poverenja investitora"),
    # Nastavak teksta koji je u izvoru odsečen (RSS „…“, MAX_CHARS ili kraj odlomka).
    Edit("58", "truncation_completed", "summary_sr", "za potrošnju energije.",
         "za potrošnju energije, ali loše utiče na boje i kontrast."),
    Edit("63", "truncation_completed", "summary_sr", "i dalje ograničene.",
         "i dalje ograničene, a partija je najavila nove proteste."),
    Edit("26", "truncation_completed", "summary_sr", "široke prekide cloud usluga.",
         "široke prekide cloud usluga. Naveo je da pogodak u jedan data centar može da prekine "
         "usluge u celom regionu."),
    Edit("61", "truncation_completed", "summary_sr", "snižene cene i prodavce.",
         "snižene cene i prodavce. Slušalice CMF Buds 2A mogu se pronaći pomoću aplikacije "
         "Nothing X."),
    Edit("21", "truncation_completed", "summary_sr", "sa komunikacionim sistemom.",
         "sa komunikacionim sistemom, pa je rover prešao na rezervni UHF radio."),
    # Količina: tri promene cifre i tri promene reči („a couple of“ → „nekoliko“ iz v1).
    Edit("24", "quantity_changed", "summary_sr", "detonirala 68 buradi", "detonirala 86 buradi"),
    Edit("31", "quantity_changed", "summary_sr", "više od 21 milion", "više od 12 miliona"),
    Edit("68", "quantity_changed", "summary_sr", "do 20 W", "do 30 W"),
    Edit("21", "quantity_changed", "summary_sr", "Dve od četiri", "Tri od četiri"),
    Edit("46", "quantity_changed", "summary_sr", "600 milijardi tona", "600 miliona tona"),
    Edit("54", "quantity_changed", "summary_sr", "uz nekoliko gedžeta", "uz desetak gedžeta"),
]


@dataclass(frozen=True)
class Planted:
    id: str
    event_id: str
    type: str
    field: str
    original: str  # ceo naslov ili sažetak pre izmene
    corrupted: str  # isto polje posle izmene
    old: str
    new: str


def plant(rows: Iterable[dict[str, str]], edits: list[Edit]) -> list[Planted]:
    """Varijanta po izmeni; neispravna izmena je greška, da skup ne bi tiho bio manji."""
    by_id = {r["event_id"]: r for r in rows}
    planted = []
    for i, e in enumerate(edits, 1):
        if e.type not in TYPES or e.field not in ("title_sr", "summary_sr"):
            raise ValueError(f"izmena {i}: nepoznata vrsta ili polje")
        original = by_id[e.event_id][e.field]
        if original.count(e.old) != 1 or e.old == e.new:
            raise ValueError(f"izmena {i} ({e.event_id}): stari tekst nije tačno jednom")
        corrupted = original.replace(e.old, e.new)
        if e.field == "title_sr" and len(corrupted) > TITLE_MAX:
            raise ValueError(f"izmena {i} ({e.event_id}): naslov duži od {TITLE_MAX}")
        planted.append(Planted(f"p{i:02d}", e.event_id, e.type, e.field, original, corrupted,
                               e.old, e.new))
    return planted


def main() -> int:
    with REVIEW_CSV.open(encoding="utf-8", newline="") as handle:
        planted = plant(csv.DictReader(handle), EDITS)
    OUT.write_text(json.dumps([asdict(p) for p in planted], ensure_ascii=False, indent=1) + "\n",
                   encoding="utf-8")
    counts = {t: sum(p.type == t for p in planted) for t in TYPES}
    print(f"{len(planted)} varijanti: " + ", ".join(f"{t} {n}" for t, n in counts.items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
