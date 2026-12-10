import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import {
  ConfigError, parseFeedConfig, parseLlmModels, parseSources,
} from "./pipeline-config.ts";

const real = (name: string) => readFileSync(new URL(`../../../pipeline/config/${name}`, import.meta.url), "utf8");

test("prave konfiguracije pipeline-a prolaze proveru", () => {
  assert.ok(parseSources(real("sources.yaml")).some((s) => s.name === "hackernews"));
  assert.ok(parseFeedConfig(real("ranking.yaml")).tau_hours > 0);
  assert.ok(parseLlmModels(real("llm.yaml")).judge);
});

test("preimenovan ključ obara build umesto da objavi pogrešan broj", () => {
  assert.throws(() => parseFeedConfig("feed:\n  tau: 24\n"), ConfigError);
  assert.throws(() => parseSources("sources:\n  - {name: x, kind: rss, role: news, url: u, wieght: 1}\n"),
                ConfigError);
});

test("vrednost van granica Pydantic šeme se odbija", () => {
  assert.throws(() => parseFeedConfig("feed:\n  max_per_day: 2.5\n"), ConfigError);
  assert.throws(() => parseFeedConfig("feed:\n  tau_hours: 0\n"), ConfigError);
  assert.throws(() => parseSources("sources:\n  - {name: x, kind: rss, role: news, url: u, weight: 2}\n"),
                ConfigError);
  assert.throws(() => parseSources("sources:\n  - {name: x, kind: ftp, role: news, url: u}\n"),
                ConfigError);
});

test("YAML se čita kao u PyYAML-u, a eksplicitan null se odbija kao u Pydantic-u", () => {
  const [off] = parseSources("sources:\n  - {name: x, kind: rss, role: news, url: u, enabled: no}\n");
  assert.equal(off?.enabled, false);
  assert.throws(() => parseSources("sources:\n  - {name: x, kind: rss, role: news, url: u, weight: null}\n"),
                ConfigError);
  assert.throws(() => parseFeedConfig("feed:\n  tau_hours:\n"), ConfigError);
  assert.throws(() => parseFeedConfig("feed: null\n"), ConfigError);
});

test("ključ koji nedostaje dobija podrazumevanu vrednost pipeline-a", () => {
  assert.deepEqual(parseFeedConfig("cluster: {}\n"),
                   { tau_hours: 24, max_per_day: 10, max_per_category: 4, min_score: 0.3 });
  const [s] = parseSources("sources:\n  - {name: x, kind: rss, role: news, url: u}\n");
  assert.equal(s?.weight, 1);
  assert.equal(s?.enabled, true);
});
