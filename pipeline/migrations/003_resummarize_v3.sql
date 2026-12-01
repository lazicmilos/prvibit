-- SPEC 1.9: kategorije iz `event_summary_v2` su šire od uskog AI feeda (popusti kao `hardware`,
-- `big_tech`), a `pending` ne gleda verziju prompta. Neobjavljeni sažeti događaji se zato
-- sažimaju ponovo sa v3; do tada ih `select_feed` ne bira (`summarized_at` je NULL).
-- Objavljeni zadržavaju sažetak, da arhiva pokazuje ono što je objavljeno (ADR-002).
-- Samo poslednja 72 h (prozor ingesta i klasterisanja): stariji događaj bi za `min_score` 0,3
-- trebalo da ima osnovu skora ≥ 0,3 · e³ ≈ 6, a bez grupisanja (prag 0,95) to je jedan izvor
-- uz ~3000 HN poena. Ponovno sažimanje takvih bi bilo plaćeno, a u feed ne bi ušli.
UPDATE events SET summarized_at = NULL
WHERE feed_date IS NULL AND title_sr IS NOT NULL AND first_seen >= now() - interval '72 hours';
