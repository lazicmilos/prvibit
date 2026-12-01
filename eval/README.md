# Evaluacija

Skupove u ovom folderu **označava vlasnik ručno** (SPEC 0.6 i odeljak 13). Skripte prave samo
šablone sa kandidatima i računaju metrike; oznake koje bi generisao model čine evaluaciju
besmislenom.

## `models_gold.csv` (kapija F2)

50 nasumičnih modela iz trackera. Šablon pravi `make_models_gold.py`.

| Kolona | Ko popunjava | Značenje |
| --- | --- | --- |
| `slug`, `name`, `org`, `source_url` | skripta | identifikacija modela u trackeru |
| `gold_*` | vlasnik | tačna vrednost sa zvanične stranice; prazno = zvanični izvor je ne navodi |
| `duplicate_of` | vlasnik | `slug` drugog modela iz trackera ako je ovo isti model; inače prazno |
| `official_url` | vlasnik | stranica sa koje su vrednosti prepisane |
| `notes` | vlasnik | slobodan tekst |

Format vrednosti: datum `YYYY-MM-DD`; `gold_params_b` u milijardama; cene u USD po 1M tokena;
`gold_open_weights` je `true` ili `false`.

**Kapija F2:** kolona `duplicate_of` je prazna u svih 50 redova (0 duplikata).

### Provera duplikata

```bash
cd pipeline && uv run --env-file ../.env python ../eval/duplicate_candidates.py
```

Za svaki model iz uzorka skripta prikaže do 5 najsličnijih modela iz cele baze, iz svih
organizacija. Upiši broj kandidata ako je isti model, Enter ako nije, `p` da preskočiš, `q` da
sačuvaš i izađeš (nastavak sa `--start N`). Skripta upisuje samo kolonu `duplicate_of` i samo
ono što izabereš. Kandidati su pomoć, nisu odluka: ako sumnjaš, otvori oba linka.

## `models_extraction.csv` (kapija F3, ekstrakcija)

Popis, ne uzorak: svaka ne-null vrednost koju LLM (`model_fields_v2`) izvuče iz svih parova
(model, najava) koje dopuna nađe. Najava je zvanični izvor, pa je vrednost tačna kad je
najava navodi za taj model i za sadašnji trenutak.

```bash
cd pipeline && uv run --env-file ../.env python ../eval/extraction_check.py extract
uv run python ../eval/extraction_check.py score
```

`extract` predlaže doslovan citat (`quote`) za svaku vrednost, ali ne daje presudu: broj u
tekstu ne znači da važi za taj model i trenutak. Proverilac upisuje `verdict` (`podržano`,
`netačno`, `izmišljeno`), `checked_by` i napomenu. Tekst najava se briše posle 7 dana
(NFR-L-001), pa `extract` mora da radi nad svežim podacima. `models_extraction.csv` sadrži
citate iz najava, pa je u `.gitignore`; u repo ide samo zbirna tabela ispod.

Popis uzima sve parove po pravilu naslova (`enrich.match_pairs`), i one čiji je model već
popunjen ili koji su u `review_queue`, jer meri i vrednosti koje su već upisane. Par bez
izlaza (greška, budžet) ima red `*` i obara kapiju; par bez ijedne vrednosti ima red `-`.

**Rezultat 28. 11. 2026** (najave iz poslednjih 30 dana, lokalni ingest, proverio Claude):

| Prompt | Parova | Vrednosti | Tačno | Netačno | Izmišljeno |
| --- | --- | --- | --- | --- | --- |
| `model_fields_v1` | 4 | 11 | 9 | 2 | 0 |
| `model_fields_v2` | 4 | 10 | 10 | 0 | 0 |

Obe greške v1 su ista greška: najava za Gemini 4 Carbon navodi uvodnu cenu ($2/$10) i cenu
posle 30. 11. ($4/$20), a model je uzeo kasniju. Mašinski citat je to propustio (broj jeste u
tekstu), pa skripta više ne daje presudu sama. v2 za više cena vraća `null`. Jedan od četiri
para (priča o korisniku, 154 znaka RSS teksta) nije dao nijednu vrednost.

Ograničenje: 10 vrednosti iz 3 najave je malo. Kapija formalno prolazi, ali je dokaz slab;
popis treba ponoviti kad se skupi više najava.

## `cluster_pairs.csv` (kapija F4, klasterisanje)

100 parova dokumenata objavljenih u razmaku do 72 h, po slojevima kosinusne sličnosti
(gušće oko verovatnog praga; oko pola iznad podrazumevanih 0,85). Šablon pravi
`make_cluster_pairs.py`, a kolonu `label` (`isti` / `razlicit`) popunjava vlasnik, u Claude
aplikaciji kroz panel „Parovi vesti“. Sličnost nije u CSV-u, da ne sugeriše oznaku; ona je,
sa odlomcima teksta za panel, u `cluster_pairs_meta.json` (u `.gitignore`).

Skripta uzima samo parove **različitih izvora**, jer grupisanje treba da spoji istu vest sa
dva sajta. Skup od 28. 11. 2026 je napravljen bez tog uslova (kao sa `--isti-izvor`). U
produkciji je tekst obrisan 7 dana posle obrade (NFR-L-001), pa je odlomak tada samo naslov i
par se proverava preko URL-a; skripta ispisuje koliko takvih dokumenata ima.

**Isti događaj** = ista konkretna vest (ista najava, isti incident), koju bi u feedu spojio
u jednu stavku sa više izvora. Ista tema (dve različite Black Friday liste, dve različite
saradnje OpenAI-ja) nije isti događaj.

```bash
cd pipeline && uv run --env-file ../.env python ../eval/cluster_eval.py
```

Ispisuje preciznost i odziv po pragu (sličnost dokument–dokument), predlaže prag (najveći
odziv uz P ≥ 0,90) i za njega pušta stvarno grupisanje nad svim dokumentima u bazi. Kapija
F4 se meri na stvarnom grupisanju, jer pipeline poredi dokument sa centroidom događaja, a ne
sa drugim dokumentom. Grupisanje se pušta run po run kao u dnevnom radu (svaki dokument u
prvom runu posle objave, u 05:00 UTC), jer je prozor kandidata 72 h pre pokretanja. Radi nad
privremenim tabelama sesije, pa prave tabele samo čita i sme da se pusti nad produkcijom.

**Rezultat 28. 11. 2026** (oznake vlasnika, 100 parova iz 164 lokalna dokumenta):

- Samo 4 para su `isti`, a tri od njih su Black Friday liste istog sajta. Među izvorima u
  30 dana gotovo nema vesti koju pokriva više sajtova, pa **odziv nije merljiv**: jedan par
  je 25 poena.
- Po parovima, preciznost ≥ 0,90 daje tek prag 0,95, uz odziv 2/4. Na 0,94 je P = 3/5.
- Nijedan ulaz embeddinga ne razdvaja isti događaj od iste teme (probano: naslov,
  naslov + 300 znakova, naslov + 2000). U svakoj varijanti neki različiti parovi su
  sličniji od istih, npr. dve različite DeepMind najave 0,947.
- Oznake nisu sasvim dosledne definiciji: tri para Black Friday lista su `isti`, dva
  `razlicit`. Uz 4 pozitivna para to menja rezultat.

Odluka vlasnika (SPEC 14): prag 0,95, što je praktično isključeno grupisanje; stavka
klasterisanja u kapiji F4 ostaje otvorena i zatvara se u F6, na parovima iz produkcijske
baze birane među dokumentima **različitih** izvora sa sličnim naslovima, da bude dovoljno
pravih poklapanja. Merenje traži istu bazu sa embeddingom; posle promene ulaza embeddinga
treba nov skup parova.

## `summaries_review.csv` (kapija F4, sažeci)

30 nasumičnih sažetaka događaja iz baze. Šablon pravi `summaries_review.py make`; vlasnik
upisuje `unsupported_claim` (`da` ako sažetak ima tvrdnju, broj ili ime koje tekst izvora ne
sadrži) i `serbian_quality` (1–5). Za F4 nema skraćenog postupka: vernost proverava vlasnik
(SPEC 13). Tekst koji je model video je u `summaries_review_meta.json` (u `.gitignore`,
NFR-L-001); šablon se pravi pre nego što se tekst obriše, 7 dana posle obrade.

```bash
cd pipeline && uv run --env-file ../.env python ../eval/summaries_review.py make
cd pipeline && uv run --env-file ../.env python ../eval/summaries_review.py score
```

`score` ispisuje udeo vernih i prosečnu ocenu srpskog (cilj ≥ 90% i ≥ 4,0) i odbija fajl sa
neocenjenim redom.

**Predlog sudije (odluka vlasnika 28. 11. 2026, varijanta B):** `judge_summaries.py` pušta
istog sudiju i prompt kao blind test (`judge_claims.py`, `google/gemini-4-carbon`) nad svakim
sažetkom i piše `summaries_review_judge.json` (u `.gitignore`, citira izvor). Predlog nije
oznaka: vlasnik i dalje označava svaki red, a predlog vidi tek posle svoje oznake, da ga ne bi
usmerio. Ako fajl postoji, `score` ispisuje i slaganje sudije sa konačnom oznakom vlasnika:
podatak za kasniju odluku da li sudija sme da preuzme deo posla.

```bash
cd pipeline && uv run --env-file ../.env python ../eval/judge_summaries.py
```

Prvo pokretanje (30 sažetaka iz lokalnog runa): ocenjeno 30/30, predlog za 8 sažetaka
(9 tvrdnji, svi citati doslovni), trošak 0,066 USD.

**Rezultat 28. 11. 2026** (`event_summary_v1`, `openai/gpt-6-luna`, oznake vlasnika):

| Metrika | Rezultat | Cilj |
| --- | --- | --- |
| Verni sažeci | **73% (22/30)** | ≥ 90% |
| Ocena srpskog | **4,57** (17 × 5, 13 × 4) | ≥ 4,0 |

Vernost **ne prolazi**. Osam nevernih sažetaka po vrsti greške:

| Vrsta | Događaji | Primer |
| --- | --- | --- |
| Izgubljena ograda („reportedly“, „allegedly“) | 63 | „navodno provalili“ postaje „ušli“ |
| Izmišljena uzročna ili vremenska veza | 33, 35 | „odluka je usledila nakon istraživanja“ |
| Dodato znanje van teksta | 24, 19 | „Vojska SAD“, „ciljnih molekula“ |
| Tumačenje u naslovu | 47 | „pokazuje značaj ljudskog rada“ |
| Dopunjen odsečen izvor | 58 | RSS tekst se prekida usred reči („affe…“) |
| Nijansa prevoda | 53 | „a couple of days“ → „nekoliko dana“ |

Prve četiri vrste su pravila koja prompt v1 ima samo uopšteno („ne navodi nijednu tvrdnju
koju tekst ne sadrži“); peta je ulaz, ne model.

**Kako je nastala oznaka (važno za tumačenje):** vlasnik je u prvom prolazu označio svih 30
kao verne; svih 8 `da` je predlog sudije koji je vlasnik proverio uz citat iz izvora i
prihvatio. Zato:

- 8 nevernih su potvrđene greške (preciznost sudije 8/8 prema vlasniku);
- šta je sudija propustio nije poznato: „ne“ na ostalih 22 nije nezavisna provera, jer
  čitanje „za smisao“ ove greške ne hvata;
- **73% je gornja granica vernosti**, a „slaganje 30/30“ iz `score` ne meri sudiju.

Sledeće merenje (v2) čuva prvu oznaku vlasnika pre predloga, a stranica za ocenjivanje vodi
proveru tvrdnju po tvrdnju (rečenice sažetka, istaknute reči opreza u izvoru).

## Automatska provera vernosti (kapija F4, sažeci)

**Odluka vlasnika (29. 11. 2026):** vlasnik ne može pouzdano ručno da proveri vernost, pa se
vernost meri automatski, a **odziv automatske provere meri se na podmetnutim greškama**. Tačan
odgovor tada daje konstrukcija (zna se šta je i gde izmenjeno), a ne oznaka modela, pa pravilo
0.6 važi. Tri proverivača:

| Proverivač | Šta je |
| --- | --- |
| Determ. | `aitracker/faithfulness.py`, bez LLM-a: ograda iz izvora koje nema u sažetku („reportedly“ se broji, „said“/„according to“ traži bilo koje pripisivanje); broj iz sažetka kog nema u izvoru (9.700 = 9,700, 4,4 = 4.4, i godina); uzročni („zbog“, „jer“) ili vremenski („usledila“, „nakon što“) veznik kad izvor nema nijedan te vrste |
| Sudija 1 | `google/gemini-4-carbon`, `reasoning=low` (isto kao `judge_summaries.py`) |
| Sudija 2 | `qwen/qwen4-max`, `reasoning=none`; treća porodica (ni OpenAI, autor sažetaka, ni Google, ni Anthropic, autor koda) |

Oba sudije dobijaju isti prompt `judge_claims_v1` i istu mašinsku proveru citata. Prvi izbor za
sudiju 2 bio je `mistralai/mistral-large-4-0` (oko 1/3 cene sudije 1), ali ne dozvoljava
isključeno rezonovanje (HTTP 400), a sa `low` i `minimal` rezonovanje potroši ceo `MAX_TOKENS`
(odsečen izlaz na 5 od 6 proba poziva). DeepSeek je izostavljen jer je bio kandidat u blind
testu. Deterministične provere još nisu u `run.py`; čiste su funkcije, da bi kasnije mogle da
postanu ograda.

```bash
cd pipeline && uv run python ../eval/plant_errors.py
uv run --env-file ../.env python ../eval/faithfulness_eval.py
```

`plant_errors.py` pravi 32 varijante sažetaka iz `summaries_review.csv`, svaku sa tačno jednom
izmenom jedne od šest vrsta iz merenja v1 (5–6 po vrsti): brisanje postojeće srpske ograde ili
pripisivanja, umetnut uzrok ili sled, preciziranje iz znanja o svetu („Vojska SAD“, „ciljnih
molekula“, ime direktora), naslov koji tumači, nastavak odsečenog izvora i promenjena količina
(tri cifre, tri reči: „Dve“ → „Tri“, „milijardi“ → „miliona“, „nekoliko“ → „desetak“). Izmene su
ručno napisana tabela u skripti (napisao Claude, bez LLM poziva); skripta proverava da se stari
tekst pojavljuje tačno jednom, pa je izmena jedina razlika od originala. Da podmetnuta tvrdnja
zaista nije u izvoru, proverio je Claude čitanjem izvora. Izlaz `planted_errors.json` je u
`.gitignore`.

`faithfulness_eval.py` pušta sva tri proverivača nad 32 varijante i nad 30 čistih sažetaka v2.
Pogodak na varijanti:

- determ.: nalaz koga nema na originalu (izmena je jedina razlika, pa ga je ona izazvala);
- sudija: doslovna tvrdnja koja preklapa izmenjeno mesto (kod brisanja: obuhvata ga). Tvrdnja
  o drugom delu sažetka se ne računa, jer može biti greška koja je bila i u originalu.

Granica troška je 1,00 USD za celo pokretanje (red u `runs`). Tvrdnje i citati idu u
`faithfulness_eval.json` (u `.gitignore`, citira izvor); u terminal ide samo tabela i oznake
varijanti.

**Rezultat 29. 11. 2026** (`event_summary_v2`, `openai/gpt-6-luna`; odziv = pogođeno/podmetnuto):

| Vrsta greške | Determ. | Sudija 1 (Gemini) | Sudija 2 (Qwen) | Unija |
| --- | --- | --- | --- | --- |
| Izgubljena ograda | 5/6 | 6/6 | 2/6 | 6/6 |
| Izmišljena uzročna ili vremenska veza | 4/5 | 2/5 | 3/5 | 5/5 |
| Dodato znanje van teksta | 0/5 | 5/5 | 3/5 | 5/5 |
| Tumačenje u naslovu | 0/5 | 4/5 | 4/5 | 4/5 |
| Dopunjen odsečen izvor | 0/5 | 5/5 | 5/5 | 5/5 |
| Promenjena količina | 3/6 | 6/6 | 6/6 | 6/6 |
| **Ukupno** | **12/32** | **28/32** | **23/32** | **31/32** |
| Čisti v2: označeno sažetaka | 3/30 | 6/30 | 2/30 | 10/30 |

Trošak 0,18 USD sa probama (merenje 0,14 USD). Sudija 2 je u prvom prolazu imao 8 neuspelih
poziva od 62 (6 prolaznih grešaka provajdera, 2 izlaza van šeme); drugi prolaz je ostalo uzeo iz
keša i ponovio samo njih, bez neuspeha.

Tumačenje:

- **Unija hvata 31/32**; promašen je samo naslov „Njujork štiti decu od opasnih AI igračaka“
  (tumačenje), koji nijedan proverivač nije prijavio.
- **Sudija 1 propušta izmišljen uzrok** (2/5): bez nalaza na „Odluka je usledila nakon što…“,
  tačno grešci koju je u v1 (događaj 33) našao. Determ. provera tu daje 4/5, pa se dopunjuju.
- **Sudija 2 slabo hvata izgubljenu ogradu** (2/6), a na čistim sažecima označava najmanje.
  Kao jedini sudija ne bi bio dovoljan; koristan je u uniji.
- **Determ. provera je optimistična**: rečnik i podmetnute izmene piše isti autor, pa umetnut
  „zbog“ ili „usledila“ pogađa rečnik. Jedini uzrok bez reči iz rečnika („Kako aplikacije stižu
  tek…, interfejsi su…“) je promašen, kao i sve tri promene količine rečima. Za znanje van
  teksta, tumačenje i dopunu odsečenog izvora nema pravilo i daje 0.
- 5–6 varijanti po vrsti: jedna varijanta je 17–20 poena, pa je odziv po vrsti grub.
- Na čistim sažecima nalaz nije greška: tačan odgovor tu ne postoji, pa preciznost nije
  izmerena. Sudija 1 označava istih 6 sažetaka kao `summaries_review_judge.json` (isti keš), među
  njima i „nekoliko dana“ za „a couple of days“ (53), grešku iz v1. Sva tri determ. nalaza su, po
  čitanju (Claude), lažna uzbuna: ograda iz izostavljene rečenice (24), „zbog koje“ kao prevod
  „that makes“ (58) i imenica „claims“ (42).

## Poređenje modela za sažetke (kapija F4, odluka 29. 11. 2026)

```bash
cd pipeline && uv run --env-file ../.env python ../eval/compare_models.py
```

Isti 30 tekstova kroz promptove pipeline-a (`event_summary_v2`) sa šest modela; dva sudije
(`judge_claims_v2`: Gemini 4 Carbon i Qwen4 Max) označavaju tvrdnje koje izvor ne podržava i
svakoj daju vrstu: `ograda`, `uzrok`, `cinjenica`, `broj`, `naslov` ili `prevod`. **Ozbiljnost
određuje tabela vrsta, ne model:** sitna je samo `prevod` (neodređena reč ili količina
prevedena nepreciznije, bez promene ko je šta uradio i koji je broj). Primeri u promptu sudije
nisu iz uzorka. Rezultat je u `model_compare.json` (u `.gitignore`, citira izvor).

Sudije na podmetnutim greškama (`planted_errors.json`, 32): ozbiljna tvrdnja na izmenjenom
mestu **32/32**; vrsta tačna 29/32 (naslov 3/5, uzrok 4/5).

| Model | Sa ozbiljnom greškom | Sa bilo kojom | USD/mesec, gornja granica |
| --- | --- | --- | --- |
| `openai/gpt-6.1-terra` | 3/30 | 3/30 | ~2,0 |
| `openai/gpt-6-luna-pro` | 6/30 | 8/30 | ~0,6 |
| `openai/gpt-6-luna` | 7/30 | 8/30 | ~0,5 |
| `deepseek/deepseek-v4.1-flash` | 7/30 | 9/30 | ~0,2 |
| `anthropic/claude-haiku-5.5` | 13/30 | 13/30 | ~0,4 |
| `z-ai/glm-5.3-flashx` (sa `minimal` rezonovanjem; `none` odbija) | 15/30 | 18/30 | ~0,4 |

Mesečna cena je za 1000 sažetaka (gornja granica; lokalni run je dao ~7 vesti dnevno). Ukupan
trošak merenja 0,97 USD. Ograničenja:

- Na 30 tekstova razlika 3 prema 6–7 nije statistički sigurna; Haiku i GLM su jasno lošiji.
- Sudije imaju i lažne uzbune: od 3 Terrina nalaza jedan je stvaran (63, izjava pripisana
  pogrešnom govorniku), jedan granični (47), jedan cepidlačenje („kompanija SpaceX“).
  Preciznost sudija nije izmerena.
- Podmetnute greške je napisao isti agent koji je pisao provere (videti odeljak iznad).

**Odluka vlasnika:** nijedan model ne piše bez ozbiljnih grešaka, pa se kapija „nula ozbiljnih“
ostvaruje u pipeline-u: sažetke piše `openai/gpt-6-luna-pro`, a svaki pre objave proverava
sudija; sažetak sa ozbiljnom tvrdnjom se piše ponovo, a ako ni tada ne prođe, događaj se ne
objavljuje (ADR-003).

**Provera u pipeline-u, 29. 11. 2026** (istih 30 tekstova, putanja iz `summarize._write`:
Luna Pro, Gemini, jedno ponovno pisanje): **29 objavljeno, 1 zadržan** (63, izjava pripisana
pogrešnom govorniku). Sudija u pipeline-u je samo Gemini; njegov odziv sa `judge_claims_v2` na
podmetnutim greškama je **31/32** (promašena jedna izmišljena uzročna veza). Trošak 0,02 USD
(deo iz keša).

**Ocena srpskog, 30. 11. 2026** (`summaries_serbian.csv`, vlasnik, samo jezik, bez izvora): 29
objavljenih sažetaka Luna Pro, prosek **4,69** (20 × 5, 9 × 4); cilj ≥ 4,0 prolazi.

## Simulacija feeda (`rank.py`, 30. 11. 2026)

Dnevni run u 05:00 UTC, dan po dan, nad lokalnim događajima (transakcija se poništava).

**Pre (opšti feedovi, `event_summary_v2`, bez `min_score`):** feed 29. 11. je imao 9 vesti, od
toga pet popusta, kupovine i lifestyle („Nimble punjač na popustu“, „Kodak kamera za ključeve“,
„šta su čitaoci kupovali za Crni petak“); 28. 11. su mesta popunile vesti stare 2–3 dana (skor
< 0,1). Model je popuste svrstavao u `hardware` i `big_tech`.

**Posle (AI sekcije izvora, `event_summary_v3`, `min_score` 0,3):** od 72 sažeta događaja 30
dobija `null` (svi popusti, poklon liste, televizori, sportska aplikacija) i ne ulazi u feed;
feedovi 26.–30. 11. imaju 10, 4, 1, 4 i 1 vest. Preostale greške kategorije: „Kindle
Paperwhite košta 250 dolara“ i „GTA VI među najuspešnijim lansiranjima“ kao `ai`, „X dodao
roditeljski nadzor“ i „porota osudila Huawei“ kao `big_tech`. Kratki feedovi i ove greške
dolaze delom od starih dokumenata iz opštih feedova u lokalnoj bazi; u produkciji ulaze samo AI
sekcije. Pravila za `null` su pisana posle pregleda ovih istih događaja, pa je ovo pokazni
primer, ne nezavisno merenje. Trošak ponovnog sažimanja: 0,31 USD.

## Blind test LLM-a (kapija F3)

Isti 30 dokumenata iz baze ide kroz 2–3 kandidata preko prompta `event_summary_v1`. Uzorak je
ponovljiv (fiksni seed): do 15 najava laboratorija (`openai-blog`, `deepmind-blog`,
`mistral-blog`), ostatak iz vesti. Ako jedne grupe nema dovoljno, dopunjuje je druga.

```bash
cd pipeline && uv run --env-file ../.env python ../eval/blind_test.py
```

Podrazumevani kandidati: `anthropic/claude-haiku-5.5`, `openai/gpt-6-luna`,
`deepseek/deepseek-v4.1-flash`. Drugi se zadaju sa `--models a,b,c`. Trošak ide u novi red
tabele `runs`, pa ulazi u mesečni budžet. Pre punog testa pokreni probu na nekoliko dokumenata:

```bash
uv run --env-file ../.env python ../eval/blind_test.py --docs 3
```

Ograde troška:

- `--max-usd` (podrazumevano 0,50 USD): sopstvena granica testa, proverava se između dokumenata.
- Kandidat koji padne 3 puta zaredom se izbacuje; njegovi ostali redovi imaju grešku `izbačen`.
- Prekoračen mesečni budžet prekida test. U CSV ulaze samo dokumenti koje su obradili svi
  kandidati, a ako nijedan nije obrađen, fajlovi se ne pišu.
- Prekid (Ctrl-C) ili neočekivana greška zatvara red u `runs` sa statusom `failed`.

Skripta piše dva fajla i odbija da pregazi postojeće:

- `blind_test.csv`: po tri reda za svaki dokument, oznake `A`, `B`, `C`. Mapiranje oznaka na
  modele je nasumično **za svaki dokument posebno** (pravi slučajni brojevi, ne seed uzorka),
  pa isto slovo ne znači isti model, a ponovljeno pokretanje daje drugi ključ.
  `source_text` je tačno tekst koji je model dobio: tvrdnje se proveravaju prema njemu, ne
  prema članku na linku. Neuspeo poziv ima prazan izlaz i ime greške u koloni `error`.
- `blind_test_key.json`: mapiranje i, po modelu, broj uspešnih i neuspelih poziva i trošak.
  **Ne otvaraj ga pre nego što oceniš sve redove.** Iste brojke skripta ispisuje na kraju, ali
  one ne otkrivaju koje slovo pripada kom modelu.

Oba fajla su u `.gitignore`: CSV sadrži pun tekst članaka, a on se nikad ne objavljuje
(NFR-L-001). U repo i README ide samo zbirna tabela po modelu: udeo vernih sažetaka, prosečna
ocena srpskog, broj neuspelih poziva i trošak.

| Kolona | Ko popunjava | Značenje |
| --- | --- | --- |
| `unsupported_claim` | vlasnik | `da` ako sažetak ili naslov tvrdi nešto čega nema u `source_text`; inače `ne` |
| `serbian_quality` | vlasnik | ocena srpskog 1–5 |
| `notes` | vlasnik | slobodan tekst |

### Pred-provera vernosti (sudija)

Opciono, pre ocenjivanja: model koji nije kandidat ni iz porodice autora koda (podrazumevano
`google/gemini-4-carbon`) označi tvrdnje koje izvor ne podržava. Ne vidi ključ.

```bash
uv run --env-file ../.env python ../eval/judge_claims.py
```

Piše `blind_test_judge.csv` (u `.gitignore`): po red za svaku tvrdnju, sa doslovnim delom
sažetka (`claim`), najbližim citatom iz izvora (`evidence`) i kratkim razlogom. Skripta
mašinski odbacuje tvrdnju koja nije doslovan deo sažetka i briše citat koji nije doslovan
deo izvora (`evidence_verified = ne`). Tvrdnja koju sudija nije prepisao doslovno ostaje,
sa `claim_verified = ne`, i sažetak se i dalje računa kao označen. Uz CSV ide
`blind_test_judge_meta.json` sa sudijom i spiskom ocenjenih dokumenata: rezultat odbija da
računa ako neki dokument sa izlazom nije ocenjen, jer bi se računao kao veran. Trošak za 30
dokumenata je oko 0,12 USD.

**Ovo je predlog, ne oznaka** (SPEC 0.6): skripta ne dira kolone u `blind_test.csv`. Kolonu
`unsupported_claim` i dalje popunjava vlasnik, za svaki red, i za redove koje sudija nije
označio. Sudija je namerno strog (radije označi previše nego što propusti), pa oznaka znači
„proveri ovo“, ne „netačno“. Ocenu srpskog sudija ne daje, da ne bi sidrio vlasnika.

### Skraćen postupak (odluka vlasnika, SPEC 13)

Vernost daje sudija za svih 90 redova; vlasnik ocenjuje samo `serbian_quality`, za prvih
10 dokumenata u fajlu (redosled je nasumičan). U Claude aplikaciji to ide kroz panel
„Blind test: srpski“, koji upisuje ocene pravo u `blind_test.csv`. Rezultat:

```bash
uv run python ../eval/score_blind_test.py --vernost sudija --srpski 10
```

Tabela tada u zaglavlju kaže da vernost daje sudija i, uz prosek srpskog, broj ocenjenih
redova (`n`). Sudija je strog, pa apsolutni udeo vernih potcenjuje vernost; za poređenje
modela je pouzdaniji nego kao broj.

### Zbirni rezultat

Kad su svi redovi ocenjeni:

```bash
uv run python ../eval/score_blind_test.py
```

Skripta odbija da računa dok bilo koji sažetak nije ocenjen. Ispisuje Markdown tabelu po
modelu (udeo vernih uz brojilac i imenilac, prosečna ocena srpskog, neuspeli pozivi, trošak)
za README, a ako postoji `blind_test_judge.csv`, i odziv i preciznost sudije prema vlasniku.
Taj broj odlučuje da li sudija sme da pomaže i kod `summaries_review.csv` u F4.

Napomene za tumačenje rezultata:

- `anthropic/claude-haiku-5.5` i `openai/gpt-6-luna` ne podržavaju `temperature` (prema
  `supported_parameters` OpenRouter-a), pa se kod njih ponovljivost oslanja samo na keš.
- Klijent šalje `reasoning.effort=none`. Kandidat koji to ne podržava pokazaće se kroz
  greške (`LLMError`) ili odsečen izlaz u koloni `error`.

Skupovi `cluster_pairs.csv` i `summaries_review.csv` i skripta `run_eval.py` dolaze u F3 i F4.
