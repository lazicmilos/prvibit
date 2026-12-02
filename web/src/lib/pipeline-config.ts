// Izvori i parametri skora za „Kako radi“ (FR-018), čitani iz konfiguracije pipeline-a u
// build-u, da stranica ne opisuje drugačija pravila od onih po kojima pipeline radi.
import { readFileSync } from "node:fs";
import path from "node:path";

import { parse } from "yaml";

const CONFIG_DIR = path.resolve("../pipeline/config");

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

function load(name: string): Record<string, unknown> {
  return parse(readFileSync(path.join(CONFIG_DIR, name), "utf8")) as Record<string, unknown>;
}

/** Podrazumevane vrednosti su iste kao u `aitracker/config.py`, koji yaml i validira. */
export function readSources(): SourceConfig[] {
  const raw = load("sources.yaml").sources as
    (Omit<SourceConfig, "weight" | "enabled"> & Partial<SourceConfig>)[];
  return raw.map((s) => ({ ...s, weight: s.weight ?? 1.0, enabled: s.enabled ?? true }));
}

export function readFeedConfig(): FeedConfig {
  return load("ranking.yaml").feed as FeedConfig;
}

export function readLlmModels(): { summary: string; judge: string } {
  const llm = load("llm.yaml") as Record<string, { model: string }>;
  return { summary: llm.summary!.model, judge: llm.judge!.model };
}
