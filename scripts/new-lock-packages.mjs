// Names the packages a pull request adds to a lockfile, with their provenance (ZIF-231). Renovate cannot put them in
// their own pull request: it groups updates before the lockfile is written and does not know transitive packages.
// Report only. Prints Markdown, or nothing when no package is new. Signatures are not verified here.
// Run: node scripts/new-lock-packages.mjs <base ref>
import { execFileSync } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";

export const LOCKFILES = {
  "backend/uv.lock": "uv",
  "frontend/pnpm-lock.yaml": "pnpm",
  "landing/package-lock.json": "npm",
};
const NPM = "https://registry.npmjs.org/";
const PYPI = "https://pypi.org/simple";
const npmFile = (name, version) => `${NPM}${name}/-/${name.split("/").at(-1)}-${version}.tgz`;

const PARSERS = {
  uv: (text) =>
    text
      .split("[[package]]\n")
      .slice(1)
      .map((block) => ({
        name: /^name = "(.+)"$/m.exec(block)[1],
        version: /^version = "(.+)"$/m.exec(block)?.[1],
        source: /^source = \{ (.+) \}$/m.exec(block)?.[1],
        files: [...block.matchAll(/url = "([^"]+)", hash = "sha256:(\w+)"/g)].map(([, url, sha256]) => ({
          filename: decodeURIComponent(url.split("/").at(-1)),
          sha256,
        })),
      })),
  // Line by line: the repo scripts have no dependencies, so no YAML parser. pnpm writes one fixed layout.
  pnpm: (text) => {
    const found = [];
    let inPackages = false;
    for (const line of text.split("\n")) {
      if (/^\S/.test(line)) inPackages = line === "packages:";
      if (!inPackages) continue;
      const key = /^ {2}'?([^\s'].*?)'?:$/.exec(line)?.[1];
      if (key) {
        const at = key.indexOf("@", 1);
        const [name, version] = [key.slice(0, at), key.slice(at + 1)];
        // pnpm leaves the URL out for a registry package; anything else has it as the version or in the resolution.
        found.push({ name, version, url: /^\d/.test(version) ? npmFile(name, version) : version });
      }
      const resolution = /^ {4}resolution: \{(.*)\}$/.exec(line)?.[1];
      if (resolution) {
        const pkg = found.at(-1);
        const [registry, integrity, tarball] = /^integrity: ([^,\s]+)(?:, tarball: ([^,\s]+))?$/.exec(resolution) ?? [];
        pkg.integrity = integrity;
        // With any other field (git, a directory) pnpm does not install the registry's file: show it all.
        pkg.url = registry ? (tarball ?? pkg.url) : resolution;
      }
    }
    return found;
  },
  npm: (text) =>
    Object.entries(JSON.parse(text).packages)
      .filter(([path]) => path.includes("node_modules/"))
      .map(([path, { name, version, resolved, integrity }]) => ({
        name: name ?? path.split("node_modules/").at(-1),
        version,
        url: resolved,
        integrity,
      })),
};

export function parse(kind, text) {
  const packages = PARSERS[kind](text);
  // Never an empty lockfile here: the format changed, and "nothing new" would be a lie.
  if (!packages.length) throw new Error(`no packages found in the ${kind} lockfile`);
  return packages;
}

export function newPackages(kind, base, head) {
  const known = new Set(base ? parse(kind, base).map(({ name }) => name) : []);
  const added = parse(kind, head).filter(({ name }) => !known.has(name));
  // npm lists a package once per place it is installed in.
  return [...new Map(added.map((pkg) => [JSON.stringify([pkg.name, pkg.version, pkg.url]), pkg])).values()];
}

// Names, URLs and publishers are pull request or registry input, shown in a comment: keep them inside a code span.
const code = (text) => `\`${String(text).replace(/[`|]/g, "").replace(/\s+/g, " ")}\``;

async function npmProvenance({ name, version, url, integrity }, get) {
  // The exact file, not a prefix: "..", or another version's file, would pass a prefix.
  if (url !== npmFile(name, version)) return `**Not npm's file.** For this name and version the lockfile installs ${code(url ?? "no URL")}.`;
  // The hash too: with a warm cache npm installs the file that has the locked hash, without asking the URL.
  const published = await get(`${NPM}${encodeURIComponent(name)}/${encodeURIComponent(version)}`);
  if (!integrity || published?.dist.integrity !== integrity) return "**Mismatch.** npm does not have this version with the locked hash.";
  const found = await get(`${NPM}-/npm/v1/attestations/${encodeURIComponent(name)}@${encodeURIComponent(version)}`);
  const attestation = found?.attestations.find(({ predicateType }) => predicateType.startsWith("https://slsa.dev/provenance/"));
  if (!attestation) return "**None.** npm has no provenance for this version.";
  const { subject, predicate } = JSON.parse(Buffer.from(attestation.bundle.dsseEnvelope.payload, "base64"));
  const locked = Buffer.from(/sha512-(\S+)/.exec(integrity)?.[1] ?? "", "base64").toString("hex");
  if (subject[0].digest.sha512 !== locked) return "**Mismatch.** npm's provenance is for a different file than the locked one.";
  const v1 = predicate.buildDefinition?.externalParameters?.workflow;
  const v02 = predicate.invocation?.configSource;
  return `Built from ${code(v1?.repository ?? v02?.uri)} by ${code(v1?.path ?? v02?.entryPoint)}.`;
}

async function pypiProvenance({ name, source, files }, get) {
  if (source !== `registry = "${PYPI}"`) return `**Not from PyPI.** The lockfile installs it from ${code(source)}.`;
  const index = new Map((await get(`${PYPI}/${encodeURIComponent(name)}/`))?.files.map((file) => [file.filename, file]));
  const unknown = files.filter(({ filename, sha256 }) => index.get(filename)?.hashes.sha256 !== sha256);
  if (unknown.length) return `**Mismatch.** Not on PyPI with the locked hash: ${unknown.map((file) => code(file.filename)).join(", ")}.`;
  const attested = files.map(({ filename }) => index.get(filename).provenance).filter(Boolean);
  const count = `${attested.length} of ${files.length} files`;
  if (!attested.length) return `**None.** PyPI has attestations for ${count}.`;
  const bundles = (await Promise.all(attested.map(get))).flatMap((body) => body.attestation_bundles);
  const publishers = new Set(
    bundles.map(({ publisher: { kind, repository, workflow, workflow_filepath } }) =>
      repository ? `${kind} ${code(repository)} by ${code(workflow ?? workflow_filepath)}` : code(kind),
    ),
  );
  return `${attested.length < files.length ? "**Partial.** " : ""}${count} attested, published from ${[...publishers].join(", ")}.`;
}

export async function provenance(kind, pkg, get) {
  try {
    return await (kind === "uv" ? pypiProvenance : npmProvenance)(pkg, get);
  } catch (error) {
    return `**Not checked.** ${code(error.message)}. Re-run this job.`;
  }
}

export function report(rows) {
  const names = new Set(rows.map(({ name }) => name));
  return `### New packages in a lockfile

This pull request adds ${names.size === 1 ? "1 package" : `${names.size} packages`} the base branch's lockfile does not have. Check once where each comes from before merging.

| Lockfile | New package | Provenance |
| --- | --- | --- |
${rows.map(({ path, name, version, result }) => `| ${code(path)} | ${code(`${name} ${version}`)} | ${result} |`).join("\n")}

Checked: each locked file's hash against npm or PyPI; npm's provenance attestation, and that it is for the locked file; the publisher in PyPI's attestations. Not checked: the attestations' signatures, and what the code does.
`;
}

export async function getJson(url) {
  // PyPI's index answers HTML unless asked; the other endpoints ignore the first type.
  const accept = "application/vnd.pypi.simple.v1+json, application/json;q=0.9, */*;q=0.1";
  const response = await fetch(url, { headers: { accept }, signal: AbortSignal.timeout(30_000) });
  if (response.status === 404) return null;
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return response.json();
}

if (import.meta.url === `file://${process.argv[1]}`) {
  const base = process.argv[2];
  if (!base) throw new Error("usage: node scripts/new-lock-packages.mjs <base ref>");
  const git = (...args) => execFileSync("git", args, { encoding: "utf8", maxBuffer: 64 * 1024 * 1024 });
  const added = Object.entries(LOCKFILES)
    .filter(([path]) => existsSync(path))
    .flatMap(([path, kind]) => {
      const before = git("ls-tree", "--name-only", base, "--", path) && git("show", `${base}:${path}`);
      return newPackages(kind, before, readFileSync(path, "utf8")).map((pkg) => ({ path, kind, ...pkg }));
    });
  const rows = await Promise.all(added.map(async (pkg) => ({ ...pkg, result: await provenance(pkg.kind, pkg, getJson) })));
  if (rows.length) process.stdout.write(report(rows));
}
