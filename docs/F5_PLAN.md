# F5 plan: sajt (radna verzija)

Planiranje faze F5 pre nego što kapija F4 prođe (SPEC 0.1). Ovde su odluke vlasnika, obrazloženja
i otvorena pitanja. Kod sajta se ne piše dok F4 ne prođe.

## Odluke

| # | Odluka | Datum | Obrazloženje |
| --- | --- | --- | --- |
| 1 | Ime proizvoda: **Kontekst** | 29. 11. 2026. | Ima dvostruko značenje: context window je ključno polje modela, a sajt daje kontekst vestima. Kratko je i bez „AI“ u imenu. |
| 2 | Vizija ostaje kao u SPEC 1: tracker modela je jezgro, a feed donosi samo najbitnije vesti (≤ 10 dnevno) | 29. 11. 2026. | Ime ne sme da obeća širok tech portal: tu bi sajt bio slabiji od velikih portala, a diferencijator su strukturirani podaci o modelima na srpskom. |
| 3 | Vizuelni pravac: B („Novine“) kao osnova, uz elemente pravca A | 29. 11. 2026. | Vlasnik je izabrao B. Predlog kombinacije D je na skicama i čeka potvrdu. |

## Skice

Artifakt sa skicama: https://claude.ai/artifact/NBFWmHzmcsHE1aKKqu4beA (privatan)

- A · Tabela: tracker prvi, Inter i JetBrains Mono, bela pozadina i plava boja.
- B · Novine: feed prvi, Source Serif 4 i Inter, topla pozadina boje papira i rđastocrvena boja.
- C · Terminal: tamno i gusto, ceo sajt u monospace fontu (odbačeno).
- D · A + B: tipografija i boje iz B, raspored iz A (tabela modela pre feeda), svetla i tamna tema.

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

## Otvorena pitanja

- Domen (videti tabelu iznad).
- Potvrda kombinacije D, ili izmene.
- Šta početna strana prikazuje kad je feed prazan ili slab.
- Struktura stranice „Kako radi“ (FR-018).
- Da li ruta `/` ostaje „feed + 5 modela“ (SPEC 12.2) ili tabela ide prva. Ako tabela ide prva, treba izmeniti SPEC 12.2 uz odobrenje vlasnika.
