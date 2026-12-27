#!/usr/bin/env node
// Lighthouse za NFR-P-001 i NFR-A-001 nad statičkim izvozom `out/` (posle `npm run build`).
//
//   npm run lighthouse -- [--runs 3] [--out <dir za izveštaje>] [--page /modeli/]
//
// Lighthouse nema preset „Fast 4G“: podrazumevani mobilni profil je „Slow 4G“ (150 ms RTT,
// 1,6 Mb/s, CPU 4x; lighthouse/docs/throttling.md). „Fast 4G“ je preset DevTools-a
// (devtools-frontend, NetworkManager.ts: 60 ms RTT, 9 Mb/s dole, 1,5 Mb/s gore). Zato se meri
// oba: `fast4g` je kapija iz SPEC-a, `slow4g` je stroža referenca. CPU je u oba 4x, kao u
// mobilnom profilu Lighthouse-a. „Učitavanje“ iz NFR-P-001 je LCP.
//
// Tamna tema: Lighthouse ne emulira `prefers-color-scheme`, pa se Accessibility meri još
// jednom sa Chrome zastavicom `--blink-settings=preferredColorScheme=0` (tamna).
//
// Server pakuje odgovore gzip-om, kao svaki statički hosting; bez toga bi HTML bio meren
// nekompresovan.
import { execFile } from "node:child_process";
import { createReadStream, existsSync, mkdirSync, readFileSync, statSync } from "node:fs";
import { createServer } from "node:http";
import os from "node:os";
import path from "node:path";
import { parseArgs } from "node:util";
import { createGzip } from "node:zlib";

const LIGHTHOUSE = "lighthouse@13.6.0";
const CHROME = process.env.CHROME_PATH ?? "/opt/pw-browsers/chromium";
const CHROME_FLAGS = "--headless --no-sandbox";
const DARK = "--blink-settings=preferredColorScheme=0";

const PROFILES = {
  fast4g: { rttMs: 60, throughputKbps: 9000, uploadThroughputKbps: 1500, cpuSlowdownMultiplier: 4 },
  slow4g: null, // podrazumevani mobilni profil Lighthouse-a
};
const LCP_MAX_MS = 1500; // NFR-P-001, samo za /modeli/
const PERF_MIN = 90; // NFR-P-001, samo za /modeli/
const A11Y_MIN = 95; // NFR-A-001, sve stranice

const { values: args } = parseArgs({
  options: {
    runs: { type: "string", default: "3" },
    out: { type: "string", default: path.join(os.tmpdir(), "aitracker-lighthouse") },
    dir: { type: "string", default: "out" },
    page: { type: "string", multiple: true }, // samo ove stranice (npr. --page /modeli/)
  },
});
const RUNS = Number(args.runs);
if (!Number.isInteger(RUNS) || RUNS < 1) {
  console.error(`--runs mora biti pozitivan ceo broj, ne ${args.runs}.`);
  process.exit(2);
}
const ROOT = path.resolve(args.dir);
if (!existsSync(path.join(ROOT, "modeli/index.html"))) {
  console.error(`Nema ${ROOT}/modeli/index.html: prvo npm run build.`);
  process.exit(2);
}
mkdirSync(args.out, { recursive: true });

// Stranice iz SPEC 12.2; slug, par za poređenje i datum su prvi iz izvoza koji je build koristio.
const firstModels = [...readFileSync(path.join(ROOT, "modeli/index.html"), "utf8")
  .matchAll(/href="\/modeli\/([a-z0-9.-]+)\/?"/g)].map((m) => m[1]);
const firstDate = readFileSync(path.join(ROOT, "arhiva/index.html"), "utf8")
  .match(/href="\/arhiva\/(\d{4}-\d{2}-\d{2})\/"/)?.[1];
// Stranica koja ne postoji daje 404 stranu, koja može dobiti dobru ocenu: bez ovoga bi izveštaj
// izgledao ispravno, a merio pogrešnu stranicu.
if (!args.page && (firstModels.length < 2 || !firstDate)) {
  console.error("Izvoz treba bar 2 modela i 1 dan feeda (npm run fixture:large); ili zadaj --page.");
  process.exit(2);
}
const ALL_PAGES = [
  "/modeli/",
  "/",
  `/modeli/${firstModels[0]}/`,
  `/uporedi/?m=${firstModels[0]},${firstModels[1]}`,
  `/arhiva/${firstDate}/`,
  "/kako-radi/",
];
const PAGES = args.page ?? ALL_PAGES;

const TYPES = { ".html": "text/html; charset=utf-8", ".js": "text/javascript", ".css": "text/css",
  ".json": "application/json", ".txt": "text/plain; charset=utf-8", ".svg": "image/svg+xml",
  ".ico": "image/x-icon", ".woff2": "font/woff2", ".png": "image/png" };

const server = createServer((req, res) => {
  let pathname;
  try {
    pathname = decodeURIComponent(new URL(req.url, "http://x").pathname);
  } catch {
    return res.writeHead(400).end(); // npr. `%E0`: bez ovoga bi izuzetak srušio celo merenje
  }
  let file = path.join(ROOT, pathname);
  // Sa separatorom: inače bi `/../out2/x` prošao proveru jer `.../out2` počinje sa `.../out`.
  if (file !== ROOT && !file.startsWith(ROOT + path.sep)) return res.writeHead(403).end();
  if (existsSync(file) && statSync(file).isDirectory()) file = path.join(file, "index.html");
  if (!existsSync(file)) {
    res.writeHead(404, { "content-type": TYPES[".html"] });
    return createReadStream(path.join(ROOT, "404.html")).pipe(res);
  }
  const type = TYPES[path.extname(file)] ?? "application/octet-stream";
  const gzip = /gzip/.test(req.headers["accept-encoding"] ?? "") && !type.startsWith("image/png");
  res.writeHead(200, { "content-type": type, ...(gzip && { "content-encoding": "gzip" }) });
  const stream = createReadStream(file);
  (gzip ? stream.pipe(createGzip()) : stream).pipe(res);
});
await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
const BASE = `http://127.0.0.1:${server.address().port}`;

function lighthouse(url, { throttling, dark, categories, file }) {
  const flags = [
    LIGHTHOUSE, url, "--quiet", "--output=json", `--output-path=${file}`,
    `--only-categories=${categories}`, `--chrome-flags=${CHROME_FLAGS}${dark ? ` ${DARK}` : ""}`,
    ...Object.entries(throttling ?? {}).map(([k, v]) => `--throttling.${k}=${v}`),
  ];
  // Asinhrono: server radi u ovom procesu, a sinhroni poziv bi ga blokirao.
  return new Promise((resolve, reject) => {
    execFile("npx", ["--yes", ...flags], { env: { ...process.env, CHROME_PATH: CHROME } },
      (error) => (error ? reject(error) : resolve(JSON.parse(readFileSync(file, "utf8")))));
  });
}

const median = (xs) => [...xs].sort((a, b) => a - b)[Math.floor(xs.length / 2)];
const slugOf = (page) => page.replace(/[^a-z0-9]+/gi, "_").replace(/^_|_$/g, "") || "pocetna";

const rows = [];
for (const page of PAGES) {
  const row = { page };
  for (const [name, throttling] of Object.entries(PROFILES)) {
    const runs = [];
    for (let i = 1; i <= RUNS; i++) {
      const lhr = await lighthouse(BASE + page, {
        throttling, categories: name === "fast4g" ? "performance,accessibility" : "performance",
        file: path.join(args.out, `${slugOf(page)}.${name}.${i}.json`),
      });
      runs.push({
        perf: Math.round(lhr.categories.performance.score * 100),
        a11y: lhr.categories.accessibility && Math.round(lhr.categories.accessibility.score * 100),
        lcp: lhr.audits["largest-contentful-paint"].numericValue,
        fcp: lhr.audits["first-contentful-paint"].numericValue,
        tbt: lhr.audits["total-blocking-time"].numericValue,
        cls: lhr.audits["cumulative-layout-shift"].numericValue,
      });
      process.stderr.write(`${page} ${name} #${i}: perf ${runs.at(-1).perf}, LCP ${Math.round(runs.at(-1).lcp)} ms\n`);
    }
    row[name] = Object.fromEntries(Object.keys(runs[0]).filter((k) => runs[0][k] != null)
      .map((k) => [k, median(runs.map((r) => r[k]))]));
  }
  const dark = [];
  for (let i = 1; i <= RUNS; i++) {
    const lhr = await lighthouse(BASE + page, {
      dark: true, categories: "accessibility",
      file: path.join(args.out, `${slugOf(page)}.dark.${i}.json`),
    });
    dark.push(Math.round(lhr.categories.accessibility.score * 100));
  }
  row.a11yDark = median(dark);
  rows.push(row);
}
server.close();

const s = (ms) => (ms / 1000).toLocaleString("sr-Latn", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const lines = [
  `Lighthouse ${LIGHTHOUSE.split("@")[1]}, mobilni profil, medijana ${RUNS} merenja.`,
  "",
  "| Stranica | Perf. Fast 4G | LCP Fast 4G | Perf. Slow 4G | LCP Slow 4G | TBT | CLS | Pristupačnost (svetla / tamna) |",
  "| --- | --- | --- | --- | --- | --- | --- | --- |",
  ...rows.map((r) => `| \`${r.page.replace(firstModels[0], "<slug>").replace(firstModels[1], "<slug2>").replace(firstDate, "<datum>")}\` | ` +
    `${r.fast4g.perf} | ${s(r.fast4g.lcp)} s | ${r.slow4g.perf} | ${s(r.slow4g.lcp)} s | ` +
    `${Math.round(r.fast4g.tbt)} ms | ${r.fast4g.cls.toFixed(3)} | ${r.fast4g.a11y} / ${r.a11yDark} |`),
];
console.log(lines.join("\n"));

const key = rows.find((r) => r.page === "/modeli/")?.fast4g;
const failures = [
  ...(key && key.lcp >= LCP_MAX_MS ? [`/modeli/ LCP ${s(key.lcp)} s ≥ 1,5 s (NFR-P-001)`] : []),
  ...(key && key.perf < PERF_MIN ? [`/modeli/ Performance ${key.perf} < ${PERF_MIN} (NFR-P-001)`] : []),
  ...rows.flatMap((r) => [r.fast4g.a11y, r.a11yDark].some((a) => a < A11Y_MIN)
    ? [`${r.page} Accessibility ${r.fast4g.a11y} / ${r.a11yDark} < ${A11Y_MIN} (NFR-A-001)`] : []),
];
console.log(failures.length ? `\nNE PROLAZI:\n- ${failures.join("\n- ")}` : "\nNFR-P-001 i NFR-A-001 prolaze.");
console.error(`Izveštaji: ${args.out}`);
process.exit(failures.length ? 1 : 0);
