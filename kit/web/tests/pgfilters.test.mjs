// 4.8 S013 (FEATURES § 19.3): the project page's range and provider filters, kept in the URL query.
import test from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
const require = createRequire(import.meta.url);
const F = require("../filters.js");

test("pgFilters: all the history by default; range, dates and provider from the query; server and project ignored", () => {
  assert.deepEqual(F.pgFilters(""), { range: "all", from: "", to: "", provider: "all" });
  assert.deepEqual(F.pgFilters("?range=7d&provider=openai&server=x&project=y"), { range: "7d", from: "", to: "", provider: "openai" });
  assert.deepEqual(F.pgFilters("?from=2026-12-01&to=2026-12-05"), { range: "custom", from: "2026-12-01", to: "2026-12-05", provider: "all" });
  assert.deepEqual(F.pgFilters("?range=bad&provider=a%20b"), { range: "all", from: "", to: "", provider: "all" });
});

test("pgSet: 7d is written, all is dropped, a range clears dates; other keys stay", () => {
  assert.equal(F.pgSet("", "range", "7d"), "?range=7d");
  assert.equal(F.pgSet("?range=7d", "range", "all"), "");
  assert.equal(F.pgSet("?from=2026-12-01&x=1", "range", "30d"), "?x=1&range=30d");
  assert.equal(F.pgSet("?range=30d", "provider", "google"), "?range=30d&provider=google");
  assert.equal(F.pgSet("?range=30d", "server", "x"), "?range=30d");
});

test("pgDefault, pgQuery and pgKeep", () => {
  assert.equal(F.pgDefault(F.pgFilters("")), true);
  assert.equal(F.pgDefault(F.pgFilters("?provider=openai")), false);
  assert.equal(F.pgQuery("abc", F.pgFilters("")), "/api/overview?project=abc&server=local&range=all");
  assert.equal(F.pgQuery("abc", F.pgFilters("?range=24h&provider=openai")), "/api/overview?project=abc&server=local&range=24h&provider=openai");
  assert.equal(F.pgQuery("abc", F.pgFilters("?from=2026-12-01")), "/api/overview?project=abc&server=local&from=2026-12-01");
  assert.deepEqual(F.pgKeep("?p=abc&range=7d&server=x&provider=openai"), ["range=7d", "provider=openai"]);
});
