// Prikaz vrednosti na srpskom (NFR-U-001): datum `10. 11. 2026.`, decimalni zarez.
import type { Category } from "./types.ts";

const ZONE = "Europe/Belgrade";
const DAY = /^(\d{4})-(\d{2})-(\d{2})$/;

/** `2026-11-10` → `10. 11. 2026.` Dan izvoza nema vreme, pa se ne pomera po zoni. */
export function formatDay(iso: string): string {
  const m = DAY.exec(iso);
  if (!m) throw new Error(`neispravan datum: ${iso}`);
  return `${Number(m[3])}. ${Number(m[2])}. ${m[1]}.`;
}

function belgradeParts(iso: string): Record<string, string> {
  const parts = new Intl.DateTimeFormat("en-GB", {
    timeZone: ZONE, year: "numeric", month: "numeric", day: "numeric",
    hour: "2-digit", minute: "2-digit", hourCycle: "h23",
  }).formatToParts(new Date(iso));
  return Object.fromEntries(parts.map((p) => [p.type, p.value]));
}

/** Trenutak u UTC → datum i vreme po beogradskom vremenu: `2. 12. 2026. u 06:12`. */
export function formatMoment(iso: string): string {
  const p = belgradeParts(iso);
  return `${formatMomentDay(iso)} u ${p.hour}:${p.minute}`;
}

/** Trenutak u UTC → samo datum po beogradskom vremenu. */
export function formatMomentDay(iso: string): string {
  const p = belgradeParts(iso);
  return `${Number(p.day)}. ${Number(p.month)}. ${p.year}.`;
}

const number = new Intl.NumberFormat("sr-Latn-RS", { maximumFractionDigits: 3 });

export function formatNumber(value: number): string {
  return number.format(value);
}

/** Cena u USD po 1M tokena; 0 je besplatan model, `null` nepoznata cena. */
export function formatPrice(value: number | null): string {
  if (value === null) return "—";
  if (value === 0) return "besplatno";
  return number.format(value);
}

/**
 * Context window u tokenima: `128K`, `1M`, `1,05M`. Vrednost koja nije okrugla decimalno a
 * jeste binarno deli se sa 1024, jer je laboratorije tako navode (32 768 je „32K“).
 */
export function formatContext(value: number | null): string {
  if (value === null) return "—";
  if (value % 1_000 !== 0) {
    if (value % 1_048_576 === 0) return `${number.format(value / 1_048_576)}M`;
    if (value % 1_024 === 0) return `${number.format(value / 1_024)}K`;
  }
  // Od 999 500 bi zaokruživanje na hiljade dalo „1.000K“.
  if (value >= 999_500) return `${number.format(Math.round(value / 10_000) / 100)}M`;
  if (value >= 1_000) return `${number.format(Math.round(value / 1_000))}K`;
  return number.format(value);
}

/** Broj parametara u milijardama. */
export function formatParams(value: number | null): string {
  return value === null ? "—" : `${number.format(value)} mlrd.`;
}

export function formatOpenWeights(value: boolean | null): string {
  if (value === null) return "—";
  return value ? "da" : "ne";
}

export function formatLicense(value: string | null): string {
  if (value === null) return "—";
  return value === "proprietary" ? "vlasnička" : value;
}

export const CATEGORY_LABELS: Record<Category, string> = {
  ai: "AI",
  hardware: "Hardver",
  big_tech: "Velike kompanije",
  security: "Bezbednost",
};

const SOURCE_LABELS: Record<string, string> = {
  openrouter: "OpenRouter",
  huggingface: "Hugging Face",
  "openai-blog": "OpenAI blog",
  "deepmind-blog": "Google DeepMind blog",
  "mistral-blog": "Mistral AI blog",
  "anthropic-blog": "Anthropic blog",
  "meta-ai-blog": "Meta AI blog",
  "the-verge": "The Verge",
  "ars-technica": "Ars Technica",
  techcrunch: "TechCrunch",
  hackernews: "Hacker News",
};

// Početna stranica izvora za čitaoca; URL iz konfiguracije je API ili RSS adresa.
const SOURCE_HOMES: Record<string, string> = {
  openrouter: "https://openrouter.ai/models",
  huggingface: "https://huggingface.co/models",
  "openai-blog": "https://openai.com/news/",
  "deepmind-blog": "https://deepmind.google/blog/",
  "mistral-blog": "https://mistral.ai/news",
  "the-verge": "https://www.theverge.com/ai-artificial-intelligence",
  "ars-technica": "https://arstechnica.com/ai/",
  techcrunch: "https://techcrunch.com/category/artificial-intelligence/",
  hackernews: "https://news.ycombinator.com/",
};

/**
 * Stranica izvora za čitaoca; za izvor bez upisane stranice, koren njegovog URL-a. `null` kad
 * URL iz konfiguracije nije apsolutna http(s) adresa (prikazuje se samo ime, bez linka).
 */
export function sourceHome(name: string, configUrl: string): string | null {
  const home = SOURCE_HOMES[name];
  if (home) return home;
  try {
    const url = new URL(configUrl);
    return url.protocol === "https:" || url.protocol === "http:" ? url.origin : null;
  } catch {
    return null;
  }
}

/** Ime izvora za prikaz; nov izvor bez oznake se prikazuje imenom iz konfiguracije. */
export function sourceLabel(name: string): string {
  return SOURCE_LABELS[name] ?? name;
}
