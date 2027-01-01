import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

// build-image signs the pushed image only when the caller passes COSIGN_PRIVATE_KEY;
// without it signing is skipped and CI stays green, so every build job must pass it explicitly.
test("every image build passes the signing key", () => {
  const lines = readFileSync(new URL("../.github/workflows/ci.yml", import.meta.url), "utf8").split("\n");
  const starts = lines
    .map((line, index) => (index > lines.indexOf("jobs:") && /^  [A-Za-z0-9_-]+:\s*$/.test(line) ? index : -1))
    .filter((index) => index >= 0);
  const jobs = new Map(
    starts.map((start, i) => [lines[start].trim().slice(0, -1), lines.slice(start, starts[i + 1])]),
  );
  const builders = [...jobs.keys()].filter((name) => jobs.get(name).some((line) => line.includes("/build-image.yml@")));
  assert.deepEqual(builders, ["backend-images", "frontend-image"]);
  for (const name of builders) {
    assert.ok(jobs.get(name).includes("    secrets:"), `${name}: pass the signing key`);
    assert.ok(
      jobs.get(name).includes("      COSIGN_PRIVATE_KEY: ${{ secrets.COSIGN_PRIVATE_KEY }}"),
      `${name}: pass the signing key`,
    );
  }
});
