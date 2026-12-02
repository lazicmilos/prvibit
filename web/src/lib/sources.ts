// Link na izvor svakog polja modela (NFR-T-001).
import { sourceLabel } from "./format.ts";
import type { ModelFile } from "./types.ts";

export interface FieldSource {
  label: string;
  url: string;
}

const SEARCH: Record<string, (name: string) => string> = {
  openrouter: (name) => `https://openrouter.ai/models?q=${encodeURIComponent(name)}`,
  huggingface: (name) => `https://huggingface.co/models?search=${encodeURIComponent(name)}`,
};

function host(url: string): string {
  try {
    return new URL(url).hostname;
  } catch {
    return "";
  }
}

/**
 * Izvor vrednosti polja: najava za LLM dopunu (`llm:<url>`), stranica modela kod
 * strukturiranog izvora koji je napravio zapis, a pretraga tog izvora kad je polje popunio
 * drugi strukturirani izvor (izvoz nema njegovu stranicu modela).
 */
export function fieldSource(model: ModelFile, field: string): FieldSource | null {
  const source = model.field_sources[field];
  if (source === undefined) return null;
  if (source.startsWith("llm:")) {
    return { label: "najava laboratorije (AI ekstrakcija)", url: source.slice(4) };
  }
  const own = host(model.source_url).replace(/^www\./, "").split(".")[0];
  const search = SEARCH[source];
  const url = own === source || search === undefined ? model.source_url : search(model.name);
  return { label: sourceLabel(source), url };
}
