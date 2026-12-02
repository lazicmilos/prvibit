import type { Metadata } from "next";
import { Suspense } from "react";

import { Compare } from "@/components/Compare";

export const metadata: Metadata = { title: "Uporedi modele" };

export default function ComparePage() {
  return (
    <div className="space-y-6">
      <h1>Uporedi modele</h1>
      <Suspense fallback={<p className="muted">Učitavam modele…</p>}>
        <Compare />
      </Suspense>
    </div>
  );
}
