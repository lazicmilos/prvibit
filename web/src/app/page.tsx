import Link from "next/link";

import { FeedList } from "@/components/FeedList";
import { ModelTable } from "@/components/ModelTable";
import { readFeed, readFeedDates, readModels } from "@/lib/data";
import { applyFilters, DEFAULT_FILTERS } from "@/lib/filters";
import { formatDay } from "@/lib/format";
import { SITE_DESCRIPTION } from "@/lib/site";

/** Poslednji feed i 5 najnovijih modela (SPEC 12.2). */
export default function HomePage() {
  const latest = readFeedDates()[0];
  const newest = applyFilters(readModels(), DEFAULT_FILTERS).slice(0, 5);
  return (
    <div className="space-y-12">
      <p className="muted max-w-prose">{SITE_DESCRIPTION}</p>
      <section aria-labelledby="vesti" className="space-y-4">
        <h1 id="vesti">{latest ? `Vesti, ${formatDay(latest)}` : "Vesti"}</h1>
        {latest ? <FeedList events={readFeed(latest)} /> : <p className="muted">Još nema vesti.</p>}
        <p><Link href="/arhiva/">Arhiva po danima</Link></p>
      </section>
      <section aria-labelledby="najnoviji" className="space-y-4">
        <h2 id="najnoviji">Najnoviji modeli</h2>
        <ModelTable models={newest} caption="Pet najnovijih modela" />
        <p><Link href="/modeli/">Svi modeli</Link></p>
      </section>
    </div>
  );
}
