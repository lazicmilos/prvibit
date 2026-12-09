import Link from "next/link";

import { CATEGORY_LABELS, formatMomentDay, sourceLabel } from "@/lib/format";
import { httpUrl } from "@/lib/sources";
import type { FeedEvent } from "@/lib/types";

/** Događaji jednog dana feeda; svaki sažetak ima link na izvore (NFR-T-001). */
export function FeedList({ events }: { events: FeedEvent[] }) {
  if (events.length === 0) {
    return <p className="muted">Za ovaj dan nema događaja iznad praga važnosti.</p>;
  }
  return (
    <ol className="space-y-8">
      {events.map((event) => (
        <li key={event.id}>
          <article id={`dogadjaj-${event.id}`} aria-labelledby={`naslov-${event.id}`} className="scroll-mt-4">
            <p className="muted text-xs font-medium uppercase tracking-wide">
              {CATEGORY_LABELS[event.category]}
            </p>
            {/* h2: lista je uvek odmah ispod h1 stranice (početna, dan arhive). */}
            <h2 id={`naslov-${event.id}`} className="mt-1 text-lg font-semibold">
              {event.title}
            </h2>
            <p className="mt-2 max-w-prose leading-relaxed">{event.summary}</p>
            {event.models.length > 0 && (
              <p className="mt-2 text-sm">
                <span className="muted">Modeli: </span>
                {event.models.map((m, i) => (
                  <span key={m.slug}>
                    {i > 0 && ", "}
                    <Link href={`/modeli/${m.slug}/`}>{m.name}</Link>
                  </span>
                ))}
              </p>
            )}
            <ul className="mt-2 space-y-1 text-sm">
              {event.sources.map((s, i) => (
                // Isti URL može doći iz dva izvora (npr. blog i Hacker News).
                <li key={`${i}-${s.url}`}>
                  {httpUrl(s.url)
                    ? <a href={s.url} lang="en" rel="noopener">{s.title}</a>
                    : <span lang="en">{s.title}</span>}
                  <span className="muted">
                    {" "}· {sourceLabel(s.source)}
                    {s.published_at && `, ${formatMomentDay(s.published_at)}`}
                  </span>
                </li>
              ))}
            </ul>
          </article>
        </li>
      ))}
    </ol>
  );
}
