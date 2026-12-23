// Logic behind the account screens: the resend countdown, taking a link's token out of the address bar, and
// the country list.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, test } from "node:test";

import { byName, clock, likelyCountry, RESEND_AFTER_MS, secondsLeft, signInOutcome, signUpRequest, siteKeyFrom, takeToken, trimmedName } from "../lib/account.ts";

const countryNames = (locale) => JSON.parse(readFileSync(new URL(`../messages/${locale}.json`, import.meta.url))).CompleteSignUp.countries;

describe("resend countdown", () => {
  const sentAt = 1_000_000;

  test("stays locked for the whole 60 seconds", () => {
    assert.equal(RESEND_AFTER_MS, 60_000);
    assert.equal(secondsLeft(sentAt, sentAt), 60);
    assert.equal(secondsLeft(sentAt, sentAt + 59_001), 1);
    assert.equal(secondsLeft(sentAt, sentAt + 59_999), 1);
  });

  test("unlocks at 60 seconds and stays unlocked", () => {
    assert.equal(secondsLeft(sentAt, sentAt + 60_000), 0);
    assert.equal(secondsLeft(sentAt, sentAt + 3_600_000), 0);
  });

  test("reads as minutes and seconds", () => {
    assert.deepEqual([60, 42, 9, 0].map(clock), ["1:00", "0:42", "0:09", "0:00"]);
  });
});

function fakeWindow(url) {
  const later = [];
  const place = {
    location: new URL(url),
    history: {
      replaceState(_data, _unused, next) {
        place.location = new URL(next, place.location);
      },
    },
    setTimeout: (callback) => later.push(callback),
  };
  return { place, runLater: () => later.splice(0).forEach((callback) => callback()) };
}

describe("taking the token from the link", () => {
  test("hands the token over and then removes the fragment, keeping the path and query", () => {
    const { place, runLater } = fakeWindow("https://app.example/en/reset-password?x=1#tok-EN_123");

    assert.equal(takeToken(place), "tok-EN_123");
    runLater();

    assert.equal(place.location.href, "https://app.example/en/reset-password?x=1");
  });

  test("leaves the address bar alone until the page's router is ready", () => {
    // Next wraps history.replaceState after hydration; a call made while hydrating must wait for it.
    const { place } = fakeWindow("https://app.example/en/reset-password#tok-1");

    takeToken(place);

    assert.equal(place.location.hash, "#tok-1");
  });

  test("no fragment means no token, and nothing is kept for a reload", () => {
    const first = fakeWindow("https://app.example/en/sign-up/complete#tok-2");
    takeToken(first.place);
    first.runLater();

    assert.equal(takeToken(first.place), null);
    assert.equal(takeToken(fakeWindow("https://app.example/en/sign-up/complete").place), null);
  });
});

describe("choosing a country", () => {
  test("guesses only where the language points at one country", () => {
    assert.deepEqual(["nl", "pt", "en"].map(likelyCountry), ["NL", "", ""]);
  });

  test("lists the countries by their name in the reader's language", () => {
    for (const [locale, expected] of [
      ["en", ["BR", "NL", "PT", "GB", "US"]],
      ["nl", ["BR", "NL", "PT", "GB", "US"]],
      ["pt", ["BR", "US", "NL", "PT", "GB"]],
    ]) {
      const names = countryNames(locale);
      assert.deepEqual(byName(locale, (c) => names[c]), expected);
    }
  });
});

describe("a person's name", () => {
  test("is trimmed before it is sent", () => {
    assert.equal(trimmedName("  Carol Mendes "), "Carol Mendes");
  });

  test("blank or whitespace-only is nothing to send", () => {
    assert.equal(trimmedName(""), null);
    assert.equal(trimmedName("   \t"), null);
  });
});

describe("building the sign-up request", () => {
  test("rejects a blank business name", () => {
    assert.deepEqual(signUpRequest("Carol", "", "NL"), { errors: { name: "nameRequired" } });
  });

  test("rejects a whitespace-only business name", () => {
    assert.deepEqual(signUpRequest("Carol", "   ", "NL"), { errors: { name: "nameRequired" } });
  });

  test("rejects no country", () => {
    assert.deepEqual(signUpRequest("Carol", "Acme", ""), { errors: { country: "countryRequired" } });
  });

  test("refuses a whitespace-only person name before any request is built", () => {
    assert.deepEqual(signUpRequest("   ", "Acme", "NL"), { errors: { personName: "personNameRequired" } });
    assert.deepEqual(signUpRequest("", "Acme", "NL"), { errors: { personName: "personNameRequired" } });
  });

  test("reports every missing field at once", () => {
    assert.deepEqual(signUpRequest(" ", "  ", ""), {
      errors: { personName: "personNameRequired", name: "nameRequired", country: "countryRequired" },
    });
  });

  test("builds the request body from valid input, the person's name trimmed", () => {
    assert.deepEqual(signUpRequest(" Carol Mendes ", "Acme", "NL"), {
      body: { name: "Carol Mendes", business_name: "Acme", country: "NL" },
    });
  });
});

describe("sign-in outcome", () => {
  test("a challenge with a site key shows the widget", () => {
    assert.equal(signInOutcome(429, "challenge_required", true), "challenge");
  });

  test("a challenge with no site key says try later, never a dead end", () => {
    assert.equal(signInOutcome(429, "challenge_required", false), "try_later");
  });

  test("a plain rate limit is still try later", () => {
    assert.equal(signInOutcome(429, "rate_limited", true), "try_later");
  });

  // ZIF-73 fence F5. Kills: a suspended business worded as "no business" (a 403 lumped together), and the reverse.
  test("a suspended business is told apart from one the account left", () => {
    assert.equal(signInOutcome(403, "business_suspended", false), "suspended");
    assert.equal(signInOutcome(403, "no_tenant", false), "error");
  });

  // ZIF-78 fence. Kills: a member left out of the plan's places worded as "no business" or as a suspension.
  test("a paused place is told apart from a suspension and a lost membership", () => {
    assert.equal(signInOutcome(403, "place_paused", false), "paused");
  });

  // ZIF-251 fence. Kills: a platform admin with no business worded as a removed member, and the reverse; a link that
  // leads anywhere but the admin sign-in; a locale without the message or its link.
  test("a platform admin with no business is told to use the admin sign-in", () => {
    assert.equal(signInOutcome(403, "use_admin_sign_in", false), "use_admin");
    assert.notEqual(signInOutcome(403, "no_tenant", false), "use_admin");

    const form = readFileSync(new URL("../app/[locale]/sign-in/sign-in-form.tsx", import.meta.url), "utf8");
    const branch = /\} else if \(meaning === "use_admin"\) \{([\s\S]*?)\n {4}\}/.exec(form);
    assert.ok(branch, "a use_admin branch");
    assert.match(branch[1], /t\.rich\("useAdmin", \{ admin: \(chunks\) => <Link href="\/admin\/sign-in">\{chunks\}<\/Link> \}\)/);
    assert.ok(branch.index < form.indexOf("outcome.status === 403"), "before any other 403");
    for (const locale of ["en", "nl", "pt"]) {
      const { useAdmin } = JSON.parse(readFileSync(new URL(`../messages/${locale}.json`, import.meta.url))).SignIn;
      assert.match(useAdmin, /<admin>.+<\/admin>/, locale);
      assert.doesNotMatch(useAdmin, /—/, locale);
    }
  });

  test("the other answers keep their meaning", () => {
    assert.equal(signInOutcome(200, undefined, true), "ok");
    assert.equal(signInOutcome(401, undefined, true), "invalid");
    assert.equal(signInOutcome(503, undefined, true), "error");
  });
});

describe("Turnstile site key", () => {
  test("an empty variable is no site key, as compose passes an unset one", () => {
    assert.equal(siteKeyFrom(""), null);
    assert.equal(siteKeyFrom(undefined), null);
    assert.equal(siteKeyFrom("0x4AAAAAAA"), "0x4AAAAAAA");
  });

  test("an empty variable says try later to a challenge, never a widget that is not there", () => {
    assert.equal(signInOutcome(429, "challenge_required", Boolean(siteKeyFrom(""))), "try_later");
    assert.equal(signInOutcome(429, "challenge_required", Boolean(siteKeyFrom("0x4AAAAAAA"))), "challenge");
  });
});
