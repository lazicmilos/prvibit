import assert from "node:assert/strict";
import { test } from "node:test";

import {
  applyFilters, DEFAULT_FILTERS, hasFilters, parseFilters, toSearchParams,
} from "./filters.ts";
import type { ModelListItem } from "./types.ts";

function model(slug: string, fields: Partial<ModelListItem> = {}): ModelListItem {
  return {
    slug, name: slug, org: null, released_at: null, params_b: null, context_window: null,
    price_in: null, price_out: null, license: null, open_weights: null, verified: false,
    ...fields,
  };
}

const models = [
  model("a", { org: "Lab", released_at: "2026-11-01", price_in: 3, context_window: 200_000,
               license: "proprietary", open_weights: false }),
  model("b", { org: "Lab", released_at: "2026-10-01", price_in: 0.5, context_window: 32_000,
               license: "apache-2.0", open_weights: true }),
  model("c", { org: "Drugi", released_at: null, price_in: null }),
  model("d", { org: "Drugi", released_at: "2026-11-01", price_in: 1 }),
];
const slugs = (list: ModelListItem[]) => list.map((m) => m.slug);

test("podrazumevano: noviji prvo, isti datum po slugu, bez datuma na kraju", () => {
  assert.deepEqual(slugs(applyFilters(models, DEFAULT_FILTERS)), ["a", "d", "b", "c"]);
});

test("nepoznata cena je na kraju u oba smera", () => {
  assert.deepEqual(slugs(applyFilters(models, { ...DEFAULT_FILTERS, sort: "jeftiniji" })),
                   ["b", "d", "a", "c"]);
  assert.deepEqual(slugs(applyFilters(models, { ...DEFAULT_FILTERS, sort: "skuplji" })),
                   ["a", "d", "b", "c"]);
});

test("filter po vrednosti isključuje model kome je vrednost nepoznata", () => {
  const f = { ...DEFAULT_FILTERS, priceMax: 1 };
  assert.deepEqual(slugs(applyFilters(models, f)), ["d", "b"]);
  assert.deepEqual(slugs(applyFilters(models, { ...DEFAULT_FILTERS, contextMin: 100_000 })), ["a"]);
  assert.deepEqual(slugs(applyFilters(models, { ...DEFAULT_FILTERS, open: "ne" })), ["a"]);
});

test("filteri se kombinuju", () => {
  const f = { ...DEFAULT_FILTERS, org: "Lab", priceMin: 1, license: "proprietary" };
  assert.deepEqual(slugs(applyFilters(models, f)), ["a"]);
});

test("URL: povratno preslikavanje i izostavljanje podrazumevanih vrednosti", () => {
  const f = { ...DEFAULT_FILTERS, org: "Primer Lab", open: "da" as const, priceMax: 2.5,
              sort: "jeftiniji" as const };
  const params = toSearchParams(f);
  assert.equal(params.toString(), "org=Primer+Lab&otvoreni=da&cena_do=2.5&sort=jeftiniji");
  assert.deepEqual(parseFilters(params), f);
  assert.equal(toSearchParams(DEFAULT_FILTERS).toString(), "");
});

test("kontekst 0 je ispravna vrednost filtera, ne „bez vrednosti“", () => {
  assert.equal(parseFilters(new URLSearchParams("kontekst=0")).contextMin, 0);
});

test("URL: neispravne vrednosti se ignorišu", () => {
  const f = parseFilters(new URLSearchParams("otvoreni=mozda&cena_od=-1&kontekst=x&sort=hack"));
  assert.deepEqual(f, DEFAULT_FILTERS);
  // Ključevi prototipa nisu načini sortiranja.
  for (const sort of ["toString", "constructor", "__proto__"]) {
    assert.equal(parseFilters(new URLSearchParams({ sort })).sort, DEFAULT_FILTERS.sort);
  }
});

test("sortiranje nije filter", () => {
  assert.equal(hasFilters({ ...DEFAULT_FILTERS, sort: "skuplji" }), false);
  assert.equal(hasFilters({ ...DEFAULT_FILTERS, contextMin: 8000 }), true);
});
