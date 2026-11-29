-- ADR-002: vreme poslednjeg sažetka događaja. Sažetak se pravi kad je NULL ili starije od
-- `updated_at`, tj. kad je događaju posle sažetka pridružen dokument.
ALTER TABLE events ADD COLUMN summarized_at TIMESTAMPTZ;
