import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { createServer } from "node:http";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

import { getJson, LOCKFILES, newPackages, parse, provenance, report } from "./new-lock-packages.mjs";

const root = new URL("../", import.meta.url);
const script = fileURLToPath(new URL("./new-lock-packages.mjs", import.meta.url));
const read = (path) => readFileSync(new URL(path, root), "utf8");

const uvLock = (...packages) =>
  `version = 1\n\n${packages
    .map(
      ([name, version]) => `[[package]]
name = "${name}"
version = "${version}"
source = { registry = "https://pypi.org/simple" }
dependencies = [
    { name = "not-a-package-entry" },
]
sdist = { url = "https://files.pythonhosted.org/packages/aa/${name}-${version}.tar.gz", hash = "sha256:aa11", size = 1 }
wheels = [
    { url = "https://files.pythonhosted.org/packages/bb/${name}-${version}-py3-none-any.whl", hash = "sha256:bb22", size = 1 },
]
`,
    )
    .join("\n")}`;
// Two YAML documents, as pnpm writes them: its own pin first, then the app.
const pnpmLock = (...keys) => `---
lockfileVersion: '9.0'

packages:

  pnpm@12.29.0:
    resolution: {integrity: sha512-AAAA}

snapshots:

  pnpm@12.29.0: {}

---
lockfileVersion: '9.0'

importers:

  .:
    dependencies:
      next:
        specifier: 16.0.0

packages:

${keys.map((key) => `  ${key}:\n    resolution: {integrity: sha512-AAAA}\n    engines: {node: '>=18'}\n`).join("\n")}
snapshots:

  only-a-snapshot@1.0.0: {}
`;
const npmLock = (packages) => JSON.stringify({ lockfileVersion: 3, packages: { "": { name: "app" }, ...packages } });
const npmEntry = (name, version) => ({
  version,
  resolved: `https://registry.npmjs.org/${name}/-/${name.split("/").at(-1)}-${version}.tgz`,
  integrity: "sha512-AAAA",
});
const names = (packages) => packages.map(({ name, version }) => `${name}@${version}`);

// Kills: a parser that misses one of the three formats, and comparing name@version instead of the name.
test("a name new to the lockfile is reported; a bump or a second version of a known name is not", () => {
  assert.deepEqual(
    names(newPackages("uv", uvLock(["mako", "1.0"]), uvLock(["mako", "1.1"], ["mako", "2.0"], ["evil", "0.1"]))),
    ["evil@0.1"],
  );
  assert.deepEqual(
    names(newPackages("pnpm", pnpmLock("next@16.0.0"), pnpmLock("next@16.1.0", "next@15.0.0", "evil@0.1.0", "'@evil/scoped@1.0.0'"))),
    ["evil@0.1.0", "@evil/scoped@1.0.0"],
  );
  assert.deepEqual(
    names(
      newPackages(
        "npm",
        npmLock({ "node_modules/wrangler": npmEntry("wrangler", "4.0.0") }),
        npmLock({
          "node_modules/wrangler": npmEntry("wrangler", "4.1.0"),
          "node_modules/a/node_modules/wrangler": npmEntry("wrangler", "3.0.0"),
          "node_modules/a/node_modules/@evil/scoped": npmEntry("@evil/scoped", "1.0.0"),
          "node_modules/b/node_modules/@evil/scoped": npmEntry("@evil/scoped", "1.0.0"),
          "node_modules/alias": { ...npmEntry("evil", "0.1.0"), name: "evil" },
        }),
      ),
    ),
    ["@evil/scoped@1.0.0", "evil@0.1.0"],
  );
});

test("a lockfile that is new itself has only new packages", () => {
  assert.deepEqual(names(newPackages("uv", "", uvLock(["mako", "1.0"]))), ["mako@1.0"]);
});

// Kills: a format change that makes every later report say nothing is new.
test("a lockfile no package can be read from is an error", () => {
  for (const [kind, text] of [["uv", "version = 2\n"], ["pnpm", "lockfileVersion: '10.0'\n"], ["npm", npmLock({})]]) {
    assert.throws(() => parse(kind, text), /no packages/, kind);
  }
});

test("every package and file hash of the real lockfiles is read", () => {
  const count = (text, pattern) => [...text.matchAll(pattern)].length;
  const uv = read("backend/uv.lock");
  const pnpm = read("frontend/pnpm-lock.yaml");
  assert.equal(parse("uv", uv).length, count(uv, /^\[\[package\]\]$/gm));
  assert.equal(parse("uv", uv).flatMap((pkg) => pkg.files).length, count(uv, /hash = "sha256:/g));
  assert.equal(parse("pnpm", pnpm).length, count(pnpm, /^ {4}resolution: /gm));
  assert.ok(parse("pnpm", pnpm).every((pkg) => pkg.name && pkg.integrity));
  const npm = JSON.parse(read("landing/package-lock.json")).packages;
  assert.equal(parse("npm", read("landing/package-lock.json")).length, Object.keys(npm).length - 1);
});

// Kills: a new app whose lockfile nobody reports on.
test("every lockfile in the repo is covered, by the script and by the workflow's path filter", () => {
  const tracked = execFileSync("git", ["ls-files", "*uv.lock", "*pnpm-lock.yaml", "*package-lock.json", "*yarn.lock"], {
    cwd: root,
    encoding: "utf8",
  });
  assert.deepEqual(tracked.trim().split("\n").sort(), Object.keys(LOCKFILES).sort());
  const workflow = read(".github/workflows/lock-report.yml");
  for (const path of Object.keys(LOCKFILES)) assert.ok(workflow.includes(`- ${path}\n`), `${path} is not in lock-report.yml`);
});

// "sha512-AAAA" in hex, the digest an attestation names.
const DIGEST = "000000";
const statement = (predicateType, predicate, digest = DIGEST) => ({
  attestations: [
    { predicateType: "https://github.com/npm/attestation/tree/main/specs/publish/v0.1", bundle: {} },
    {
      predicateType,
      bundle: {
        dsseEnvelope: {
          payload: Buffer.from(JSON.stringify({ subject: [{ digest: { sha512: digest } }], predicate })).toString("base64"),
        },
      },
    },
  ],
});
const V1 = {
  buildDefinition: {
    externalParameters: { workflow: { repository: "https://github.com/good/repo", path: ".github/workflows/release.yml" } },
  },
};
const npmPackage = () => parse("npm", npmLock({ "node_modules/@s/pkg": npmEntry("@s/pkg", "1.0.0") }))[0];
// The registry's answers for that package: its published hash, and its attestations.
const npmRegistry = (attestations, version = { dist: { integrity: "sha512-AAAA" } }) => async (url) => {
  if (url === "https://registry.npmjs.org/%40s%2Fpkg/1.0.0") return version;
  assert.equal(url, "https://registry.npmjs.org/-/npm/v1/attestations/%40s%2Fpkg@1.0.0");
  return attestations;
};
const uvPackage = () => parse("uv", uvLock(["pkg", "1.0"]))[0];

test("npm: names the repository and workflow that built the package", async () => {
  assert.equal(
    await provenance("npm", npmPackage(), npmRegistry(statement("https://slsa.dev/provenance/v1", V1))),
    "Built from `https://github.com/good/repo` by `.github/workflows/release.yml`.",
  );
  const v02 = { invocation: { configSource: { uri: "git+https://github.com/old/repo@refs/tags/v1", entryPoint: "publish.yml" } } };
  assert.equal(
    await provenance("npm", npmPackage(), npmRegistry(statement("https://slsa.dev/provenance/v0.2", v02))),
    "Built from `git+https://github.com/old/repo@refs/tags/v1` by `publish.yml`.",
  );
});

// Kills: saying nothing about a package without provenance, and reading a publish-only attestation as provenance.
test("npm and pnpm: a package without provenance says so", async () => {
  assert.match(await provenance("npm", npmPackage(), npmRegistry(null)), /^\*\*None\.\*\*/);
  const publishOnly = { attestations: statement("x", {}).attestations.slice(0, 1) };
  assert.match(await provenance("npm", npmPackage(), npmRegistry(publishOnly)), /^\*\*None\.\*\*/);
  const fromPnpm = parse("pnpm", pnpmLock("'@s/pkg@1.0.0'")).at(-1);
  assert.match(await provenance("pnpm", fromPnpm, npmRegistry(null)), /^\*\*None\.\*\*/);
});

// Kills: trusting an attestation made for another file than the one the lockfile installs.
test("npm: provenance for a different file is a mismatch", async () => {
  const get = npmRegistry(statement("https://slsa.dev/provenance/v1", V1, "ffffff"));
  assert.match(await provenance("npm", npmPackage(), get), /^\*\*Mismatch\.\*\* npm's provenance/);
});

// Kills: trusting the URL alone. With a warm cache npm installs the file that has the locked hash, whatever the URL holds.
test("npm: a locked hash that is not the published one is a mismatch", async () => {
  const locked = (integrity) => ({ ...npmPackage(), integrity });
  const cases = [
    [locked("sha512-BBBB")],
    [locked("sha512-AAAA sha512-BBBB")], // npm accepts either
    [locked(undefined)],
    [locked(undefined), { dist: {} }],
    [npmPackage(), null], // npm does not have the version
  ];
  for (const [pkg, version] of cases) {
    const result = await provenance("npm", pkg, npmRegistry(null, version));
    assert.match(result, /^\*\*Mismatch\.\*\* npm does not have/, `${pkg.integrity} ${JSON.stringify(version)}`);
  }
});

// Kills: looking up the declared name while the lockfile installs something else (lockfile injection).
test("a package that is not the registry's file for its name and version is named as such, without a lookup", async () => {
  const get = async () => assert.fail("looked up");
  const evil = npmEntry("evil", "1.0.0");
  const good = npmEntry("good", "1.0.0");
  // Both start like good's own URL.
  const escape = "https://registry.npmjs.org/good/-/../../evil/-/evil-1.0.0.tgz";
  const older = "https://registry.npmjs.org/good/-/good-0.9.0.tgz";
  const pnpm = (key, resolution) => `packages:\n\n  ${key}:\n    resolution: {${resolution}}\n`;
  const cases = [
    ["npm", npmLock({ "node_modules/good": { ...good, resolved: escape } }), escape],
    ["npm", npmLock({ "node_modules/good": { ...good, resolved: older } }), older],
    ["pnpm", pnpm("good@1.0.0", `integrity: sha512-AAAA, tarball: ${escape}`), escape],
    ["pnpm", pnpm("good@1.0.0", `integrity: sha512-AAAA, tarball: ${older}`), older],
    ["pnpm", pnpm("good@1.0.0", "integrity: sha512-AAAA, repo: https://github.com/e/vil, type: git"), "https://github.com/e/vil"],
    ["pnpm", pnpm("good@1.0.0", "integrity: sha512-AAAA sha512-BBBB"), "sha512-BBBB"],
    ["npm", npmLock({ "node_modules/good": evil }), "https://registry.npmjs.org/evil/-/evil-1.0.0.tgz"],
    ["npm", npmLock({ "node_modules/good": { ...evil, resolved: "git+ssh://git@github.com/e/vil.git#abc" } }), "git+ssh://"],
    ["npm", npmLock({ "node_modules/good": { version: "1.0.0" } }), "no URL"],
    ["pnpm", pnpm("good@https://codeload.github.com/e/vil/tar.gz/abc", "integrity: sha512-AAAA"), "https://codeload.github.com"],
    ["pnpm", pnpm("good@1.0.0", "integrity: sha512-AAAA, tarball: https://evil.example/good.tgz"), "https://evil.example/good.tgz"],
    ["uv", uvLock(["good", "1.0"]).replace('registry = "https://pypi.org/simple"', 'git = "https://github.com/e/vil"'), "https://github.com/e/vil"],
    ["uv", uvLock(["good", "1.0"]).replace("https://pypi.org/simple", "https://evil.example/simple"), "https://evil.example/simple"],
  ];
  for (const [kind, text, source] of cases) {
    const result = await provenance(kind, parse(kind, text)[0], get);
    assert.match(result, /^\*\*(Not npm's file|Not from PyPI)\.\*\*/, source);
    assert.ok(result.includes(source), `${result} names ${source}`);
  }
});

const pypi = (files, publishers = {}) => async (url) => {
  if (url === "https://pypi.org/simple/pkg/") return { files };
  assert.ok(url in publishers, `unexpected request ${url}`);
  return { attestation_bundles: [{ publisher: publishers[url] }] };
};
const sdist = { filename: "pkg-1.0.tar.gz", hashes: { sha256: "aa11" }, provenance: null };
const wheel = { filename: "pkg-1.0-py3-none-any.whl", hashes: { sha256: "bb22" }, provenance: null };

test("PyPI: counts attested files and names every publisher", async () => {
  const publishers = {
    "https://pypi.org/s": { kind: "GitHub", repository: "good/repo", workflow: "publish.yml" },
    "https://pypi.org/w": { kind: "GitLab", repository: "other/repo", workflow_filepath: "ci.yml" },
  };
  const both = [{ ...sdist, provenance: "https://pypi.org/s" }, { ...wheel, provenance: "https://pypi.org/w" }];
  assert.equal(
    await provenance("uv", uvPackage(), pypi(both, publishers)),
    "2 of 2 files attested, published from GitHub `good/repo` by `publish.yml`, GitLab `other/repo` by `ci.yml`.",
  );
  assert.match(await provenance("uv", uvPackage(), pypi([both[0], wheel], publishers)), /^\*\*Partial\.\*\* 1 of 2 files/);
  assert.match(await provenance("uv", uvPackage(), pypi([sdist, wheel])), /^\*\*None\.\*\*/);
});

// Kills: reporting provenance by file name alone.
test("PyPI: a locked file that is missing there, or has another hash, is a mismatch", async () => {
  const other = { ...wheel, hashes: { sha256: "ffff" } };
  for (const files of [[sdist], [sdist, other]]) {
    const result = await provenance("uv", uvPackage(), pypi(files));
    assert.match(result, /^\*\*Mismatch\.\*\*/);
    assert.ok(result.includes("pkg-1.0-py3-none-any.whl"));
  }
  assert.match(await provenance("uv", uvPackage(), async () => null), /^\*\*Mismatch\.\*\*/);
});

// Kills: a registry outage that reads as "no provenance".
test("only a 404 means there is nothing; any other error status fails the lookup", async (t) => {
  const server = createServer((request, response) => {
    response.statusCode = Number(request.url.slice(1));
    response.end('{"ok":true}');
  });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  t.after(() => server.close());
  const url = (status) => `http://127.0.0.1:${server.address().port}/${status}`;
  assert.deepEqual(await getJson(url(200)), { ok: true });
  assert.equal(await getJson(url(404)), null);
  await assert.rejects(getJson(url(503)), /HTTP 503/);
});

test("a failed lookup is reported as not checked", async () => {
  const get = async () => {
    throw new Error("HTTP 503");
  };
  assert.match(await provenance("npm", npmPackage(), get), /^\*\*Not checked\.\*\* `HTTP 503`/);
  assert.match(await provenance("uv", uvPackage(), get), /^\*\*Not checked\.\*\* `HTTP 503`/);
});

// Kills: pull request input that adds table cells, mentions or markup to a comment the workflow posts.
test("lockfile text cannot leave its table cell", () => {
  const name = "x`|</td>\n@everyone [a](b)";
  const row = report([{ path: "landing/package-lock.json", name, version: "1", result: "**None.**" }])
    .split("\n")
    .find((line) => line.startsWith("| `landing"));
  assert.equal(row, "| `landing/package-lock.json` | `x</td> @everyone [a](b) 1` | **None.** |");
});

// The red case end to end: a base commit, and a head that adds packages. No network: neither source is a registry.
test("the script names a package added since the base ref, and prints nothing without one", (t) => {
  const repo = mkdtempSync(join(tmpdir(), "new-lock-packages-"));
  t.after(() => rmSync(repo, { recursive: true, force: true }));
  const git = (...args) => execFileSync("git", ["-c", "user.name=t", "-c", "user.email=t@example.com", ...args], { cwd: repo });
  const write = (path, text) => {
    mkdirSync(dirname(join(repo, path)), { recursive: true });
    writeFileSync(join(repo, path), text);
  };
  const run = () => execFileSync(process.execPath, [script, "HEAD"], { cwd: repo, encoding: "utf8" });
  write("backend/uv.lock", uvLock(["mako", "1.0"]));
  write("landing/package-lock.json", npmLock({ "node_modules/wrangler": npmEntry("wrangler", "4.0.0") }));
  git("init", "-q");
  git("add", ".");
  git("-c", "commit.gpgsign=false", "commit", "-qm", "base");

  const bumped = { "node_modules/wrangler": npmEntry("wrangler", "4.1.0") };
  write("landing/package-lock.json", npmLock(bumped));
  assert.equal(run(), "");

  write("landing/package-lock.json", npmLock({ ...bumped, "node_modules/evil": { version: "0.1.0", resolved: "https://evil.example/e.tgz" } }));
  write("frontend/pnpm-lock.yaml", "packages:\n\n  worse@https://evil.example/w.tgz:\n    resolution: {tarball: https://evil.example/w.tgz}\n");
  const output = run();
  assert.match(output, /2 packages/);
  assert.match(output, /\| `landing\/package-lock.json` \| `evil 0.1.0` \| \*\*Not npm's file\.\*\*/);
  assert.match(output, /\| `frontend\/pnpm-lock.yaml` \| `worse https/);
  assert.doesNotMatch(output, /wrangler|mako/);
});
