"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const LINKS = [
  { href: "/modeli/", label: "Modeli" },
  { href: "/uporedi/", label: "Uporedi" },
  { href: "/arhiva/", label: "Arhiva" },
  { href: "/kako-radi/", label: "Kako radi" },
] as const;

export function Nav() {
  // Sa `trailingSlash` putanja može doći sa ili bez završne kose crte.
  const pathname = usePathname().replace(/\/?$/, "/");
  return (
    <nav aria-label="Glavna navigacija">
      <ul className="flex flex-wrap gap-x-4 gap-y-1">
        {LINKS.map(({ href, label }) => {
          const current = pathname.startsWith(href);
          return (
            <li key={href}>
              <Link
                href={href}
                aria-current={current ? "page" : undefined}
                className={current ? "font-semibold no-underline" : "no-underline hover:underline"}
              >
                {label}
              </Link>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}
