// End-to-end checks against the production server (`next start`) with stub APIs standing in for FastAPI.
// Requires a build first: `pnpm build && pnpm test`.
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { readFileSync } from "node:fs";
import { createServer, request as httpRequest } from "node:http";
import { connect } from "node:net";
import { after, before, describe, test } from "node:test";
import { gzipSync } from "node:zlib";

import { MAX_BODY_BYTES, WEBHOOK_MAX_BODY_BYTES } from "../lib/upstream.ts";

const WEB_DIR = new URL("..", import.meta.url).pathname;

function stubApi(version) {
  // seen: the headers of the last request per path, for requests this server makes itself (the
  // booking page's loader) whose response never reaches the test.
  const seen = new Map();
  return new Promise((resolve) => {
    const server = createServer((req, res) => {
      seen.set(req.url, req.headers);
      // Echoes the request's own x-request-id back as a response header (E1): lets a test check
      // the id the proxy forwarded without depending on its random value.
      if (req.headers["x-request-id"]) res.setHeader("X-Request-ID", req.headers["x-request-id"]);
      res.setHeader("Content-Type", "application/json");
      res.end(JSON.stringify({ status: "ok", version, path: req.url, headers: req.headers }));
    }).listen(0, "127.0.0.1", () => resolve(Object.assign(server, { seen })));
  });
}

function stubGzipCookies(version) {
  return new Promise((resolve) => {
    const server = createServer((req, res) => {
      const body = gzipSync(Buffer.from(JSON.stringify({ status: "ok", version })));
      res.setHeader("Content-Type", "application/json");
      res.setHeader("Content-Encoding", "gzip");
      res.setHeader("Set-Cookie", ["a=1", "b=2"]);
      res.end(body);
    }).listen(0, "127.0.0.1", () => resolve(server));
  });
}

// requests: the headers of every request it got, so a test can assert none arrived.
function stubEcho() {
  const requests = [];
  return new Promise((resolve) => {
    const server = createServer((req, res) => {
      requests.push(req.headers);
      const chunks = [];
      req.on("data", (chunk) => chunks.push(chunk));
      req.on("end", () => {
        res.setHeader("Content-Type", "application/json");
        res.end(JSON.stringify({ method: req.method, body: Buffer.concat(chunks).toString("utf8") }));
      });
    }).listen(0, "127.0.0.1", () => resolve(Object.assign(server, { requests })));
  });
}

function stubHopByHopResponse(version) {
  return new Promise((resolve) => {
    const server = createServer((req, res) => {
      res.setHeader("Content-Type", "application/json");
      res.setHeader("Proxy-Connection", "x");
      res.setHeader("Trailer", "t");
      res.end(JSON.stringify({ status: "ok", version }));
    }).listen(0, "127.0.0.1", () => resolve(server));
  });
}

function stubServerHeaders(version) {
  return new Promise((resolve) => {
    const server = createServer((req, res) => {
      res.setHeader("Content-Type", "application/json");
      res.setHeader("Server", "uvicorn");
      res.setHeader("X-Middleware-Rewrite", "https://evil.example");
      res.setHeader("X-Middleware-Next", "1");
      res.end(JSON.stringify({ status: "ok", version }));
    }).listen(0, "127.0.0.1", () => resolve(server));
  });
}

function stubRedirect(location) {
  return new Promise((resolve) => {
    const server = createServer((req, res) => {
      res.writeHead(302, { Location: location });
      res.end();
    }).listen(0, "127.0.0.1", () => resolve(server));
  });
}

// Sends Expect: 100-continue, which fetch()/undici's client side refuses to let a caller set
// (forbidden request header); node:http has no such restriction.
function postWithExpectContinue(port, path, payload) {
  return new Promise((resolve, reject) => {
    const req = httpRequest(
      { host: "127.0.0.1", port, path, method: "POST", headers: { Expect: "100-continue", "Content-Type": "application/json", "Content-Length": Buffer.byteLength(payload) } },
      (res) => {
        const chunks = [];
        res.on("data", (chunk) => chunks.push(chunk));
        res.on("end", () => resolve({ status: res.statusCode, body: Buffer.concat(chunks).toString("utf8") }));
      },
    );
    req.on("error", reject);
    req.end(payload);
  });
}

// Sends each part as written: with a Content-Length for the total, or chunked (no Content-Length),
// which fetch() only does for a stream body. No parts: no body and neither header.
function send(port, path, parts, { method = "POST", chunked = false } = {}) {
  const length = parts.reduce((total, part) => total + part.length, 0);
  const declared = chunked || parts.length === 0 ? {} : { "Content-Length": length };
  const headers = { "Content-Type": "application/json", ...declared };
  return new Promise((resolve, reject) => {
    const req = httpRequest({ host: "127.0.0.1", port, path, method, headers }, (res) => {
      const chunks = [];
      res.on("data", (chunk) => chunks.push(chunk));
      res.on("end", () => resolve({ status: res.statusCode, headers: res.headers, body: Buffer.concat(chunks).toString("utf8") }));
    });
    req.on("error", reject);
    for (const part of parts) req.write(part);
    req.end();
  });
}

// A raw GET with arbitrary headers, written straight to the socket: fetch()'s client side refuses
// to let a caller set some of these (Connection, like Expect), and node:http's own client
// special-cases and rejects a bare Trailer header outside chunked transfer.
function getWithHeaders(port, path, headers) {
  return new Promise((resolve, reject) => {
    const socket = connect(port, "127.0.0.1", () => {
      const lines = [`GET ${path} HTTP/1.1`, `Host: 127.0.0.1:${port}`];
      for (const [name, value] of Object.entries(headers)) lines.push(`${name}: ${value}`);
      socket.write(lines.join("\r\n") + "\r\n\r\n");
    });
    let raw = "";
    socket.on("data", (chunk) => {
      raw += chunk;
      // A keep-alive connection never sends 'end' on its own, and the proxy may reply chunked
      // (a streamed fetch body) rather than with a Content-Length, so stop as soon as whichever
      // terminator applies has arrived (every response here is a small JSON body).
      const split = raw.indexOf("\r\n\r\n");
      if (split === -1) return;
      const head = raw.slice(0, split);
      const rest = raw.slice(split + 4);
      const chunked = /transfer-encoding: chunked/i.test(head);
      const contentLength = Number(/content-length: (\d+)/i.exec(head)?.[1] ?? -1);
      const done = chunked ? rest.endsWith("0\r\n\r\n") : contentLength >= 0 && Buffer.byteLength(rest) >= contentLength;
      if (!done) return;
      socket.destroy();
      const body = chunked ? rest.split("\r\n").filter((_, i) => i % 2 === 1).join("") : rest;
      resolve({ status: Number(head.split(" ")[1]), body });
    });
    socket.on("error", reject);
  });
}

function parsedLogLines(getText, msg) {
  return getText()
    .split("\n")
    .filter((line) => line.startsWith("{"))
    .map((line) => {
      try {
        return JSON.parse(line);
      } catch {
        return null;
      }
    })
    .filter((parsed) => parsed && parsed.msg === msg);
}

// Poll a growing text buffer (from startWeb's child.logs) for a JSON line with the given msg.
// Never counts total lines: Next prints its own banner, which never starts with "{". After the
// first match, wait a bit and re-read once more before the caller counts, so a second line
// written just after (a duplicate) is caught rather than raced.
async function waitForLog(getText, msg, timeoutMs = 5000) {
  const deadline = Date.now() + timeoutMs;
  for (;;) {
    const lines = parsedLogLines(getText, msg);
    if (lines.length > 0) {
      await new Promise((r) => setTimeout(r, 200));
      return parsedLogLines(getText, msg);
    }
    if (Date.now() > deadline) return [];
    await new Promise((r) => setTimeout(r, 50));
  }
}

async function startWeb(apiUrl, port, env = {}) {
  const child = spawn("node_modules/.bin/next", ["start", "-p", String(port), "-H", "127.0.0.1"], {
    cwd: WEB_DIR,
    // undefined values are skipped by spawn, so ZIF_CLIENT_IP_HEADER defaults to unset even if a
    // developer's shell happens to export it. ZIF_LOG_LEVEL/FORMAT are pinned the same way, unless
    // a test overrides them.
    env: { ...process.env, ZIF_API_URL: apiUrl, ZIF_CLIENT_IP_HEADER: undefined, ZIF_LOG_LEVEL: "INFO", ZIF_LOG_FORMAT: "json", ...env },
  });
  let stdout = "";
  let stderr = "";
  child.stdout.on("data", (chunk) => {
    stdout += chunk;
  });
  child.stderr.on("data", (chunk) => {
    stderr += chunk;
  });
  child.logs = { stdout: () => stdout, stderr: () => stderr };
  for (let attempt = 0; attempt < 100; attempt++) {
    try {
      await fetch(`http://127.0.0.1:${port}/en`, { redirect: "manual" });
      return child;
    } catch {
      if (child.exitCode !== null) throw new Error(`next start exited early (${child.exitCode}): ${stderr}`);
      await new Promise((r) => setTimeout(r, 200));
    }
  }
  child.kill();
  throw new Error("next start did not come up");
}

const stop = (child) => new Promise((resolve) => child.once("exit", resolve).kill());

describe("one build, ZIF_API_URL read at runtime", () => {
  let apiA, apiB;
  before(async () => {
    apiA = await stubApi("A");
    apiB = await stubApi("B");
  });
  after(() => {
    apiA.close();
    apiB.close();
  });

  for (const [name, getApi, port] of [
    ["A", () => apiA, 3201],
    ["B", () => apiB, 3202],
  ]) {
    test(`forwards /api to API ${name}`, async () => {
      const web = await startWeb(`http://127.0.0.1:${getApi().address().port}`, port);
      try {
        const response = await fetch(`http://127.0.0.1:${port}/api/healthz?probe=1`, { redirect: "manual" });
        assert.equal(response.status, 200);
        const body = await response.json();
        assert.equal(body.version, name);
        assert.equal(body.path, "/api/healthz?probe=1", "path and query forwarded unchanged");
      } finally {
        await stop(web);
      }
    });
  }
});

describe("locale routing", () => {
  let api, web;
  const port = 3203;
  before(async () => {
    api = await stubApi("C");
    web = await startWeb(`http://127.0.0.1:${api.address().port}`, port);
  });
  after(async () => {
    await stop(web);
    api.close();
  });

  test("/api is never redirected to a locale", async () => {
    const response = await fetch(`http://127.0.0.1:${port}/api/healthz`, {
      redirect: "manual",
      headers: { "Accept-Language": "pt-BR" },
    });
    assert.equal(response.status, 200);
  });

  test("/ redirects to the visitor's language", async () => {
    const response = await fetch(`http://127.0.0.1:${port}/`, {
      redirect: "manual",
      headers: { "Accept-Language": "pt-BR" },
    });
    assert.equal(response.status, 307);
    assert.equal(new URL(response.headers.get("location"), "http://x").pathname, "/pt");
  });

  // G2 (ZIF-145): a business's clean booking-page address (no locale segment - the address the
  // owner is given and shares) resolves through the same locale redirect any other unprefixed
  // path gets. This PR changes no routing, so this is a guard, not a fence.
  test("a business's clean booking-page address redirects to the visitor's language", async () => {
    const response = await fetch(`http://127.0.0.1:${port}/nail-bar-carol`, {
      redirect: "manual",
      headers: { "Accept-Language": "nl" },
    });
    assert.equal(response.status, 307);
    assert.equal(new URL(response.headers.get("location"), "http://x").pathname, "/nl/nail-bar-carol");
  });

  test("no response sets a cookie", async () => {
    for (const path of ["/", "/en", "/nl", "/pt", "/api/healthz"]) {
      const response = await fetch(`http://127.0.0.1:${port}${path}`, { redirect: "manual" });
      assert.equal(response.headers.get("set-cookie"), null, `${path} set a cookie`);
    }
  });
});

describe("account pages", () => {
  let api, web;
  const port = 3204;
  const origin = `http://127.0.0.1:${port}`;
  before(async () => {
    api = await stubApi("D");
    web = await startWeb(`http://127.0.0.1:${api.address().port}`, port);
  });
  after(async () => {
    await stop(web);
    api.close();
  });

  const pages = [
    "/en",
    "/en/sign-in",
    "/en/sign-up",
    "/en/sign-up/complete",
    "/en/forgot-password",
    "/nl/reset-password",
    "/pt/invite",
    "/en/calendar",
    "/nl/clients",
    "/pt/settings",
    "/en/opening-hours",
    "/en/team",
    "/nl/team/00000000-0000-0000-0000-000000000000",
    "/pt/my-hours",
    "/en/services",
    "/nl/services/new",
    "/pt/services/00000000-0000-0000-0000-000000000000",
    "/en/team/00000000-0000-0000-0000-000000000000/time-off",
    "/nl/my-hours/time-off",
  ];

  test("no page sends a Referer or can be framed", async () => {
    for (const path of pages) {
      const response = await fetch(`${origin}${path}`, { redirect: "manual" });
      assert.equal(response.status, 200, path);
      assert.equal(response.headers.get("referrer-policy"), "no-referrer", `${path} Referrer-Policy`);
      assert.match(response.headers.get("content-security-policy") ?? "", /frame-ancestors 'none'/, `${path} CSP`);
    }
  });

  test("forms post, so a submit before the page runs never puts a password in the address bar", async () => {
    for (const path of ["/en/sign-in", "/en/sign-up", "/en/forgot-password"]) {
      const html = await (await fetch(`${origin}${path}`)).text();
      const forms = html.match(/<form[^>]*>/g) ?? [];
      assert.equal(forms.length, 1, `${path} has one form`);
      assert.match(forms[0], /method="post"/, `${path} form method`);
    }
  });

  test("a link page without JavaScript explains itself and has no form to submit", async () => {
    for (const [path, words] of [
      ["/en/sign-up/complete", "This page needs JavaScript to keep your link private."],
      ["/nl/reset-password", "Deze pagina heeft JavaScript nodig om je link privé te houden."],
      ["/pt/invite", "Esta página precisa de JavaScript para manter seu link privado."],
    ]) {
      const html = await (await fetch(`${origin}${path}`)).text();
      // Inside the element: the page's message catalogue also carries the words.
      const noscript = html.match(/<noscript>([\s\S]*?)<\/noscript>/)?.[1] ?? "";
      assert.ok(noscript.includes(words), `${path} noscript message`);
      assert.doesNotMatch(html, /<form|type="password"/, `${path} renders a form before it has read its link`);
    }
  });
});

describe("the visitor's address", () => {
  let api, unset, withHeader;
  const forged = {
    "X-Forwarded-For": "198.51.100.1",
    "X-Real-IP": "198.51.100.2",
    Forwarded: "for=198.51.100.3",
    "X-Forwarded-Proto": "https",
  };

  before(async () => {
    api = await stubApi("E");
    const target = `http://127.0.0.1:${api.address().port}`;
    unset = await startWeb(target, 3205);
    withHeader = await startWeb(target, 3206, { ZIF_CLIENT_IP_HEADER: "cf-connecting-ip" });
  });
  after(async () => {
    await stop(unset);
    await stop(withHeader);
    api.close();
  });

  test("unset: nothing the client sent reaches the API", async () => {
    const response = await fetch("http://127.0.0.1:3205/api/healthz", {
      headers: { ...forged, "CF-Connecting-IP": "203.0.113.7" },
    });
    const { headers } = await response.json();

    for (const name of ["x-forwarded-for", "x-real-ip", "forwarded", "x-forwarded-proto"]) {
      assert.equal(headers[name], undefined, name);
    }
  });

  test("set: the trusted header's value is forwarded as X-Forwarded-For alone", async () => {
    const response = await fetch("http://127.0.0.1:3206/api/healthz", {
      headers: { ...forged, "CF-Connecting-IP": "203.0.113.7" },
    });
    const { headers } = await response.json();

    assert.equal(headers["x-forwarded-for"], "203.0.113.7");
    assert.equal(headers["x-real-ip"], undefined);
    assert.equal(headers["forwarded"], undefined);
  });

  for (const [label, value] of [
    ["not an IP", "nope"],
    ["a list", "203.0.113.7, 198.51.100.9"],
    ["missing", undefined],
  ]) {
    test(`set: ${label} forwards no X-Forwarded-For`, async () => {
      const headers = value === undefined ? { ...forged } : { ...forged, "CF-Connecting-IP": value };
      const response = await fetch("http://127.0.0.1:3206/api/healthz", { headers });
      const { headers: seen } = await response.json();

      assert.equal(seen["x-forwarded-for"], undefined);
    });
  }

  test("set: an IPv4-mapped address loses its ::ffff: prefix", async () => {
    const response = await fetch("http://127.0.0.1:3206/api/healthz", {
      headers: { ...forged, "CF-Connecting-IP": "::ffff:203.0.113.8" },
    });
    const { headers } = await response.json();

    assert.equal(headers["x-forwarded-for"], "203.0.113.8");
  });

  // ZIF-140: the booking page's server loader calls the API itself; without this every visitor's
  // page load would share this server's address and its per-IP limit.
  test("set: the booking page's loader forwards each visitor's own address", async () => {
    const path = "/api/public/booking-pages/corner-salon";
    for (const visitor of ["203.0.113.21", "203.0.113.22"]) {
      await (await fetch("http://127.0.0.1:3206/en/corner-salon", { headers: { ...forged, "CF-Connecting-IP": visitor } })).text();
      assert.equal(api.seen.get(path)?.["x-forwarded-for"], visitor);
    }
  });

  test("unset: the booking page's loader forwards no address", async () => {
    const path = "/api/public/booking-pages/quiet-salon";
    await (await fetch("http://127.0.0.1:3205/en/quiet-salon", { headers: { ...forged, "CF-Connecting-IP": "203.0.113.23" } })).text();
    assert.ok(api.seen.has(path), "the loader called the API");
    assert.equal(api.seen.get(path)["x-forwarded-for"], undefined);
  });
});

describe("request id forwarding (E1)", () => {
  let api, web;
  const port = 3207;
  const HEX32 = /^[0-9a-f]{32}$/;

  before(async () => {
    api = await stubApi("F");
    web = await startWeb(`http://127.0.0.1:${api.address().port}`, port);
  });
  after(async () => {
    await stop(web);
    api.close();
  });

  test("no x-request-id sent: upstream sees 32 hex, response echoes it", async () => {
    const response = await fetch(`http://127.0.0.1:${port}/api/healthz`);
    const body = await response.json();
    assert.match(body.headers["x-request-id"], HEX32);
    assert.equal(response.headers.get("x-request-id"), body.headers["x-request-id"]);
  });

  test("a client's x-request-id is not the request id; it is forwarded as x-client-request-id", async () => {
    const response = await fetch(`http://127.0.0.1:${port}/api/healthz`, {
      headers: { "x-request-id": "abc", "x-client-request-id": "spoofed" },
    });
    const body = await response.json();
    assert.match(body.headers["x-request-id"], HEX32);
    assert.equal(body.headers["x-client-request-id"], "abc");
    assert.equal(response.headers.get("x-request-id"), body.headers["x-request-id"]);
  });

  test("an invalid x-request-id is replaced with 32 hex, never the raw value", async () => {
    const response = await fetch(`http://127.0.0.1:${port}/api/healthz`, { headers: { "x-request-id": "a b" } });
    const body = await response.json();
    assert.match(body.headers["x-request-id"], HEX32);
    assert.notEqual(body.headers["x-request-id"], "a b");
    assert.equal(body.headers["x-client-request-id"], undefined);
  });
});

describe("dead upstream (E2)", () => {
  const port = 3208;

  test("502 with one clean error line, no leaked query, no rewrite header", async () => {
    // A port obtained by listening on 0 and closing again: guaranteed refused, never port 9
    // (which fetch itself blocks).
    const deadServer = createServer().listen(0, "127.0.0.1");
    await new Promise((resolve) => deadServer.once("listening", resolve));
    const deadPort = deadServer.address().port;
    await new Promise((resolve) => deadServer.close(resolve));

    const web = await startWeb(`http://127.0.0.1:${deadPort}`, port);
    try {
      const response = await fetch(`http://127.0.0.1:${port}/api/x?email=a%40b.c`, { redirect: "manual" });
      assert.equal(response.status, 502);
      assert.deepEqual(await response.json(), { code: "api_unavailable" });
      assert.equal(response.headers.get("x-middleware-rewrite"), null);
      assert.equal(response.headers.get("x-content-type-options"), "nosniff");

      const requestIdHeader = response.headers.get("x-request-id");
      const lines = await waitForLog(web.logs.stdout, "api unavailable");
      assert.equal(lines.length, 1, "exactly one parsed 'api unavailable' line");
      assert.equal(lines[0].level, "ERROR");
      assert.equal(lines[0].request_id, requestIdHeader);
      assert.ok(lines[0].exc.some((link) => link.code === "ECONNREFUSED"));

      assert.doesNotMatch(web.logs.stdout(), /email/);
      assert.doesNotMatch(web.logs.stderr(), /email/);
    } finally {
      await stop(web);
    }
  });
});

// Guard, not a fence: on Next 16.3.5 Headers iteration already splits multiple Set-Cookie apart
// (see proxy.ts) and the runtime already serves an already-decoded body without a stale
// content-encoding, so neither half of this can be forced red against a wrong implementation in
// this stack. Kept to catch a regression if that runtime behavior ever changes.
describe("response headers passthrough (E3, guard)", () => {
  const port = 3209;

  test("multiple Set-Cookie reach the client; a gzipped upstream body arrives already decoded", async () => {
    const api = await stubGzipCookies("G");
    const web = await startWeb(`http://127.0.0.1:${api.address().port}`, port);
    try {
      const response = await fetch(`http://127.0.0.1:${port}/api/x`, { redirect: "manual" });
      assert.deepEqual(response.headers.getSetCookie().sort(), ["a=1", "b=2"]);
      const body = await response.json();
      assert.equal(body.version, "G");
    } finally {
      await stop(web);
      api.close();
    }
  });
});

describe("body and redirects (E4)", () => {
  const port = 3212;

  test("Expect: 100-continue: 200, body echoed byte-exact with its method", async () => {
    const api = await stubEcho();
    const web = await startWeb(`http://127.0.0.1:${api.address().port}`, port);
    try {
      const payload = JSON.stringify({ a: 1, b: "two" });
      const { status, body } = await postWithExpectContinue(port, "/api/echo", payload);
      assert.equal(status, 200);
      assert.deepEqual(JSON.parse(body), { method: "POST", body: payload });
    } finally {
      await stop(web);
      api.close();
    }
  });

  test("a 302 with an absolute Location comes back as a 302 with that Location, not followed", async () => {
    const target = "https://example.com/somewhere";
    const api = await stubRedirect(target);
    const web = await startWeb(`http://127.0.0.1:${api.address().port}`, port + 1);
    try {
      const response = await fetch(`http://127.0.0.1:${port + 1}/api/x`, { redirect: "manual" });
      assert.equal(response.status, 302);
      assert.equal(response.headers.get("location"), target);
    } finally {
      await stop(web);
      api.close();
    }
  });
});

// ZIF-136: Next hands the proxy a body cut at proxyClientMaxBodySize, ended as if complete. The
// proxy reads at most MAX_BODY_BYTES itself, so an oversized body never reaches the API, cut or whole.
describe("request body cap (ZIF-136)", () => {
  const port = 3219;
  let api;
  let web;
  before(async () => {
    api = await stubEcho();
    // DEBUG: the hang-up test reads the proxy's "client closed" line.
    web = await startWeb(`http://127.0.0.1:${api.address().port}`, port, { ZIF_LOG_LEVEL: "DEBUG" });
  });
  after(async () => {
    await stop(web);
    api.close();
  });

  test("fence: a declared body one byte over the cap is a 413, and the API never sees it", async () => {
    // Wrong implementation killed: forwarding it and leaving the limit to the API.
    api.requests.length = 0;
    const { status, headers, body } = await send(port, "/api/x", [Buffer.alloc(MAX_BODY_BYTES + 1, "a")]);
    assert.equal(status, 413);
    assert.deepEqual(JSON.parse(body), { code: "content_too_large" });
    assert.match(headers["x-request-id"], /.+/);
    assert.equal(headers["x-content-type-options"], "nosniff");
    assert.equal(api.requests.length, 0);
  });

  test("fence: Stripe's webhook body is forwarded whole up to 256 KiB, nothing else is", async () => {
    // Wrong implementation killed: the proxy still cutting webhooks at 64 KiB (a silent 413 until
    // Stripe gives up on the endpoint).
    api.requests.length = 0;
    const big = Buffer.alloc(200 * 1024, "a");
    const hook = await send(port, "/api/stripe/webhook", [big]);
    assert.equal(hook.status, 200);
    assert.equal(JSON.parse(hook.body).body.length, big.length);
    const billing = await send(port, "/api/stripe/billing-webhook", [big]);
    assert.equal(billing.status, 200);
    const other = await send(port, "/api/sign-up", [big]);
    assert.equal(other.status, 413);
    const over = await send(port, "/api/stripe/webhook", [Buffer.alloc(WEBHOOK_MAX_BODY_BYTES + 1, "a")]);
    assert.equal(over.status, 413);
    assert.equal(api.requests.length, 2);
  });

  test("fence: a chunked body past Next's own limit is a 413, never forwarded cut", async () => {
    // Wrong implementations killed: a check on Content-Length only, and trusting Next's limit
    // (2 MiB here; Next ends its copy at 1 MiB as if the body were complete).
    api.requests.length = 0;
    const parts = Array.from({ length: 32 }, () => Buffer.alloc(64 * 1024, "a"));
    const { status, body } = await send(port, "/api/x", parts, { chunked: true });
    assert.equal(status, 413);
    assert.deepEqual(JSON.parse(body), { code: "content_too_large" });
    assert.equal(api.requests.length, 0);
  });

  test("fence: a chunked body of exactly the cap arrives whole, with its Content-Length", async () => {
    // Wrong implementations killed: `>=` instead of `>`, and a read that drops the last chunk.
    api.requests.length = 0;
    const parts = Array.from({ length: 4 }, (_, i) => Buffer.alloc(MAX_BODY_BYTES / 4, "abcd"[i]));
    const { status, body } = await send(port, "/api/x", parts, { chunked: true });
    assert.equal(status, 200);
    assert.equal(JSON.parse(body).body, Buffer.concat(parts).toString("utf8"));
    assert.equal(api.requests[0]["content-length"], String(MAX_BODY_BYTES));
  });

  test("fence: a DELETE with no body at all still goes through", async () => {
    // Wrong implementation killed: refusing any write without a Content-Length (logout sends none).
    const { status, body } = await send(port, "/api/sessions", [], { method: "DELETE" });
    assert.equal(status, 200);
    assert.deepEqual(JSON.parse(body), { method: "DELETE", body: "" });
  });

  test("fence: a client hanging up mid-upload is logged as gone, and the API gets nothing", async () => {
    // Wrong implementation killed: a read not cancelled on request.signal, which waits forever on
    // Next's copy of the body (it never ends after a hang-up), so the request never finishes.
    api.requests.length = 0;
    const req = httpRequest({ host: "127.0.0.1", port, path: "/api/x", method: "POST", headers: { "Content-Type": "application/json" } });
    req.on("error", () => {});
    req.write('{"a":');
    await new Promise((r) => setTimeout(r, 300));
    req.destroy();
    const lines = await waitForLog(web.logs.stdout, "client closed");
    assert.equal(lines.length, 1);
    assert.equal(api.requests.length, 0);
  });

  test("guard: the cap equals the API's MAX_BODY, and Next's own limit stays a socket read above it", () => {
    // Next ends a body it cuts at proxyClientMaxBodySize, minus up to one socket read (64 KiB), as
    // if complete: that cut must always land above the cap, where the proxy refuses it.
    const product = (expr) => expr.split("*").reduce((total, n) => total * Number(n.trim()), 1);
    const main = readFileSync(new URL("../../backend/app/main.py", import.meta.url), "utf8");
    const config = readFileSync(new URL("../next.config.ts", import.meta.url), "utf8");
    assert.equal(product(/^MAX_BODY = ([\d *]+)$/m.exec(main)[1]), MAX_BODY_BYTES);
    assert.equal(product(/^WEBHOOK_MAX_BODY = ([\d *]+)$/m.exec(main)[1]), WEBHOOK_MAX_BODY_BYTES);
    assert.ok(product(/proxyClientMaxBodySize: ([\d *]+)/.exec(config)[1]) >= WEBHOOK_MAX_BODY_BYTES + 64 * 1024);
  });
});

describe("bad ZIF_LOG_LEVEL at startup (E5)", () => {
  test("next start exits non-zero within the startup wait; stderr names ZIF_LOG_LEVEL, not the value", async () => {
    const child = spawn("node_modules/.bin/next", ["start", "-p", "3210", "-H", "127.0.0.1"], {
      cwd: WEB_DIR,
      env: { ...process.env, ZIF_API_URL: "http://127.0.0.1:1", ZIF_CLIENT_IP_HEADER: undefined, ZIF_LOG_LEVEL: "nope", ZIF_LOG_FORMAT: "json" },
    });
    let stderr = "";
    child.stderr.on("data", (chunk) => (stderr += chunk));

    const exitCode = await new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        child.kill();
        reject(new Error("next start did not exit within the startup wait"));
      }, 20_000); // startWeb's wait (100 x 200ms): a 5s cap failed on a loaded machine (ZIF-141)
      child.once("exit", (code) => {
        clearTimeout(timer);
        resolve(code);
      });
    });

    assert.notEqual(exitCode, 0);
    assert.match(stderr, /ZIF_LOG_LEVEL/);
    assert.doesNotMatch(stderr, /nope/);
  });
});

describe("unset ZIF_API_URL (E7)", () => {
  test("502 api_unavailable plus one ERROR 'api url unset' line", async () => {
    const port = 3211;
    const web = await startWeb(undefined, port);
    try {
      const response = await fetch(`http://127.0.0.1:${port}/api/x`, { redirect: "manual" });
      assert.equal(response.status, 502);
      assert.deepEqual(await response.json(), { code: "api_unavailable" });
      assert.equal(response.headers.get("x-content-type-options"), "nosniff");

      const lines = await waitForLog(web.logs.stdout, "api url unset");
      assert.equal(lines.length, 1);
      assert.equal(lines[0].level, "ERROR");
    } finally {
      await stop(web);
    }
  });
});

describe("hop-by-hop headers", () => {
  const port = 3214;

  test("Proxy-Authorization and Trailer never reach the upstream; the client's X-Request-ID arrives as X-Client-Request-ID", async () => {
    const api = await stubApi("H");
    const web = await startWeb(`http://127.0.0.1:${api.address().port}`, port);
    try {
      const { status, body } = await getWithHeaders(port, "/api/x", { "Proxy-Authorization": "p", Trailer: "t", "X-Request-ID": "r1" });
      assert.equal(status, 200);
      const { headers } = JSON.parse(body);
      assert.equal(headers["proxy-authorization"], undefined);
      assert.equal(headers["trailer"], undefined);
      assert.notEqual(headers["x-request-id"], "r1");
      assert.equal(headers["x-client-request-id"], "r1");
    } finally {
      await stop(web);
      api.close();
    }
  });

  // Guard: this is the exact shape of the bug the review found (an "@" isn't a legal header-name
  // character, so a naive headers.delete(name) on a token read out of Connection throws).
  test("guard: Connection: x@y never 500s the proxy", async () => {
    const api = await stubApi("I");
    const web = await startWeb(`http://127.0.0.1:${api.address().port}`, port + 1);
    try {
      const { status, body } = await getWithHeaders(port + 1, "/api/x", { Connection: "x@y" });
      assert.equal(status, 200);
      assert.equal(JSON.parse(body).version, "I");
    } finally {
      await stop(web);
      api.close();
    }
  });

  test("Proxy-Connection and Trailer from the upstream never reach the client", async () => {
    const api = await stubHopByHopResponse("J");
    const web = await startWeb(`http://127.0.0.1:${api.address().port}`, port + 2);
    try {
      // keep-alive/connection are excluded on purpose: Node's own HTTP server sets those itself.
      const response = await fetch(`http://127.0.0.1:${port + 2}/api/x`, { redirect: "manual" });
      assert.equal(response.status, 200);
      assert.equal(response.headers.get("proxy-connection"), null);
      assert.equal(response.headers.get("trailer"), null);
    } finally {
      await stop(web);
      api.close();
    }
  });

  test("Server and x-middleware-* from the upstream never reach the client", async () => {
    const api = await stubServerHeaders("S");
    const web = await startWeb(`http://127.0.0.1:${api.address().port}`, port + 3);
    try {
      const response = await fetch(`http://127.0.0.1:${port + 3}/api/x`, { redirect: "manual" });
      assert.equal(response.status, 200);
      assert.equal(response.headers.get("server"), null);
      assert.equal(response.headers.get("x-middleware-rewrite"), null);
      assert.equal(response.headers.get("x-middleware-next"), null);
    } finally {
      await stop(web);
      api.close();
    }
  });
});

// W3: the proxy sets its own traceparent on the upstream request; the browser's own trace headers
// (a client never chooses a trace, R5) are dropped.
describe("trace propagation to the API (W3)", () => {
  const port = 3217;

  test("the stub sees a fresh traceparent; incoming tracestate/baggage never reach it", async () => {
    const api = await stubApi("K");
    const web = await startWeb(`http://127.0.0.1:${api.address().port}`, port);
    try {
      const knownTraceId = "4bf92f3577b34da6a3ce929d0e0e4736";
      const response = await fetch(`http://127.0.0.1:${port}/api/healthz`, {
        headers: {
          traceparent: `00-${knownTraceId}-00f067aa0ba902b7-01`,
          tracestate: "vendor=value",
          baggage: "key=value",
        },
      });
      const { headers } = await response.json();
      assert.match(headers.traceparent, /^00-[0-9a-f]{32}-[0-9a-f]{16}-0[01]$/);
      assert.notEqual(headers.traceparent.split("-")[1], knownTraceId);
      assert.equal(headers.tracestate, undefined);
      assert.equal(headers.baggage, undefined);
    } finally {
      await stop(web);
      api.close();
    }
  });
});

// W4 (guard): the proxy's own error logs carry that span's ids.
describe("proxy log lines carry the span's ids (W4)", () => {
  const port = 3218;

  test("the 'api unavailable' line's trace_id/span_id are in the traceparent id formats", async () => {
    const deadServer = createServer().listen(0, "127.0.0.1");
    await new Promise((resolve) => deadServer.once("listening", resolve));
    const deadPort = deadServer.address().port;
    await new Promise((resolve) => deadServer.close(resolve));

    const web = await startWeb(`http://127.0.0.1:${deadPort}`, port);
    try {
      await fetch(`http://127.0.0.1:${port}/api/x`, { redirect: "manual" });
      const lines = await waitForLog(web.logs.stdout, "api unavailable");
      assert.equal(lines.length, 1);
      assert.match(lines[0].trace_id, /^[0-9a-f]{32}$/);
      assert.match(lines[0].span_id, /^[0-9a-f]{16}$/);
    } finally {
      await stop(web);
    }
  });
});

// ZB-12: every page names the scripts it may run by a nonce of its own. Until ZIF_CSP_ENFORCE=true the
// policy goes out report-only: browsers report what it would block, and block nothing.
const policyNonce = (policy) => /'nonce-([^']+)'/.exec(policy ?? "")?.[1];

// Every header of that name, as sent: fetch() joins repeats into one value.
// A page as a browser on `host` would load it: http.request, as fetch() never sends a chosen Host.
function pageOn(port, path, host, headers = {}) {
  return new Promise((resolve, reject) => {
    httpRequest({ host: "127.0.0.1", port, path, headers: { ...headers, host } }, (res) => {
      res.resume();
      res.on("end", () => resolve({ status: res.statusCode, headers: res.headers }));
    })
      .on("error", reject)
      .end();
  });
}

function rawHeaders(port, path, name) {
  return new Promise((resolve, reject) => {
    httpRequest({ host: "127.0.0.1", port, path }, (res) => {
      res.resume();
      const values = [];
      for (let i = 0; i < res.rawHeaders.length; i += 2) {
        if (res.rawHeaders[i].toLowerCase() === name) values.push(res.rawHeaders[i + 1]);
      }
      res.on("end", () => resolve(values));
    })
      .on("error", reject)
      .end();
  });
}

describe("page Content-Security-Policy, report-only (ZB-12)", () => {
  let api, web;
  const port = 3220;
  const origin = `http://127.0.0.1:${port}`;
  before(async () => {
    api = await stubApi("G");
    web = await startWeb(`http://127.0.0.1:${api.address().port}`, port, {
      ZIF_CSP_ENFORCE: undefined,
      ZIF_MEDIA_URL: "https://media.example.test/ziftbook-media",
      ZIF_S3_ENDPOINT: "https://store.example.test",
      ZIF_S3_PUBLIC_ENDPOINT: undefined,
      // Cloudflare's always-passes test site key: the forgot-password page then renders the widget.
      ZIF_TURNSTILE_SITE_KEY: "1x00000000000000000000AA",
    });
  });
  after(async () => {
    await stop(web);
    api.close();
  });

  test("fence: a page gets a report-only policy whose nonce is new on every request", async () => {
    // Wrong implementation killed: one nonce for the process, which a page once read gives away.
    const first = await fetch(`${origin}/en/sign-in`);
    const second = await fetch(`${origin}/en/sign-in`);
    const a = policyNonce(first.headers.get("content-security-policy-report-only"));
    const b = policyNonce(second.headers.get("content-security-policy-report-only"));
    assert.ok(a && b, "both pages carry a nonce");
    assert.notEqual(a, b);
    assert.equal(Buffer.from(a, "base64").length, 16, "128 bits");
    // A report-only policy enforces nothing, so the framing header stays the one enforced policy.
    assert.deepEqual(await rawHeaders(port, "/en/sign-in", "content-security-policy"), ["frame-ancestors 'none'"]);
  });

  test("fence: an /api answer gets no page policy", async () => {
    const response = await fetch(`${origin}/api/healthz`);
    assert.equal(response.status, 200);
    assert.equal(response.headers.get("content-security-policy-report-only"), null);
    assert.equal(response.headers.get("content-security-policy"), null);
  });

  test("the media and photo-store origins come from this server's environment at runtime", async () => {
    const policy = (await fetch(`${origin}/en/services/new`)).headers.get("content-security-policy-report-only");
    assert.match(policy, /img-src 'self' data: https:\/\/media\.example\.test blob: /);
    assert.match(policy, /connect-src 'self' [^;]* https:\/\/store\.example\.test;/);
  });

  test("fence: every script on a page carries that page's nonce, pages once built ahead of time included", async () => {
    // Wrong implementation killed: a page prerendered at build time, whose scripts have no nonce at all.
    for (const path of ["/en", "/nl/privacy", "/pt/terms", "/en/sign-in", "/en/forgot-password", "/en/admin", "/nl/admin/sign-in", "/en/calendar", "/pt/services/new", "/en/no-such/page"]) {
      const response = await fetch(`${origin}${path}`, { redirect: "manual" });
      const nonce =
        policyNonce(response.headers.get("content-security-policy-report-only")) ??
        policyNonce(response.headers.get("content-security-policy"));
      assert.ok(nonce, `${path} has a policy`);
      const html = await response.text();
      const scripts = html.match(/<script\b[^>]*>/g) ?? [];
      assert.ok(scripts.length > 0, `${path} has scripts`);
      for (const tag of scripts) assert.ok(tag.includes(` nonce="${nonce}"`), `${path}: ${tag}`);
      // The policy has no style-src: styles fall to default-src 'self', which refuses inline ones.
      assert.doesNotMatch(html, /<style[\s>]/, `${path} has no <style> element`);
      assert.ok(!html.includes(' style="'), `${path} has no style attribute`);
    }
  });

  test("Turnstile's script is fetched under the page's nonce", async () => {
    const response = await fetch(`${origin}/en/forgot-password`);
    const nonce = policyNonce(response.headers.get("content-security-policy-report-only"));
    const preload = (await response.text()).match(/<link[^>]*challenges\.cloudflare\.com\/turnstile[^>]*>/)?.[0];
    assert.ok(preload, "the page preloads Turnstile");
    assert.ok(preload.includes(` nonce="${nonce}"`), preload);
  });

  test("fence (ZIF-146): the booking, checkout, manage and account pages enforce it in a report-only deployment", async () => {
    // Wrong implementation killed: one switch for every page, so the pages that share an origin with a
    // signed-in person's details would only report an injected script, never block it.
    for (const path of ["/en/salon-ana", "/nl/salon-ana/book", "/en/booking", "/en/invite", "/pt/account/sign-in"]) {
      const enforced = await rawHeaders(port, path, "content-security-policy");
      assert.equal(enforced.length, 1, `${path}: ${enforced.join(" | ")}`);
      assert.ok(policyNonce(enforced[0]), `${path} enforces the whole policy`);
      assert.match(enforced[0], /frame-ancestors 'none'/);
      // Trusted Types, report-only there, to find any string-to-markup sink before it is enforced.
      assert.deepEqual(await rawHeaders(port, path, "content-security-policy-report-only"), ["require-trusted-types-for 'script'"], path);
    }
    // The console stays report-only until ZIF-224.
    assert.deepEqual(await rawHeaders(port, "/en/sign-in", "content-security-policy"), ["frame-ancestors 'none'"]);
  });

  test("fence (ZIF-146): Fetch Metadata reaches the API, which refuses another site's read of a person's details", async () => {
    // Wrong implementation killed: a proxy that drops Sec-Fetch-*: the API would see no header and answer.
    const echoed = await new Promise((resolve, reject) => {
      httpRequest({ host: "127.0.0.1", port, path: "/api/account", headers: { "sec-fetch-site": "cross-site", "sec-fetch-mode": "cors" } }, (res) => {
        const chunks = [];
        res.on("data", (c) => chunks.push(c));
        res.on("end", () => resolve(JSON.parse(Buffer.concat(chunks).toString("utf8"))));
      })
        .on("error", reject)
        .end();
    });
    assert.equal(echoed.headers["sec-fetch-site"], "cross-site");
    assert.equal(echoed.headers["sec-fetch-mode"], "cors");
  });

  test("fence: a nonce or policy the client sends never reaches the page", async () => {
    // Wrong implementation killed: forwarding the client's headers, so Next stamps the client's nonce.
    const forged = Buffer.from("not this server's").toString("base64");
    const response = await fetch(`${origin}/en/sign-in`, {
      headers: { "x-nonce": forged, "content-security-policy": `script-src 'nonce-${forged}'`, "content-security-policy-report-only": `script-src 'nonce-${forged}'` },
    });
    const nonce = policyNonce(response.headers.get("content-security-policy-report-only"));
    assert.notEqual(nonce, forged);
    const html = await response.text();
    assert.ok(!html.includes(forged), "the client's nonce appears nowhere on the page");
    assert.ok(html.includes(` nonce="${nonce}"`));
  });
});

describe("page Content-Security-Policy, enforced (ZB-12)", () => {
  let api, web;
  const port = 3221;
  before(async () => {
    api = await stubApi("H");
    web = await startWeb(`http://127.0.0.1:${api.address().port}`, port, { ZIF_CSP_ENFORCE: "true", ZIF_MEDIA_URL: undefined, ZIF_S3_ENDPOINT: undefined, ZIF_S3_PUBLIC_ENDPOINT: undefined });
  });
  after(async () => {
    await stop(web);
    api.close();
  });

  test("fence: ZIF_CSP_ENFORCE=true sends one enforced policy, the whole one, and nothing report-only", async () => {
    // Wrong implementation killed: a second Content-Security-Policy header beside the framing one.
    const policies = await rawHeaders(port, "/en/sign-in", "content-security-policy");
    assert.equal(policies.length, 1, policies.join(" | "));
    assert.ok(policyNonce(policies[0]), "it carries the nonce");
    assert.match(policies[0], /frame-ancestors 'none'/);
    assert.match(policies[0], /img-src 'self' data: blob: /);
    assert.deepEqual(await rawHeaders(port, "/en/sign-in", "content-security-policy-report-only"), []);

    const response = await fetch(`http://127.0.0.1:${port}/en/sign-in`);
    const nonce = policyNonce(response.headers.get("content-security-policy"));
    const scripts = (await response.text()).match(/<script\b[^>]*>/g) ?? [];
    assert.ok(scripts.length > 0);
    for (const tag of scripts) assert.ok(tag.includes(` nonce="${nonce}"`), tag);
  });

  test("an /api answer still gets no page policy", async () => {
    assert.deepEqual(await rawHeaders(port, "/api/healthz", "content-security-policy"), []);
  });
});

// ZIF-146 (security B3.1, code review N8): a booking page renders every merchant-controlled field as text. A stub
// API serves a business whose name, services, descriptions, worker names and cancellation policy are script.
const PAYLOAD = `<img src=x onerror=alert(1)><script>alert(2)</script>"><a href="javascript:alert(3)">x</a>`;

function stubBookingPage(slug) {
  const service = (id) => ({
    id,
    name: { en: `${PAYLOAD} service`, nl: PAYLOAD, pt: PAYLOAD },
    description: { en: `${PAYLOAD} description`, nl: PAYLOAD, pt: PAYLOAD },
    duration_minutes: 30,
    price: { amount_minor: 3500, currency: "EUR" },
    // Two, so the checkout lists them to choose from.
    workers: [
      { id: "00000000-0000-4000-8000-000000000002", display_name: `${PAYLOAD} worker` },
      { id: "00000000-0000-4000-8000-000000000004", display_name: `${PAYLOAD} second worker` },
    ],
    placeholder: "hair",
    photo: null,
    payment: false,
  });
  const page = {
    id: "00000000-0000-4000-8000-000000000001",
    slug,
    name: `${PAYLOAD} salon`,
    country: "NL",
    timezone: "Europe/Amsterdam",
    language: "en",
    booking_horizon_days: 60,
    consent: { en: { policy_version: "2026-10-20/en", marketing_email: "Email me." } },
    cancellation: { text: `${PAYLOAD} policy`, free_cancellation_hours: 24, reschedule_cutoff_hours: 24, max_reschedules: 2 },
    services: [service("00000000-0000-4000-8000-000000000003")],
    auto_confirm: false,
    payment: null,
  };
  return new Promise((resolve) => {
    const server = createServer((req, res) => {
      res.setHeader("Content-Type", "application/json");
      if (req.url === `/api/public/booking-pages/${slug}`) res.end(JSON.stringify(page));
      else res.end(JSON.stringify({}));
    }).listen(0, "127.0.0.1", () => resolve(server));
  });
}

describe("a booking page renders merchant text as text (ZIF-146)", () => {
  let api, web;
  const port = 3230;
  const slug = "xss-salon";
  before(async () => {
    api = await stubBookingPage(slug);
    web = await startWeb(`http://127.0.0.1:${api.address().port}`, port);
  });
  after(async () => {
    await stop(web);
    api.close();
  });

  test("fence: script in every merchant field arrives escaped, never as markup or a javascript: link", async () => {
    // Wrong implementation killed: any merchant field rendered through dangerouslySetInnerHTML, or put into an
    // href: the payload would arrive as a live <img onerror>, <script> or javascript: link.
    const response = await fetch(`http://127.0.0.1:${port}/en/${slug}`);
    assert.equal(response.status, 200);
    const html = await response.text();
    assert.ok(html.includes("salon"), "the page rendered the business");
    assert.ok(html.includes("&lt;img src=x onerror=alert(1)&gt;"), "the payload is there, as text");
    assert.ok(!html.includes("<img src=x onerror"), "no live image handler");
    assert.ok(!html.includes("<script>alert(2)"), "no live script");
    assert.doesNotMatch(html, /\b(?:href|src|action)="\s*javascript:/i, "no javascript: link");
  });

  test("fence: the checkout shows the worker names and the cancellation policy as text too (fold re-verify NB-4)", async () => {
    const response = await fetch(`http://127.0.0.1:${port}/en/${slug}/book?service=00000000-0000-4000-8000-000000000003`);
    assert.equal(response.status, 200);
    const html = await response.text();
    const escaped = "&lt;img src=x onerror=alert(1)&gt;&lt;script&gt;alert(2)&lt;/script&gt;";
    for (const field of ["worker", "second worker", "policy"]) {
      assert.ok(html.includes(`${escaped}&quot;&gt;&lt;a href=&quot;javascript:alert(3)&quot;&gt;x&lt;/a&gt; ${field}`), `${field} is shown, as text`);
    }
    assert.ok(!html.includes("<img src=x onerror"), "no live image handler");
    assert.ok(!html.includes("<script>alert(2)"), "no live script");
    assert.doesNotMatch(html, /\b(?:href|src|action)="\s*javascript:/i, "no javascript: link");
  });
});

describe("the personal pages' emergency switch and violation reports (ZIF-146)", () => {
  let api, web;
  const port = 3231;
  before(async () => {
    api = await stubApi("R");
    web = await startWeb(`http://127.0.0.1:${api.address().port}`, port, {
      ZIF_CSP_ENFORCE: undefined,
      ZIF_CSP_PERSONAL_REPORT_ONLY: "true",
    });
  });
  after(async () => {
    await stop(web);
    api.close();
  });

  test("fence: ZIF_CSP_PERSONAL_REPORT_ONLY=true puts the booking pages back on the report-only policy", async () => {
    // Wrong implementation killed: a switch that is read nowhere, so ops cannot undo a blocking policy without a build.
    for (const path of ["/en/salon-ana", "/en/booking", "/en/invite"]) {
      assert.deepEqual(await rawHeaders(port, path, "content-security-policy"), ["frame-ancestors 'none'"], path);
      const reportOnly = await rawHeaders(port, path, "content-security-policy-report-only");
      assert.equal(reportOnly.length, 1, path);
      assert.ok(policyNonce(reportOnly[0]), `${path} still reports the whole policy`);
    }
  });
});

describe("CSP violation reports (ZIF-236)", () => {
  let echo, web, refused;
  const port = 3240;
  const reports = `https://app.example.test/api/csp-reports`;
  before(async () => {
    echo = await stubEcho();
    web = await startWeb(`http://127.0.0.1:${echo.address().port}`, port, { ZIF_CSP_ENFORCE: undefined, ZIF_CSP_REPORT_URL: reports });
    refused = await startWeb(`http://127.0.0.1:${echo.address().port}`, port + 1, {
      ZIF_CSP_ENFORCE: undefined,
      ZIF_CSP_REPORT_URL: "https://Zzyzx-collector.example.test/csp",
    });
  });
  after(async () => {
    await stop(web);
    await stop(refused);
    echo.close();
  });

  test("fence: with ZIF_CSP_REPORT_URL set, every page served on its host reports there, in both forms", async () => {
    // Wrong implementation killed: report-to without the Reporting-Endpoints header that names its group.
    const response = await pageOn(port, "/en/sign-in", "app.example.test");
    const policy = response.headers["content-security-policy-report-only"] ?? "";
    assert.match(policy, /report-uri https:\/\/app\.example\.test\/api\/csp-reports(;|$)/);
    assert.match(policy, /report-to csp(;|$)/);
    assert.equal(response.headers["reporting-endpoints"], `csp="${reports}"`);
    assert.deepEqual(await rawHeaders(port, "/en/sign-in", "content-security-policy"), ["frame-ancestors 'none'"]);
    const started = parsedLogLines(web.logs.stdout, "started");
    assert.deepEqual([started[0]?.csp, started[0]?.csp_reports], ["report-only", "on"]);
  });

  test("the enforced personal policy and Trusted Types use the same host-checked endpoint", async () => {
    const allowed = await pageOn(port, "/en/booking", "app.example.test");
    assert.ok(policyNonce(allowed.headers["content-security-policy"]));
    assert.match(allowed.headers["content-security-policy"], /report-to csp$/);
    assert.equal(allowed.headers["content-security-policy-report-only"],
      `require-trusted-types-for 'script'; report-uri ${reports}; report-to csp`);
    const refused = await pageOn(port, "/en/booking", "dev.example.test");
    assert.doesNotMatch(refused.headers["content-security-policy"], /report-(uri|to)/);
    assert.equal(refused.headers["content-security-policy-report-only"], "require-trusted-types-for 'script'");
    assert.equal(refused.headers["reporting-endpoints"], undefined);
  });

  test("fence: a page served on another host names no report endpoint, and says so once", async () => {
    // Wrong implementation killed: a typo'd or another environment's URL that ships every visitor's raw reports
    // (a checkout's client secret in them) cross-origin to a host nobody chose.
    for (const host of [`127.0.0.1:${port}`, "dev.example.test", `app.example.test:8443`]) {
      const response = await pageOn(port, "/en/sign-in", host);
      assert.doesNotMatch(response.headers["content-security-policy-report-only"] ?? "", /report-(uri|to)/, host);
      assert.equal(response.headers["reporting-endpoints"], undefined, host);
    }
    // Only the Host the page was served on counts: an X-Forwarded-Host naming the URL's host changes nothing.
    const forwarded = await pageOn(port, "/en/sign-in", "evil.example.test", { "x-forwarded-host": "app.example.test" });
    assert.doesNotMatch(forwarded.headers["content-security-policy-report-only"] ?? "", /report-(uri|to)/);
    assert.equal(forwarded.headers["reporting-endpoints"], undefined);
    const warnings = await waitForLog(web.logs.stdout, "csp report url is not this page's host: violations are not reported");
    assert.equal(warnings.length, 1);
    assert.equal(warnings[0].level, "WARNING");
    assert.doesNotMatch(JSON.stringify(warnings[0]), /example|127\.0\.0\.1/);
  });

  test("fence: a refused ZIF_CSP_REPORT_URL names no endpoint, and the startup line says so without the URL", async () => {
    const response = await fetch(`http://127.0.0.1:${port + 1}/en/sign-in`);
    assert.doesNotMatch(response.headers.get("content-security-policy-report-only") ?? "", /report-/);
    assert.equal(response.headers.get("reporting-endpoints"), null);
    const [warning] = await waitForLog(refused.logs.stdout, "csp report url refused: violations are not reported");
    assert.equal(warning?.level, "WARNING");
    assert.equal(parsedLogLines(refused.logs.stdout, "started")[0]?.csp_reports, "off");
    assert.doesNotMatch(refused.logs.stdout() + refused.logs.stderr(), /Zzyzx/i);
  });

  test("a report reaches the API with its own content type, body and Sec-Fetch-Site, in either format", async () => {
    // Wrong implementation killed: a proxy that drops Sec-Fetch-Site, so the API's cross-site filter (ZIF-236 B3)
    // sees every report as unlabelled and lets another site's reports through to its database.
    for (const type of ["application/csp-report", "application/reports+json"]) {
      const body = type === "application/csp-report" ? '{"csp-report":{}}' : '[{"type":"csp-violation","body":{}}]';
      for (const site of ["cross-site", "same-origin"]) {
        const response = await fetch(`http://127.0.0.1:${port}/api/csp-reports`, {
          method: "POST",
          headers: { "content-type": type, "sec-fetch-site": site },
          body,
        });
        assert.equal(response.status, 200, type);
        assert.deepEqual(await response.json(), { method: "POST", body });
        assert.equal(echo.requests.at(-1)["content-type"], type);
        assert.equal(echo.requests.at(-1)["sec-fetch-site"], site);
      }
    }
  });

  test("an oversize report batch is named in the proxy's line, and only a report batch", async () => {
    // Wrong implementation killed: a 413 on the report route indistinguishable from any other oversize body.
    const before = echo.requests.length;
    const big = "x".repeat(MAX_BODY_BYTES + 1);
    for (const path of ["/api/csp-reports", "/api/sign-up"]) {
      const response = await fetch(`http://127.0.0.1:${port}${path}`, { method: "POST", headers: { "content-type": "application/csp-report" }, body: big });
      assert.equal(response.status, 413, path);
    }
    assert.equal(echo.requests.length, before, "neither reached the API");
    const lines = await waitForLog(web.logs.stdout, "body too large");
    assert.deepEqual(lines.map((line) => line.api_route), ["csp-reports", undefined]);
  });
});
