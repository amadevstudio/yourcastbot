import { CircleCheck, ExternalLink, Info, MonitorSmartphone, Share, SquareMenu, SquarePlus } from "lucide-react";
import type { ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { useText } from "@/i18n";
import { apple, install, installed, useInstall } from "@/lib/install";
import { useOnline } from "@/lib/offline";
import { useSites } from "@/lib/sites";
import { inTelegram, openBrowser } from "@/lib/telegram";

const Line = ({ icon, children }: { icon: ReactNode; children: ReactNode }) => (
  <li className="flex items-start gap-3 [&_svg]:mt-0.5 [&_svg]:size-5 [&_svg]:shrink-0">
    {icon}
    <span>{children}</span>
  </li>
);

/** A Mini App cannot install the site: it leads to this page in a browser, at an address that answers. */
function FromTelegram() {
  const { t } = useText();
  const { shown, closed, checking } = useSites();
  const online = useOnline();
  return (
    <>
      <p>{t("installFromBrowser")}</p>
      {checking ? (
        <Button disabled aria-busy>
          {t("siteChecking")}
        </Button>
      ) : null}
      {shown.map((site) => (
        <Button key={closed ? site : "site"} look={closed ? "outline" : "brand"} className="max-w-full" onClick={() => openBrowser(new URL("install", site).href)}>
          <ExternalLink />
          <bdi dir="ltr" className="truncate">
            {new URL(site).host}
          </bdi>
        </Button>
      ))}
      {closed ? (
        <p role="status" className="flex gap-3 text-sm text-ink-soft">
          <Info aria-hidden className="size-5 shrink-0" /> {t(online ? "noSiteAnswers" : "errorNetwork")}
        </p>
      ) : null}
    </>
  );
}

function Here() {
  const { t } = useText();
  const { question, done } = useInstall();
  if (installed || done)
    return (
      <p role="status" className="flex gap-3">
        <CircleCheck aria-hidden className="size-6 shrink-0 fill-brand" /> {t(installed ? "installedAlready" : "installDone")}
      </p>
    );
  if (question)
    return (
      <Button look="brand" onClick={() => void install()}>
        <MonitorSmartphone /> {t("install")}
      </Button>
    );
  return (
    <>
      <ol className="flex flex-col gap-4">
        {apple ? (
          <>
            <Line icon={<Share aria-hidden />}>{t("installShare")}</Line>
            <Line icon={<SquarePlus aria-hidden />}>{t("installAdd")}</Line>
          </>
        ) : (
          <Line icon={<SquareMenu aria-hidden />}>{t("installMenu")}</Line>
        )}
      </ol>
      <p className="text-sm text-ink-soft">{t(apple ? "installOwn" : "installElsewhere")}</p>
    </>
  );
}

export function Install() {
  const { t } = useText();
  return (
    <div className="max-w-2xl">
      <title>{`${t("installTitle")} – Yourcast`}</title>
      <h1 className="text-3xl font-bold text-balance">{t("installTitle")}</h1>
      <p className="mt-2 text-ink-soft">{t("installText")}</p>
      <div className="mt-6 flex flex-col items-start gap-4 rounded-lg bg-surface p-6">{inTelegram ? <FromTelegram /> : <Here />}</div>
    </div>
  );
}
