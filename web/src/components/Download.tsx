import { ArrowDownToLine, CircleCheck, CircleX, Download as Icon, ExternalLink, FileDown, Info, LoaderCircle, Trash2 } from "lucide-react";
import { DropdownMenu } from "radix-ui";
import { useEffect, useId } from "react";
import { toast } from "sonner";
import { useText } from "@/i18n";
import { downloads, nameOf, useDownloads, type Trouble } from "@/lib/downloads";
import { useOnline } from "@/lib/offline";
import type { Track } from "@/lib/player";
import { askSignIn, keepHere, useKeepLimit, useMe, useUi } from "@/lib/session";
import { useSites } from "@/lib/sites";
import { here, inTelegram, openBrowser } from "@/lib/telegram";
import { cn } from "@/lib/utils";
import { OpenBot } from "./SignIn";
import { Button } from "./ui/button";
import { Dialog } from "./ui/dialog";

export const TROUBLES = { closed: "troubleClosed", space: "troubleSpace", network: "troubleNetwork" } as const satisfies Record<Trouble, string>;

const item = "flex min-h-11 cursor-pointer items-center gap-3 rounded-sm px-3 py-2 outline-none data-highlighted:bg-surface data-disabled:cursor-default data-disabled:text-ink-soft [&_svg]:size-5 [&_svg]:shrink-0";

/** How much of a download has come, as a ring. */
export function Ring({ done, size }: { done: number; size: number }) {
  const part = size ? Math.min(1, done / size) : 0.25;
  return (
    <svg viewBox="0 0 24 24" className={size ? "-rotate-90" : "animate-spin"} aria-hidden>
      <circle cx="12" cy="12" r="9" fill="none" strokeWidth="3" className="stroke-surface-strong" />
      <circle cx="12" cy="12" r="9" fill="none" strokeWidth="3" pathLength="1" strokeDasharray={`${part} 1`} className="stroke-brand" />
    </svg>
  );
}

/** The way out of Telegram, to the same episode in a browser. Grey where no address answers, and still to be tried. */
function OnSite() {
  const { t } = useText();
  const { shown, closed, checking } = useSites();
  const online = useOnline();
  const note = useId();
  return (
    <>
      {checking ? (
        <DropdownMenu.Item disabled className={item}>
          <LoaderCircle aria-hidden className="animate-spin" />
          <span>
            {t("openOnSite")}
            <span className="block text-sm text-ink-soft">{t("siteChecking")}</span>
          </span>
        </DropdownMenu.Item>
      ) : null}
      {shown.map((site) => (
        <DropdownMenu.Item
          key={closed ? site : "site"}
          className={cn(item, closed && "text-ink-soft")}
          aria-describedby={closed ? note : undefined}
          onSelect={() => openBrowser(new URL(here(), site).href)}
        >
          <ExternalLink />
          <span>
            {t("openOnSite")}
            <span className="block text-sm text-ink-soft">
              <bdi dir="ltr">{new URL(site).host}</bdi>
            </span>
          </span>
        </DropdownMenu.Item>
      ))}
      {closed ? (
        <DropdownMenu.Label id={note} className="flex gap-3 px-3 pt-1 pb-3 text-sm text-ink-soft">
          <Info aria-hidden className="size-5 shrink-0" />
          {t(online ? "noSiteAnswers" : "errorNetwork")}
        </DropdownMenu.Label>
      ) : null}
    </>
  );
}

/** Into the browser or as a file; kept already: out of it. */
export function DownloadButton({ track }: { track: Track }) {
  const { t, size: write } = useText();
  const name = nameOf(track);
  const kept = useDownloads((state) => state.kept[name]);
  const loading = useDownloads((state) => state.loading[name]);
  const mayKeep = useKeepLimit() !== 0;
  const trouble = loading?.trouble;
  useEffect(() => {
    if (trouble) toast.error(t(TROUBLES[trouble]), { id: "download" });
  }, [trouble, t]);
  const coming = loading && !trouble;
  const said = coming
    ? loading.size
      ? `${Math.floor((loading.done / loading.size) * 100)}%`
      : t("waiting")
    : kept
      ? write(kept.size)
      : "";
  return (
    <DropdownMenu.Root>
      <DropdownMenu.Trigger asChild>
        <Button look="outline" size="icon" aria-label={[t(kept ? "downloads" : "keepHere"), said].filter(Boolean).join(", ")}>
          {coming ? <Ring done={loading.done} size={loading.size} /> : kept ? <CircleCheck className="fill-brand" /> : <Icon />}
        </Button>
      </DropdownMenu.Trigger>
      <DropdownMenu.Portal>
        <DropdownMenu.Content sideOffset={6} collisionPadding={12} className="origin-(--radix-dropdown-menu-content-transform-origin) data-[state=closed]:animate-pop-out data-[state=open]:animate-pop-in z-50 max-w-72 rounded-md border border-line bg-paper p-1">
          {coming ? (
            <DropdownMenu.Item className={item} onSelect={() => downloads.cancel(name)}>
              <CircleX />
              <span>
                {t("cancel")} <span className="text-ink-soft">{said}</span>
              </span>
            </DropdownMenu.Item>
          ) : kept ? (
            <DropdownMenu.Item className={item} onSelect={() => void downloads.remove([name])}>
              <Trash2 />
              <span>
                {t("removeKept")} <span className="text-ink-soft">{said}</span>
              </span>
            </DropdownMenu.Item>
          ) : mayKeep || inTelegram ? (
            <DropdownMenu.Item className={item} disabled={!mayKeep} onSelect={() => void keepHere(track)}>
              <ArrowDownToLine />
              <span>
                {t("keepHere")}
                <span className="block text-sm text-ink-soft">{t(mayKeep ? "keepHereNote" : "keepOnSite")}</span>
              </span>
            </DropdownMenu.Item>
          ) : null}
          {inTelegram ? <OnSite /> : null}
          <DropdownMenu.Item asChild>
            {/* the file comes from the show's own host, straight to the listener */}
            <a href={track.audio} download target="_blank" rel="noopener noreferrer" className={item}>
              <FileDown /> {t("saveFile")}
            </a>
          </DropdownMenu.Item>
        </DropdownMenu.Content>
      </DropdownMenu.Portal>
    </DropdownMenu.Root>
  );
}

/** No place left under the limit of the plan (the admin's page "Tariffs": web_downloads). */
export function KeepLimitDialog() {
  const { t } = useText();
  const { data: me } = useMe();
  const limit = useKeepLimit();
  const close = () => useUi.setState({ keepLimitOpen: false });
  return (
    <Dialog
      open={useUi((state) => state.keepLimitOpen)}
      onOpenChange={close}
      title={t("limitTitle")}
      text={t("keepLimit", { count: limit ?? 0 })}
    >
      <div className="mt-6 flex flex-col gap-3">
        <OpenBot />
        {me?.signed_in ? null : (
          <Button
            look="outline"
            onClick={() => {
              close();
              askSignIn();
            }}
          >
            {t("signIn")}
          </Button>
        )}
      </div>
    </Dialog>
  );
}
