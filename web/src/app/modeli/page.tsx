import type { Metadata } from "next";
import { Suspense } from "react";

import { ModelExplorer, ModelExplorerFallback } from "@/components/ModelExplorer";
import { readModels } from "@/lib/data";

export const metadata: Metadata = { title: "Modeli" };

export default function ModelsPage() {
  const models = readModels();
  return (
    <div className="space-y-6">
      <div className="space-y-2">
        <h1>Modeli</h1>
        <p className="muted max-w-prose">
          Svi modeli iz trackera. Cene su u USD po milion tokena; crta znači da izvor ne navodi
          vrednost, a ne da je nula.
        </p>
      </div>
      <Suspense fallback={<ModelExplorerFallback models={models} />}>
        <ModelExplorer models={models} />
      </Suspense>
    </div>
  );
}
