import type { Metadata } from "next";
import Link from "next/link";

import { Nav } from "@/components/Nav";
import { readMeta } from "@/lib/data";
import { formatMoment } from "@/lib/format";
import { REPO_URL, SITE_DESCRIPTION, SITE_NAME } from "@/lib/site";

import "./globals.css";

export const metadata: Metadata = {
  title: { default: SITE_NAME, template: `%s · ${SITE_NAME}` },
  description: SITE_DESCRIPTION,
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  const meta = readMeta();
  return (
    <html lang="sr-Latn">
      <body className="flex min-h-screen flex-col">
        <a
          href="#sadrzaj"
          className="sr-only focus:not-sr-only focus:absolute focus:left-4 focus:top-4 focus:bg-white focus:p-2 dark:focus:bg-neutral-950"
        >
          Preskoči na sadržaj
        </a>
        <header className="border-b border-neutral-200 dark:border-neutral-800">
          <div className="mx-auto flex max-w-6xl flex-wrap items-baseline justify-between gap-2 px-4 py-4">
            <Link href="/" className="text-lg font-semibold text-inherit no-underline dark:text-inherit">
              {SITE_NAME}
            </Link>
            <Nav />
          </div>
        </header>
        <main id="sadrzaj" className="mx-auto w-full max-w-6xl flex-1 px-4 py-8">
          {children}
        </main>
        <footer className="muted border-t border-neutral-200 text-sm dark:border-neutral-800">
          <div className="mx-auto max-w-6xl space-y-1 px-4 py-6">
            <p>
              Podaci ažurirani {formatMoment(meta.generated_at)}
              {meta.last_run_status === "partial" && " (poslednje pokretanje nije obradilo sve izvore)"}.
            </p>
            <p>
              Naslove i sažetke na srpskom piše AI: <Link href="/kako-radi/">kako radi</Link>.
              Izvorni kod: <a href={REPO_URL}>GitHub</a>.
            </p>
          </div>
        </footer>
      </body>
    </html>
  );
}
