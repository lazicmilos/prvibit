import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";

import { FeedList } from "@/components/FeedList";
import { EMPTY_PARAM, readFeed, readFeedDates, staticParams } from "@/lib/data";
import { formatDay } from "@/lib/format";

export const dynamicParams = false;

export function generateStaticParams() {
  return staticParams("datum", readFeedDates());
}

export async function generateMetadata({ params }: PageProps<"/arhiva/[datum]">): Promise<Metadata> {
  const { datum } = await params;
  return datum === EMPTY_PARAM ? {} : { title: `Vesti, ${formatDay(datum)}` };
}

export default async function FeedDayPage({ params }: PageProps<"/arhiva/[datum]">) {
  const { datum } = await params;
  if (datum === EMPTY_PARAM) notFound();
  const dates = readFeedDates();
  const i = dates.indexOf(datum);
  // Datumi su najnoviji prvi: prethodni dan je sledeći u nizu.
  const older = dates[i + 1];
  const newer = i > 0 ? dates[i - 1] : undefined;
  return (
    <div className="space-y-8">
      <h1>Vesti, {formatDay(datum)}</h1>
      <FeedList events={readFeed(datum)} />
      <nav aria-label="Drugi dani" className="flex justify-between gap-4 border-t border-neutral-200 pt-4 text-sm dark:border-neutral-800">
        {older ? <Link href={`/arhiva/${older}/`}>← {formatDay(older)}</Link> : <span />}
        <Link href="/arhiva/">Svi dani</Link>
        {newer ? <Link href={`/arhiva/${newer}/`}>{formatDay(newer)} →</Link> : <span />}
      </nav>
    </div>
  );
}
