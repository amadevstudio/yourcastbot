import { Send } from "lucide-react";
import { Button } from "@/components/ui/button";
import { useText } from "@/i18n";
import { useSettings } from "@/lib/session";
import { openTelegram } from "@/lib/telegram";

const PARTS = [
  ["privacyKeepTitle", "privacyKeep"],
  ["privacyNotTitle", "privacyNot"],
  ["privacyOthersTitle", "privacyOthers"],
  ["privacyCookiesTitle", "privacyCookies"],
  ["privacyEndTitle", "privacyEnd"],
] as const;

/** What the server keeps, in plain words. A change of db/web.py or of what is sent elsewhere is a change here too. */
export function Privacy() {
  const { t } = useText();
  const { data: settings } = useSettings();
  return (
    <article className="max-w-2xl">
      <title>{`${t("privacy")} – Yourcast`}</title>
      <h1 className="text-3xl font-bold">{t("privacy")}</h1>
      {PARTS.map(([title, text]) => (
        <section key={title} className="mt-8">
          <h2 className="mb-2 text-xl font-semibold">{t(title)}</h2>
          <p className="leading-relaxed">{t(text)}</p>
        </section>
      ))}
      {settings ? (
        <Button className="mt-8" onClick={() => openTelegram(settings.contact)}>
          <Send /> {t("writeToUs")}
        </Button>
      ) : null}
    </article>
  );
}
