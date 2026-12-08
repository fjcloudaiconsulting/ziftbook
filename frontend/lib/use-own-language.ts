import { useLocale } from "next-intl";
import { useEffect, useState } from "react";

import { accountSetLocale, sessionRead } from "@/api-client";
import { send } from "@/app/[locale]/_ui/parts";
import { usePathname, useRouter } from "@/i18n/navigation";

import { type Locale, readSavedPublicLanguage, savePickedLanguage, usesSavedPublicLanguage } from "./locale";

/** Only the saved-language switcher mounts this hook, so a personal page does not load the viewer. */
export function useOwnLanguage() {
  const locale = useLocale() as Locale;
  const pathname = usePathname();
  const router = useRouter();
  const [viewer, setViewer] = useState<{ user_id: string; tenant_id: string } | null>(null);

  useEffect(() => {
    let cancelled = false;
    void readSavedPublicLanguage(pathname, locale, () => send(sessionRead())).then((result) => {
      if (cancelled || !result) return;
      setViewer(result.viewer);
      if (result.locale !== locale) router.replace(`${pathname}${window.location.search}`, { locale: result.locale });
    });
    return () => {
      cancelled = true;
    };
    // Read once per mount. Later language picks use the identity captured here.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  if (!viewer || !usesSavedPublicLanguage(pathname)) return undefined;
  return {
    user: viewer.user_id,
    async save(picked: Locale) {
      const result = await savePickedLanguage(viewer, () => send(sessionRead()), () => send(accountSetLocale({ body: { locale: picked } })));
      if (result === "mismatch") window.location.reload();
      if (result === "signedOut") setViewer(null);
      return result === "saved";
    },
  };
}
