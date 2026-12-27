"use client";

import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useId, useMemo, useState } from "react";

import { ModelTable } from "@/components/ModelTable";
import {
  applyFilters, DEFAULT_FILTERS, distinct, type Filters, hasFilters, parseFilters, type Sort, SORTS,
  toSearchParams,
} from "@/lib/filters";
import { formatContext, formatLicense } from "@/lib/format";
import type { ModelListItem } from "@/lib/types";

const CONTEXT_STEPS = [8_000, 32_000, 128_000, 200_000, 1_000_000];
export const MAX_COMPARE = 3;
/**
 * Redova u tabeli pre „Prikaži još“. Hidratacija svih ~1000 redova blokira glavnu nit ~1 s na
 * mobilnom profilu Lighthouse-a (NFR-P-001); filteri i sortiranje i dalje rade nad svim modelima.
 */
const PAGE_SIZE = 100;

const field = "flex flex-col gap-1 text-sm";
const control =
  "rounded border border-neutral-400 bg-white px-2 py-1.5 dark:border-neutral-600 dark:bg-neutral-900";

/** Polje za broj: dok je u fokusu prikazuje ono što korisnik kuca, inače vrednost iz URL-a. */
function NumberField({ label, value, onChange }: {
  label: string; value: number | null; onChange: (value: number | null) => void;
}) {
  const id = useId();
  const [draft, setDraft] = useState<string | null>(null);
  return (
    <div className={field}>
      <label htmlFor={id}>{label}</label>
      <input
        id={id}
        type="number"
        inputMode="decimal"
        min={0}
        step="any"
        className={`${control} w-28`}
        value={draft ?? (value === null ? "" : String(value))}
        onChange={(e) => {
          setDraft(e.target.value);
          const parsed = e.target.value === "" ? null : Number(e.target.value);
          onChange(parsed !== null && Number.isFinite(parsed) && parsed >= 0 ? parsed : null);
        }}
        onBlur={() => setDraft(null)}
      />
    </div>
  );
}

function Select({ label, value, onChange, children }: {
  label: string; value: string; onChange: (value: string) => void; children: React.ReactNode;
}) {
  const id = useId();
  return (
    <div className={field}>
      <label htmlFor={id}>{label}</label>
      <select id={id} className={control} value={value} onChange={(e) => onChange(e.target.value)}>
        {children}
      </select>
    </div>
  );
}

/** Filteri iz URL-a (FR-007, SPEC 12.2); izmena filtera menja URL bez nove stavke u istoriji. */
export function ModelExplorer({ models }: { models: ModelListItem[] }) {
  const router = useRouter();
  // Završna kosa crta: `skipTrailingSlashRedirect` je ne dodaje sam (next.config.ts).
  const pathname = usePathname().replace(/\/?$/, "/");
  const query = useSearchParams().toString();
  const filters = useMemo(() => parseFilters(new URLSearchParams(query)), [query]);
  return (
    <ModelBrowser
      models={models}
      filters={filters}
      onChange={(next) => {
        const q = toSearchParams(next).toString();
        router.replace(q ? `${pathname}?${q}` : pathname, { scroll: false });
      }}
      interactive
    />
  );
}

/**
 * Isti prikaz sa podrazumevanim filterima za statički HTML dok se ne pročita URL (`Suspense`
 * fallback). Isti izgled sprečava pomeranje sadržaja; kontrole su isključene, jer bi izbor
 * napravljen u ovoj kopiji nestao kad je zameni prava komponenta.
 */
export function ModelExplorerFallback({ models }: { models: ModelListItem[] }) {
  return (
    <ModelBrowser models={models} filters={DEFAULT_FILTERS} onChange={() => {}} interactive={false} />
  );
}

/** Vrednosti za padajuću listu, uz vrednost iz URL-a koje nema u podacima (inače bi lista
 * pokazivala „Sve“ dok filter i dalje važi). */
function withCurrent(values: string[], current: string): string[] {
  return current && !values.includes(current) ? [current, ...values] : values;
}

/** Lista modela sa filterima (FR-007) i izborom 2–3 modela za poređenje (FR-009). */
function ModelBrowser({ models, filters, onChange, interactive }: {
  models: ModelListItem[]; filters: Filters; onChange: (filters: Filters) => void;
  interactive: boolean;
}) {
  const [selected, setSelected] = useState<string[]>([]);
  // „Prikaži još“ važi za filtere za koje je kliknuto; nov filter ili sortiranje kreće od
  // PAGE_SIZE, inače bi proširena tabela vratila cenu hidratacije svih redova.
  const [expanded, setExpanded] = useState<{ filters: Filters; limit: number } | null>(null);
  const limit = expanded?.filters === filters ? expanded.limit : PAGE_SIZE;

  const orgs = withCurrent(useMemo(() => distinct(models, (m) => m.org), [models]), filters.org);
  const licenses = withCurrent(
    useMemo(() => distinct(models, (m) => m.license), [models]), filters.license);
  // Izbor ostaje i kad ga filter sakrije (filtriranjem se traži sledeći model za poređenje),
  // pa se izabrani prikazuju iznad tabele, gde mogu da se uklone.
  const chosen = selected.flatMap((slug) => models.find((m) => m.slug === slug) ?? []);
  const shown = useMemo(() => applyFilters(models, filters), [models, filters]);

  const update = (change: Partial<Filters>) => onChange({ ...filters, ...change });

  function toggle(slug: string) {
    setSelected((list) =>
      list.includes(slug) ? list.filter((s) => s !== slug)
        : list.length < MAX_COMPARE ? [...list, slug] : list);
  }

  return (
    <div className="space-y-4">
      <form
        role="search"
        aria-label="Filteri modela"
        className="flex flex-wrap items-end gap-3"
        onSubmit={(e) => e.preventDefault()}
      >
        <fieldset disabled={!interactive} className="contents">
        <legend className="sr-only">Filteri</legend>
        <Select label="Organizacija" value={filters.org} onChange={(org) => update({ org })}>
          <option value="">Sve</option>
          {orgs.map((org) => <option key={org} value={org}>{org}</option>)}
        </Select>
        <Select label="Licenca" value={filters.license} onChange={(license) => update({ license })}>
          <option value="">Sve</option>
          {licenses.map((l) => <option key={l} value={l}>{formatLicense(l)}</option>)}
        </Select>
        <Select
          label="Otvorene težine"
          value={filters.open}
          onChange={(open) => update({ open: open === "da" || open === "ne" ? open : "" })}
        >
          <option value="">Svejedno</option>
          <option value="da">Da</option>
          <option value="ne">Ne</option>
        </Select>
        <NumberField label="Cena ulaza od ($/1M)" value={filters.priceMin}
                     onChange={(priceMin) => update({ priceMin })} />
        <NumberField label="Cena ulaza do ($/1M)" value={filters.priceMax}
                     onChange={(priceMax) => update({ priceMax })} />
        <Select
          label="Kontekst najmanje"
          value={filters.contextMin === null ? "" : String(filters.contextMin)}
          onChange={(v) => update({ contextMin: v === "" ? null : Number(v) })}
        >
          <option value="">Bilo koji</option>
          {/* Vrednost iz ručno izmenjenog URL-a koja nije među koracima ostaje izabrana. */}
          {[...new Set([...CONTEXT_STEPS, ...(filters.contextMin !== null ? [filters.contextMin] : [])])]
            .sort((a, b) => a - b)
            .map((n) => <option key={n} value={n}>{formatContext(n)} tokena</option>)}
        </Select>
        <Select label="Sortiranje" value={filters.sort} onChange={(sort) => update({ sort: sort as Sort })}>
          {Object.entries(SORTS).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </Select>
        {hasFilters(filters) && (
          <button
            type="button"
            className="rounded px-2 py-1.5 text-sm text-blue-700 underline dark:text-blue-300"
            onClick={() => update({ ...DEFAULT_FILTERS, sort: filters.sort })}
          >
            Poništi filtere
          </button>
        )}
        </fieldset>
      </form>

      <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
        <p aria-live="polite" className="muted">
          Filterima odgovara {shown.length} od {models.length} modela.
        </p>
        <p>
          {chosen.length >= 2 ? (
            <Link href={`/uporedi/?m=${chosen.map((m) => m.slug).join(",")}`} className="font-medium">
              Uporedi izabrane ({chosen.length})
            </Link>
          ) : (
            <span className="muted">Označi 2–{MAX_COMPARE} modela za poređenje.</span>
          )}
        </p>
      </div>

      {chosen.length > 0 && (
        <ul aria-label="Izabrano za poređenje" className="flex flex-wrap gap-2 text-sm">
          {chosen.map((m) => (
            <li key={m.slug} className="flex items-center gap-1 rounded border border-neutral-300 px-2 py-0.5 dark:border-neutral-700">
              {m.name}
              <button
                type="button"
                className="px-1 text-blue-700 dark:text-blue-300"
                onClick={() => toggle(m.slug)}
                aria-label={`Ukloni ${m.name} iz izbora`}
              >
                ×
              </button>
            </li>
          ))}
        </ul>
      )}

      <ModelTable
        models={shown.slice(0, limit)}
        caption="Modeli"
        compare={{ selected, max: MAX_COMPARE, toggle, disabled: !interactive }}
      />
      {shown.length > limit && (
        <button
          type="button"
          className="rounded border border-neutral-400 px-3 py-1.5 text-sm dark:border-neutral-600"
          disabled={!interactive}
          onClick={() => setExpanded({ filters, limit: limit + PAGE_SIZE })}
        >
          Prikaži još {Math.min(PAGE_SIZE, shown.length - limit)} (prikazano {limit} od {shown.length})
        </button>
      )}
    </div>
  );
}
