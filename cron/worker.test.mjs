import assert from "node:assert/strict";
import { test } from "node:test";

import worker from "./worker.mjs";

const run = () => worker.scheduled({}, { GITHUB_TOKEN: "t" });

test("šalje dispatch za daily.yml na main", async (t) => {
  const fetch = t.mock.method(globalThis, "fetch", async () => new Response(null, { status: 204 }));
  await run();
  assert.equal(fetch.mock.callCount(), 1);
  const [url, init] = fetch.mock.calls[0].arguments;
  assert.match(url, /\/lazicmilos\/prvibit\/actions\/workflows\/daily\.yml\/dispatches$/);
  assert.equal(init.method, "POST");
  assert.equal(init.headers.Authorization, "Bearer t");
  assert.deepEqual(JSON.parse(init.body), { ref: "main" });
});

test("odbijen token je greška, bez tokena u poruci", async (t) => {
  t.mock.method(globalThis, "fetch", async () => new Response("{}", { status: 401 }));
  await assert.rejects(run, { message: "GitHub dispatch: HTTP 401" });
});
