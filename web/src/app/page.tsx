import Link from "next/link";

import { ModelTable } from "@/components/ModelTable";
import { readModels } from "@/lib/data";
import { applyFilters, DEFAULT_FILTERS } from "@/lib/filters";
import { SITE_DESCRIPTION } from "@/lib/site";

/** 5 najnovijih modela (SPEC 12.2); feed vesti dolazi uz rute vesti. */
export default function HomePage() {
  const newest = applyFilters(readModels(), DEFAULT_FILTERS).slice(0, 5);
  return (
    <div className="space-y-4">
      <p className="muted max-w-prose">{SITE_DESCRIPTION}</p>
      <h1>Najnoviji modeli</h1>
      <ModelTable models={newest} caption="Pet najnovijih modela" />
      <p><Link href="/modeli/">Svi modeli</Link></p>
    </div>
  );
}
