-- Slug je bio `identity.normalize(ime)`, pa je mogao da sadrži `:`, `+`, `(`, ne-ASCII i sl.
-- Takav model izvoz izostavlja (SPEC 12.1: slug je ime fajla i deo URL-a). Ovde se stari
-- slugovi prevode istim pravilima kao `identity.slugify` (NFKD, samo ASCII, malim slovima,
-- ostalo u `-`, bez ponovljenih crtica i bez `._-` na krajevima; prazan → `model`).
-- Ispravni slugovi se ne diraju, pa postojeće adrese ostaju iste. Ako je novi slug zauzet
-- (ispravnim slugom ili drugim prevedenim), dobija sufiks `-{id}`, koji je jedinstven.
WITH fixed AS (
  SELECT id,
         COALESCE(NULLIF(
           regexp_replace(
             regexp_replace(
               regexp_replace(
                 lower(regexp_replace(normalize(slug, NFKD), '[^\x01-\x7F]', '', 'g')),
                 '[^a-z0-9._-]+', '-', 'g'),
               '-{2,}', '-', 'g'),
             '^[._-]+|[._-]+$', '', 'g'),
           ''), 'model') AS base
  FROM models
  WHERE slug !~ '^[a-z0-9][a-z0-9._-]*$'
), ranked AS (
  SELECT id, base, row_number() OVER (PARTITION BY base ORDER BY id) AS rn
  FROM fixed
)
UPDATE models m
SET slug = CASE
             WHEN r.rn = 1 AND NOT EXISTS (SELECT 1 FROM models o WHERE o.slug = r.base)
               THEN r.base
             ELSE r.base || '-' || m.id
           END,
    updated_at = now()
FROM ranked r
WHERE m.id = r.id;
