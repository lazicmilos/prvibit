// Izvori i parametri skora za „Kako radi“ (FR-018), čitani iz konfiguracije pipeline-a u
// build-u, da stranica ne opisuje drugačija pravila od onih po kojima pipeline radi.
// Provera prati Pydantic šeme iz `aitracker/config.py` (tipovi, granice, podrazumevane
// vrednosti iz pipeline-defaults.json, koje test_web_config.py poredi sa Python modelima),
// a uz to odbija nepoznat ključ: preimenovan ključ bi pipeline tiho zamenio podrazumevanom
// vrednošću, a stranica bi objavila broj za koji niko ne zna odakle je.
import { readFileSync } from "node:fs";
import path from "node:path";

import { parse as parseYaml } from "yaml";

import DEFAULTS from "./pipeline-defaults.json" with { type: "json" };

export class ConfigError extends Error {}

// Pipeline čita YAML preko PyYAML-a (YAML 1.1: `yes`/`no`/`on`/`off` su bool), pa i sajt.
const parse = (text: string): unknown => parseYaml(text, { version: "1.1" });

// Ključ koji nedostaje dobija podrazumevanu vrednost; eksplicitan `null` Pydantic odbija.
const orDefault = <T>(value: unknown, def: T | undefined): unknown => (value === undefined ? def : value);

export interface SourceConfig {
  name: string;
  kind: "api" | "rss";
  role: "tracker" | "news" | "signal" | "both";
  url: string;
  weight: number;
  enabled: boolean;
}

export interface FeedConfig {
  tau_hours: number;
  max_per_day: number;
  max_per_category: number;
  min_score: number;
}

type Obj = Record<string, unknown>;

function object(value: unknown, where: string, keys: readonly string[]): Obj {
  if (typeof value !== "object" || value === null || Array.isArray(value)) {
    throw new ConfigError(`${where}: očekivan objekat`);
  }
  const unknown = Object.keys(value).filter((k) => !keys.includes(k));
  if (unknown.length) throw new ConfigError(`${where}: nepoznat ključ ${unknown.join(", ")}`);
  return value as Obj;
}

function number(o: Obj, key: string, where: string, rule: {
  def?: number; int?: boolean; gt?: number; ge?: number; le?: number;
}): number {
  const value = orDefault(o[key], rule.def);
  const ok = typeof value === "number" && Number.isFinite(value)
    && (!rule.int || Number.isInteger(value))
    && (rule.gt === undefined || value > rule.gt) && (rule.ge === undefined || value >= rule.ge)
    && (rule.le === undefined || value <= rule.le);
  if (!ok) throw new ConfigError(`${where}.${key}: neispravna vrednost ${JSON.stringify(o[key])}`);
  return value as number;
}

function text<T extends string>(o: Obj, key: string, where: string, oneOf?: readonly T[]): T {
  const value = o[key];
  if (typeof value !== "string" || !value || (oneOf && !oneOf.includes(value as T))) {
    throw new ConfigError(`${where}.${key}: neispravna vrednost ${JSON.stringify(value)}`);
  }
  return value as T;
}

function flag(o: Obj, key: string, where: string, def: boolean): boolean {
  const value = orDefault(o[key], def);
  if (typeof value !== "boolean") throw new ConfigError(`${where}.${key}: očekivano true/false`);
  return value;
}

export function parseSources(yamlText: string): SourceConfig[] {
  const file = object(parse(yamlText), "sources.yaml", DEFAULTS.sources_file_keys);
  if (!Array.isArray(file.sources)) throw new ConfigError("sources.yaml: nema liste sources");
  return file.sources.map((raw, i) => {
    const where = `sources.yaml: sources[${i}]`;
    const s = object(raw, where, DEFAULTS.source_keys);
    return {
      name: text(s, "name", where),
      kind: text(s, "kind", where, ["api", "rss"] as const),
      role: text(s, "role", where, ["tracker", "news", "signal", "both"] as const),
      url: text(s, "url", where),
      weight: number(s, "weight", where, { def: DEFAULTS.source.weight, ge: 0.5, le: 1.5 }),
      enabled: flag(s, "enabled", where, DEFAULTS.source.enabled),
    };
  });
}

export function parseFeedConfig(yamlText: string): FeedConfig {
  const file = object(parse(yamlText), "ranking.yaml", DEFAULTS.ranking_file_keys);
  const where = "ranking.yaml: feed";
  const f = object(file.feed === undefined ? {} : file.feed, where, Object.keys(DEFAULTS.feed));
  const d = DEFAULTS.feed;
  return {
    tau_hours: number(f, "tau_hours", where, { def: d.tau_hours, gt: 0 }),
    max_per_day: number(f, "max_per_day", where, { def: d.max_per_day, int: true, gt: 0 }),
    max_per_category: number(f, "max_per_category", where,
                             { def: d.max_per_category, int: true, gt: 0 }),
    min_score: number(f, "min_score", where, { def: d.min_score, ge: 0 }),
  };
}

export function parseLlmModels(yamlText: string): { summary: string; judge: string } {
  const file = object(parse(yamlText) ?? {}, "llm.yaml", DEFAULTS.llm_file_keys);
  const model = (key: "summary" | "judge") => {
    if (file[key] === undefined) return DEFAULTS.llm[key];
    return text(object(file[key], `llm.yaml: ${key}`, DEFAULTS.llm_choice_keys), "model",
                `llm.yaml: ${key}`);
  };
  return { summary: model("summary"), judge: model("judge") };
}

// npm pokreće skripte iz `web/`; drugi raspored zadaje AITRACKER_CONFIG_DIR.
const CONFIG_DIR = path.resolve(process.env.AITRACKER_CONFIG_DIR ?? "../pipeline/config");

function load(name: string): string {
  const file = path.join(CONFIG_DIR, name);
  try {
    return readFileSync(file, "utf8");
  } catch (error) {
    throw new ConfigError(
      `Nema konfiguracije pipeline-a: ${file}. Build se pokreće iz web/ u celom repou, ` +
        "ili AITRACKER_CONFIG_DIR pokazuje na pipeline/config.", { cause: error });
  }
}

export const readSources = () => parseSources(load("sources.yaml"));
export const readFeedConfig = () => parseFeedConfig(load("ranking.yaml"));
export const readLlmModels = () => parseLlmModels(load("llm.yaml"));
