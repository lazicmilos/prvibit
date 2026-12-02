# AI Tracker (radni naziv)

Tracker AI modela i dnevni feed tech vesti na srpskom. Pipeline se pokreće jednom dnevno,
prikuplja podatke iz izvora, i (od faze F5) izvozi statički sajt. Specifikacija je u
[SPEC.md](SPEC.md), arhitektonske odluke u [docs/adr/](docs/adr/).

**Stanje:** F1 (ingest, deduplikacija) radi u produkciji; F2 (tracker modela) je prošao
kapiju; F3 (LLM obrada) ima rezultat blind testa i provere ekstrakcije i čeka potvrdu kapije.
Vesti i sajt dolaze u fazama F4–F5.

## Preduslovi

- [uv](https://docs.astral.sh/uv/) (sam instalira Python 3.12)
- Docker (za lokalni Postgres 16 sa `pgvector`)

## Pokretanje lokalno

```bash
docker compose up -d
```

```bash
cp .env.example .env
```

```bash
cd pipeline && uv sync
```

```bash
uv run --env-file ../.env python -m aitracker.run
```

Pokretanje primenjuje migracije, preuzima vesti i modele iz izvora u `config/sources.yaml`,
izvozi JSON za sajt u `web/public/data/` (SPEC 12.1) i upisuje red u tabelu `runs`. Ponovno
pokretanje ne pravi duplikate, a izvoz menja samo fajlove čiji se sadržaj promenio (uvek
`meta.json`).

Ako su postavljeni `LLM_MODEL` i `OPENROUTER_API_KEY`, pokretanje dopunjuje `NULL` polja modela
iz najava laboratorija (mesečni budžet 5 USD). Bez njih se korak preskače. U GitHub Actions ključ
je secret `OPENROUTER_API_KEY`, a model promenljiva repozitorijuma `LLM_MODEL`.

## Izbor LLM modela (blind test, F3)

Izabran je `openai/gpt-6-luna`. Test je urađen 28. 11. 2026: 30 dokumenata (15 najava
laboratorija, 15 vesti), tri kandidata, prompt `event_summary_v1`, mapiranje oznaka
nasumično za svaki dokument. Postupak je skraćen odlukom vlasnika (SPEC 13): vernost je
ocenio model sudija bez provere čoveka, a srpski vlasnik, na prvih 10 dokumenata.

| Model | Verni sažeci (sudija `google/gemini-4-carbon`) | Srpski, prosek 1–5 (vlasnik) | Neuspeli pozivi | Trošak 30 poziva (USD) |
| --- | --- | --- | --- | --- |
| `anthropic/claude-haiku-5.5` | 60% (18/30) | 4.20 (n=10) | 0 | 0.0088 |
| `openai/gpt-6-luna` | 60% (18/30) | 4.00 (n=10) | 0 | 0.0049 |
| `deepseek/deepseek-v4.1-flash` | 57% (17/30) | 3.80 (n=10) | 0 | 0.0067 |

**Obrazloženje.** Test ne razdvaja modele: vernost se razlikuje za jedan sažetak, a srpski
za manje od 0,5 poena na 10 ocena, što je u granicama šuma. Kad razlike nisu merljive,
pravilo postavljeno pre otvaranja ključa bira niži trošak, pa manje oznaka sudije. Po oba
je prvi `gpt-6-luna` (44% jeftiniji od Haiku-a; 13 oznaka sudije prema 17 i 17). Ocena
srpskog nije korišćena za izbor: tu je Haiku prvi, a kod pisao Claude, pa tesan izbor u
korist modela iste porodice ne bi bio uverljiv.

**Ograničenja.**

- Apsolutni udeo vernih nije merenje. Sudija je strog i označava i bezopasne stvari (npr.
  „tekst ne navodi da je SpaceX kompanija“), pa 60% ne znači da 40% sažetaka izmišlja.
  Da li bilo koji model ispunjava cilj od 90%, utvrđuje kapija F4 uz proveru vlasnika.
- Kod `gpt-6-luna` OpenRouter ne podržava `temperature`; ponovljivost se oslanja na keš.
- Izbor je reverzibilan: promenljiva `LLM_MODEL` (lokalno `.env`, u produkciji promenljiva
  repozitorijuma).

Postupak i skripte: [eval/README.md](eval/README.md).

## Embedding vesti

Korak posle ingest-a upisuje `documents.embedding` (384 dimenzije) za svaki dokument koji ga
nema, modelom `intfloat/multilingual-e5-small` na zakucanoj reviziji (SPEC 4). Model je ~470 MB
i preuzima se pri prvom pokretanju (u GitHub Actions jednom, pa iz keša); PyTorch je verzija
za CPU, ~1,3 GB okruženja. Ako se model ne učita, tok vesti se preskače, pokretanje je
`partial`, a tracker radi normalno. Testovi koriste lažni embedder i ne pristupaju mreži.

Kod e5 i nepovezani tekstovi imaju kosinusnu sličnost oko 0,80 (izmereno: 0,96 za istu vest,
0,80 za nepovezane). Merenje na 100 označenih parova nije našlo prag koji razdvaja isti
događaj od iste teme, pa grupisanje radi sa pragom 0,95, što je praktično isključeno: skoro
svaka vest je svoj događaj. Stavka je otvorena do F6 (SPEC 14, `eval/README.md`).

## Pregled sličnih imena modela

Model čije ime liči na postojeći model iste organizacije ne ulazi u tracker sam, nego u
`review_queue` (SPEC 10.1). Red se rešava ručno:

```bash
uv run --env-file ../.env python -m aitracker.review
```

Za svaku stavku biraš: `s` spoji sa ponuđenim modelom, `n` napravi novi model, `o` odbaci.

## Sajt (web/)

Next.js sa statičkim izvozom (ADR-001): build čita JSON iz `web/public/data/` i pravi HTML u
`web/out/`. Treba Node 22.18+.

```bash
cd web && npm ci
```

Sa podacima iz lokalnog pokretanja pipeline-a:

```bash
npm run dev
```

Bez baze, nad malim fixture izvozom (isti format, proverava ga `test_web_fixtures.py`):

```bash
AITRACKER_DATA_DIR=fixtures/data npm run dev
```

Provere: `npm run lint`, `npm run typecheck`, `npm test`, `npm run build`.

### Lighthouse (NFR-P-001, NFR-A-001)

Meri se nad izvozom realne veličine: `scripts/large-fixture.mjs` pravi 1000 modela i 60 dana
feeda u formatu SPEC 12.1. OpenRouter je 2. 12. 2026. imao 433 modela, a Hugging Face upit daje
najviše 100, pa je današnji gornji broj oko 530. 1000 ostavlja oko 2x rezerve za rast. Generisani
podaci se ne commituju.

```bash
cd web
npm run fixture:large -- /tmp/veliki-izvoz
AITRACKER_DATA_DIR=/tmp/veliki-izvoz npm run build
npm run lighthouse            # treba Chrome; CHROME_PATH ako nije /opt/pw-browsers/chromium
```

Lighthouse 13.6.0 (`npx`), mobilni profil, CPU 4x. Lighthouse nema preset „Fast 4G“; njegov
podrazumevani mobilni profil je „Slow 4G“ (150 ms RTT, 1,6 Mb/s). Zato skripta meri dva profila.
„Fast 4G“ koristi vrednosti istoimenog DevTools preseta (60 ms RTT, 9 Mb/s dole, 1,5 Mb/s gore)
i po njemu se ocenjuje kapija. „Slow 4G“ je stroža referenca. „Učitavanje“ iz NFR-P-001 je LCP.
Pristupačnost se meri i u tamnoj temi (Chrome `--blink-settings=preferredColorScheme=0`), jer je
Lighthouse sam ne emulira. Lokalni server pakuje odgovore gzip-om, kao statički hosting.

Rezultat 2. 12. 2026. (1000 modela, medijana 3 merenja):

| Stranica | Perf. Fast 4G | LCP Fast 4G | Perf. Slow 4G | LCP Slow 4G | TBT | CLS | Pristupačnost (svetla / tamna) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `/modeli/` | 97 | 0,38 s | 96 | 0,90 s | 193 ms | 0 | 100 / 100 |
| `/` | 99 | 0,30 s | 99 | 0,75 s | 148 ms | 0 | 100 / 100 |
| `/modeli/<slug>/` | 99 | 0,30 s | 99 | 0,75 s | 149 ms | 0 | 100 / 100 |
| `/uporedi/?m=<slug>,<slug2>` | 97 | 0,36 s | 98 | 0,90 s | 204 ms | 0 | 100 / 100 |
| `/arhiva/<datum>/` | 98 | 0,30 s | 99 | 0,75 s | 160 ms | 0 | 100 / 100 |
| `/kako-radi/` | 99 | 0,30 s | 98 | 0,75 s | 134 ms | 0 | 100 / 100 |

Bez ograničenja na 100 redova `/modeli/` je imao Performance 78 i TBT 977 ms, zbog hidratacije
1000 redova. Zato tabela prikazuje prvih 100 rezultata filtera i dugme „Prikaži još“.

## Testovi i provere

```bash
cd pipeline && uv run --env-file ../.env pytest --cov=aitracker --cov-branch
```

```bash
uv run ruff check . && uv run mypy
```

Testovi ne pristupaju mreži: rade nad stvarnim odgovorima izvora sačuvanim u
`pipeline/tests/fixtures/`. Testovi označeni sa `db` traže `TEST_DATABASE_URL` (rade u privremenoj
šemi koju brišu za sobom) i preskaču se ako promenljiva nije postavljena.

## Struktura

```
pipeline/
  config/sources.yaml     izvori, težine, uloge
  config/llm.yaml         modeli za sažetke i sudiju (ADR-003); dopuna koristi LLM_MODEL
  migrations/             numerisani SQL fajlovi
  src/aitracker/
    run.py                orkestrator, upis u `runs`
    enrich.py             LLM dopuna NULL polja modela iz najava laboratorija
    db.py                 konekcija i runner migracija
    normalize.py          kanonski URL, hash sadržaja
    dedup.py              upis dokumenata bez duplikata
    identity.py           identitet modela: postojeći / sličan / novi
    tracker.py            upis modela, aliasa i istorije cena
    review.py             CLI za review_queue
    budget.py             mesečni budžet LLM-a (5 USD), trošak se upisuje u `runs`
    embed.py              embedding dokumenata (multilingual-e5-small, zakucana revizija)
    cluster.py            grupisanje dokumenata u događaje (kosinusna sličnost, config/ranking.yaml)
    summarize.py          LLM sažeci novih i izmenjenih događaja (ADR-002), pa veze sa modelima
    verify.py             provera sažetka pre objave: sudija i tabela ozbiljnosti (ADR-003)
    faithfulness.py       provere vernosti bez LLM-a (za merenje; nisu u pipeline-u)
    link.py               veze događaj–model iz pomena u sažetku (samo tačan alias)
    export.py             deterministički JSON izvoz u web/public/data/ (SPEC 12.1)
    llm/                  klijent (OpenRouter, keš, retry), šeme izlaza, promptovi (verzija u imenu)
    sources/              klijenti izvora (RSS, Hacker News, OpenRouter, Hugging Face) i pun tekst najava
  tests/fixtures/         stvarni odgovori izvora
web/
  src/app/                rute iz SPEC 12.2
  src/lib/                tipovi izvoza, čitanje podataka, filteri, formatiranje
  fixtures/data/          mali izvoz za CI build
eval/                     šabloni i skripte za evaluaciju (oznake unosi vlasnik)
.github/workflows/        ci.yml (ruff, mypy, pytest; ESLint, tsc, build sajta), daily.yml (cron 05:00 UTC)
```

## Dnevno pokretanje (GitHub Actions)

`daily.yml` traži secret `DATABASE_URL` (Postgres 16 sa `pgvector` ekstenzijom, npr. Neon).
`schedule` radi samo sa podrazumevane grane repozitorijuma.

## Kako doprineti

Jedan zadatak = jedna grana = jedan PR do ~400 linija. Commit poruke po
[Conventional Commits](https://www.conventionalcommits.org/). Pravila rada su u SPEC.md, odeljak 0.
