import assert from "node:assert/strict";
import { test } from "node:test";

import { fieldSource } from "./sources.ts";
import type { ModelFile } from "./types.ts";

const model: ModelFile = {
  slug: "otvoreni-7b", name: "Otvoreni 7B", org: null, released_at: null, params_b: 7,
  context_window: 32768, price_in: 0, price_out: 0, license: "apache-2.0", open_weights: true,
  verified: true, summary_sr: null, source_url: "https://huggingface.co/grupa/otvoreni-7b",
  field_sources: { params_b: "huggingface", price_in: "openrouter",
                   license: "llm:https://lab.example/najava" },
  price_history: [], events: [],
};

test("polje izvora koji je napravio zapis vodi na stranicu modela", () => {
  assert.deepEqual(fieldSource(model, "params_b"),
                   { label: "Hugging Face", url: "https://huggingface.co/grupa/otvoreni-7b" });
});

test("polje drugog strukturiranog izvora vodi na pretragu tog izvora", () => {
  assert.deepEqual(fieldSource(model, "price_in"),
                   { label: "OpenRouter", url: "https://openrouter.ai/models?q=Otvoreni%207B" });
});

test("LLM dopuna vodi na najavu; polje bez izvora nema link", () => {
  assert.equal(fieldSource(model, "license")?.url, "https://lab.example/najava");
  assert.equal(fieldSource(model, "released_at"), null);
});

test("link koji nije http(s) se ne prikazuje kao link", () => {
  const bad = { ...model, field_sources: { license: "llm:data:text/html,<b>x</b>",
                                           params_b: "llm:javascript:alert(1)" } };
  assert.deepEqual(fieldSource(bad, "license"),
                   { label: "najava laboratorije (AI ekstrakcija)", url: null });
  assert.equal(fieldSource(bad, "params_b")?.url, null);
});
