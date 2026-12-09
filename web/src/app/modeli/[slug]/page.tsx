import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";

import { EMPTY_PARAM, readModel, readModels, staticParams } from "@/lib/data";
import {
  formatContext, formatDay, formatLicense, formatMoment, formatOpenWeights, formatParams,
  formatPrice,
} from "@/lib/format";
import { fieldSource, httpUrl } from "@/lib/sources";
import type { ModelFile } from "@/lib/types";

// Samo modeli iz izvoza; nepoznat slug je 404 statičkog hosta.
export const dynamicParams = false;

export function generateStaticParams() {
  return staticParams("slug", readModels().map((m) => m.slug));
}

export async function generateMetadata({ params }: PageProps<"/modeli/[slug]">): Promise<Metadata> {
  const { slug } = await params;
  if (slug === EMPTY_PARAM) return {};
  const model = readModel(slug);
  return { title: model.name, description: model.summary_sr ?? `${model.name}: podaci o modelu.` };
}

const FIELDS: { key: keyof ModelFile & string; label: string; show: (m: ModelFile) => string }[] = [
  { key: "released_at", label: "Izdat", show: (m) => (m.released_at ? formatDay(m.released_at) : "—") },
  { key: "params_b", label: "Parametri", show: (m) => formatParams(m.params_b) },
  { key: "context_window", label: "Kontekst (tokena)", show: (m) => formatContext(m.context_window) },
  { key: "price_in", label: "Cena ulaza ($/1M tokena)", show: (m) => formatPrice(m.price_in) },
  { key: "price_out", label: "Cena izlaza ($/1M tokena)", show: (m) => formatPrice(m.price_out) },
  { key: "license", label: "Licenca", show: (m) => formatLicense(m.license) },
  { key: "open_weights", label: "Otvorene težine", show: (m) => formatOpenWeights(m.open_weights) },
];

export default async function ModelPage({ params }: PageProps<"/modeli/[slug]">) {
  const { slug } = await params;
  if (slug === EMPTY_PARAM) notFound();
  const model = readModel(slug);
  return (
    <article className="space-y-8">
      <header className="space-y-2">
        <h1>{model.name}</h1>
        <p className="muted">
          {model.org ?? "Organizacija nije navedena"}
          {!model.verified && " · zapis nije ručno proveren"}
        </p>
        {model.summary_sr && (
          <div className="max-w-prose space-y-1">
            <p className="leading-relaxed">{model.summary_sr}</p>
            <p className="muted text-sm">Sažetak je napisao AI iz podataka izvora.</p>
          </div>
        )}
      </header>

      <section aria-labelledby="podaci" className="space-y-3">
        <h2 id="podaci">Podaci</h2>
        <dl className="divide-y divide-neutral-200 border-y border-neutral-200 dark:divide-neutral-800 dark:border-neutral-800">
          {FIELDS.map(({ key, label, show }) => {
            const source = fieldSource(model, key);
            return (
              <div key={key} className="grid gap-1 py-2 sm:grid-cols-[14rem_1fr_auto] sm:gap-4">
                <dt className="muted">{label}</dt>
                <dd className="tabular-nums">{show(model)}</dd>
                <dd className="text-sm">
                  {source?.url ? (
                    <a href={source.url} rel="noopener">izvor: {source.label}</a>
                  ) : source ? (
                    <span className="muted">izvor: {source.label}</span>
                  ) : (
                    <span className="muted">izvor ne navodi</span>
                  )}
                </dd>
              </div>
            );
          })}
        </dl>
        {httpUrl(model.source_url) && (
          <p className="text-sm">
            Stranica modela kod izvora: <a href={model.source_url} rel="noopener">{model.source_url}</a>
          </p>
        )}
      </section>

      {model.price_history.length > 0 && (
        <section aria-labelledby="istorija-cene" className="space-y-3">
          <h2 id="istorija-cene">Istorija cene</h2>
          <div className="overflow-x-auto" role="region" aria-label="Istorija cene" tabIndex={0}>
            <table className="text-sm">
              <thead>
                <tr className="text-left">
                  <th scope="col" className="py-1 pr-6 font-medium">Zabeleženo</th>
                  <th scope="col" className="py-1 pr-6 text-right font-medium">Ulaz ($/1M)</th>
                  <th scope="col" className="py-1 text-right font-medium">Izlaz ($/1M)</th>
                </tr>
              </thead>
              <tbody className="tabular-nums">
                {model.price_history.map((p) => (
                  <tr key={p.observed_at}>
                    <td className="py-1 pr-6">{formatMoment(p.observed_at)}</td>
                    <td className="py-1 pr-6 text-right">{formatPrice(p.price_in)}</td>
                    <td className="py-1 text-right">{formatPrice(p.price_out)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      <section aria-labelledby="dogadjaji" className="space-y-3">
        <h2 id="dogadjaji">Vesti o modelu</h2>
        {model.events.length === 0 ? (
          <p className="muted">Još nema objavljenih vesti koje pominju ovaj model.</p>
        ) : (
          <ul className="space-y-1">
            {model.events.map((e) => (
              <li key={e.id}>
                <span className="muted tabular-nums">{formatDay(e.date)} </span>
                <Link href={`/arhiva/${e.date}/#dogadjaj-${e.id}`}>{e.title}</Link>
              </li>
            ))}
          </ul>
        )}
      </section>

      <p>
        <Link href={`/uporedi/?m=${model.slug}`}>Uporedi sa drugim modelima</Link>
      </p>
    </article>
  );
}
