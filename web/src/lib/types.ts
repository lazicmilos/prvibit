// Tipovi JSON izvoza (SPEC 12.1), usklađeni sa Pydantic šemama u pipeline/src/aitracker/export.py.
// Datumi su ISO niske: `YYYY-MM-DD` za dan, ISO 8601 u UTC za trenutak.

export type Category = "ai" | "hardware" | "big_tech" | "security";

/** Stavka `models.json`: polja za listu i filtere (FR-007). */
export interface ModelListItem {
  slug: string;
  name: string;
  org: string | null;
  released_at: string | null;
  params_b: number | null;
  context_window: number | null;
  price_in: number | null;
  price_out: number | null;
  license: string | null;
  open_weights: boolean | null;
  verified: boolean;
}

export interface PricePoint {
  observed_at: string;
  price_in: number | null;
  price_out: number | null;
}

/** Objavljen događaj koji pominje model; `date` je dan feeda. */
export interface EventRef {
  id: number;
  date: string;
  title: string;
}

/** `models/{slug}.json`: pun zapis modela (FR-008). */
export interface ModelFile extends ModelListItem {
  summary_sr: string | null;
  source_url: string;
  /** Polje → izvor: `openrouter`, `huggingface` ili `llm:<url najave>`. */
  field_sources: Record<string, string>;
  price_history: PricePoint[];
  events: EventRef[];
}

export interface SourceRef {
  source: string;
  url: string;
  title: string;
  published_at: string | null;
}

export interface ModelRef {
  slug: string;
  name: string;
}

/** Stavka `feed/{datum}.json`, redom kojim je feed izabran. */
export interface FeedEvent {
  id: number;
  title: string;
  summary: string;
  category: Category;
  sources: SourceRef[];
  models: ModelRef[];
}

export interface Meta {
  generated_at: string;
  model_count: number;
  last_run_status: "ok" | "partial";
}
