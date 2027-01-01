// ZIF-73: the admin's businesses list and detail. node --test can't render the screens (no DOM or React renderer),
// so this checks the plain logic and, loosely, what the screens read.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, test } from "node:test";

import { labelFor, needsSignIn, pageCount, settingText, shortDate, writeStep } from "../lib/admin.ts";
import { dateLocale } from "../lib/console.ts";

// Every setting key the API sends (backend/app/business_settings.py BusinessSettings) and every audit
// action the admin event list can carry (backend/app/auth.py Action), as of ZIF-322.
const SETTING_KEYS = [
  "timezone", "auto_confirm", "language", "workers_edit_own_hours", "workers_answer_requests", "buffer_pct",
  "slot_step_minutes", "min_notice_minutes", "booking_horizon_days", "max_pending_per_email", "pending_ttl_hours",
  "cancellation_policy_text", "free_cancellation_hours", "reschedule_cutoff_hours", "max_reschedules", "published",
  "payment_check", "contact_email",
];
const ACTIONS = [
  "setting_changed", "sign_in_succeeded", "sign_in_failed", "signed_out", "signed_out_everywhere",
  "password_reset_completed", "business_created", "service_created", "service_changed", "service_workers_changed",
  "member_role_changed", "member_removed", "member_display_name_changed", "member_keeps_access_changed",
  "user_name_set", "working_hours_changed", "opening_hours_changed", "time_off_created", "time_off_changed",
  "time_off_deleted", "member_invited", "invite_revoked", "invite_accepted", "client_created", "client_changed",
  "consent_recorded", "booking_confirmed", "booking_declined", "booking_cancelled_by_merchant",
  "booking_completed", "booking_no_show_recorded", "booking_created", "booking_rescheduled",
  "payment_account_created", "account_created", "account_signed_in", "account_signed_out",
  "account_details_changed", "contact_email_requested", "contact_email_request_cancelled",
];

const read = (path) => readFileSync(new URL(`../app/[locale]/admin/${path}`, import.meta.url), "utf8");
const list = read("businesses/businesses.tsx");
const detail = read("businesses/[id]/business.tsx");
const suspension = read("businesses/[id]/suspension.tsx");
// The second-factor re-check moved to a hook shared with the billing writes (ZIF-78); its phases are tested in admin-write.test.mjs.
const recheck = read("recheck.tsx");
const phases = readFileSync(new URL("../lib/admin-write.ts", import.meta.url), "utf8");
const signInForm = readFileSync(new URL("../app/[locale]/sign-in/sign-in-form.tsx", import.meta.url), "utf8");

describe("signed out or short of the second factor", () => {
  // ZIF-73 fence. Kills: a half session (403) or an ended one (401) left on an empty businesses screen instead of
  // sent back through sign-in, which resumes at the right step.
  test("401 and 403 go back through sign-in, nothing else does", () => {
    assert.equal(needsSignIn(401), true);
    assert.equal(needsSignIn(403), true);
    for (const status of [0, 200, 404, 422, 500, 503]) assert.equal(needsSignIn(status), false);
    for (const screen of [list, detail]) assert.match(screen, /needsSignIn\((shown\.)?outcome\.status\)\) router\.replace\("\/admin\/sign-in"\)/);
  });
});

describe("answers in flight", () => {
  // ZIF-73 fence. Kills: the detail fetched again when the router or a translator changes (each GET writes a
  // business_read), and a stale answer (an earlier search or id) overwriting the newer one.
  test("the detail fetches on its id alone; both screens drop a stale answer", () => {
    assert.match(detail, /\}, \[id, reloads\]\);/); // no router or translator: a refetch follows only the admin's own change
    for (const screen of [list, detail]) assert.match(screen, /if \(current\) set/);
  });

  // ZIF-73 fence. Kills: a failed page fetch leaving the previous page's rows under the new page number.
  test("the list keeps rows and page number in one answer", () => {
    assert.match(list, /setShown\(\{ query, outcome \}\)/);
    assert.match(list, /const page = shown\?\.query\.page/);
    assert.doesNotMatch(list, /[^.]query\.page/); // only shown?.query.page names the page shown
  });
});

describe("pages", () => {
  // ZIF-73 fence. Kills: a pager that offers an empty last page, or none for an empty search.
  test("whole pages, at least one", () => {
    assert.equal(pageCount(0, 25), 1);
    assert.equal(pageCount(25, 25), 1);
    assert.equal(pageCount(26, 25), 2);
  });
});

describe("settings and dates", () => {
  test("switches read yes or no, nothing reads as a dash", () => {
    assert.equal(settingText(true, "Yes", "No"), "Yes");
    assert.equal(settingText(false, "Yes", "No"), "No");
    assert.equal(settingText("", "Yes", "No"), "—");
    assert.equal(settingText(null, "Yes", "No"), "—");
    assert.equal(settingText(0, "Yes", "No"), "0");
    assert.equal(settingText("Europe/Lisbon", "Yes", "No"), "Europe/Lisbon");
  });

  test("a date the API doesn't have is a dash; en reads day first", () => {
    const day = new Intl.DateTimeFormat(dateLocale("en"), { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
    assert.equal(shortDate(null, day), "—");
    assert.equal(shortDate("2026-11-08T12:00:00Z", day), "8 Nov 2026");
  });
});

describe("no client data", () => {
  // ZIF-73 fence. Kills: a client's field read on the admin screens before the audited reveal (a later PR) exists.
  test("the screens read no client, booking, email, phone or address field", () => {
    for (const screen of [list, detail]) assert.doesNotMatch(screen, /client_|\.email|phone|\.ip\b|user_agent|booking/i);
  });
});

const NEW_KEYS = [
  "statusLabel", "active", "suspendedSince", "suspended", "reasonLabel", "suspendAction", "reactivateAction", "suspendTitle",
  "reactivateTitle", "suspendBody", "suspendHint", "reactivateHint", "reasonRequired", "reasonInvalid", "recheckTitle",
  "recheckLede", "suspendedDone", "reactivatedDone", "changedNote", "upcomingTitle", "upcomingSome", "upcomingNone",
  "upcomingZone", "keepRunning", "keepSuspended",
];

describe("copy", () => {
  // ZIF-73 fence. Kills: a key the screens use missing in a language (check-catalogs compares the catalogs with each
  // other, not with the code).
  const keys = [...new Set([...`${list}\n${detail}\n${suspension}\n${recheck}`.matchAll(/\bt\("([A-Za-z.]+)"/g)].map((match) => match[1]))];
  for (const locale of ["en", "nl", "pt"]) {
    test(`every key the screens use is in ${locale}`, () => {
      const { Admin, SignIn } = JSON.parse(readFileSync(new URL(`../messages/${locale}.json`, import.meta.url), "utf8"));
      for (const key of keys) assert.ok(key.split(".").reduce((node, part) => node?.[part], Admin), `${locale}: Admin.${key}`);
      for (const key of NEW_KEYS) assert.ok(Admin[key], `${locale}: Admin.${key}`);
      assert.ok(SignIn.suspended, `${locale}: SignIn.suspended`);
      assert.ok(!/—/.test(JSON.stringify([NEW_KEYS.map((key) => Admin[key]), SignIn.suspended])), `${locale}: no em dash`);
      for (const group of ["stripe.none", "stripe.onboarding", "stripe.ready", "role.owner", "role.worker"]) {
        assert.ok(group.split(".").reduce((node, part) => node?.[part], Admin), `${locale}: Admin.${group}`);
      }
    });
  }
});

describe("settings and audit events with friendly labels", () => {
  const catalog = (locale) => JSON.parse(readFileSync(new URL(`../messages/${locale}.json`, import.meta.url), "utf8")).Admin;

  // ZIF-322 fence F1. Kills: a lookup returning the raw key itself (no fallback left), a prototype lookup
  // without an own check (constructor -> a function rendered as a label), and a blank label shown as "".
  test("a known key shows the catalog label, an unknown key falls back to undefined", () => {
    const labels = catalog("en").settingLabels;
    assert.equal(labelFor(labels, "buffer_pct"), "Break after each appointment");
    assert.equal(labelFor(labels, "a_key_added_next_month"), undefined);
    assert.equal(labelFor({}, "constructor"), undefined);
    assert.equal(labelFor({ blank: "" }, "blank"), undefined);
    assert.equal(labelFor(catalog("en").actionLabels, "client_created"), "Client added");
    assert.equal(labelFor(catalog("en").actionLabels, "a_new_action"), undefined);
  });

  // ZIF-322 fence F2. Kills: the screens keeping the raw key as the only title (labels never shown), a
  // missing ?? fallback (unknown key renders nothing), or mono kept on a known label.
  test("the detail shows the label when known and the raw name in monospace when not", () => {
    assert.match(detail, /const settingLabels = useMessages\(\)\.Admin\.settingLabels;/);
    assert.match(detail, /const actionLabels = useMessages\(\)\.Admin\.actionLabels;/);
    assert.match(detail, /const label = labelFor\(settingLabels, key\);/);
    assert.match(detail, /<dt className=\{label \? undefined : admin\.mono\}>\{label \?\? key\}<\/dt>/);
    assert.match(detail, /const label = labelFor\(actionLabels, event\.action\);/);
    assert.match(detail, /<span className=\{label \? styles\.rowTitle : `\$\{styles\.rowTitle\} \$\{admin\.mono\}`\}>\{label \?\? event\.action\}<\/span>/);
  });

  // ZIF-322 fence F3. Kills: a setting key or audit action missing a label in one locale (check-catalogs
  // compares the locales with each other, never with the code), and an em dash in the copy.
  for (const locale of ["en", "nl", "pt"]) {
    test(`every setting key and audit action has a non-empty label in ${locale}`, () => {
      const { settingLabels, actionLabels } = catalog(locale);
      for (const key of SETTING_KEYS) {
        const label = labelFor(settingLabels, key);
        assert.ok(label && !/—/.test(label), `${locale}: settingLabels.${key}`);
      }
      for (const action of ACTIONS) {
        const label = labelFor(actionLabels, action);
        assert.ok(label && !/—/.test(label), `${locale}: actionLabels.${action}`);
      }
    });
  }
});

describe("a write's answer (writeStep)", () => {
  // ZIF-73 fence F1. Kills: writeStep delegating to needsSignIn (a stale factor sent to /admin/sign-in, which replaces
  // straight back to /admin: a redirect loop, and the typed reason lost).
  test("a stale or missing second factor is a re-check, not a sign-in", () => {
    assert.equal(writeStep(403, "second_factor_stale"), "recheck");
    assert.equal(writeStep(403, "second_factor_required"), "recheck");
  });

  // ZIF-73 fence F2. Kills: every 401/403 read as a re-check (a code prompt on a dead session, a loop on an unrelated 403).
  test("a dead session or any other 403 goes back through sign-in", () => {
    assert.equal(writeStep(401), "signIn");
    assert.equal(writeStep(403, "forbidden"), "signIn");
    assert.equal(writeStep(403), "signIn");
  });

  // ZIF-73 fence F3. Kills: a 204 (no body) read as a failure, and a 409 shown as a generic error.
  test("204 is done and a 409 means someone changed it first", () => {
    assert.equal(writeStep(204), "done");
    assert.equal(writeStep(409, "already_suspended"), "changed");
    assert.equal(writeStep(409, "not_suspended"), "changed");
  });

  test("404, 422 and the rest", () => {
    assert.equal(writeStep(404), "notFound");
    assert.equal(writeStep(422), "invalid");
    assert.equal(writeStep(503), "other");
    assert.equal(writeStep(0), "other");
  });
});

describe("what the suspension screens read", () => {
  // ZIF-73 fences F6, F3b. Kills: the re-check bypassed (needsSignIn on a write), a write's 204 read as data.
  test("the panel sends through writeStep and the code form, never needsSignIn, never a body", () => {
    assert.match(suspension, /useSecondFactorRecheck\(/);
    assert.match(phases, /writeStep\(event\.status, event\.code\)/);
    assert.match(recheck, /adminPassSecondFactor\(/);
    assert.doesNotMatch(`${suspension}${recheck}${phases}`, /needsSignIn\(/);
    assert.doesNotMatch(`${suspension}${recheck}`, /\.data\b/);
  });

  // ZIF-73 fences F6, F6b. Kills: no refetch after a change, browser-zone times, "[object Object]" for a service,
  // a second formatter without the business's zone.
  test("the detail shows times in the business's zone and a service by its name", () => {
    assert.match(detail, /\}, \[id, reloads\]\);/);
    assert.match(detail, /serviceName\(/);
    // the only formatRange call is on the formatter that has the business's zone
    assert.equal(detail.split("formatRange(").length - 1, 1);
    assert.match(detail, /const range =\s+business && new Intl\.DateTimeFormat\([^\n]*timeZone: business\.settings\.timezone/);
    assert.match(detail, /range\.formatRange\(/);
    assert.equal(detail.split("timeZone: business.settings.timezone").length - 1, 1);
  });

  // ZIF-73 fence F6. Kills: no pill on a suspended row.
  test("a suspended row carries the warning pill", () => {
    assert.match(list, /suspended_at/);
    assert.match(list, /pillWarn/);
  });

  // ZIF-73 fence F6. Kills: the suspended branch after the 403 noBusiness one (never reached).
  test("sign-in reads a suspended business before any other 403", () => {
    const suspended = signInForm.indexOf('meaning === "suspended"');
    assert.ok(suspended > -1);
    assert.ok(suspended < signInForm.indexOf("outcome.status === 403"));
  });
});

describe("suspension and refresh", () => {
  // ZIF-73 fence. Kills: a used code left in state, the resend dropped, or the resend wrapped in the guarded no-op.
  test("a passed code is cleared, the form returns to the reason and the write is sent again", () => {
    assert.match(phases, /event\.status === 200\) return \{ state: \{ \.\.\.state, phase: "reason" \}, then: "resend" \}/);
    assert.match(recheck, /then === "resend"\) \{\s*setCode\(""\)[^\n]*\n\s*await sendWrite\(\);/);
  });

  // ZIF-73 fence. Kills: the detail never read back after a change (the refetch counter not bumped), and the action
  // offered while that read is in flight.
  test("a change bumps the refetch and hides the action meanwhile", () => {
    assert.match(detail, /setReloads\(\(\w+\) => \w+ \+ 1\)/);
    // and never on a kept stale detail after a failed read-back (its 409 would blame someone else)
    assert.match(detail, /\{!refreshing && outcome\?\.data && \(\s*<Suspension/);
  });

  // ZIF-73 fence. Kills: the suspended pill shown on every row.
  test("the pill shows only for a suspended business", () => {
    assert.match(list, /business\.suspended_at && <span className=\{`\$\{styles\.pill\} \$\{styles\.pillWarn\}`\}>\{t\("suspended"\)\}/);
  });

  // ZIF-73 fence. Kills: the lock notice kept in `message`, which the next submit or the resend clears.
  test("the lock notice renders from the blocked state", () => {
    assert.match(recheck, /blocked === "locked" && <Banner tone="error">\{t\("locked"\)\}/);
    assert.match(recheck, /blocked === "unavailable" && <Banner tone="note">\{t\("appUnavailable"\)\}/);
    assert.doesNotMatch(`${suspension}${recheck}`, /set(Message|Notice)\([^\n]*t\("(locked|appUnavailable)"\)/);
  });

  // ZIF-73 fence. Kills: a failed read-back after a change blanking the business the admin was looking at.
  test("a failed refetch keeps the last good detail", () => {
    assert.match(detail, /if \(current && outcome\.data\) setLastGood\(/);
    assert.match(detail, /const business = outcome\?\.data \?\? \(lastGood\?\.id === id \? lastGood\.data : undefined\)/);
    // Kills: the failure banner hidden behind the kept detail.
    assert.match(detail, /!outcome \|\| outcome\.data \|\|/);
  });

  // ZIF-73 fence. Kills: a code surviving Cancel, the kind switched mid-check, and the lock path going through the
  // busy-gated switch (a no-op inside the chain, so the kind would stay "app").
  test("cancel, the switch and the lock path leave no stale code or kind", () => {
    assert.match(suspension, /function cancel\(\) \{[^}]*recheck\.reset\(\);/);
    assert.match(recheck, /reset\(\) \{[\s\S]*?setCode\(""\);\s*setCodeError\(undefined\);/);
    assert.match(recheck, /function switchTo[^{]*\{\s*if \(busy\) return;/);
    assert.match(phases, /blocked: answer, kind: "recovery"/);
  });
});
