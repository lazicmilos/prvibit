import assert from "node:assert/strict";
import { test } from "node:test";

import { formatContext, formatDay, formatMoment, formatPrice, sourceHome } from "./format.ts";

test("datum po NFR-U-001", () => {
  assert.equal(formatDay("2026-11-10"), "10. 11. 2026.");
  assert.equal(formatDay("2026-01-05"), "5. 1. 2026.");
  assert.throws(() => formatDay("10.11.2026"));
});

test("trenutak po beogradskom vremenu, i preko ponoći", () => {
  assert.equal(formatMoment("2026-12-02T05:12:00Z"), "2. 12. 2026. u 06:12");
  assert.equal(formatMoment("2026-07-31T22:30:00Z"), "1. 8. 2026. u 00:30");
});

test("cena i context window", () => {
  assert.equal(formatPrice(null), "—");
  assert.equal(formatPrice(0), "besplatno");
  assert.equal(formatPrice(1.25), "1,25");
  assert.equal(formatContext(128_000), "128K");
  assert.equal(formatContext(1_000_000), "1M");
  assert.equal(formatContext(1_048_576), "1M");
  assert.equal(formatContext(1_050_000), "1,05M");
  assert.equal(formatContext(32_768), "32K");
  assert.equal(formatContext(200_000), "200K");
  assert.equal(formatContext(131_072), "128K");
  assert.equal(formatContext(999_999), "1M");
  assert.equal(formatContext(999_499), "999K");
  assert.equal(formatContext(null), "—");
});

test("početna stranica izvora", () => {
  assert.equal(sourceHome("techcrunch", "https://techcrunch.com/feed/"),
               "https://techcrunch.com/category/artificial-intelligence/");
  assert.equal(sourceHome("novi", "https://novi.example/rss.xml"), "https://novi.example");
  assert.equal(sourceHome("novi", "feeds/novi.xml"), null);
  assert.equal(sourceHome("novi", "ftp://novi.example/rss"), null);
});
