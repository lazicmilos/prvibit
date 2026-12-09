import type { NextConfig } from "next";

// Statički sajt bez serverskog koda (SPEC 4, ADR-001): build čita JSON izvoz i pravi HTML.
const nextConfig: NextConfig = {
  output: "export",
  // `/modeli/` → `modeli/index.html`: radi na svakom statičkom hostu bez pravila prepisivanja.
  trailingSlash: true,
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
