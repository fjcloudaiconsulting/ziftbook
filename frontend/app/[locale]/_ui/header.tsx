"use client";

import { useLocale, useTranslations } from "next-intl";
import { type MouseEvent, useEffect, useId, useRef, useState, useSyncExternalStore } from "react";

import { Link, usePathname, useRouter } from "@/i18n/navigation";
import { routing } from "@/i18n/routing";
import { movesOnPick, pickedHere, recordPick, subscribePick, takeUnsavedNotice, usesSavedPublicLanguage } from "@/lib/locale";

import { useOwnLanguage } from "@/lib/use-own-language";

import styles from "./ui.module.css";

type Locale = (typeof routing.locales)[number];

// Each language names itself, as on the landing page. Untranslated by design: these are endonyms,
// not messages, so they never route through the catalogs.
export const NAMES: Record<Locale, string> = { en: "English", nl: "Nederlands", pt: "Português" }; // i18n-allow: Language autonyms stay in their own language for every viewer.

// One small inline flag per language, next to NAMES: adding a language later means adding a
// catalog, a name here, a flag here, and a routing entry, nothing else. Never emoji flags: they
// render as bare letter pairs on Windows.
const FLAGS: Record<Locale, React.ReactNode> = {
  en: (
    <>
      <rect width="20" height="14" fill="#00247d" />
      <path d="M0 0L20 14M20 0L0 14" stroke="#fff" strokeWidth="2.8" />
      <path d="M0 0L20 14M20 0L0 14" stroke="#cf142b" strokeWidth="1.2" />
      <path d="M10 0V14M0 7H20" stroke="#fff" strokeWidth="4.6" />
      <path d="M10 0V14M0 7H20" stroke="#cf142b" strokeWidth="2.6" />
    </>
  ),
  nl: (
    <>
      <rect width="20" height="14" fill="#fff" />
      <rect width="20" height="4.67" fill="#ae1c28" />
      <rect y="9.33" width="20" height="4.67" fill="#21468b" />
    </>
  ),
  pt: (
    <>
      <rect width="20" height="14" fill="#ff0000" />
      <rect width="8" height="14" fill="#046a38" />
      <circle cx="8" cy="7" r="2.6" fill="#ffcc00" stroke="#046a38" strokeWidth="0.4" />
    </>
  ),
};

function Flag({ locale }: { locale: Locale }) {
  const clipId = useId();
  return (
    <svg aria-hidden="true" viewBox="0 0 20 14" width="20" height="14" className={styles.flag}>
      <clipPath id={clipId}>
        <rect width="20" height="14" rx="2" />
      </clipPath>
      <g clipPath={`url(#${clipId})`}>{FLAGS[locale]}</g>
    </svg>
  );
}

/** ZIF-102: the signed-in person the language button is for, and how to save a pick to their
 * account (true once it holds it). */
export type OwnLanguage = {
  user: string;
  save(locale: Locale): Promise<boolean>;
  /** The console: its shell moves the page once the saved language changes (movesOnPick). */
  shellMoves?: boolean;
};

/** The language list, shared by the signed-out header's popover and the console's. With `own`
 * (a signed-in person), a pick is saved to their account before the page changes language. */
export function LanguageLinks({ own }: { own?: OwnLanguage }) {
  const locale = useLocale();
  const pathname = usePathname();
  const router = useRouter();
  const [busy, setBusy] = useState(false);

  async function pick(event: MouseEvent, id: Locale) {
    if (!own) return; // signed out: the link only changes this view, as before
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    const saved = await own.save(id);
    setBusy(false);
    // Not saved: it still applies here, for now (resolveLocale's `picked`), and the menu says so.
    recordPick(own.user, id, saved, { onScreen: id === locale });
    if (movesOnPick({ current: locale, picked: id, saved, shellMoves: own.shellMoves ?? false })) {
      router.replace(`${pathname}${window.location.search}`, { locale: id });
    }
  }

  return (
    <ul aria-busy={busy || undefined}>
      {routing.locales.map((id) => (
        <li key={id}>
          {/* The fragment of an emailed link was already taken out of the address bar. */}
          <Link
            href={pathname}
            locale={id}
            hrefLang={id}
            lang={id}
            aria-current={id === locale ? "page" : undefined}
            onClick={own ? (event) => void pick(event, id) : undefined}
          >
            <span className={styles.languageRow}>
              <Flag locale={id} />
              {NAMES[id]}
            </span>
          </Link>
        </li>
      ))}
    </ul>
  );
}

/**
 * The language button and its popover: one component for the signed-out header and the console
 * top bar, so there is only ever one switcher to keep in sync. Closed, it shows only the current
 * language's flag; its accessible name (e.g. "Language: English") still names the language, for
 * anyone not reading the flag. With `own` (ZIF-102), the menu is the person's own language: a
 * pick is saved to their account, and the menu says so.
 */
export function LanguageSwitcher({ own }: { own?: OwnLanguage }) {
  const t = useTranslations("Header");
  const locale = useLocale() as Locale;
  const id = useId();
  const menu = useRef<HTMLElement>(null);
  const user = own?.user;
  // Re-read on every pick, so a failed save of the language on screen says so at once.
  const picked = useSyncExternalStore(subscribePick, () => (user === undefined ? null : pickedHere(user)), () => null);
  const unsaved = picked !== null && picked === locale;

  // The page a pick that could not be saved led to: open the menu once, where its note says so.
  useEffect(() => {
    if (user !== undefined && takeUnsavedNotice(user, locale)) menu.current?.showPopover?.();
  }, [user, locale]);

  return (
    <>
      <button className={styles.languageButton} type="button" popoverTarget={id} aria-label={`${t("language")}: ${t("languageName")}`}>
        <Flag locale={locale} />
      </button>
      <nav ref={menu} id={id} className={styles.languageMenu} popover="auto" aria-label={own ? t("yourLanguage") : t("language")}>
        {own && <p className={styles.languageHead}>{t("yourLanguage")}</p>}
        <LanguageLinks own={own} />
        {own && (
          <p className={styles.languageFoot} role="status">
            {unsaved ? t("languageNotSaved") : t("languageSaved")}
          </p>
        )}
      </nav>
    </>
  );
}

function SavedLanguageSwitcher() {
  return <LanguageSwitcher own={useOwnLanguage()} />;
}

export function OwnLanguageSwitcher() {
  return usesSavedPublicLanguage(usePathname()) ? <SavedLanguageSwitcher /> : <LanguageSwitcher />;
}

/** `end`: what sits after the language button (the account pages' account button, ZIF-146). */
export function Header({ end }: { end?: React.ReactNode }) {
  return (
    <header className={styles.top}>
      <Link className={styles.wordmark} href="/">
        ziftbook
      </Link>
      {end ? (
        <span className={styles.headerActions}>
          <OwnLanguageSwitcher />
          {end}
        </span>
      ) : (
        <OwnLanguageSwitcher />
      )}
    </header>
  );
}
