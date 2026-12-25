import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Check, FileMusic, Plus, Share2 } from "lucide-react";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { useText } from "@/i18n";
import { api, type AdviceSource, type EpisodePage, type SendResult, type ShowCard, type ShowPage } from "@/lib/api";
import { usePlayer } from "@/lib/player";
import { askSignIn, useMe, useSettings } from "@/lib/session";
import { buzz, share, showChat } from "@/lib/telegram";
import { useProblem } from "./parts";
import { ConnectChat, OpenBot, useChatLink, useNoTelegram } from "./SignIn";
import { Button } from "./ui/button";
import { Dialog } from "./ui/dialog";

/** The free number of shows is reached. */
function FollowLimit({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
  const { t } = useText();
  const { data: settings } = useSettings();
  return (
    <Dialog open={open} onOpenChange={onOpenChange} title={t("limitTitle")} text={t("followLimit", { count: settings?.free_shows ?? 0 })}>
      <div className="mt-6 flex flex-col">
        <OpenBot />
      </div>
    </Dialog>
  );
}

/** Follow or leave a show, whatever button asks. `onChange`: for a list whose own answer does not say who is followed. */
function useFollow(show: ShowCard, followed: boolean, onChange?: (followed: boolean) => void, source?: AdviceSource) {
  const { t } = useText();
  const { data: me } = useMe();
  const queries = useQueryClient();
  const problem = useProblem();
  const [limit, setLimit] = useState(false);
  const change = useMutation({
    mutationFn: async () => {
      if (followed) await api.unfollow(show.show_key);
      return followed ? "removed" : (await api.follow(show.show_key, source)).result;
    },
    onSuccess: (result) => {
      buzz(result === "limit" || result === "failed" ? "wrong" : "done");
      if (result === "limit") return setLimit(true);
      if (result === "failed") return void toast.error(t("followFailed"));
      const now = result === "added";
      onChange?.(now);
      queries.setQueryData<ShowPage>(["show", show.show_key], (page) => page && { ...page, followed: now });
      queries.setQueriesData<EpisodePage>({ queryKey: ["episode", show.show_key] }, (page) => page && { ...page, followed: now });
      void queries.invalidateQueries({ queryKey: ["show", show.show_key] }); // the chat's choices come and go with it
      void queries.invalidateQueries({ queryKey: ["library"] });
    },
    onError: (error) => toast.error(problem(error)),
  });
  return {
    button: {
      "aria-pressed": followed,
      "aria-busy": change.isPending,
      disabled: change.isPending,
      onClick: () => (me?.signed_in ? change.mutate() : askSignIn()),
    },
    dialog: <FollowLimit open={limit} onOpenChange={setLimit} />,
  };
}

export function FollowButton({
  show,
  followed,
  size,
  look = "brand",
  onChange,
  source,
}: {
  show: ShowCard;
  followed: boolean;
  size?: "sm";
  look?: "brand" | "plain";
  onChange?: (followed: boolean) => void;
  source?: AdviceSource;
}) {
  const { t } = useText();
  const { button, dialog } = useFollow(show, followed, onChange, source);
  return (
    <>
      <Button size={size} look={followed ? "outline" : look} {...button}>
        {followed ? <Check /> : <Plus />}
        {followed ? t("following") : t("follow")}
      </Button>
      {dialog}
    </>
  );
}

/** The same as a mark on a cover. */
export function FollowPlus({ show }: { show: ShowCard }) {
  const { t } = useText();
  const [followed, setFollowed] = useState(false);
  const { button, dialog } = useFollow(show, followed, setFollowed, "similar");
  return (
    <>
      <Button size="icon" look={followed ? "plain" : "brand"} aria-label={`${followed ? t("following") : t("follow")}: ${show.title}`} {...button}>
        {followed ? <Check /> : <Plus />}
      </Button>
      {dialog}
    </>
  );
}

/** A feed no catalog has: its page opens to who follows it in the chat, so it is followed first. */
export function FollowFeed({ url }: { url: string }) {
  const { t } = useText();
  const { data: me } = useMe();
  const queries = useQueryClient();
  const navigate = useNavigate();
  const problem = useProblem();
  const noTelegram = useNoTelegram();
  const [stop, setStop] = useState<"limit" | "no_chat" | null>(null);
  const follow = useMutation({
    mutationFn: () => api.followFeed(url),
    onSuccess: ({ result, show_key }) => {
      buzz(result === "added" ? "done" : "wrong");
      if (result === "failed") return void toast.error(t("followFailed"));
      if (result !== "added") return setStop(result);
      void queries.invalidateQueries({ queryKey: ["library"] });
      queries.removeQueries({ queryKey: ["search", url] }); // from now on the link opens the show
      navigate(`/show/${show_key}`, { replace: true });
    },
    onError: (error) => toast.error(problem(error)),
  });
  return (
    <>
      <Button look="brand" aria-busy={follow.isPending} disabled={follow.isPending} onClick={() => (me?.signed_in ? follow.mutate() : askSignIn())}>
        <Plus /> {t("follow")}
      </Button>
      <FollowLimit open={stop === "limit"} onOpenChange={() => setStop(null)} />
      <Dialog
        open={stop === "no_chat"}
        onOpenChange={() => setStop(null)}
        title={t(noTelegram ? "addTelegram" : "needChatTitle")}
        text={t(noTelegram ? "needTelegram" : "needChat")}
      >
        <div className="mt-6 flex flex-col">
          <ConnectChat />
        </div>
      </Dialog>
    </>
  );
}

/** The link opens in the bot (app/web/links.py): an episode comes to whoever taps it. */
export function ShareButton({ title, link, show, episode }: { title: string; link: string; show: string; episode?: string }) {
  const { t } = useText();
  const sharing = useMutation({
    mutationFn: () => share(title, link, async () => (await api.prepareShare(show, episode)).id),
    onSuccess: (copied) => copied && toast.success(t("copied")),
  });
  return (
    <Button
      look="outline"
      size="icon"
      aria-label={t("share")}
      aria-busy={sharing.isPending}
      disabled={sharing.isPending}
      onClick={() => sharing.mutate()}
    >
      <Share2 />
    </Button>
  );
}

/** Something came to the chat with the bot: a moment to read that, then the chat. What plays is not cut off. */
export function useShowChat() {
  const link = useChatLink();
  return () => setTimeout(() => showChat(link, usePlayer.getState().playing), 1000);
}

/** The episode's file, to the person's own chat with the bot: not a link, and to nobody else. */
export function SendButton({ page }: { page: EpisodePage }) {
  const { t, length } = useText();
  const { data: me } = useMe();
  const problem = useProblem();
  const noTelegram = useNoTelegram();
  const toChat = useShowChat();
  const [stop, setStop] = useState<SendResult | null>(null);
  const send = useMutation({
    mutationFn: () => api.send(page.show.show_key, page.id),
    onSuccess: (result) => {
      buzz(result.result === "queued" ? "done" : "wrong");
      if (result.result === "queued") {
        toast.success(t("sent"));
        toChat();
      } else if (result.result === "limit" || result.result === "no_chat") setStop(result);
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
        <FileMusic /> {t("send")}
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
