// ZIF-102: where the language rules are wired in. The pure rules are fenced in locale.test.mjs; these
// guards fail when a page stops calling them, which no unit test of a helper can see.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, test } from "node:test";

import { readSavedPublicLanguage } from "../lib/locale.ts";

const read = (path) => readFileSync(new URL(path, import.meta.url), "utf8");

describe("the public header's language switcher", () => {
  test("personal headers use the URL locale without reading the session, including while checkout resumes", async () => {
    const header = read("../app/[locale]/_ui/header.tsx");
    assert.match(header, /usesSavedPublicLanguage\(usePathname\(\)\) \? <SavedLanguageSwitcher \/> : <LanguageSwitcher \/>/);
    assert.match(header, /export function Header[\s\S]*<OwnLanguageSwitcher \/>/);
    for (const page of ["../app/[locale]/[slug]/page.tsx", "../app/[locale]/[slug]/book/page.tsx"]) {
      const headers = read(page).match(/<header className=\{styles\.minimalHeader\}>[\s\S]*?<\/header>/g) ?? [];
      assert.ok(headers.length >= 2, page);
      for (const header of headers) assert.match(header, /<OwnLanguageSwitcher \/>/, page);
    }
    const readSession = async () => assert.fail("a personal header read the console session");
    for (const path of ["/salon-ana", "/salon-ana/book", "/booking", "/invite", "/account/sign-in"]) {
      assert.equal(await readSavedPublicLanguage(path, "en", readSession), null, path);
    }
  });

  test("a non-personal header still reads and applies the viewer's saved locale", async () => {
    const hook = read("../lib/use-own-language.ts");
    assert.match(hook, /readSavedPublicLanguage\(pathname, locale, \(\) => send\(sessionRead\(\)\)\)/);
    assert.match(hook, /if \(result\.locale !== locale\) router\.replace\(\`\$\{pathname\}\$\{window\.location\.search\}\`, \{ locale: result\.locale \}\)/);
    let reads = 0;
    const viewer = { user_id: "viewer", tenant_id: "tenant" };
    const result = await readSavedPublicLanguage("/terms", "en", async () => {
      reads += 1;
      return { status: 200, data: { ...viewer, locale: "nl" } };
    });
    assert.equal(reads, 1);
    assert.deepEqual(result, { viewer, locale: "nl" });
  });
});

describe("the moves to the person's own language are wired in", () => {
  test("fence: the console's shell resolves the person's language and moves the page to it", () => {
    // Wrong implementation killed: a console that never leaves the URL's language, so a Portuguese
    // speaker in a Dutch salon keeps a Dutch console (the ticket's visible outcome).
    const src = read("../app/[locale]/_ui/console.tsx");
    assert.match(src, /const language = session\s*\? resolveLocale\(\{[\s\S]*surface: "console"[\s\S]*\}\)\s*: locale;/);
    assert.match(src, /if \(language !== locale\) router\.replace\(`\$\{pathname\}\$\{window\.location\.search\}`, \{ locale: language \}\);/);
    assert.match(src, /if \(language !== locale\) return null;/);
  });
});

describe("the public hook's same-session safeguard", () => {
  test("fence: the hook's save goes through the same-session check, never a direct PUT", () => {
    // Wrong implementation killed: the hook calling accountSetLocale itself, which saves a pick to
    // whoever's cookie the browser holds after a sign-in as someone else in another tab.
    const src = read("../lib/use-own-language.ts");
    assert.match(src, /await savePickedLanguage\(viewer, \(\) => send\(sessionRead\(\)\), \(\) => send\(accountSetLocale\(/);
    assert.equal(src.match(/accountSetLocale\(/g)?.length, 1);
  });
});

describe("the console's own language, where it is wired", () => {
  test("fence: the console's language button leaves a saved pick to the shell, so the page moves once", () => {
    // Wrong implementation killed: shellMoves false (or missing), so the button and the shell both
    // navigate after a saved pick.
    const src = read("../app/[locale]/_ui/console.tsx");
    assert.match(src, /const ownLanguage: OwnLanguage \| undefined = session\s*\? \{\s*user: session\.user_id,\s*shellMoves: true,/);
  });

  test("fence: the console reads, and records, an unsaved pick for the signed-in person", () => {
    // Wrong implementation killed: the shell asking for another id's pick, so one person's unsaved
    // pick keeps (or never keeps) the console's language for another.
    const src = read("../app/[locale]/_ui/console.tsx");
    assert.match(src, /surface: "console",[\s\S]*?picked: pickedHere\(session\.user_id\),/);
    assert.match(src, /= session\s*\? \{\s*user: session\.user_id,/);
  });
});

describe("the language menu's note, where it is wired", () => {
  test("fence: a pick of the language on screen is recorded as such, and the menu follows the store", () => {
    // Wrong implementations killed: onScreen not passed (the note pops up on a later page instead),
    // and the menu reading the store once at render (it keeps saying "Saved" after a failed save).
    const src = read("../app/[locale]/_ui/header.tsx");
    assert.match(src, /recordPick\(own\.user, id, saved, \{ onScreen: id === locale \}\);/);
    assert.match(src, /const picked = useSyncExternalStore\(subscribePick, \(\) => \(user === undefined \? null : pickedHere\(user\)\), \(\) => null\);\s*const unsaved = picked !== null && picked === locale;/);
    assert.match(src, /\{unsaved \? t\("languageNotSaved"\) : t\("languageSaved"\)\}/);
  });
});
