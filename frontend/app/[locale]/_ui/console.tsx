"use client";

import { useSearchParams } from "next/navigation";
import { useLocale, useTranslations } from "next-intl";
import { createContext, type Dispatch, type FormEvent, type ReactNode, type SetStateAction, useContext, useEffect, Suspense, useId, useRef, useState } from "react";
import { createPortal } from "react-dom";

import {
  accountGiveName,
  accountSetLocale,
  billingReadEntitlements,
  bookingApprovalsList,
  type BusinessSettingsOutput,
  type EntitlementsOut,
  type SessionOut,
  sessionRead,
  sessionSignOut,
  sessionSignOutEverywhere,
  settingsRead,
} from "@/api-client";
import { Link, usePathname, useRouter } from "@/i18n/navigation";
import { trimmedName } from "@/lib/account";
import { bannerFor, featureNotice } from "@/lib/billing";
import { allowed, canAnswerRequests, dateLocale, guardedWrite, navFor, needsName, type Role, sectionOf, type Section, stickyHeight, writeOutcome } from "@/lib/console";
import { forgetPick, type Locale, pickedHere, resolveLocale } from "@/lib/locale";
import { badgeText } from "@/lib/today";
import { type AppVersion, versionLabel } from "@/lib/version";

import { LanguageSwitcher, type OwnLanguage } from "./header";
import { Banner, FieldError, Heading, JSON_WRITE, NoScript, type Outcome, problem, send, Submit } from "./parts";
import styles from "./console.module.css";
import uiStyles from "./ui.module.css";

export { JSON_WRITE } from "./parts";

// The shell's sticky bars, measured for the scroll padding that keeps keyboard focus clear of them.
const topbarHeight = stickyHeight("--topbar-height"); // i18n-allow: CSS custom property name.
const bottombarHeight = stickyHeight("--bottombar-height"); // i18n-allow: CSS custom property name.

type ConsoleContextValue = {
  session: SessionOut;
  settings: BusinessSettingsOutput;
  /** Every write goes through this. `request` is a thunk: a generated SDK call fires its request the
   * instant it's invoked, so an already-started promise here would race the session re-read this
   * runs first for a write (`guardedWrite`). It rereads the session first, so a sign-in as someone
   * else in another tab never lets this tab's write land in the wrong business. */
  call<T>(request: () => Promise<{ data?: T; error?: unknown; response?: Response }>, options?: { write?: boolean }): Promise<Outcome<T>>;
  updateSession(patch: Partial<SessionOut>): void;
  /** Patches the console's own settings state from a PUT's response (ZIF-145: publish/unpublish),
   * so a dependent screen (Today's step 5) updates live, with no reload. */
  updateSettings(patch: Partial<BusinessSettingsOutput>): void;
  /** Requests waiting for an answer, for the Today badge in the nav. `null` until the Shell's own
   * read lands, and for good if that read failed: no badge, never a failed console. Today sets it
   * after it loads and after each answer, so the badge follows what the page shows. */
  pendingCount: number | null;
  setPendingCount: Dispatch<SetStateAction<number | null>>;
  /** The business's plan and what it allows: undefined while loading, null if the read failed.
   * A failed read leaves the console usable, with gated controls unavailable. */
  entitlements: EntitlementsOut | null | undefined;
  /** Reads the plan again (after Checkout, or when a screen knows it changed). A failed read keeps what is shown. */
  reloadEntitlements(): Promise<void>;
  /** Where a page's own bottom action bar (the week editor's savebar) renders on phone, so it
   * stacks directly on the tab bar as one element with no gap between them - never a sticky offset
   * computed to line up with a separately-stickied tab bar, which a page nested many levels deep
   * has no reliable room to reach (`FooterSlot`/`FooterPortal`, below). `null` until mounted. */
  footerSlot: HTMLDivElement | null;
};

const ConsoleContext = createContext<ConsoleContextValue | null>(null);

export function useConsole(): ConsoleContextValue {
  const value = useContext(ConsoleContext);
  if (!value) throw new Error("useConsole must be used inside Shell"); // i18n-allow: Developer context invariant, never rendered as UI text.
  return value;
}

/** Portals a page's phone-only footer action bar (the week editor's savebar) into the Shell's own
 * bottom bar, right above the tab bar: one sticky container, one set of edges, so no gap can open
 * between the two. Renders nothing until the slot has mounted, and nothing at all on desktop
 * (the slot isn't rendered there - see `.footerSlot` in console.module.css). */
export function FooterPortal({ children }: { children: ReactNode }) {
  const { footerSlot } = useConsole();
  return footerSlot ? createPortal(children, footerSlot) : null;
}

const ICONS: Record<Section, ReactNode> = {
  today: (
    <svg aria-hidden="true" viewBox="0 0 24 24" width="20" height="20">
      <rect x="3.5" y="5" width="17" height="15" rx="2.5" fill="none" stroke="currentColor" strokeWidth="1.7" />
      <path d="M3.5 9.5h17M8 3.5v3M16 3.5v3" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" />
      <circle cx="8.5" cy="14" r="1.2" fill="currentColor" />
    </svg>
  ),
  calendar: (
    <svg aria-hidden="true" viewBox="0 0 24 24" width="20" height="20">
      <circle cx="12" cy="12" r="8.25" fill="none" stroke="currentColor" strokeWidth="1.7" />
      <path d="M12 7.5v5l3 2" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" />
    </svg>
  ),
  services: (
    <svg aria-hidden="true" viewBox="0 0 24 24" width="20" height="20">
      <path d="M4.5 7h15M4.5 12h15M4.5 17h9" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" />
    </svg>
  ),
  team: (
    <svg aria-hidden="true" viewBox="0 0 24 24" width="20" height="20">
      <circle cx="9.5" cy="9" r="3.2" fill="none" stroke="currentColor" strokeWidth="1.7" />
      <path
        d="M3.5 19c.9-2.9 3.2-4.4 6-4.4S14.6 16.1 15.5 19"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.7"
        strokeLinecap="round"
      />
      <path d="M16.5 6.4a3.2 3.2 0 0 1 0 5.2M18 14.9c1.3.7 2.2 2 2.6 4.1" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" />
    </svg>
  ),
  "my-hours": (
    <svg aria-hidden="true" viewBox="0 0 24 24" width="20" height="20">
      <rect x="3.5" y="5" width="17" height="15" rx="2.5" fill="none" stroke="currentColor" strokeWidth="1.7" />
      <path d="M3.5 9.5h17" fill="none" stroke="currentColor" strokeWidth="1.7" />
      <path d="M8 13.5h8M8 16.5h5" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" />
    </svg>
  ),
  clients: (
    <svg aria-hidden="true" viewBox="0 0 24 24" width="20" height="20">
      <circle cx="12" cy="9" r="3.4" fill="none" stroke="currentColor" strokeWidth="1.7" />
      <path d="M5 19.3c1.3-3.2 3.9-4.9 7-4.9s5.7 1.7 7 4.9" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" />
    </svg>
  ),
  "opening-hours": (
    <svg aria-hidden="true" viewBox="0 0 24 24" width="20" height="20">
      <path
        d="M4 9.5h16v9.4a1.4 1.4 0 0 1-1.4 1.4H5.4A1.4 1.4 0 0 1 4 18.9V9.5Z"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.7"
        strokeLinejoin="round"
      />
      <path d="M3 9.5 5.2 4.5h13.6L21 9.5" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinejoin="round" />
      <path d="M9.5 20.3v-5.4h5v5.4" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinejoin="round" />
    </svg>
  ),
  settings: (
    <svg aria-hidden="true" viewBox="0 0 24 24" width="20" height="20">
      <circle cx="12" cy="12" r="3" fill="none" stroke="currentColor" strokeWidth="1.7" />
      <path
        d="M12 3.5v2.2M12 18.3v2.2M20.5 12h-2.2M5.7 12H3.5M18 6l-1.6 1.6M7.6 16.4 6 18M18 18l-1.6-1.6M7.6 7.6 6 6"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.7"
        strokeLinecap="round"
      />
    </svg>
  ),
};

const HREF: Record<Section, string> = {
  today: "/",
  calendar: "/calendar",
  services: "/services",
  team: "/team",
  "my-hours": "/my-hours",
  clients: "/clients",
  "opening-hours": "/opening-hours",
  settings: "/settings",
};

function NavLink({
  section,
  current,
  className,
  onClick,
  variant = "item",
  badge,
}: {
  section: Section;
  current: Section | null;
  className: string;
  onClick?(): void;
  /** "tab" ellipsizes its label (the phone tab bar, where space is tight); "item" (sidebar, More
   * sheet) renders it plainly, at the same size as every other row. */
  variant?: "item" | "tab";
  /** Requests waiting (Today only): a number in the corner, with its words for a screen reader. */
  badge?: number | null;
}) {
  const t = useTranslations("Console.nav");
  const labelKey = section === "my-hours" ? "myHours" : section === "opening-hours" ? "openingHours" : section;
  const label = t(labelKey);
  return (
    <Link href={HREF[section]} className={className} aria-current={current === section ? "page" : undefined} onClick={onClick}>
      {ICONS[section]}
      {variant === "tab" ? <span className={styles.tabLabel}>{label}</span> : label}
      {badge ? (
        <>
          <span className={variant === "tab" ? styles.tabBadge : styles.navBadge} aria-hidden="true">
            {badgeText(badge)}
          </span>
          <span className={uiStyles.srOnly}>{t("waiting", { count: badge })}</span>
        </>
      ) : null}
    </Link>
  );
}

function AccountPopover({ session, onSignOut }: { session: SessionOut; onSignOut(everywhere: boolean): void }) {
  const t = useTranslations("Console.account");
  const person = useTranslations("Console.person");

  return (
    <div id="account" className={styles.accountPopover} popover="auto" aria-label={t("menu")}>
      <p className={styles.accountName}>{session.display_name || person("nameNotSet")}</p>
      <p className={styles.accountMeta}>
        {session.email} · {t(session.role === "owner" ? "owner" : "worker")}
      </p>
      <div className={styles.popoverDivider} role="presentation" />
      <div className={uiStyles.stack}>
        <button className={`${uiStyles.button} ${uiStyles.secondary}`} type="button" onClick={() => onSignOut(false)}>
          {t("signOut")}
        </button>
        <p className={uiStyles.hint}>{t("everywhereHint")}</p>
        <button className={uiStyles.textButton} type="button" onClick={() => onSignOut(true)}>
          {t("signOutEverywhere")}
        </button>
      </div>
    </div>
  );
}

/** The banner a write shows when `call()`'s session check finds the cookie already signed out
 * (U3). Sign-out is the one write that does not use it: a 401 there just means already signed out. */
export function SignedOutBanner() {
  const t = useTranslations("Console.errors");
  return (
    <Banner tone="error">
      {t.rich("signedOut", {
        link: (chunks) => (
          <a href="/sign-in" target="_blank" rel="noopener">
            {chunks}
          </a>
        ),
      })}
    </Banner>
  );
}

/** The trial, downgrade-grace or grant notice above every page (ZIF-79); one at a time, grace first. */
export function PlanBanner({ entitlements, owner, timeZone, locale }: { entitlements: EntitlementsOut; owner: boolean; timeZone: string; locale: string }) {
  const t = useTranslations("Console.planBanner");
  const { kind, days } = bannerFor(entitlements, new Date());
  if (!kind) return null;
  const button = `${uiStyles.button} ${uiStyles.primary} ${uiStyles.small}`;
  return (
    <div className={styles.bannerSlot}>
      <Banner tone="note">
        {kind === "grace" ? t(owner ? "grace" : "graceWorker", { days }) : null}
        {kind === "trial" ? t("trial", { days }) : null}
        {kind === "granted"
          ? t("granted", { date: new Intl.DateTimeFormat(dateLocale(locale), { dateStyle: "long", timeZone }).format(new Date(entitlements.grant_ends_at!)) })
          : null}
        {owner && kind !== "granted" && (
          <>
            {" "}
            <Link href="/settings?tab=plan" className={kind === "grace" ? button : uiStyles.inlineLink}>
              {t("choose")}
            </Link>
          </>
        )}
        {owner && kind === "grace" && (
          <>
            {" "}
            <Link className={uiStyles.inlineLink} href="/team">{t("keep")}</Link>
          </>
        )}
      </Banner>
    </div>
  );
}

/** A feature's availability beside its controls, including while the plan read is unresolved. */
export function FeatureNote({ feature }: { feature: string }) {
  const { entitlements, session } = useConsole();
  const t = useTranslations("Console.planLimit");
  const notice = featureNotice(entitlements, feature);
  if (!notice) return null;
  if (notice === "unavailable") return <Banner tone="note">{t("unavailable")}</Banner>;
  return <PlanLimitNote feature={feature} owner={session.role === "owner"} />;
}

/** A 402 belongs to the tab on which it happened. Inline feature notes stay with their controls. */
function PlanLimitAlert({ feature, owner }: { feature: string; owner: boolean }) {
  const query = useSearchParams().toString();
  const [cameUpOn] = useState(query);
  return query === cameUpOn ? <PlanLimitNote feature={feature} owner={owner} /> : null;
}

function PlanLimitNote({ feature, owner }: { feature: string; owner: boolean }) {
  const t = useTranslations("Console.planLimit");
  const features = useTranslations("Console.features");
  // Unknown feature keys still have a readable explanation.
  const key = feature as "other";
  const name = features.has(key) ? features(key) : features("other");
  return (
    <Banner tone="note">
      {t(owner ? "owner" : "worker", { feature: name })}
      {owner && (
        <>
          {" "}
          <Link className={uiStyles.inlineLink} href="/settings?tab=plan">{t("link")}</Link>
        </>
      )}
    </Banner>
  );
}

function VersionLine({ version }: { version: AppVersion | null }) {
  return version && <p className={styles.versionLine}>{`${versionLabel(version)} · ${version.revision}`}</p>;
}

function MoreSheet({ more, current, open, onClose, version }: { more: Section[]; current: Section | null; open: boolean; onClose(): void; version: AppVersion | null }) {
  const nav = useTranslations("Console.nav");
  const ref = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    if (open && !dialog.open) dialog.showModal();
    if (!open && dialog.open) dialog.close();
  }, [open]);

  return (
    <dialog
      ref={ref}
      className={styles.sheet}
      aria-label={nav("moreSections")}
      onClose={onClose}
      // The padding sits on the inner wrapper, so a click whose target is the <dialog> itself can
      // only land on the backdrop, never the content.
      onClick={(event) => {
        if (event.target === ref.current) ref.current?.close();
      }}
    >
      <div className={styles.sheetInner}>
        <div className={styles.sheetGrab} aria-hidden="true" />
        {more.map((section) => (
          <NavLink key={section} section={section} current={current} className={styles.navItem} onClick={() => ref.current?.close()} />
        ))}
        <button className={styles.navItem} type="button" onClick={() => ref.current?.close()}>
          <svg aria-hidden="true" viewBox="0 0 24 24" width="20" height="20">
            <path d="M6 6l12 12M18 6L6 18" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" />
          </svg>
          <span>{nav("close")}</span>
        </button>
        <VersionLine version={version} />
      </div>
    </dialog>
  );
}

/** The first thing anyone without a name sees (ZIF-131): until they give one the API refuses everything else,
 * so this replaces the whole console. It runs outside ConsoleContext, which needs the settings the API won't
 * yet give: the one write here is a plain `send`, not `call()`. */
function NameStep({
  onNamed,
  onSignOut,
  signOutFailure,
}: {
  onNamed(session: SessionOut): Promise<void>;
  onSignOut(everywhere: boolean): void;
  signOutFailure: ReturnType<typeof problem> | null;
}) {
  const t = useTranslations("Console.nameStep");
  const accountT = useTranslations("Console.account");
  const form = useTranslations("Form");
  const router = useRouter();
  const id = useId();
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const [failure, setFailure] = useState<ReturnType<typeof problem> | null>(null);

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    const given = trimmedName(name);
    if (!given) {
      setError(t("required"));
      return;
    }
    setError(undefined);
    setFailure(null);
    setBusy(true);
    let outcome = await send(accountGiveName({ body: { name: given } }));
    // 409: named in another tab meanwhile. The session has the name already: carry on with it.
    if (outcome.status === 409) outcome = await send(sessionRead());
    if (outcome.status === 200 && outcome.data) await onNamed(outcome.data);
    else if (outcome.status === 401) router.replace("/sign-in");
    else setFailure(problem(outcome));
    setBusy(false);
  }

  return (
    // .shell: the same focus rules as the console (no ring on a heading focused by script).
    <div className={styles.shell}>
      <header className={styles.topbar}>
        <span className={uiStyles.wordmark}>ziftbook</span>
        <button className={styles.plainLink} type="button" onClick={() => onSignOut(false)}>
          {accountT("signOut")}
        </button>
      </header>
      <main id="content" className={uiStyles.screen}>
        <div className={uiStyles.col}>
          {signOutFailure && <Banner tone="error">{form(signOutFailure)}</Banner>}
          <Heading focus>{t("title")}</Heading>
          <p className={uiStyles.lede}>{t("lede")}</p>
          {failure && <Banner tone={failure === "busy" ? "note" : "error"}>{form(failure)}</Banner>}
          <form className={uiStyles.form} method="post" onSubmit={onSubmit}>
            <div className={uiStyles.field}>
              <label className={uiStyles.label} htmlFor={id}>
                {t("label")}
              </label>
              <div className={uiStyles.input}>
                <input
                  id={id}
                  name="name"
                  autoComplete="name"
                  required
                  maxLength={60}
                  value={name}
                  onChange={(event) => setName(event.target.value)}
                  aria-invalid={error ? true : undefined}
                  aria-describedby={error ? `${id}-error` : undefined}
                />
              </div>
              {error && <FieldError id={`${id}-error`}>{error}</FieldError>}
            </div>
            <Submit busy={busy} busyLabel={t("save")}>
              {t("save")}
            </Submit>
          </form>
        </div>
      </main>
    </div>
  );
}

export function Shell({ children }: { children: ReactNode }) {
  const form = useTranslations("Form");
  const navT = useTranslations("Console.nav");
  const accountT = useTranslations("Console.account");
  const router = useRouter();
  const pathname = usePathname();
  const locale = useLocale();
  const [session, setSession] = useState<SessionOut | null>(null);
  const [settings, setSettings] = useState<BusinessSettingsOutput | null>(null);
  const [failure, setFailure] = useState<ReturnType<typeof problem> | null>(null);
  const [signOutFailure, setSignOutFailure] = useState<ReturnType<typeof problem> | null>(null);
  const [moreOpen, setMoreOpen] = useState(false);
  const [footerSlot, setFooterSlot] = useState<HTMLDivElement | null>(null);
  const [pendingCount, setPendingCount] = useState<number | null>(null);
  const [version, setVersion] = useState<AppVersion | null>(null);
  const [entitlements, setEntitlements] = useState<EntitlementsOut | null | undefined>(undefined);
  // The feature a 402 plan_limit named on this page, for the upgrade message; a new page starts clean.
  const [planLimit, setPlanLimit] = useState<{ feature: string; n: number } | null>(null);
  const [planLimitPath, setPlanLimitPath] = useState(pathname);
  if (pathname !== planLimitPath) {
    setPlanLimitPath(pathname);
    setPlanLimit(null);
  }

  // Dev-only version line: 404 unless the deployment turns it on; any failure just leaves it out.
  useEffect(() => {
    fetch("/version.json")
      .then((res) => (res.ok ? res.json() : null))
      .then(setVersion)
      .catch(() => {});
  }, []);

  useEffect(() => {
    let cancelled = false;
    Promise.all([send(sessionRead()), send(settingsRead())]).then(([sessionOutcome, settingsOutcome]) => {
      if (cancelled) return;
      if (sessionOutcome.status === 401 || settingsOutcome.status === 401) {
        router.replace("/sign-in");
        return;
      }
      if (sessionOutcome.status === 200 && sessionOutcome.data && needsName(sessionOutcome.data.name)) {
        // The API refuses the settings (403 name_required) until the name is given: no failure banner.
        setSession(sessionOutcome.data);
      } else if (sessionOutcome.status === 200 && sessionOutcome.data && settingsOutcome.status === 200 && settingsOutcome.data) {
        setSession(sessionOutcome.data);
        setSettings(settingsOutcome.data);
      } else {
        setFailure(problem(sessionOutcome.status !== 200 ? sessionOutcome : settingsOutcome));
      }
      // The badge's count is read after the gate resolves and never holds it: only a 200 counts (a
      // nameless session's 403, or any failure, just means no badge).
      // ponytail: limit=100, so a badge can't count past 100 (it shows "99+" anyway).
      if (sessionOutcome.status === 200 && settingsOutcome.status === 200) {
        send(bookingApprovalsList({ query: { limit: 100 } })).then((pending) => {
          const rows = pending.status === 200 ? pending.data : undefined;
          if (!cancelled && rows) setPendingCount((current) => current ?? rows.length);
        });
        send(billingReadEntitlements()).then((plan) => {
          if (!cancelled) setEntitlements(plan.status === 200 && plan.data ? plan.data : null);
        });
      }
    });
    return () => {
      cancelled = true;
    };
    // Client navigation keeps this layout mounted, so this reads the session once.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (session && !allowed(session.role as Role, pathname)) router.replace("/");
  }, [session, pathname, router]);

  // ZIF-102: the console opens in the person's own language, else their browser's, else the
  // business's (CONTRIBUTING.md, "Which language a person sees"). Nothing renders until it does.
  // The session is only ever set in the browser, so navigator is there to read.
  const language = session
    ? resolveLocale({
        own: session.locale,
        signedIn: true,
        surface: "console",
        browser: navigator.languages,
        business: settings?.language,
        url: locale as Locale,
        picked: pickedHere(session.user_id),
      })
    : locale;
  useEffect(() => {
    if (language !== locale) router.replace(`${pathname}${window.location.search}`, { locale: language });
  }, [language, locale, pathname, router]);

  async function reloadEntitlements() {
    const outcome = await send(billingReadEntitlements());
    if (outcome.status === 200 && outcome.data) setEntitlements(outcome.data);
    else setEntitlements((current) => current ?? null);
  }

  /** Every answer passes here, so a 402 plan_limit gets its upgrade message wherever it comes from. */
  async function call<T>(
    request: () => Promise<{ data?: T; error?: unknown; response?: Response }>,
    options?: { write?: boolean },
  ): Promise<Outcome<T>> {
    const outcome = await run(request, options);
    if (outcome.status === 402 && outcome.code === "plan_limit") setPlanLimit((current) => ({ feature: outcome.feature ?? "other", n: (current?.n ?? 0) + 1 }));
    return outcome;
  }

  async function run<T>(
    request: () => Promise<{ data?: T; error?: unknown; response?: Response }>,
    options?: { write?: boolean },
  ): Promise<Outcome<T>> {
    if (!options?.write) {
      const outcome = await send(request());
      if (outcome.status === 401) router.replace("/sign-in");
      return outcome;
    }
    const result = await guardedWrite<T>(
      () => send(sessionRead()),
      session!,
      () => send(request()),
    );
    // Nothing was sent: the reload throws this tab's state away, so a bare status back to the
    // caller is fine, but every other mapping (including "the identity check itself failed, don't
    // report that as a success") lives in writeOutcome, not here.
    if (result.kind === "mismatch") window.location.reload();
    return writeOutcome(result);
  }

  function updateSession(patch: Partial<SessionOut>) {
    setSession((current) => (current ? { ...current, ...patch } : current));
  }

  function updateSettings(patch: Partial<BusinessSettingsOutput>) {
    setSettings((current) => (current ? { ...current, ...patch } : current));
  }

  /** The name is saved: read the settings the API now allows, then show the page that was asked for. */
  async function onNamed(named: SessionOut) {
    const outcome = await send(settingsRead());
    if (outcome.status === 401) {
      router.replace("/sign-in");
      return;
    }
    setSession(named);
    if (outcome.status === 200 && outcome.data) {
      setSettings(outcome.data);
      void reloadEntitlements();
    } else setFailure(problem(outcome));
  }

  async function onSignOut(everywhere: boolean) {
    const outcome = await send(everywhere ? sessionSignOutEverywhere(JSON_WRITE) : sessionSignOut(JSON_WRITE));
    // 401: the session had already ended, which is where signing out leads anyway.
    if (outcome.status === 204 || outcome.status === 401) {
      forgetPick(); // whoever signs in next gets their own language
      router.replace("/sign-in");
    } else setSignOutFailure(problem(outcome));
  }

  /** ZIF-102: the language button saves the person's own language (PUT /api/session/locale). */
  const ownLanguage: OwnLanguage | undefined = session
    ? {
        user: session.user_id,
        shellMoves: true, // the redirect below moves the page once the saved language changes
        async save(locale) {
          const outcome = await call(() => accountSetLocale({ body: { locale } }), { write: true });
          if (outcome.status !== 200 || !outcome.data) return false;
          updateSession({ locale: outcome.data.locale });
          return true;
        },
      }
    : undefined;

  // On its way to the person's own language: nothing in this one.
  if (language !== locale) return null;

  // Before the early return below and before any failure: a nameless person has no settings to wait for.
  if (session && needsName(session.name)) {
    return <NameStep onNamed={onNamed} onSignOut={onSignOut} signOutFailure={signOutFailure} />;
  }

  if (!session || !settings) {
    return failure ? (
      <>
        <header className={styles.topbar}>
          <span className={uiStyles.wordmark}>ziftbook</span>
        </header>
        <main id="content" className={styles.content}>
          <Banner tone="error">{form(failure)}</Banner>
        </main>
      </>
    ) : (
      <NoScript>{form("needsJavaScript")}</NoScript>
    );
  }

  if (!allowed(session.role as Role, pathname)) return null;

  const nav = navFor(session.role as Role);
  const current = sectionOf(pathname);
  // The badge counts requests for this person to answer: none for a worker who can't (ZIF-143).
  const badge = canAnswerRequests(session.role as Role, settings.workers_answer_requests, entitlements) ? pendingCount : null;

  return (
    <ConsoleContext.Provider value={{ session, settings, call, updateSession, updateSettings, pendingCount, setPendingCount, entitlements, reloadEntitlements, footerSlot }}>
      <div className={styles.shell}>
        <header ref={topbarHeight} className={styles.topbar}>
          <span className={styles.brand}>
            <Link className={uiStyles.wordmark} href="/">
              ziftbook
            </Link>
            <span className={styles.bizName}>{session.business_name}</span>
          </span>
          <div className={styles.topbarActions}>
            <LanguageSwitcher own={ownLanguage} />
            <button className={styles.iconButton} type="button" popoverTarget="account" aria-label={accountT("menu")}>
              <svg aria-hidden="true" viewBox="0 0 24 24" width="18" height="18">
                <circle cx="12" cy="9" r="3.5" fill="none" stroke="currentColor" strokeWidth="1.8" />
                <path d="M5 19.5c1.2-3.3 3.8-5 7-5s5.8 1.7 7 5" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" />
              </svg>
            </button>
            <AccountPopover session={session} onSignOut={onSignOut} />
          </div>
        </header>

        {signOutFailure && (
          <div className={styles.bannerSlot}>
            <Banner tone="error">{form(signOutFailure)}</Banner>
          </div>
        )}

        {entitlements && <PlanBanner entitlements={entitlements} owner={session.role === "owner"} timeZone={settings.timezone} locale={locale} />}

        <div className={styles.shellBody}>
          <nav className={styles.sidebar} aria-label={navT("sections")}>
            {nav.sidebar.map((section) => (
              <NavLink key={section} section={section} current={current} className={styles.navItem} badge={section === "today" ? badge : null} />
            ))}
            <VersionLine version={version} />
          </nav>

          <main id="content" className={styles.content}>
            <div className={styles.col}>
              {planLimit && (
                <Suspense key={planLimit.n} fallback={null}>
                  <PlanLimitAlert feature={planLimit.feature} owner={session.role === "owner"} />
                </Suspense>
              )}
              {children}
            </div>
          </main>
        </div>

        {/* One sticky container for a page's own phone footer bar (FooterPortal) stacked directly
            on the tab bar: adjacent children of the same box, so there is no gap either could show
            scrolled content through. Desktop has no tab bar and renders nothing here (a page's
            footer bar sticks on its own there, inside .content - see week-editor.tsx). */}
        <div ref={bottombarHeight} className={styles.bottomBar}>
          <div ref={setFooterSlot} className={styles.footerSlot} />
          <nav className={styles.tabbar} aria-label={navT("sections")}>
            {nav.tabs.map((section) =>
              section === "more" ? (
                <button
                  key="more"
                  type="button"
                  className={styles.tab}
                  aria-haspopup="dialog"
                  aria-expanded={moreOpen}
                  onClick={() => setMoreOpen(true)}
                >
                  <svg aria-hidden="true" viewBox="0 0 24 24" width="20" height="20">
                    <circle cx="5.5" cy="12" r="1.6" fill="currentColor" />
                    <circle cx="12" cy="12" r="1.6" fill="currentColor" />
                    <circle cx="18.5" cy="12" r="1.6" fill="currentColor" />
                  </svg>
                  <span className={styles.tabLabel}>{navT("more")}</span>
                </button>
              ) : (
                <NavLink key={section} section={section} current={current} className={styles.tab} variant="tab" badge={section === "today" ? badge : null} />
              ),
            )}
          </nav>
        </div>

        <MoreSheet more={nav.more} current={current} open={moreOpen} onClose={() => setMoreOpen(false)} version={version} />
      </div>
    </ConsoleContext.Provider>
  );
}
