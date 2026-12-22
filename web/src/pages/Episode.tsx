import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, Pause, Play, Sparkles } from "lucide-react";
import { Tabs } from "radix-ui";
import { useEffect, useRef, useState } from "react";
import { Link, Navigate, useParams } from "react-router-dom";
import { FollowButton, SendButton, ShareButton } from "@/components/actions";
import { Bone, Cover, Problem, RichText, RowBones, Timed, useProblem } from "@/components/parts";
import { ConnectChat, OpenBot, useNoTelegram } from "@/components/SignIn";
import { Button } from "@/components/ui/button";
import { useText } from "@/i18n";
import { api, type AiState, type EpisodePage } from "@/lib/api";
import { guestPlace, player, trackOf, usePlayer } from "@/lib/player";
import { askSignIn, useMe, useSettings } from "@/lib/session";
import { clock, cues } from "@/lib/time";

const useCurrent = (page: EpisodePage) =>
  usePlayer((state) => state.track?.episode === page.id && state.track.showKey === page.show.show_key);

function PlayLine({ page }: { page: EpisodePage }) {
  const { t, length } = useText();
  const current = useCurrent(page);
  const playing = usePlayer((state) => state.playing) && current;
  const place = page.progress ?? guestPlace(page.show.show_key, page.id);
  // the one in the player, paused: where it stands there
  const standing = usePlayer((state) => (state.playing ? 0 : state.time));
  const from = current ? standing : place && !place.done ? place.position : 0;
  return (
    <Button look="brand" onClick={() => (current ? player.toggle() : player.play(trackOf(page), from))}>
      {playing ? <Pause fill="currentColor" /> : <Play fill="currentColor" />}
      {playing ? t("pause") : from > 5 ? t("resumeAt", { time: clock(from) }) : t("play")}
      {!playing && page.seconds && from <= 5 ? <span className="font-normal">{length(page.seconds)}</span> : null}
    </Button>
  );
}

function SummaryTab({ page, onTime }: { page: EpisodePage; onTime: (at: number) => void }) {
  const { t } = useText();
  const { data: me } = useMe();
  const noTelegram = useNoTelegram();
  const problem = useProblem();
  const queries = useQueryClient();
  const key = ["ai", page.show.show_key, page.id];
  const ai = useQuery({
    queryKey: key,
    queryFn: () => api.ai(page.show.show_key, page.id),
    enabled: me?.signed_in === true,
    refetchInterval: (query) => (query.state.data?.state === "working" ? 5000 : false),
  });
  const ask = useMutation({
    mutationFn: () => api.askSummary(page.show.show_key, page.id),
    onSuccess: (state) => queries.setQueryData<AiState>(key, state),
  });
  // it was being made and is not here: it could not be made
  const wasWorking = useRef(false);
  const [failed, setFailed] = useState(false);
  const state = ai.data?.state;
  useEffect(() => {
    if (state === "working") wasWorking.current = true;
    else if (wasWorking.current) {
      wasWorking.current = false;
      setFailed(state === "none");
    }
  }, [state]);

  if (!me?.signed_in)
    return (
      <Offer text={t("summaryIntro")}>
        <Button look="brand" onClick={() => askSignIn()}>
          {t("signIn")}
        </Button>
      </Offer>
    );
  if (ai.isPending) return <RowBones rows={2} />;
  if (ai.isError) return <Problem error={ai.error} retry={() => void ai.refetch()} />;
  if (ai.data.state === "ready")
    return (
      <div dir="auto" className="space-y-3 leading-relaxed">
        {(ai.data.summary ?? "")
          .split("\n")
          .filter((line) => line.trim())
          .map((line, index) => (
            <p key={index} dir="auto">
              <Timed text={line} length={page.seconds} onTime={onTime} />
            </p>
          ))}
      </div>
    );
  if (ai.data.state === "working")
    return (
      <p role="status" className="text-ink-soft">
        {t("summaryWorking")}
      </p>
    );
  if (ai.data.state === "no_chat")
    return (
      <Offer text={t(noTelegram ? "needTelegram" : "needChat")}>
        <ConnectChat />
      </Offer>
    );
  if (ai.data.state === "no_plan" || ai.data.state === "no_hours")
    return (
      <Offer text={t(ai.data.state === "no_plan" ? "summaryNoPlan" : "summaryNoHours")}>
        <OpenBot />
      </Offer>
    );
  return (
    <Offer text={failed ? t("summaryFailed") : ask.isError ? problem(ask.error) : t("summaryIntro")}>
      <Button look="brand" disabled={ask.isPending} aria-busy={ask.isPending} onClick={() => ask.mutate()}>
        <Sparkles /> {t("makeSummary")}
      </Button>
    </Offer>
  );
}

const Offer = ({ text, children }: { text: React.ReactNode; children: React.ReactNode }) => (
  <div className="flex flex-col items-start gap-4 rounded-lg bg-surface p-6">
    <p>{text}</p>
    {children}
  </div>
);

function TranscriptTab({ page, onTime }: { page: EpisodePage; onTime: (at: number) => void }) {
  const text = useQuery({
    queryKey: ["transcript", page.show.show_key, page.id],
    queryFn: () => api.transcript(page.show.show_key, page.id),
    staleTime: Infinity,
  });
  if (text.isPending) return <RowBones />;
  if (text.isError) return <Problem error={text.error} retry={() => void text.refetch()} />;
  return (
    <ol className="space-y-3">
      {cues(text.data.text).map((cue, index) => (
        <li key={index} className="flex gap-4 [contain-intrinsic-size:auto_4rem] [content-visibility:auto]">
          {cue.at !== null ? (
            <button
              type="button"
              dir="ltr"
              onClick={() => onTime(cue.at!)}
              className="h-fit w-16 shrink-0 text-start font-medium text-link tabular-nums underline"
            >
              {clock(cue.at)}
            </button>
          ) : null}
          <p dir="auto" className="min-w-0 flex-1 leading-relaxed">
            {cue.text}
          </p>
        </li>
      ))}
    </ol>
  );
}

export function Episode() {
  const { t, date, length } = useText();
  const { show = "", episode = "" } = useParams();
  const { data: me } = useMe();
  const { data: settings } = useSettings();
  const query = useQuery({ queryKey: ["episode", show, episode], queryFn: () => api.episode(show, episode) });
  const ai = useQuery({
    queryKey: ["ai", show, episode],
    queryFn: () => api.ai(show, episode),
    enabled: me?.signed_in === true && settings?.ai === true && query.isSuccess && query.data.id === episode,
  });
  if (query.isPending)
    return (
      <div className="space-y-6">
        <Bone className="h-32" />
        <RowBones />
      </div>
    );
  if (query.isError) return <Problem error={query.error} retry={() => void query.refetch()} />;
  const page = query.data;
  // a search knows an episode by Apple's number: its address here is the show's own
  if (page.id !== episode) return <Navigate replace to={`/show/${show}/${page.id}`} />;
  const track = trackOf(page);
  const onTime = (at: number) => player.play(track, at);
  const tabs = [
    { value: "notes", text: t("showNotes") },
    ...(settings?.ai ? [{ value: "summary", text: t("summary") }] : []),
    ...(ai.data?.transcript ? [{ value: "transcript", text: t("transcript") }] : []),
  ];
  return (
    <article>
      <title>{`${page.title} – Yourcast`}</title>
      <header className="flex flex-col gap-6 sm:flex-row">
        <Cover src={page.image} className="w-32 rounded-lg sm:w-44" />
        <div className="min-w-0 flex-1">
          <Link to={`/show/${show}`} dir="auto" className="name block w-fit max-w-full truncate font-medium text-link hover:underline">
            {page.show.title}
          </Link>
          <h1 dir="auto" className="name mt-1 text-2xl leading-tight font-bold text-balance sm:text-3xl">
            {page.title}
          </h1>
          <p className="mt-2 text-ink-soft">
            {[date(page.published), page.seconds ? length(page.seconds) : ""].filter(Boolean).join(" · ")}
          </p>
        </div>
      </header>
      <div className="mt-6 flex flex-wrap gap-2">
        <PlayLine page={page} />
        <SendButton page={page} />
        {page.followed ? null : <FollowButton show={page.show} followed={false} />}
        {/* the file comes from the show's own host, straight to the listener */}
        <Button asChild look="outline" size="icon">
          <a href={page.audio} download target="_blank" rel="noopener noreferrer" aria-label={t("download")}>
            <Download />
          </a>
        </Button>
        <ShareButton title={page.title} />
      </div>
      <Tabs.Root key={page.id} defaultValue="notes" className="mt-8 max-w-3xl">
        {tabs.length > 1 ? (
          <Tabs.List className="mb-6 flex gap-6 overflow-x-auto border-b border-line">
            {tabs.map((tab) => (
              <Tabs.Trigger
                key={tab.value}
                value={tab.value}
                className="min-h-11 shrink-0 border-b-3 border-transparent font-medium text-ink-soft data-[state=active]:border-brand data-[state=active]:text-ink"
              >
                {tab.text}
              </Tabs.Trigger>
            ))}
          </Tabs.List>
        ) : null}
        <Tabs.Content value="notes">
          <RichText lines={page.description} length={page.seconds} onTime={onTime} />
        </Tabs.Content>
        <Tabs.Content value="summary">
          <SummaryTab page={page} onTime={onTime} />
        </Tabs.Content>
        <Tabs.Content value="transcript">
          <TranscriptTab page={page} onTime={onTime} />
        </Tabs.Content>
      </Tabs.Root>
      {page.next ? (
        <Button asChild look="plain" className="mt-10">
          <Link to={`/show/${show}/${page.next}`}>{t("nextEpisode")}</Link>
        </Button>
      ) : null}
    </article>
  );
}
