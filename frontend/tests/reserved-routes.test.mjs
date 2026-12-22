// F8 (ZIF-70, moved here by ZIF-303): every top-level route under frontend/app/[locale] must be in
// the newest reserved-slug list, so a future route can never be shadowed by a business slug.
import assert from "node:assert/strict";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

import { newestReservedWords, topLevelRoutes, unreservedRoutes } from "../../scripts/check-reserved-routes.mjs";

const LOCALE_DIR = fileURLToPath(new URL("../app/[locale]", import.meta.url));
const VERSIONS_DIR = fileURLToPath(new URL("../../backend/migrations/versions", import.meta.url));

// Fence: kills comparing against a stale/incomplete reserved list (e.g. one that forgot a route),
// which would let a future business slug shadow a real page.
test("every current top-level route under app/[locale] is in the newest reserved list", () => {
  const routes = topLevelRoutes(LOCALE_DIR);
  assert.ok(routes.includes("booking") && routes.includes("calendar"), routes.join(", "));
  assert.deepEqual(unreservedRoutes(routes, newestReservedWords(VERSIONS_DIR)), []);
});
