import type { Metadata } from "next";
import Link from "next/link";

import { readFeed, readFeedDates } from "@/lib/data";
import { formatDay } from "@/lib/format";

export const metadata: Metadata = { title: "Arhiva" };

const MONTHS = ["januar", "februar", "mart", "april", "maj", "jun", "jul", "avgust",
                "septembar", "oktobar", "novembar", "decembar"];

/** Dani feeda grupisani po mesecu, najnoviji prvi (FR-016). */
export default function ArchivePage() {
  const months = new Map<string, string[]>();
  for (const date of readFeedDates()) {
    const month = date.slice(0, 7);
    months.set(month, [...(months.get(month) ?? []), date]);
  }
  return (
    <div className="space-y-6">
      <h1>Arhiva vesti</h1>
      {months.size === 0 && <p className="muted">Arhiva je još prazna.</p>}
      {[...months].map(([month, dates]) => (
        <section key={month} aria-labelledby={`mesec-${month}`} className="space-y-2">
          <h2 id={`mesec-${month}`}>
            {MONTHS[Number(month.slice(5)) - 1]} {month.slice(0, 4)}.
          </h2>
          <ul className="space-y-1">
            {dates.map((date) => {
              const count = readFeed(date).length;
              return (
                <li key={date}>
                  <Link href={`/arhiva/${date}/`}>{formatDay(date)}</Link>
                  <span className="muted"> · {count} {count === 1 ? "vest" : "vesti"}</span>
                </li>
              );
            })}
          </ul>
        </section>
      ))}
    </div>
  );
}
