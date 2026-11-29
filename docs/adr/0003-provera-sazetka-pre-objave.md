# ADR-003: Provera sažetka pre objave (sudija u pipeline-u)

Status: Prihvaćeno | Datum: 29.11.2026. | Autori: Miloš Lazić

## Kontekst

Kapija F4 traži verne sažetke (SPEC 13). Merenje v1 dalo je 73% vernih (8/30 sa tvrdnjom koje
nema u izvoru), a prompt v2 i poređenje šest modela pokazali su da nijedan model sam ne piše bez
ozbiljnih grešaka: najbolji 3/30, izabrani `gpt-6-luna-pro` 6/30 (`eval/README.md`). Vlasnik
je odlučio da je kriterijum „nula ozbiljnih grešaka“, a da se vernost meri automatski, uz
odziv provere izmeren na podmetnutim greškama, jer ručna provera nije pouzdana.

## Odluka

Svaki sažetak pre upisa proverava sudija (`aitracker/verify.py`, prompt `judge_claims_v2`):

1. Model iz `config/llm.yaml` (`summary`) piše sažetak (`event_summary_v2`).
2. Sudija (`judge`) navodi tvrdnje koje izvor ne podržava i svakoj daje vrstu. Ozbiljnost
   određuje tabela vrsta u kodu, ne model: sitna je samo `prevod`.
3. Bez ozbiljne tvrdnje: sažetak se upisuje i objavljuje.
4. Sa ozbiljnom tvrdnjom: sažetak se piše još jednom (`event_summary_fix_v1`, uz spisak
   tvrdnji), pa ga sudija proverava ponovo. Ako ni tada ne prođe, događaj se ne objavljuje
   (`summarized_at` postavljen, bez naslova; `runs.errors` dobija obaveštenje `withheld`).
5. Neispravan odgovor sudije znači da sažetak nije proveren, pa se ne objavljuje.

Modeli za sažetke i sudiju su u `config/llm.yaml` (verzionisano, uz obrazloženje);
`LLM_MODEL` iz okruženja i dalje bira model za dopunu modela, izmeren u F3. Sudija deli budžet
i keš sa ostalim pozivima (`LLMClient.with_model`).

## Razlozi

- „Nula ozbiljnih“ postaje svojstvo sistema, a ne modela: nijedan izmereni model ga ne ispunjava.
- Odziv sudije je izmeren na 32 podmetnute greške šest vrsta: 31/32 (`eval/README.md`).
- Lažna uzbuna sudije košta jednu vest manje u feedu, ne pogrešnu vest; SPEC 10.3 kaže da je
  kratak feed ispravno ponašanje.
- Na 30 lokalnih tekstova: 29 objavljeno, 1 zadržan (izjava pripisana pogrešnom govorniku).

## Posledice

- (+) Na sajt ne izlazi sažetak koji sudija označi kao ozbiljno neveran.
- (+) Tabela ozbiljnosti i prompt su zajednički za pipeline i merenje (`eval/compare_models.py`).
- (−) Trošak: do 4 poziva po događaju umesto 1. Gornja granica ~2,7 USD mesečno za sažetke i
  proveru (1000 događaja), uz budžet od 5 USD; lokalno je ~7 događaja dnevno.
- (−) Greška vrste koju sudija ne prepoznaje prolazi; preciznost sudije nije izmerena.
- (−) Dva modela za sažetke u repou i treći (dopuna) u okruženju; promena modela je izmena
  `config/llm.yaml` u PR-u.

## Kada se odluka preispituje

Ako udeo zadržanih događaja u F6 pređe 20%, ili ako vlasnik u objavljenom sažetku nađe ozbiljnu
grešku koju sudija nije označio.

## Razmotrene alternative

- **Bolji model bez provere:** odbačeno, najbolji izmereni ima 3/30, a skuplji ne staje u
  budžet sa ostalim koracima.
- **Dalje doterivanje prompta:** odbačeno, v2 je ispravio greške iz v1, a nove su se pojavile
  na drugim mestima.
- **Ručna provera vlasnika:** odbačeno, u v1 vlasnik u prvom prolazu nije uočio nijednu od 8
  grešaka.
