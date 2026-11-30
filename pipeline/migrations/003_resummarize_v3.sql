-- SPEC 1.9: kategorije iz `event_summary_v2` su šire od uskog AI feeda (popusti kao `hardware`,
-- `big_tech`), a `pending` ne gleda verziju prompta. Neobjavljeni sažeti događaji se zato
-- sažimaju ponovo sa v3; do tada ih `select_feed` ne bira (`summarized_at` je NULL).
-- Objavljeni zadržavaju sažetak, da arhiva pokazuje ono što je objavljeno (ADR-002).
UPDATE events SET summarized_at = NULL
WHERE feed_date IS NULL AND title_sr IS NOT NULL;
