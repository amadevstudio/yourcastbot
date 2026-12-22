import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Check, Plus, Send, Share2 } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { useText } from "@/i18n";
import { api, type EpisodePage, type SendResult, type ShowCard, type ShowPage } from "@/lib/api";
import { askSignIn, useMe, useSettings } from "@/lib/session";
import { closeTelegram, inTelegram, share } from "@/lib/telegram";
import { useProblem } from "./parts";
import { ConnectChat, OpenBot, useNoTelegram } from "./SignIn";
import { Button } from "./ui/button";
import { Dialog } from "./ui/dialog";

export function FollowButton({ show, followed }: { show: ShowCard; followed: boolean }) {
  const { t } = useText();
  const { data: me } = useMe();
  const { data: settings } = useSettings();
  const queries = useQueryClient();
  const problem = useProblem();
  const [limit, setLimit] = useState(false);
  const change = useMutation({
    mutationFn: async () => {
      if (followed) await api.unfollow(show.show_key);
      return followed ? "removed" : (await api.follow(show.show_key)).result;
    },
    onSuccess: (result) => {
      if (result === "limit") return setLimit(true);
      if (result === "failed") return void toast.error(t("followFailed"));
      const now = result === "added";
      queries.setQueryData<ShowPage>(["show", show.show_key], (page) => page && { ...page, followed: now });
      queries.setQueriesData<EpisodePage>({ queryKey: ["episode", show.show_key] }, (page) => page && { ...page, followed: now });
      void queries.invalidateQueries({ queryKey: ["library"] });
    },
    onError: (error) => toast.error(problem(error)),
  });
  return (
    <>
      <Button
        look={followed ? "outline" : "brand"}
        aria-pressed={followed}
        aria-busy={change.isPending}
        disabled={change.isPending}
        onClick={() => (me?.signed_in ? change.mutate() : askSignIn())}
      >
        {followed ? <Check /> : <Plus />}
        {followed ? t("following") : t("follow")}
      </Button>
      <Dialog
        open={limit}
        onOpenChange={setLimit}
        title={t("limitTitle")}
        text={t("followLimit", { count: settings?.free_shows ?? 0 })}
      >
        <div className="mt-6 flex flex-col">
          <OpenBot />
        </div>
      </Dialog>
    </>
  );
}

/** The link opens in the bot (app/web/links.py): an episode comes to whoever taps it. */
export function ShareButton({ title, link }: { title: string; link: string }) {
  const { t } = useText();
  return (
    <Button
      look="outline"
      size="icon"
      aria-label={t("share")}
      onClick={() => {
        share(title, link)
          .then((copied) => copied && toast.success(t("copied")))
          .catch(() => {});
      }}
    >
      <Share2 />
    </Button>
  );
}

export function SendButton({ page }: { page: EpisodePage }) {
  const { t, length } = useText();
  const { data: me } = useMe();
  const problem = useProblem();
  const noTelegram = useNoTelegram();
  const [stop, setStop] = useState<SendResult | null>(null);
  const send = useMutation({
    mutationFn: () => api.send(page.show.show_key, page.id),
    onSuccess: (result) => {
      if (result.result === "queued") {
        toast.success(t("sent"));
        // the episode comes to the chat under the app: a moment to read that, then the app folds away
        if (inTelegram) setTimeout(closeTelegram, 1000);
      }
      else if (result.result === "limit" || result.result === "no_chat") setStop(result);
      else toast.error(t("sendFailed"));
    },
    onError: (error) => toast.error(problem(error)),
  });
  const limited = stop?.result === "limit";
  const values = { count: stop?.count ?? 0, time: length(stop?.wait_seconds ?? 0) };
  return (
    <>
      <Button
        look="outline"
        disabled={send.isPending}
        aria-busy={send.isPending}
        onClick={() => (me?.signed_in ? send.mutate() : askSignIn())}
      >
        <Send /> {t("send")}
      </Button>
      <Dialog
        open={stop !== null}
        onOpenChange={(open) => !open && setStop(null)}
        title={t(limited ? "limitTitle" : noTelegram ? "addTelegram" : "needChatTitle")}
        text={t(limited ? (stop.limit === "week" ? "limitWeek" : "limitDay") : noTelegram ? "needTelegram" : "needChat", values)}
      >
        {limited ? <p className="mt-2 text-ink-soft">{t("limitMore")}</p> : null}
        <div className="mt-6 flex flex-col">
          {limited ? <OpenBot /> : <ConnectChat />}
        </div>
      </Dialog>
    </>
  );
}
