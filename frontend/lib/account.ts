// Plain logic for the account screens, kept free of React so node --test can run it.

export const RESEND_AFTER_MS = 60_000;

/** Whole seconds until another link may be sent; 0 once it may. */
export function secondsLeft(sentAt: number, now: number): number {
  return Math.max(0, Math.ceil((sentAt + RESEND_AFTER_MS - now) / 1000));
}

export function clock(seconds: number): string {
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
}

type Place = {
  location: { hash: string; pathname: string; search: string };
  history: { replaceState(data: unknown, unused: string, url: string): void };
  setTimeout(callback: () => void): unknown;
};

/**
 * The token from an emailed link's fragment, or null. The fragment then leaves the address bar, so it can't
 * stay in history, a bookmark or a shared screenshot. It is kept nowhere else: a reload asks for a new link.
 */
export function takeToken(place: Place): string | null {
  const token = place.location.hash.slice(1);
  if (!token) return null;
  const clean = place.location.pathname + place.location.search;
  // Deferred: this runs while the page hydrates, before Next's router wraps history.replaceState. A direct call
  // would leave the router holding the #token address, and a refresh or Back would bring it back.
  place.setTimeout(() => place.history.replaceState(null, "", clean));
  return token;
}

/** The countries a business can be in; the server sets its currency, time zone and language from it.
 * Must match backend/app/countries.py: the API enum only catches extra codes here, not missing ones. */
export const COUNTRIES = ["NL", "PT", "BR", "GB", "US"] as const;
export type Country = (typeof COUNTRIES)[number];

/** Dutch is only spoken in one of them; Portuguese and English each fit two, so those don't guess. */
export function likelyCountry(locale: string): Country | "" {
  return locale === "nl" ? "NL" : "";
}

/** The countries in the reader's alphabetical order of their names. */
export function byName(locale: string, name: (country: Country) => string): Country[] {
  return [...COUNTRIES].sort((a, b) => name(a).localeCompare(name(b), locale));
}

/** A person's name as it goes to the server (which strips spaces too), or null when nothing is left: a blank
 * name never becomes a request, only a field error. */
export function trimmedName(text: string): string | null {
  return text.trim() || null;
}

type SignUpRequestErrors = { personName?: "personNameRequired"; name?: "nameRequired"; country?: "countryRequired" };

/**
 * Validates the sign-up form and builds the request body, or reports which fields are missing.
 * The server strips spaces too; a blank name would only come back as a vague "invalid request".
 * `personName` is the owner's own name, `name` the business's.
 */
export function signUpRequest(
  personName: string,
  name: string,
  country: Country | "",
): { errors: SignUpRequestErrors } | { body: { name: string; business_name: string; country: Country } } {
  const owner = trimmedName(personName);
  if (!owner || !name.trim() || !country) {
    const errors: SignUpRequestErrors = {};
    if (!owner) errors.personName = "personNameRequired";
    if (!name.trim()) errors.name = "nameRequired";
    if (!country) errors.country = "countryRequired";
    return { errors };
  }
  return { body: { name: owner, business_name: name, country } };
}

/**
 * ZIF_TURNSTILE_SITE_KEY as a page hands it to its form: empty (compose passes an unset variable as "") is no site
 * key, so no form asks for a challenge it has no widget for.
 */
export function siteKeyFrom(value: string | undefined): string | null {
  return value || null;
}

/**
 * What a sign-in answer means for the form. A challenge needs a site key to be solvable: without one (dev, CI,
 * a deployment that has no Turnstile) the form says to try later instead of showing a widget that cannot load.
 */
export function signInOutcome(
  status: number,
  code: string | undefined,
  hasSiteKey: boolean,
): "ok" | "invalid" | "challenge" | "try_later" | "suspended" | "paused" | "use_admin" | "error" {
  if (status === 200) return "ok";
  if (status === 401) return "invalid";
  if (status === 429) return code === "challenge_required" && hasSiteKey ? "challenge" : "try_later";
  if (status === 403 && code === "business_suspended") return "suspended";
  if (status === 403 && code === "place_paused") return "paused";
  if (status === 403 && code === "use_admin_sign_in") return "use_admin";
  return "error";
}
