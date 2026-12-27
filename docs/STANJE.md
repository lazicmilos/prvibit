# Stanje projekta (27. 12. 2026.)

Predaja za novu sesiju. Izvor istine je [SPEC.md](../SPEC.md) (verzija 1.10); ovde je samo
šta je urađeno, šta je otvoreno i čime se nastavlja.

## Sada: šta blokira i čime se nastavlja

**Prve vesti su objavljene 27. 12. 2026.** (run 53: `ok`, 7 sažetaka, 4 vesti). Od 30. 11. do tada je
svaki LLM poziv vraćao `HTTP 401` zbog neispravnog `OPENROUTER_API_KEY` u GitHub secrets, a workflow
je bio zelen jer `partial` izlazi sa 0. Ključ je zamenjen; zbog ovoga je dodat posao `health`.

Redom:

1. ~~Nov OpenRouter ključ~~ urađeno 27. 12.
2. **Kapija F5: sve stavke su ispunjene, čeka potvrdu vlasnika.** Merenje na `prvibit.pages.dev`
   27. 12 (369 modela, Fast 4G): `/modeli/` Performance 98 i LCP 0,41 s (medijana 3 merenja), ostalih
   5 strana 99–100 (po jedno merenje), pristupačnost 100 na svih 6 u svetloj i tamnoj temi.
3. **PR #37** (DB testovi ne vide `public`): zelen, bez konflikata, čeka odluku vlasnika.
4. **F6 ne može da počne pre kapije F5.** Uz to, zakazano pokretanje kasni 5–24 h (cron je 05:00 UTC),
   pa 2. 12. i 15. 12. po UTC nemaju nijedno pokretanje. Uz takvo kašnjenje „30 od 30 dana“ nije
   dostižno; treba pouzdaniji okidač (odluka vlasnika).

## Pregled po fazama

| Faza | Stanje |
| --- | --- |
| F1 Temelji, ingest, deduplikacija | prošla |
| F2 Tracker modela | prošla |
| F3 LLM obrada i srpski | **prošla** (vlasnik potvrdio 28. 11.) |
| F4 Vesti | **prošla delimično** (vlasnik potvrdio 1. 12); klasterisanje otvoreno do F6 |
| F5 Frontend i deploy | u toku: sajt, dnevni deploy i Lighthouse su spojeni (#28–#36, #38); merenje na javnom linku prolazi; **čeka potvrdu vlasnika** |
| F6 30 dana u produkciji | nije počela |

## Istorija: F3 i F4 (zapisano 1. 12.)

### F3 (spojeno u `main`)

- Ispravke dopune iz pregleda: broj verzije i varijante iza aliasa nisu pomen kraćeg
  modela; količine (`1.5M`, `128,000`) i godine nisu verzija.
- **Blind test:** 30 dokumenata × 3 kandidata. Vernost je ocenio sudija
  `google/gemini-4-carbon`, srpski vlasnik (10 dokumenata). Test nije razdvojio modele;
  izabran je **`openai/gpt-6-luna`** (najjeftiniji, najmanje oznaka sudije). Obrazloženje
  je u README, „Izbor LLM modela“.
- **Ekstrakcija:** popis svih vrednosti dopune umesto 50 nasumičnih modela
  (`eval/extraction_check.py`). v1 9/11, **v2 10/10 tačnih, 0 izmišljenih** (4 para).
  Prompt `model_fields_v2`: kad najava navodi više cena, vraća `null`.
- SPEC 1.5: Fable 5.2 pregled zamenjen nezavisnim pregledom (`/code-review` u novoj
  sesiji); izuzeci od pravila 0.6 zapisani kao odluke vlasnika.
- `LLM_MODEL` na GitHub-u je postavljen na `openai/gpt-6-luna`.

### F4

- **#15 (spojen) `embed.py`:** `multilingual-e5-small`, zakucana revizija, 384 dim, PyTorch
  za CPU (1,3 GB), keš modela u `daily.yml`. Kvar modela daje `partial`, ne `failed`.
- **#16 (spojen) `cluster.py`:** dodela u najsličniji događaj iz prozora od 72 h pre
  pokretanja; centroid je normalizovan prosek (u Pythonu, pgvector 0.6 nema
  `l2_normalize`); `first_seen` se ne pomera unazad; `processed_at = ctx.now`.
- **#17 (otvoren; pregled urađen, ispravke nalaza su u PR-u):**
  - `eval/make_cluster_pairs.py`, `eval/cluster_eval.py` i `eval/cluster_pairs.csv`, sa
    oznakama vlasnika za svih 100 parova;
  - prag **0,95**, što je praktično isključeno grupisanje;
  - SPEC 1.6.

### Rezultat merenja klasterisanja (zašto je stavka otvorena)

- Samo 4 od 100 parova su isti događaj, pa odziv nije merljiv.
- Nijedan prag ni ulaz embeddinga (naslov, +300, +2000 znakova) ne razdvaja isti događaj
  od iste teme. e5 hvata temu: nepovezani tekstovi imaju ~0,80, a dve različite DeepMind
  najave 0,947.
- Odluka: kriterijum F4 se ne ublažava. Stavka se zatvara u F6, na parovima iz
  produkcije sa **različitih izvora** i sličnih naslova.
- Posledica do tada: skoro svaka vest je svoj događaj, pa je `n_sources` u skoru ≈ 1.
- Stvarno grupisanje iz opisa #17 (R = 1/4, 159 događaja) je mereno sa jednim „sada“ za sve
  dokumente i ne važi; `cluster_eval.py` sada pušta run po run. Lokalna baza ne postoji, pa
  se merenje ponavlja u F6.

## Ostalo

### Kapija F4: izveštaj (1. 12. 2026, vlasnik potvrdio isti dan)

Svi zadaci koda F4 su u `main`: `embed.py` (#15), `cluster.py` (#16), `link.py` (#18),
sažeci i provera (#19–#22, #24), `rank.py` i uzak feed (#23).

| Stavka kapije (SPEC 14, izmene 28. i 29. 11) | Cilj | Rezultat | Stanje |
| --- | --- | --- | --- |
| Klasterisanje P / R | ≥ 0,90 / ≥ 0,80 | nemerljivo: 4 od 100 parova su isti događaj; prag 0,95 | **otvoreno do F6** |
| Objavljeni sažeci sa ozbiljnom greškom (sudija) | 0 | 0; sudija blokira objavu | prolazi |
| Odziv sudije na podmetnutim greškama | ≥ 90% | 97% (31/32) | prolazi |
| Udeo zadržanih događaja | ≤ 20% | 3% (1/30) | prolazi |
| Srpski, prosek (vlasnik) | ≥ 4,0 | 4,69 (n = 29, prompt v2) | prolazi |
| Pokrivenost (NFR-M-002) za `rank`, `cluster`, `dedup`, `identity`, `normalize`, izvore | ≥ 80% | 98–100% (grane) | prolazi |

**Ograničenja koja vlasnik treba da zna pre potvrde:**

- Merenja vernosti i srpskog su na lokalnom uzorku od 30 događaja, na promptu v2. #23 je
  uveo `event_summary_v3`, koji menja samo definicije kategorija. Srpski na v3 nije ponovo
  ocenjen.
- #23 (769 linija, migracija `003`) je spojen bez komentara pregleda u PR-u, a pravilo 0.10
  ga traži. Isto važi za #25 i #26.
- Posle spajanja #23 i #26 CI na `main` je bio crven (test je čekao staru poruku budžeta);
  ispravljeno na grani `claude/gallant-euler-hpemdq`, zajedno sa izolacijom DB testova.
- Prvo produkcijsko pokretanje posle #23 primenjuje migraciju `003` i ponovo sažima
  neobjavljene događaje iz poslednja 72 h. Jednokratni trošak: lokalno je 72 događaja
  koštalo 0,31 USD (#23), oko 6% mesečnog budžeta.

### F5

1. ~~`export.py` po SPEC 12.1~~ spojeno (#28, slugovi #29).
2. ~~Next.js sajt, rute iz 12.2~~ spojeno (#30, #34). Next 16, statički izvoz, CI build nad
   `web/fixtures/data`.
3. ~~Daily workflow posle izvoza commituje `web/public/data/` i pokreće deploy~~ spojeno (#34),
   radi od 9. 12.
4. Lighthouse (#33): NFR-P-001 i NFR-A-001 prolaze lokalno na 1000 modela (rezultati u README).
   Ispravka: `/modeli/` prikazuje 100 redova uz „Prikaži još“ (bez nje Performance 78). Lighthouse
   nema preset „Fast 4G“, pa je primenjen DevTools preset. Merenje na javnom linku je gore.
   Hosting je odlučen (Cloudflare Pages, SPEC 17); **domen kupuje vlasnik**, do tada
   `*.pages.dev`.

### F6

- 30 od 30 dana uspešno; trošak ≤ 5 USD mesečno. Procena 2–3 USD, ne ranijih ~0,40:
  27. 12. je 7 događaja koštalo 0,050 USD, a produkcija dobija ~15 dokumenata dnevno.
- README kompletan.
- Zatvaranje stavke klasterisanja F4.

## Sitnice i poznati problemi

- ~~DB testovi pišu u `public` šemu~~ ispravljeno 1. 12: `migrate()` je tražio
  `schema_migrations` kroz ceo `search_path`, pa je tabela iz `public` preskakala migracije
  test šeme. Posebna test baza i dalje je preporučena, ali više nije uslov.
- Commit `19197ce` u istoriji `main` sadrži kratke citate iz tri DeepMind najave (~3 KB).
  Svesno ostavljeno, jer je prepisivanje istorije `main` rizičnije. PR-ove spajati sa
  **Squash and merge**.
- Dopuna je našla „par“ za priču o korisniku (Hebbia / GPT-6 Astra). Bezopasno, jer nije
  izvukla nijednu vrednost, ali je to lažan par.

## Kako nastaviti u novoj sesiji

- **Grana:** novi radni nalog obično dobija svoju granu; prvo
  `git fetch origin && git log origin/main -3`.
- **Lokalna baza i fajlovi van repoa se gube resetom:**
  - Postgres sa pgvector;
  - 164 dokumenta i njihovi embeddinzi;
  - `blind_test*.csv` i `cluster_pairs_meta.json` (u `.gitignore`).

  U repou su: `cluster_pairs.csv` sa oznakama i svi rezultati u README i `eval/README.md`.
- **Postgres u kontejneru:**
  `apt-get install -y postgresql-16-pgvector && service postgresql start`, pa napraviti
  korisnika `aitracker` i dve baze, `aitracker` i `aitracker_test` (testovi idu na
  `aitracker_test`).
- **Podaci:** `cd pipeline && DATABASE_URL=... uv run python -m aitracker.run` (bez
  `LLM_MODEL` dopuna se preskače). Za više najava privremeno povećati `lookback_hours` u
  `config/sources.yaml`, bez commita.
- **Panel za ocenjivanje** (Claude Code mod) postoji samo u ovom kontejneru i ne prikazuje
  se na telefonu. Na telefonu ocenjivanje ide kroz pitanja u razgovoru.
- **Tok rada:**
  1. jedan zadatak = jedan PR;
  2. vlasnik pušta `/code-review <broj>` u novoj sesiji;
  3. nalaze nalepi u sesiju koja je pisala kod;
  4. odgovori na nalaze idu u PR kao komentar (pravilo 0.10);
  5. spajanje sa Squash.
