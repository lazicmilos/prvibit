import Link from "next/link";

import {
  formatContext, formatDay, formatLicense, formatOpenWeights, formatParams, formatPrice,
} from "@/lib/format";
import type { ModelListItem } from "@/lib/types";

interface Props {
  models: ModelListItem[];
  caption: string;
  /** Kolona za izbor modela za poređenje; bez nje tabela je čisto serverska. */
  compare?: {
    selected: readonly string[]; max: number; toggle: (slug: string) => void; disabled?: boolean;
  };
}

const th = "px-3 py-2 text-left font-medium whitespace-nowrap";
const td = "px-3 py-2 whitespace-nowrap";
const num = `${td} text-right tabular-nums`;

/** Tabela modela; na uskom ekranu se skroluje sama tabela, ne stranica (SPEC 12.2). */
export function ModelTable({ models, caption, compare }: Props) {
  return (
    <div
      className="overflow-x-auto rounded border border-neutral-200 dark:border-neutral-800"
      role="region"
      aria-label={caption}
      tabIndex={0}
    >
      <table className="min-w-full text-sm">
        <caption className="sr-only">{caption}</caption>
        <thead className="bg-neutral-50 dark:bg-neutral-900">
          <tr>
            {compare && <th className={th}><span className="sr-only">Izbor za poređenje</span></th>}
            <th scope="col" className={th}>Model</th>
            <th scope="col" className={th}>Organizacija</th>
            <th scope="col" className={th}>Izdat</th>
            <th scope="col" className={`${th} text-right`}>Parametri</th>
            <th scope="col" className={`${th} text-right`}>Kontekst</th>
            <th scope="col" className={`${th} text-right`}>
              Ulaz <abbr title="USD po milion tokena">$/1M</abbr>
            </th>
            <th scope="col" className={`${th} text-right`}>
              Izlaz <abbr title="USD po milion tokena">$/1M</abbr>
            </th>
            <th scope="col" className={th}>Licenca</th>
            <th scope="col" className={th}>Otvorene težine</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-neutral-200 dark:divide-neutral-800">
          {models.map((m) => {
            const checked = compare?.selected.includes(m.slug) ?? false;
            return (
              <tr key={m.slug}>
                {compare && (
                  <td className={td}>
                    <input
                      type="checkbox"
                      className="size-4 align-middle"
                      checked={checked}
                      disabled={compare.disabled || (!checked && compare.selected.length >= compare.max)}
                      onChange={() => compare.toggle(m.slug)}
                      aria-label={`Uporedi ${m.name}`}
                    />
                  </td>
                )}
                <th scope="row" className={`${td} text-left font-medium`}>
                  <Link href={`/modeli/${m.slug}/`}>{m.name}</Link>
                </th>
                <td className={td}>{m.org ?? "—"}</td>
                <td className={`${td} tabular-nums`}>{m.released_at ? formatDay(m.released_at) : "—"}</td>
                <td className={num}>{formatParams(m.params_b)}</td>
                <td className={num}>{formatContext(m.context_window)}</td>
                <td className={num}>{formatPrice(m.price_in)}</td>
                <td className={num}>{formatPrice(m.price_out)}</td>
                <td className={td}>{formatLicense(m.license)}</td>
                <td className={td}>{formatOpenWeights(m.open_weights)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
