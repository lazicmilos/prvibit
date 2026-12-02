// Čitanje JSON izvoza u build-u (ADR-001). Koristi se samo iz serverskih komponenti.
import { readFileSync } from "node:fs";
import path from "node:path";

import type { FeedEvent, Meta, ModelFile, ModelListItem } from "./types.ts";

// Podrazumevano izvoz pipeline-a; za build bez baze: AITRACKER_DATA_DIR=fixtures/data.
const DATA_DIR = path.resolve(process.env.AITRACKER_DATA_DIR ?? "public/data");
const cache = new Map<string, unknown>();

function read<T>(name: string): T {
  const cached = cache.get(name);
  if (cached !== undefined) return cached as T;
  const file = path.join(DATA_DIR, name);
  let text: string;
  try {
    text = readFileSync(file, "utf8");
  } catch (error) {
    throw new Error(
      `Nema izvoza: ${file}. Pokreni pipeline (python -m aitracker.run) ili postavi ` +
        "AITRACKER_DATA_DIR=fixtures/data.", { cause: error });
  }
  const data = JSON.parse(text) as T;
  cache.set(name, data);
  return data;
}

export const readMeta = () => read<Meta>("meta.json");
export const readModels = () => read<ModelListItem[]>("models.json");
export const readModel = (slug: string) => read<ModelFile>(`models/${slug}.json`);
/** Datumi feeda, najnoviji prvi. */
export const readFeedDates = () => read<string[]>("feed/index.json");
export const readFeed = (date: string) => read<FeedEvent[]>(`feed/${date}.json`);

/**
 * `output: "export"` ne prihvata dinamičku rutu bez ijedne stranice, a prazan feed je ispravno
 * stanje (SPEC 10.3). Tada ruta dobija samo ovaj parametar, koji nigde nije linkovan i daje 404.
 */
export const EMPTY_PARAM = "_";

export function staticParams<K extends string>(key: K, values: string[]): Record<K, string>[] {
  return (values.length ? values : [EMPTY_PARAM]).map((v) => ({ [key]: v }) as Record<K, string>);
}
