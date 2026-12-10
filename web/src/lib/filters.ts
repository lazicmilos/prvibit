// Filteri i sortiranje liste modela (FR-007); stanje živi u URL query parametrima (SPEC 12.2).
import type { ModelListItem } from "./types.ts";

export const SORTS = {
  noviji: "Datum izdanja, noviji prvo",
  stariji: "Datum izdanja, stariji prvo",
  jeftiniji: "Cena ulaza, jeftiniji prvo",
  skuplji: "Cena ulaza, skuplji prvo",
} as const;
export type Sort = keyof typeof SORTS;

export interface Filters {
  org: string;
  license: string;
  open: "" | "da" | "ne";
  priceMin: number | null;
  priceMax: number | null;
  contextMin: number | null;
  sort: Sort;
}

export const DEFAULT_FILTERS: Filters = {
  org: "", license: "", open: "", priceMin: null, priceMax: null, contextMin: null,
  sort: "noviji",
};

// Imena parametara su deo javnog URL-a: menjaju se samo uz preusmerenje starih linkova.
const PARAM = {
  org: "org", license: "licenca", open: "otvoreni", priceMin: "cena_od", priceMax: "cena_do",
  contextMin: "kontekst", sort: "sort",
} as const;

function nonNegative(raw: string | null): number | null {
  if (raw === null || raw.trim() === "") return null;
  const value = Number(raw);
  return Number.isFinite(value) && value >= 0 ? value : null;
}

/** Neispravan ili nepoznat parametar se ignoriše: ručno izmenjen link ne ruši stranicu. */
export function parseFilters(params: URLSearchParams): Filters {
  const open = params.get(PARAM.open);
  const sort = params.get(PARAM.sort);
  return {
    org: params.get(PARAM.org) ?? "",
    license: params.get(PARAM.license) ?? "",
    open: open === "da" || open === "ne" ? open : "",
    priceMin: nonNegative(params.get(PARAM.priceMin)),
    priceMax: nonNegative(params.get(PARAM.priceMax)),
    contextMin: nonNegative(params.get(PARAM.contextMin)),
    sort: sort !== null && Object.hasOwn(SORTS, sort) ? (sort as Sort) : DEFAULT_FILTERS.sort,
  };
}

/** Samo vrednosti različite od podrazumevanih, stalnim redom, da link bude kratak i stabilan. */
export function toSearchParams(filters: Filters): URLSearchParams {
  const params = new URLSearchParams();
  for (const key of Object.keys(PARAM) as (keyof Filters)[]) {
    const value = filters[key];
    if (value !== DEFAULT_FILTERS[key] && value !== null && value !== "") {
      params.set(PARAM[key], String(value));
    }
  }
  return params;
}

/** Da li je uključen bar jedan filter (sortiranje nije filter). */
export function hasFilters(filters: Filters): boolean {
  return toSearchParams({ ...filters, sort: DEFAULT_FILTERS.sort }).size > 0;
}

function matches(m: ModelListItem, f: Filters): boolean {
  if (f.org && m.org !== f.org) return false;
  if (f.license && m.license !== f.license) return false;
  if (f.open && m.open_weights !== (f.open === "da")) return false;
  // Model bez poznate vrednosti ne prolazi filter po toj vrednosti (FR-003: NULL nije procena).
  if (f.priceMin !== null && (m.price_in === null || m.price_in < f.priceMin)) return false;
  if (f.priceMax !== null && (m.price_in === null || m.price_in > f.priceMax)) return false;
  if (f.contextMin !== null && (m.context_window === null || m.context_window < f.contextMin)) {
    return false;
  }
  return true;
}

type Key = string | number | null;

/** Nepoznata vrednost je uvek na kraju, u oba smera; isti ključ rešava slug, pa je red stabilan. */
function compare(a: Key, b: Key, descending: boolean): number {
  if (a === b) return 0;
  if (a === null) return 1;
  if (b === null) return -1;
  const order = a < b ? -1 : 1;
  return descending ? -order : order;
}

export function applyFilters(models: readonly ModelListItem[], f: Filters): ModelListItem[] {
  const key = (m: ModelListItem): Key =>
    f.sort === "noviji" || f.sort === "stariji" ? m.released_at : m.price_in;
  const descending = f.sort === "noviji" || f.sort === "skuplji";
  return models
    .filter((m) => matches(m, f))
    .sort((a, b) => compare(key(a), key(b), descending) || compare(a.slug, b.slug, false));
}

/** Vrednosti za padajuće liste: sortirane, bez `null`. */
export function distinct(models: readonly ModelListItem[], pick: (m: ModelListItem) => string | null): string[] {
  const values = new Set<string>();
  for (const m of models) {
    const value = pick(m);
    if (value !== null) values.add(value);
  }
  return [...values].sort((a, b) => a.localeCompare(b, "sr-Latn"));
}
