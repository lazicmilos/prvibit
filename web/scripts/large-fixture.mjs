#!/usr/bin/env node
// Veći izvoz u formatu SPEC 12.1 za merenje performansi (Lighthouse). Ne commituje se.
//
//   node scripts/large-fixture.mjs <izlazni-dir> [broj-modela] [broj-dana]
//
// Podrazumevano 1000 modela: OpenRouter `/api/v1/models` je 2. 12. 2026. vraćao 433 modela
// (fixture u pipeline/tests/fixtures/openrouter.json je skraćen na 11), a Hugging Face upit
// iz `huggingface.py` daje najviše 100 (`limit=100`, `min_likes` 1000; fixture: 6), od kojih
// se deo spaja sa OpenRouter-om preko `hugging_face_id`. Gornja granica danas je ~530; baza
// modele ne briše, pa 1000 ostavlja ~2x rezerve za rast tokom v1.
// Vrednosti su determinističke (seed), raspodele grubo prate OpenRouter odgovor
// (~65 organizacija, ~3% besplatnih, ~40% sa otvorenim težinama).
import { existsSync, mkdirSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import path from "node:path";

const [outDir, modelArg = "1000", dayArg = "60"] = process.argv.slice(2);
if (!outDir) {
  console.error("Upotreba: node scripts/large-fixture.mjs <izlazni-dir> [broj-modela] [broj-dana]");
  process.exit(2);
}
const MODELS = Number(modelArg);
const DAYS = Number(dayArg);

// mulberry32: mali PRNG sa seed-om, da dva pokretanja daju isti izvoz.
let seed = 20261202;
function rand() {
  seed = (seed + 0x6d2b79f5) | 0;
  let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
  t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
  return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
}
const pick = (list) => list[Math.floor(rand() * list.length)];
const chance = (p) => rand() < p;

const ORGS = Array.from({ length: 65 }, (_, i) => `Laboratorija ${String.fromCharCode(65 + (i % 26))}${i >= 26 ? Math.floor(i / 26) : ""}`);
const FAMILIES = ["Atlas", "Borealis", "Cirrus", "Delta", "Echo", "Fenix", "Granit", "Horizont", "Iris", "Jasen"];
const SIZES = ["Mini", "Flash", "Pro", "Instruct", "Chat", "Coder", "Vision", "Reasoner"];
const LICENSES = ["proprietary", "apache-2.0", "mit", "llama-community", "gemma", "other"];
const CONTEXTS = [8192, 32768, 65536, 128000, 131072, 200000, 262144, 1000000, 1048576];
const CATEGORIES = ["ai", "ai", "ai", "hardware", "big_tech", "security"];
const SOURCES = ["openai-blog", "deepmind-blog", "mistral-blog", "the-verge", "ars-technica", "techcrunch", "hackernews"];

const END = Date.UTC(2026, 11, 2);
const DAY = 86_400_000;
const isoDay = (ms) => new Date(ms).toISOString().slice(0, 10);
const isoMoment = (ms) => new Date(ms).toISOString().replace(/\.\d{3}Z$/, "Z");
const price = () => Math.round(10 ** (rand() * 3.3 - 1.7) * 1000) / 1000; // ~0,02–40 USD/1M

// Ključevi sortirani i stabilan redosled, kao export.py (SPEC 12.1).
function sortKeys(value) {
  if (Array.isArray(value)) return value.map(sortKeys);
  if (value && typeof value === "object") {
    return Object.fromEntries(Object.keys(value).sort().map((k) => [k, sortKeys(value[k])]));
  }
  return value;
}
function write(rel, data) {
  const file = path.join(outDir, rel);
  mkdirSync(path.dirname(file), { recursive: true });
  writeFileSync(file, JSON.stringify(sortKeys(data), null, 2) + "\n");
}

const models = [];
const slugs = new Set();
for (let i = 0; models.length < MODELS; i++) {
  const org = pick(ORGS);
  const name = `${pick(FAMILIES)} ${1 + (i % 7)}.${i % 10} ${pick(SIZES)}`;
  const slug = `${org}-${name}`.toLowerCase().replace(/[^a-z0-9.]+/g, "-");
  if (slugs.has(slug)) continue;
  slugs.add(slug);
  const known = !chance(0.08);
  const open = known ? chance(0.4) : null;
  const free = chance(0.03);
  const pin = known ? (free ? 0 : price()) : null;
  models.push({
    slug,
    name,
    org: known ? org : null,
    released_at: known ? isoDay(END - Math.floor(rand() * 900) * DAY) : null,
    params_b: open ? pick([1.5, 3, 7, 8, 14, 32, 70.6, 123, 405, 671]) : null,
    context_window: known ? pick(CONTEXTS) : null,
    price_in: pin,
    price_out: pin === null ? null : Math.round(pin * pick([1, 2, 4, 5, 8]) * 1000) / 1000,
    license: known ? (open ? pick(LICENSES.slice(1)) : "proprietary") : null,
    open_weights: open,
    verified: chance(0.7),
  });
}
models.sort((a, b) => a.slug.localeCompare(b.slug));

// Feed: ~10 događaja dnevno, 20% pominje 1–3 modela.
const dates = [];
const eventsBySlug = new Map();
let eventId = 1;
// Briše se samo prazan dir ili izvoz koji je napravila ova skripta (oznaka MARKER), da pogrešan
// argument (npr. `fixtures/data` ili `public/data`) ne obriše commitovane ili prave podatke.
const MARKER = ".large-fixture";
if (existsSync(outDir) && readdirSync(outDir).length > 0 && !existsSync(path.join(outDir, MARKER))) {
  console.error(`${outDir} nije prazan i nije ga napravila ova skripta; izaberi drugi dir.`);
  process.exit(2);
}
rmSync(outDir, { recursive: true, force: true });
mkdirSync(outDir, { recursive: true });
writeFileSync(path.join(outDir, MARKER), "");
for (let d = 0; d < DAYS; d++) {
  const date = isoDay(END - d * DAY);
  dates.push(date);
  const events = Array.from({ length: 8 + Math.floor(rand() * 5) }, () => {
    const id = eventId++;
    // Bez ponavljanja: izvoz navodi svaki model jednom po događaju (i događaj jednom po modelu).
    const linked = [...new Set(chance(0.2) ? Array.from({ length: 1 + Math.floor(rand() * 3) }, () => pick(models)) : [])];
    const title = `Događaj ${id}: ${pick(FAMILIES)} ${pick(["donosi", "pojeftinio", "najavio", "objavio"])} novu verziju`;
    for (const m of linked) {
      const list = eventsBySlug.get(m.slug) ?? [];
      list.push({ id, date, title });
      eventsBySlug.set(m.slug, list);
    }
    return {
      id,
      title,
      summary: "Laboratorija je objavila novu verziju modela sa dužim kontekstom i nižom cenom. " +
        "Model je dostupan preko API-ja od danas. Težine nisu objavljene.",
      category: pick(CATEGORIES),
      sources: Array.from({ length: 1 + Math.floor(rand() * 3) }, (_, k) => ({
        source: pick(SOURCES),
        url: `https://izvor.example/${id}/${k}`,
        title: `Source headline for event ${id}`,
        published_at: chance(0.9) ? isoMoment(END - d * DAY - Math.floor(rand() * DAY)) : null,
      })),
      models: linked.map((m) => ({ slug: m.slug, name: m.name })),
    };
  });
  write(`feed/${date}.json`, events);
}
write("feed/index.json", dates);

for (const m of models) {
  const points = m.price_in === null ? 0 : 1 + Math.floor(rand() * 4);
  const history = Array.from({ length: points }, (_, k) => ({
    observed_at: isoMoment(END - (points - k) * 7 * DAY),
    price_in: m.price_in,
    price_out: m.price_out,
  }));
  write(`models/${m.slug}.json`, {
    ...m,
    summary_sr: m.org ? `${m.name} je model laboratorije ${m.org}.` : null,
    source_url: `https://openrouter.ai/${m.slug}`,
    field_sources: m.org ? { context_window: "openrouter", price_in: "openrouter", price_out: "openrouter" } : {},
    price_history: history,
    events: eventsBySlug.get(m.slug) ?? [],
  });
}
write("models.json", models);
write("meta.json", { generated_at: isoMoment(END + 5 * 3_600_000), model_count: models.length, last_run_status: "ok" });
console.log(`${outDir}: ${models.length} modela, ${dates.length} dana feeda, ${eventId - 1} događaja`);
