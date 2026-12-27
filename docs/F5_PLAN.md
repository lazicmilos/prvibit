# F5 plan: sajt (radna verzija)

> **Stanje 9. 12. 2026. (arhivski dokument, ne SPEC).** Plan je pisan pre koda sajta i čuva odluke vlasnika
> iz planiranja. Izvor istine ostaje `SPEC.md`. Šta je od ovoga primenjeno:
>
> - Odluka 1: ime „Prvi bit“ je u SPEC 1.10 i `web/src/lib/site.ts` (#35). Domen nije kupljen; sajt je na `prvibit.pages.dev`.
> - Odluke 3, 5, 7, 8 (vizuelni pravac H, oznaka „Poslednje vesti“, tamna tema H, „Kako radi“ u tri tačke sa linkom samo
>   u podnožju): **nisu primenjene**. Sajt u `main` ima jednostavan izgled i „Kako radi“ u glavnoj navigaciji.
>   Ako ih vlasnik i dalje želi, to je poseban zadatak u F5.
> - Odluka 9: čeka potvrdu vlasnika.

Planiranje faze F5 pre nego što kapija F4 prođe (SPEC 0.1). Ovde su odluke vlasnika, obrazloženja
i otvorena pitanja. Kod sajta se ne piše dok F4 ne prođe.

## Odluke

| # | Odluka | Datum | Obrazloženje |
| --- | --- | --- | --- |
| 1 | Ime proizvoda: **Prvi bit**, domen **prvibit.rs** (odluka vlasnika; zamenjuje ranije izbore „Kontekst“ i „Kontam“) | 30. 11. 2026. | „Bit“ ima dvostruko značenje: jedinica informacije i „bit stvari“ (suština). „Prvi bit“ = ono što prvo treba da znaš. Rizik: „prvi“ može da se čita kao „prvi sa vešću“, a pipeline radi jednom dnevno (NFR-F-001: do 24 h), pa slogan ne sme da obećava brzinu. RNIDS WHOIS 30. 11. 2026: „prvibit.rs is available“; prvibit.com je takođe slobodan (Verisign RDAP). Ništa nije kupljeno. |
| 2 | Vizija ostaje kao u SPEC 1: tracker modela je jezgro, a feed donosi samo najbitnije vesti (≤ 10 dnevno) | 29. 11. 2026. | Ime ne sme da obeća širok tech portal: tu bi sajt bio slabiji od velikih portala, a diferencijator su strukturirani podaci o modelima na srpskom. |
| 3 | Vizuelni pravac: **H = F („Monohrom“) + odeljak „Novi modeli“ iz G** (zamenjuje raniji izbor B) | 29. 11. 2026. | Playfair Display 900 za logo i naslove, Source Serif 4 za tekst, JetBrains Mono za oznake, datume i brojeve; samo crno i belo. Modeli na `/` su lista na beloj pozadini ispod dvostruke linije, naslov „Novi modeli“. Raspored odgovara SPEC 12.2 (`/` = feed + najnoviji modeli), pa SPEC ne treba menjati. Rizici: veliki Playfair 900 mora da se učita bez skoka rasporeda (NFR-P-001: `font-display`, podskup latinice sa č ć š ž đ), a početna strana zavisi od kvaliteta feeda. |
| 4 | Domen: `ukontekstu.com` odbijen; kontekst.com je zauzet | 29. 11. 2026. | Traži se novi predlog. |
| 5 | Prazan feed: `/` prikazuje poslednji dan sa vestima, jasno označen („Poslednje vesti · 28. 11. 2026.“); prag se ne spušta | 29. 11. 2026. | Strana nikad nije prazna, a ništa se ne izmišlja niti krije. Niži prag bi stavio slabe vesti na naslovnu stranu, suprotno FR-014. Ne menja SPEC: prikaz koristi postojeći `feed/index.json` (12.1). |
| 6 | (Zastarelo, B više nije izabran) Tamna tema za B: topla tamna pozadina (#16130f), narandžasta (#f4a26b) umesto rđastocrvene | 29. 11. 2026. | SPEC 12.2 traži light i dark po `prefers-color-scheme`. Skica „B · Novine, tamna“. |
| 7 | Tamna tema za H: topli grafit (pozadina #24221f, tekst #ece7df, sporedni tekst #b8b1a6, linije #48443e), bez boje. Prva verzija (#0a0a0a) je odbijena kao pretamna | 29. 11. 2026. | SPEC 12.2 traži light i dark po `prefers-color-scheme`. Svi parovi su iznad 4,5:1 (NFR-A-001). Skica „H · tamna“. |
| 8 | „Kako radi“ (FR-018): samo tri tačke na jednom ekranu telefona, bez detalja; link samo u podnožju (ne u glavnoj navigaciji) | 29. 11. 2026. | Vlasnik je hteo da ukloni stranicu. Ona je ostala jer je FR-018 obavezan (M), a sažeci se objavljuju bez ljudskog pregleda, pa čitalac mora da zna da ih piše AI (videti i transparentnost u EU AI Act-u, neprovereno pravno). Tri tačke: (1) izvori poimence, (2) sažetke piše AI, može da pogreši, prazna polja se ne procenjuju, (3) formula skora rečima. Formula u punom obliku, težine i rezultati evaluacije su u README. Ispunjava FR-018 bez izmene SPEC-a. Prva verzija sa detaljima na rasklapanje je odbijena kao preduga. |
| 9 | (Preporuka, čeka potvrdu vlasnika) Pipeline ostaje jednom dnevno u v1; dva puta dnevno se preispituje posle kapije F6 | 30. 11. 2026. | Drugo pokretanje ne bi učinilo sajt prvim (portali objavljuju za nekoliko minuta), a udvostručuje šanse za neuspešan dan pred kapijom F6 (30 od 30). LLM trošak bi ostao skoro isti (obrađuje se samo nov sadržaj), ali feed ima ograničenje od 10 dnevno, pa bi jutarnje pokretanje često popunilo dan. Pravi problem je kašnjenje zakazanog pokretanja: cron je 05:00 UTC, a run-ovi 22–29. 11. su počinjali u 12:54–15:27 UTC. Predložen je poseban zadatak za ispravku. Pipeline je van obima ove sesije. |

## Skice

Artifakt sa skicama: https://claude.ai/artifact/NBFWmHzmcsHE1aKKqu4beA (privatan)

- A · Tabela: tracker prvi, Inter i JetBrains Mono, bela pozadina i plava boja.
- B · Novine: feed prvi, Source Serif 4 i Inter, topla pozadina boje papira i rđastocrvena boja.
- C · Terminal: tamno i gusto, ceo sajt u monospace fontu (odbačeno).
- B · Novine, tamna: tamna verzija izabranog pravca.
- D · A + B: tipografija i boje iz B, raspored iz A, svetla i tamna tema (odbačeno).

### Pravci v2 (skill UI UX Pro Max)

Na zahtev vlasnika pravci su napravljeni ponovo, iz preporuka skill-a
[ui-ux-pro-max](https://github.com/nextlevelbuilder/ui-ux-pro-max-skill) (commit `968fb31`).
Skill je instaliran samo u kontejneru ove sesije, ne u repou. Svi pravci su u novinskom stilu,
jer je vlasnik izabrao B.

- E · Dnevnik: Newsreader + Roboto (par „News Editorial“), paleta News/Media (crvena #DC2626 i plava za linkove #1E40AF), numerisane vesti.
- F · Monohrom: Playfair Display 900 + Source Serif 4 + JetBrains Mono (par „Minimalist Monochrome Editorial“), samo crno i belo.
- H · F + „Novi modeli“ iz G: **izabrano**.
- G · Časopis: Libre Bodoni + Public Sans (par „Magazine Style“), stil Editorial Grid / Magazine: inicijal, dve kolone vesti, dvostruka linija.

Odbačeni predlozi skill-a: „AI-Native UI“ (ljubičasta i cijan; AI kliše, animacije teksta koji se kuca
nemaju smisla za statički sajt) i „HUD / Sci-Fi FUI“ (sam skill ga ocenjuje kao visok rizik za
pristupačnost, što je u sukobu sa NFR-A-001). Pozadina iz palete News/Media (#FEF2F2, ružičasta) je
zamenjena belom.

## Domen

Provera preko RDAP-a, 29. 11. 2026. Ništa nije kupljeno.

| Domen | Stanje |
| --- | --- |
| kontekst.com | zauzet (od 2003, ističe 2. 7. 2027.) |
| kontekst.net, .org, .dev, .app | zauzeti |
| kontekst.ai, .news | neprovereno (RDAP je odbio upit: previše zahteva) |
| kontekst.rs | neprovereno (`.rs` nema javni RDAP; proveriti na RNIDS) |
| ukontekstu.com, citajkontekst.com, kontekst-ai.com | slobodni po registru |
| kontekst.tech, .page, .io, .site, .blog | slobodni po registru |

„Slobodan po registru“ znači da RDAP registra ne vraća zapis. Pre kupovine treba proveriti cenu
i da li Cloudflare Registrar prodaje taj TLD (SPEC 17).

## Kandidati za ime sa igrom reči (domen)

Provera .com preko Verisign RDAP-a, 29. 11. 2026.

| Ime | Igra reči | .com |
| --- | --- | --- |
| Latentno | latentni prostor modela / ono što je ispod površine | latentno.com slobodan |
| Gradijent | gradient descent / postepena promena, trend | gradijent.com slobodan |
| Puna pažnja | „Attention is all you need“ / obrati pažnju | punapaznja.com slobodan |
| Pažljivo | pažnja (attention) / čitaj pažljivo | pazljivo.com slobodan |
| Slojevi | slojevi mreže / slojevi priče | slojevi.com slobodan |
| Pažnja, Težine, Sloj, Prozor | jače igre reči, ali .com zauzet | paznja.tech, tezine.tech, sloj.tech slobodni |

Vlasnik je odbio sve kandidate iz ove tabele, kao i `aikontekst.com` (29. 11. 2026.). Slobodni opisni .com, nepredloženi kao izbor: aipregled, aiindeks, aihronika, aisazeto.

Zahtev vlasnika (29. 11. 2026.): ime zvučno na srpskom kao „Kontekst“, a domen isti kao ime. „Context“ (engleski) je odbačen: gubi srpski identitet i ne može da se nađe pretragom.

Sve kratke uobičajene srpske reči su zauzete na .com (provereno 37, npr. vektor, prizma, obzor, jezgro, puls, iskra, uvid). Kandidati sa istim imenom i domenom (.com preko Verisign RDAP-a; .rs preko DNS-a, NXDOMAIN = verovatno slobodan, potvrditi na RNIDS-u):

| Ime | Smisao | .com | .rs |
| --- | --- | --- | --- |
| Poenta | „poenta“ vesti: suština, ono što treba da znaš | zauzet | verovatno slobodan |
| Ključno | ono što je ključno; i „ključ“ | slobodan | verovatno slobodan |
| Sažeto | sve bitno, sažeto | zauzet | verovatno slobodan |
| Jezgrovito | kratko i suštinski; „jezgro“ | slobodan | verovatno slobodan |
| Kontekst | (izabrano ime) | zauzet | zauzet; kontekst.tech slobodan po registru |

Odbijeni i ovi kandidati (dovoljno zvučni nisu): Poenta, Ključno, Sažeto, Jezgrovito, modeli.rs, aimodeli.rs; mojmodel.rs (predlog vlasnika) odbačen jer „moj“ obećava naloge i lične funkcije van obima (SPEC 2).

Treći krug, srpski sleng i igre sa „AI“ (zahtev: lako se pamti, prvo bih kliknuo):

| Ime | Smisao | Domen (isto ime) |
| --- | --- | --- |
| Kontam | „kontam“ = razumem; zvuči kao Kontekst | kontam.rs (verovatno slobodan) |
| AImo | „ajmo“ + AI | aimo.rs (verovatno slobodan) |
| AI bre | „bre“ | aibre.rs (verovatno slobodan), ajbre.com slobodan |
| Skontao | „skontao“ = shvatio | skontao.com, skontao.rs |
| Kontaj | „kontaj“ = shvati | kontaj.com, kontaj.rs |

Zauzeti: ajde, skontaj, kapiraj, fazon, staima (.com i .rs).

`.rs` ne prodaje Cloudflare Registrar (koliko je poznato), nego registrari ovlašćeni kod RNIDS-a; DNS i Pages mogu ostati na besplatnom Cloudflare nalogu. To menja podrazumevanu vrednost u SPEC 17 (.com preko Cloudflare Registrara).

Ime ne blokira F5: do odluke sajt radi na `*.pages.dev`, a ime je jedna konstanta (SPEC 17).

## Otvorena pitanja

- Kupovina prvibit.rs (vlasnik). Cena .rs kod ovlašćenih registara je oko 2.300–2.500 RSD godišnje sa PDV-om (npr. Hostingsrbija 2.300, Metoda 2.400, BeoHosting 2.500), a obnova obično košta isto. prvibit.com je takođe slobodan (oko 11,17 USD godišnje kod Cloudflare-a); vredi ga uzeti uz .rs da ga niko drugi ne zauzme. DNS i Pages ostaju na besplatnom Cloudflare nalogu (nameserveri registrara se preusmere na Cloudflare).
- Izmena SPEC 17 (traži odobrenje vlasnika): domen `.rs` kod domaćeg registrara umesto `.com` preko Cloudflare Registrara; ime „Prvi bit“ umesto radnog naziva u `web/src/lib/site.ts`. Trošak domena (~21 EUR godišnje) je jedini trošak van besplatnih planova; SPEC ga je i ranije predviđao (.com).
- Skice još nose logo „Kontekst“; zameniti sa „Prvi bit“.

- Analitika poseta: nije odlučeno. Ako se uvodi, mora biti besplatna i navedena na „Kako radi“.
- Skica H još ima „Kako“ u glavnoj navigaciji; po odluci 8 link ide samo u podnožje.
- Domen (videti tabelu iznad).
