# Stanje projekta (28. 11. 2026.)

Predaja za novu sesiju. Izvor istine je [SPEC.md](../SPEC.md) (verzija 1.6); ovde je samo
šta je urađeno, šta je otvoreno i čime se nastavlja.

## Pregled po fazama

| Faza | Stanje |
| --- | --- |
| F1 Temelji, ingest, deduplikacija | prošla |
| F2 Tracker modela | prošla |
| F3 LLM obrada i srpski | **prošla** (vlasnik potvrdio 28. 11.) |
| F4 Vesti | **u toku**; stavka klasterisanja kapije otvorena do F6 |
| F5 Frontend i deploy | nije počela |
| F6 30 dana u produkciji | nije počela |

## Urađeno u ovoj sesiji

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

### F4

1. Spojiti #17 (nalazi pregleda su ispravljeni, odgovori su komentar u PR-u).
2. **Sažeci događaja:** LLM (`event_summary_v1`, Luna) za nove i izmenjene događaje.
   - Otvoreno pitanje: kako znati da je događaj „izmenjen“ posle sažetka. Tabela `events`
     nema kolonu za vreme sažetka; nova kolona je izmena šeme (pravilo 0.4, ADR i
     odobrenje). Bez nje se može praviti sažetak samo kad je `title_sr IS NULL`.
   - Šablon `eval/summaries_review.csv` (30 sažetaka). **Vlasnik ocenjuje vernost i
     srpski, ~30 min**, ručno; za F4 nema skraćenog postupka (SPEC 13).
3. **`rank.py`:** skor iz SPEC 10.3 i izbor feeda (≤ 10 dnevno, ≤ 4 po kategoriji).
   `min_score` nema vrednost u SPEC-u, pa je treba izabrati i zapisati.
4. **`link.py`:** `mentioned_models` → `model_aliases`, samo tačno poklapanje →
   `model_events`. `link_event` je napisan (#18), ali ga još ništa ne poziva: uključuje se
   u `run.py` sa PR-om sažetaka, uz proveru da se pomen nalazi u tekstu događaja. Do tada
   FR-015 ne radi u produkciji.
5. Kapija F4: vernost ≥ 90%, srpski ≥ 4,0; klasterisanje ostaje otvoreno.

### F5

1. `export.py` po SPEC 12.1 (deterministički JSON).
2. Next.js sajt, rute iz 12.2.
3. Daily workflow posle izvoza commituje `web/public/data/` i pokreće deploy.
4. Lighthouse. **Vlasnik bira hosting i domen.**

### F6

- 30 od 30 dana uspešno; trošak ≤ 5 USD mesečno (procena ~0,40 USD).
- README kompletan.
- Zatvaranje stavke klasterisanja F4.

## Sitnice i poznati problemi

- **#13** (`run_eval.py` za `models_gold.csv`) je zastareo: F3 meri ekstrakciju popisom.
  Zatvoriti ga.
- **DB testovi pišu u `public` šemu** kad `TEST_DATABASE_URL` pokazuje na istu bazu kao
  pipeline (lažan red `runs` sa 4,96 USD obara budžet). Predloženo kao poseban zadatak;
  dok se ne popravi, za testove koristi **posebnu bazu**.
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
