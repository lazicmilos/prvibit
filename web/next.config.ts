import type { NextConfig } from "next";

// Statički sajt bez serverskog koda (SPEC 4, ADR-001): build čita JSON izvoz i pravi HTML.
const nextConfig: NextConfig = {
  output: "export",
  // `/modeli/` → `modeli/index.html`: radi na svakom statičkom hostu bez pravila prepisivanja.
  trailingSlash: true,
  // Linkovi ostaju tačno kako su napisani. Bez ovoga Next skida završnu kosu crtu sa putanje čiji
  // poslednji deo liči na ekstenziju (slug `nepoznati.v2`), pa link vodi na `/modeli/nepoznati.v2`,
  // a izvoz ima samo `modeli/nepoznati.v2/index.html` (404 na hostu bez preusmerenja). Zato svaki
  // interni link i `router.replace` sami završavaju kosom crtom.
  skipTrailingSlashRedirect: true,
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
