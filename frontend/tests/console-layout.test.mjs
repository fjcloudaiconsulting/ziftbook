// ZIF-305: the console shell's banner slot and the two classes that collided.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, test } from "node:test";

import { createTranslator } from "next-intl";
import { createContext } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import * as jsx from "react/jsx-runtime";
import ts from "typescript";

import * as billing from "../lib/billing.ts";
import { dateLocale, stickyHeight } from "../lib/console.ts";

const read = (path) => readFileSync(new URL(`../app/[locale]/${path}`, import.meta.url), "utf8");
const src = read("_ui/console.tsx");
const css = read("_ui/console.module.css");
const catalog = (locale) => JSON.parse(readFileSync(new URL(`../messages/${locale}.json`, import.meta.url), "utf8"));
const uiStyles = { inlineLink: "inlineLink", button: "button", primary: "primary", small: "small", srOnly: "srOnly" };

function compile(path) {
  const source = read(path);
  const { outputText } = ts.transpileModule(source, {
    fileName: path,
    compilerOptions: { module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX, esModuleInterop: true },
  });
  return new Function("require", "exports", outputText);
}

const loadConsole = compile("_ui/console.tsx");

function renderPlanBanner(entitlements, owner, locale) {
  const messages = catalog(locale);
  const modules = {
    "react/jsx-runtime": jsx,
    react: { createContext, useContext: () => ({}) },
    "next-intl": { useTranslations: (namespace) => createTranslator({ locale, messages, namespace }) },
    "@/i18n/navigation": { Link: (props) => jsx.jsx("a", props) },
    "@/lib/billing": billing,
    "@/lib/console": { dateLocale, stickyHeight },
    "./parts": { Banner: ({ children }) => jsx.jsx("div", { role: "status", children: jsx.jsx("span", { children }) }) },
    "./ui.module.css": uiStyles,
  };
  const exports = {};
  loadConsole((name) => modules[name] ?? {}, exports);
  return renderToStaticMarkup(jsx.jsx(exports.PlanBanner, { entitlements, owner, timeZone: "Europe/Amsterdam", locale }));
}

const entitlementDates = (dates) => ({ source: "free", trial_ends_at: null, grant_ends_at: null, grace_ends_at: null, ...dates });
const future = "2027-03-01T00:00:00Z";

describe("ZIF-305 the plan banner's links wear the console's link style", () => {
  test("fence: the grace banner's keep-access link is an inline link, never a browser-default blue link", () => {
    // Kills: <Link href="/team"> with no class (default blue), or the keep-access link wearing the button style.
    for (const locale of ["en", "nl", "pt"]) {
      const t = createTranslator({ locale, messages: catalog(locale), namespace: "Console.planBanner" });
      const rendered = renderPlanBanner(entitlementDates({ grace_ends_at: future }), true, locale);
      assert.match(
        rendered,
        new RegExp(`<a class="inlineLink" href="/team">${t("keep")}</a>`),
        `${locale}: keep-access link carries inlineLink`,
      );
      assert.match(rendered, new RegExp(`<a href="/settings\\?tab=plan" class="button primary small">${t("choose")}</a>`));
    }
  });

  test("fence: the trial banner's choose-a-plan link is an inline link, not the default blue link", () => {
    // Kills: className={kind === "grace" ? button : undefined}, which leaves the trial link unstyled.
    for (const locale of ["en", "nl", "pt"]) {
      const t = createTranslator({ locale, messages: catalog(locale), namespace: "Console.planBanner" });
      const rendered = renderPlanBanner(entitlementDates({ source: "trial", trial_ends_at: future }), true, locale);
      assert.match(rendered, new RegExp(`<a href="/settings\\?tab=plan" class="inlineLink">${t("choose")}</a>`));
    }
  });

  test("guard: every link the banner renders has a class, and a worker or a granted plan gets none", () => {
    for (const locale of ["en", "nl", "pt"]) {
      for (const [entitlements, owner] of [
        [entitlementDates({ grace_ends_at: future }), true],
        [entitlementDates({ grace_ends_at: future }), false],
        [entitlementDates({ source: "trial", trial_ends_at: future }), true],
        [entitlementDates({ source: "grant", grant_ends_at: future }), true],
      ]) {
        const rendered = renderPlanBanner(entitlements, owner, locale);
        for (const anchor of rendered.matchAll(/<a [^>]*>/g)) assert.match(anchor[0], / class="/, anchor[0]);
      }
      assert.doesNotMatch(renderPlanBanner(entitlementDates({ grace_ends_at: future }), false, locale), /<a /);
      assert.doesNotMatch(renderPlanBanner(entitlementDates({ source: "grant", grant_ends_at: future }), true, locale), /<a /);
    }
  });
});

describe("ZIF-305 no empty band under the plan banner", () => {
  test("fence: the banner's wrapper in the shell column does not flex-grow", () => {
    // Kills: wrapping the banner in .content (flex: 1) inside the column-flex .shell, where it grows to
    // share the viewport's spare height with .shellBody and leaves a blank band under the banner; and a
    // new wrapper class that also sets flex or flex-grow.
    const start = src.indexOf("function PlanBanner");
    assert.ok(start >= 0, "PlanBanner is in console.tsx");
    const wrap = src.slice(start, start + 1200).match(/return \(\s*<div className=\{styles\.(\w+)\}>\s*<Banner/)?.[1];
    assert.ok(wrap, "PlanBanner wraps its Banner in a console.module.css class");
    assert.notEqual(wrap, "content", "the banner must not reuse the flex-growing .content");
    const rules = [...css.matchAll(new RegExp(`^[ \\t]*\\.${wrap} \\{([^}]*)\\}`, "gm"))].map((m) => m[1]);
    assert.ok(rules.length >= 2, `.${wrap} has a top-level rule and a desktop rule`);
    for (const rule of rules) {
      assert.doesNotMatch(rule, /\bflex\b|\bflex-grow\b|\bflex-basis\b/);
      assert.match(rule, /padding:/);
    }
    assert.match(css, /^\.shell \{ min-height: 100dvh; display: flex; flex-direction: column; \}/m);
  });

  test("fence: the sign-out failure banner uses the same non-growing wrapper", () => {
    // Kills: leaving the second banner wrapper on .content, which grows the same way whenever it shows.
    const start = src.indexOf("function PlanBanner");
    const wrap = src.slice(start, start + 1200).match(/return \(\s*<div className=\{styles\.(\w+)\}>\s*<Banner/)?.[1];
    const shell = src.slice(src.indexOf("export function Shell"));
    const failure = shell.match(/\{signOutFailure && \(\s*<div className=\{styles\.(\w+)\}>/)?.[1];
    assert.ok(failure, "the sign-out failure banner has a wrapper");
    assert.equal(failure, wrap);
  });
});

describe("ZIF-305 the duplicate .body class is gone", () => {
  test("fence: .body is one paragraph rule, never a flex container", () => {
    // Kills: two .body rules, which CSS modules merge into one flex container and split each paragraph's
    // text and links into separate columns.
    const rules = [...css.matchAll(/^\.body\s*\{([^}]*)\}/gm)].map((m) => m[1]);
    assert.equal(rules.length, 1, "exactly one .body rule");
    assert.doesNotMatch(rules[0], /display:\s*flex/);
    assert.doesNotMatch(rules[0], /\bflex\b/);
    assert.match(rules[0], /font-size:/);
  });

  test("fence: the shell's sidebar-and-content row is .shellBody, used once for the layout", () => {
    // Kills: renaming a class in the CSS without renaming its use (the layout div keeps styles.body and
    // picks up the paragraph's margin/text-wrap, or loses its flex row entirely).
    const rule = css.match(/^\.shellBody \{([^}]*)\}/m)?.[1];
    assert.ok(rule, ".shellBody is defined");
    assert.match(rule, /display:\s*flex/);
    assert.match(rule, /flex:\s*1/);
    assert.equal(src.match(/styles\.shellBody\b/g)?.length, 1);
    assert.doesNotMatch(src, /<div className=\{styles\.body\}>/);
    assert.ok(!css.includes(".body { display: flex"), "no second flex .body rule");
  });
});
