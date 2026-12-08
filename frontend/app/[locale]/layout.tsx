import { hasLocale, NextIntlClientProvider } from "next-intl";
import { getTranslations } from "next-intl/server";
import localFont from "next/font/local";
import { headers } from "next/headers";
import { notFound } from "next/navigation";

import { routing } from "@/i18n/routing";

import { NonceProvider } from "./_ui/nonce";
import { ReturnPrune } from "./_ui/return-prune";

import "../tokens.css";

const display = localFont({
  src: "../fonts/young-serif-latin-400-normal.woff2",
  variable: "--font-display",
  display: "swap",
});

const body = localFont({
  src: [
    { path: "../fonts/schibsted-grotesk-latin-400-normal.woff2", weight: "400" },
    { path: "../fonts/schibsted-grotesk-latin-600-normal.woff2", weight: "600" },
  ],
  variable: "--font-body",
  display: "swap",
});

export function generateStaticParams() {
  return routing.locales.map((locale) => ({ locale }));
}

export async function generateMetadata() {
  const t = await getTranslations("Metadata");
  return { title: { default: t("title"), template: `%s · ${t("title")}` }, description: t("description") }; // i18n-allow: Page-title placeholder syntax around an already translated title.
}

export default async function LocaleLayout({ children, params }: LayoutProps<"/[locale]">) {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) notFound();
  // The proxy's per-request script nonce (ZB-12). Reading it renders every page per request, as a nonce
  // needs: a page built ahead of time would carry none, and the policy would refuse its scripts.
  const nonce = (await headers()).get("x-nonce") ?? undefined;

  return (
    <html lang={locale} className={`${display.variable} ${body.variable}`}>
      <body suppressHydrationWarning>
        <NextIntlClientProvider>
          <NonceProvider nonce={nonce}>{children}</NonceProvider>
          <ReturnPrune />
        </NextIntlClientProvider>
      </body>
    </html>
  );
}
