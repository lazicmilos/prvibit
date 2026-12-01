# ADR-002: Kolona `events.summarized_at` za izmenjene događaje

Status: Prihvaćeno | Datum: 28.11.2026. | Autori: Miloš Lazić

## Kontekst

SPEC 10, korak 4.3 traži LLM sažetak „za nove ili izmenjene događaje“. Događaj se menja kad
mu klasterisanje pridruži dokument (`events.updated_at`). Šema iz SPEC 8 nema podatak o tome
kad je sažetak napravljen, pa se izmenjen događaj ne može razlikovati od već obrađenog.

## Odluka

Migracija `002` dodaje `events.summarized_at TIMESTAMPTZ` (NULL = nema sažetka). Korak
sažetaka obrađuje događaje sa `summarized_at IS NULL OR summarized_at < updated_at` i posle
sažetka upisuje `summarized_at = now` pokretanja. Isto se upisuje i kad izlaz ne prođe šemu:
poziv je plaćen, a ponavljanje istog teksta bi palo isto, pa se događaj ponovo obrađuje tek
kad se promeni. Tada se brišu i `title_sr`, `summary_sr`, `category` i veze sa modelima, jer
stari sažetak izmenjenog događaja ne opisuje nove dokumente; izuzetak je događaj već objavljen
u feedu (`feed_date`), koji zadržava objavljen sažetak.

Dopuna 30. 11. 2026 (SPEC 1.9, `rank.py`): uspešan nov sažetak objavljenog događaja menja
naslov, tekst i veze, ali ne `category`. Kategorija je osnov izbora za feed tog dana; nova bi
mogla biti `null` (uzak feed, `event_summary_v3`) ili kategorija koja je tog dana već puna
(`max_per_category`), pa bi objavljen feed naknadno prekršio SPEC 10.3.

## Razlozi

- Sa samo `title_sr IS NULL` događaj zadržava sažetak prvog dokumenta i kad mu se pridruže
  drugi izvori: tiha greška u objavljenom feedu. Sa pragom 0,95 je retka, posle praga iz F6
  nije.
- Jedna kolona, bez nove tabele; uslov se računa iz postojećeg `updated_at`.

## Posledice

- (+) Izmenjen događaj dobija nov sažetak, a veze sa modelima (`link.py`) se zamenjuju.
- (+) Neuspeo sažetak se ne plaća svaki dan.
- (−) Događaj sa neuspelim sažetkom (`summarized_at` postavljen, `title_sr` NULL) ostaje bez
  naslova dok se ne promeni; ne ulazi u feed jer nema kategoriju (SPEC 10.3). Za već objavljen
  događaj ostaje objavljen sažetak, koji ne pokriva dokumente pridružene posle objave.
- (−) Izmena šeme: SPEC 8 i `001_init.sql` više nisu cela šema; važi `001` + `002`.

## Razmotrene alternative

- **Sažetak samo kad je `title_sr IS NULL`:** odbačeno, gore opisana tiha greška.
- **Heš skupa dokumenata događaja:** tačnije od vremena, ali traži računanje i čuvanje heša;
  `updated_at` se već menja tačno kad i skup dokumenata.
