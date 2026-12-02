"use client";

import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useEffect, useId, useState } from "react";

import {
  formatContext, formatDay, formatLicense, formatOpenWeights, formatParams, formatPrice,
} from "@/lib/format";
import { SLUG_PATTERN } from "@/lib/site";
import type { ModelListItem } from "@/lib/types";

const MAX = 3;

const ROWS: { label: string; show: (m: ModelListItem) => string }[] = [
  { label: "Organizacija", show: (m) => m.org ?? "—" },
  { label: "Izdat", show: (m) => (m.released_at ? formatDay(m.released_at) : "—") },
  { label: "Parametri", show: (m) => formatParams(m.params_b) },
  { label: "Kontekst (tokena)", show: (m) => formatContext(m.context_window) },
  { label: "Cena ulaza ($/1M)", show: (m) => formatPrice(m.price_in) },
  { label: "Cena izlaza ($/1M)", show: (m) => formatPrice(m.price_out) },
  { label: "Licenca", show: (m) => formatLicense(m.license) },
  { label: "Otvorene težine", show: (m) => formatOpenWeights(m.open_weights) },
];

/** Slugovi iz `?m=a,b,c`: samo ispravni, bez ponavljanja, najviše tri. */
export function parseSlugs(raw: string | null): string[] {
  const slugs = (raw ?? "").split(",").map((s) => s.trim()).filter((s) => SLUG_PATTERN.test(s));
  return [...new Set(slugs)].slice(0, MAX);
}

type State = { status: "loading" } | { status: "error" } | { status: "ok"; models: ModelListItem[] };

/** Poređenje 2–3 modela preko `?m=` (FR-009); lista modela se učitava u pregledaču. */
export function Compare() {
  const router = useRouter();
  const pathname = usePathname();
  const slugs = parseSlugs(useSearchParams().get("m"));
  const [state, setState] = useState<State>({ status: "loading" });
  const pickerId = useId();

  useEffect(() => {
    let live = true;
    fetch("/data/models.json")
      .then((r) => (r.ok ? (r.json() as Promise<ModelListItem[]>) : Promise.reject(r.status)))
      .then((models) => live && setState({ status: "ok", models }))
      .catch(() => live && setState({ status: "error" }));
    return () => { live = false; };
  }, []);

  if (state.status === "loading") return <p className="muted">Učitavam modele…</p>;
  if (state.status === "error") {
    return <p>Lista modela trenutno nije dostupna. Pokušaj ponovo kasnije.</p>;
  }

  const bySlug = new Map(state.models.map((m) => [m.slug, m]));
  const chosen = slugs.flatMap((s) => bySlug.get(s) ?? []);
  const missing = slugs.filter((s) => !bySlug.has(s));
  const setSlugs = (next: string[]) => {
    const query = next.length ? `?m=${next.join(",")}` : "";
    router.replace(`${pathname}${query}`, { scroll: false });
  };
  const options = [...state.models]
    .filter((m) => !chosen.includes(m))
    .sort((a, b) => a.name.localeCompare(b.name, "sr-Latn"));

  return (
    <div className="space-y-6">
      {missing.length > 0 && (
        <p role="status">Nije pronađen model: {missing.join(", ")}.</p>
      )}
      {chosen.length < MAX && (
        <div className="flex flex-col gap-1 text-sm">
          <label htmlFor={pickerId}>Dodaj model ({chosen.length} od najviše {MAX})</label>
          <select
            id={pickerId}
            className="max-w-full rounded border border-neutral-400 bg-white px-2 py-1.5 sm:w-96 dark:border-neutral-600 dark:bg-neutral-900"
            value=""
            onChange={(e) => e.target.value && setSlugs([...chosen.map((m) => m.slug), e.target.value])}
          >
            <option value="">Izaberi model…</option>
            {options.map((m) => (
              <option key={m.slug} value={m.slug}>{m.org ? `${m.name} (${m.org})` : m.name}</option>
            ))}
          </select>
        </div>
      )}
      {chosen.length === 0 ? (
        <p className="muted">
          Izaberi 2–{MAX} modela ovde ili ih označi u <Link href="/modeli/">listi modela</Link>.
        </p>
      ) : (
        <div className="overflow-x-auto" role="region" aria-label="Poređenje modela" tabIndex={0}>
          <table className="min-w-full text-sm">
            <caption className="sr-only">Poređenje modela</caption>
            <thead>
              <tr>
                <td />
                {chosen.map((m) => (
                  <th key={m.slug} scope="col" className="px-3 py-2 text-left align-bottom font-semibold">
                    <Link href={`/modeli/${m.slug}/`}>{m.name}</Link>
                    <button
                      type="button"
                      className="ml-2 text-xs font-normal text-blue-700 underline dark:text-blue-300"
                      onClick={() => setSlugs(chosen.filter((c) => c !== m).map((c) => c.slug))}
                      aria-label={`Ukloni ${m.name} iz poređenja`}
                    >
                      ukloni
                    </button>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-neutral-200 dark:divide-neutral-800">
              {ROWS.map(({ label, show }) => (
                <tr key={label}>
                  <th scope="row" className="muted whitespace-nowrap py-2 pr-3 text-left font-normal">{label}</th>
                  {chosen.map((m) => (
                    <td key={m.slug} className="whitespace-nowrap px-3 py-2 tabular-nums">{show(m)}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {chosen.length > 0 && (
        <p className="muted text-sm">Izvor svake vrednosti je na stranici modela.</p>
      )}
    </div>
  );
}
