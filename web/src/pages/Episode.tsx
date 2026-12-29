import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Copy, Download, FileText, RefreshCw, Sparkles, X } from "lucide-react";
import { Tabs } from "radix-ui";
import { useEffect, useRef, useState } from "react";
import { Link, Navigate, useNavigationType, useParams } from "react-router-dom";
import { toast } from "sonner";
import { FollowButton, SendButton, ShareButton, useShowChat } from "@/components/actions";
import { Ask } from "@/components/Ask";
import { DownloadButton } from "@/components/Download";
import { Bone, Cover, Offer, PlayIcon, Problem, RichText, RowBones, Timed, useProblem } from "@/components/parts";
import { ConnectChat, OpenBot, useNoTelegram } from "@/components/SignIn";
import { Button } from "@/components/ui/button";
import { useText } from "@/i18n";
import { api, type AiKind, type AiState, type EpisodePage, type SummaryLength } from "@/lib/api";
import { useKept, useKeptScroll } from "@/lib/back";
import { guestPlace, player, trackOf, usePlayer } from "@/lib/player";
import { askSignIn, useMe, useSettings } from "@/lib/session";
import { buzz, inTelegram } from "@/lib/telegram";
import { clock, cues } from "@/lib/time";
import { cn } from "@/lib/utils";

const useCurrent = (page: EpisodePage) =>
  usePlayer((state) => state.track?.episode === page.id && state.track.showKey === page.show.show_key);

function PlayLine({ page }: { page: EpisodePage }) {
  const { t, length } = useText();
  const current = useCurrent(page);
  const playing = usePlayer((state) => state.playing) && current;
  const place = guestPlace(page.show.show_key, page.id) ?? page.progress;
  // the one in the player, paused: where it stands there
  const standing = usePlayer((state) => (state.playing ? 0 : state.time));
  const from = current ? standing : place && !place.done ? place.position : 0;
  return (
    <Button look="brand" onClick={() => player.goOn(trackOf(page), from)}>
      <PlayIcon playing={playing} />
      {playing ? t("pause") : from > 5 ? t("resumeAt", { time: clock(from) }) : t("play")}
      {!playing && page.seconds && from <= 5 ? <span className="font-normal">{length(page.seconds)}</span> : null}
    </Button>
  );
}

const WORDS = {
  summary: {
    make: "makeSummary",
    intro: "summaryIntro",
    working: "summaryWorking",
    failed: "summaryFailed",
    noPlan: "summaryNoPlan",
    old: "redoSummary",
  },
  transcript: {
    make: "makeTranscript",
    intro: "transcriptIntro",
    working: "transcriptWorking",
    failed: "transcriptFailed",
    noPlan: "transcriptNoPlan",
    old: "redoTranscript",
  },
} as const;

/** How far the server is: the same steps the bot writes in the chat. `cancel`: until a model is asked. */
function Progress({
  progress,
  text,
  cancel,
}: {
  progress: AiState["summary_progress"];
  text: string;
  cancel: { isPending: boolean; mutate: () => void };
}) {
  const { t } = useText();
  if (!progress) return <p role="status">{text}</p>;
  const { stage, done, total } = progress;
  const step = {
    queued: total ? t("stageQueued", { total }) : t("stageNext"),
    download: t("stageDownload"),
    transcribe: t("stageTranscribe", { done, total }),
    write: t("stageWrite"),
  }[stage];
  // the parts of the audio are most of the work; a part being made is not a part done
  const part = { queued: 0.02, download: 0.08, transcribe: 0.1 + 0.8 * (total ? (done - 1) / total : 0), write: 0.93 }[
    stage
  ];
  return (
    <div className="rounded-lg bg-surface p-6">
      <p role="status" className="font-medium">
        {step}
      </p>
      <div dir="ltr" className="my-3 h-2 overflow-hidden rounded-full bg-surface-strong">
        <div className="h-full overflow-hidden rounded-full bg-brand transition-[width] duration-700" style={{ width: `${part * 100}%` }}>
          {/* a part takes minutes: the light on it says it is being made */}
          <div className="h-full animate-sweep bg-linear-to-r from-transparent via-paper/60 to-transparent" />
        </div>
      </div>
      <p className="text-sm text-ink-soft">{text}</p>
      {progress.can_cancel ? (
        <Button size="sm" className="mt-4" disabled={cancel.isPending} aria-busy={cancel.isPending} onClick={() => cancel.mutate()}>
          <X /> {t("cancel")}
        </Button>
      ) : null}
    </div>
  );
}

/** `length`: the summary asked for; none: the one the person chose in the settings. */
function useAi(page: EpisodePage, length?: SummaryLength) {
  const { data: me } = useMe();
  const queryKey = ["ai", page.show.show_key, page.id, ...(length ? [length] : [])];
  const state = useQuery({
    queryKey,
    queryFn: () => api.ai(page.show.show_key, page.id, length),
    enabled: me?.signed_in === true,
    refetchInterval: ({ state: { data } }) =>
      data?.summary_progress || data?.transcript_progress || data?.summary_state === "working" || data?.transcript_state === "working"
        ? 4000
        : false,
  });
  return { queryKey, state };
}

/** Cancel what is on its way; `onCancel` before the page learns of it: it did not fail. */
function useCancelAi(page: EpisodePage, kind: AiKind, length: SummaryLength | undefined, onCancel: () => void) {
  const queries = useQueryClient();
  const { queryKey } = useAi(page, length);
  return useMutation({
    mutationFn: () => api.cancelAi(page.show.show_key, page.id, kind, length),
    onSuccess: (now) => {
      if (!now[`${kind}_progress`]) onCancel();
      queries.setQueryData<AiState>(queryKey, now);
    },
  });
}

/** Over a result made by code that is better now: how the new one goes, or the button that asks for it. */
function Redo({ page, kind, length, state }: { page: EpisodePage; kind: AiKind; length?: SummaryLength; state: AiState }) {
  const { t } = useText();
  const { data: me } = useMe();
  const problem = useProblem();
  const queries = useQueryClient();
  const { queryKey } = useAi(page, length);
  const words = WORDS[kind];
  const progress = state[`${kind}_progress`];
  const ask = useMutation({
    mutationFn: () => api.askAi(page.show.show_key, page.id, kind, length, true),
    // refused: the old one stays on the page, only the note says why
    onSuccess: (now) => {
      if (now[`${kind}_state`] === "ready") queries.setQueryData<AiState>(queryKey, now);
    },
  });
  const [failed, setFailed] = useState(false);
  const wasWorking = useRef(false);
  const cancel = useCancelAi(page, kind, length, () => (wasWorking.current = false));
  useEffect(() => {
    if (progress) wasWorking.current = true;
    else if (wasWorking.current) {
      wasWorking.current = false;
      setFailed(true); // it is still the old one: the new one takes this note away with it
    }
  }, [progress]);
  if (progress)
    return (
      <div className="mb-6">
        <Progress progress={progress} text={t(words.working)} cancel={cancel} />
      </div>
    );
  const refused = ask.data?.[`${kind}_state`];
  if (!me?.chat) return null; // it is made for a chat with a plan
  const note =
    refused === "no_plan"
      ? t(words.noPlan)
      : refused === "no_hours"
        ? t("summaryNoHours")
        : failed || refused === "failed"
          ? t("redoFailed")
          : ask.isError
            ? problem(ask.error)
            : t(kind === "transcript" && state.transcript_published ? "redoSummary" : words.old);
  return (
    <div className="mb-6 flex flex-wrap items-center gap-x-4 gap-y-3 rounded-lg bg-surface p-4">
      <p role="status" className="min-w-48 flex-1 text-sm text-ink-soft">
        {note}
      </p>
      {refused === "no_plan" || refused === "no_hours" ? (
        <OpenBot />
      ) : (
        <Button size="sm" look="brand" disabled={ask.isPending} aria-busy={ask.isPending} onClick={() => ask.mutate()}>
          <RefreshCw /> {t("redo")}
        </Button>
      )}
    </div>
  );
}

/** A summary or a transcript: shown when made, asked for when not, said why when it cannot be. */
function AiTab({
  page,
  kind,
  length,
  intro,
  children,
}: {
  page: EpisodePage;
  kind: AiKind;
  length?: SummaryLength;
  intro?: string; // why it is needed, when it is not what the tab is for
  children: (state: AiState) => React.ReactNode;
}) {
  const { t } = useText();
  const { data: me } = useMe();
  const noTelegram = useNoTelegram();
  const problem = useProblem();
  const queries = useQueryClient();
  const words = WORDS[kind];
  const { queryKey: key, state: ai } = useAi(page, length);
  const ask = useMutation({
    mutationFn: () => api.askAi(page.show.show_key, page.id, kind, length),
    onSuccess: (state) => queries.setQueryData<AiState>(key, state),
  });
  // it was being made and is not here: it could not be made
  const wasWorking = useRef(false);
  const cancel = useCancelAi(page, kind, length, () => (wasWorking.current = false));
  const [failed, setFailed] = useState(false);
  const state = ai.data?.[`${kind}_state`];
  useEffect(() => {
    if (state === "working") wasWorking.current = true;
    else if (wasWorking.current) {
      wasWorking.current = false;
      setFailed(state === "none");
    }
  }, [state]);
  // made anew: the transcript's text is kept apart and is another one now
  const old = ai.data?.[`${kind}_old`] ?? false;
  const wasOld = useRef(false);
  useEffect(() => {
    if (wasOld.current && !old && kind === "transcript")
      void queries.invalidateQueries({ queryKey: ["transcript", page.show.show_key, page.id] });
    wasOld.current = old;
  }, [old, kind, queries, page.show.show_key, page.id]);

  if (!me?.signed_in)
    return (
      <Offer text={intro ?? t(words.intro)}>
        <Button look="brand" onClick={() => askSignIn()}>
          {t("signIn")}
        </Button>
      </Offer>
    );
  if (ai.isPending) return <RowBones rows={2} />;
  if (ai.isLoadingError) return <Problem error={ai.error} retry={() => void ai.refetch()} />;
  if (state === "ready")
    return (
      <>
        {ai.data[`${kind}_old`] ? <Redo page={page} kind={kind} length={length} state={ai.data} /> : null}
        {children(ai.data)}
      </>
    );
  if (state === "working") return <Progress progress={ai.data[`${kind}_progress`]} text={t(words.working)} cancel={cancel} />;
  if (state === "no_chat")
    return (
      <Offer text={t(noTelegram ? "needTelegram" : "needChat")}>
        <ConnectChat />
      </Offer>
    );
  if (state === "no_plan" || state === "no_hours")
    return (
      <Offer text={t(state === "no_plan" ? words.noPlan : "summaryNoHours")}>
        <OpenBot />
      </Offer>
    );
  return (
    <Offer text={failed ? t(words.failed) : ask.isError ? problem(ask.error) : (intro ?? t(words.intro))}>
      <Button look="brand" disabled={ask.isPending} aria-busy={ask.isPending} onClick={() => ask.mutate()}>
        <Sparkles /> {t(words.make)}
      </Button>
    </Offer>
  );
}

function CopyButton({ text }: { text: string }) {
  const { t } = useText();
  return (
    <Button
      size="sm"
      onClick={() =>
        navigator.clipboard.writeText(text).then(
          () => toast.success(t("textCopied")),
          () => toast.error(t("errorServer")),
        )
      }
    >
      <Copy /> {t("copyText")}
    </Button>
  );
}

/** The transcript to keep: a file in a browser; a Mini App has nowhere to save one, so the bot sends it to the chat. */
function TranscriptFile({ page }: { page: EpisodePage }) {
  const { t } = useText();
  const { data: me } = useMe();
  const problem = useProblem();
  const toChat = useShowChat();
  const send = useMutation({
    mutationFn: () => api.sendTranscript(page.show.show_key, page.id),
    onSuccess: ({ sent }) => {
      buzz(sent ? "done" : "wrong");
      if (!sent) return void toast.error(t("sendFailed"));
      toast.success(t("transcriptSent"));
      toChat();
    },
    onError: (error) => toast.error(problem(error)),
  });
  return (
    <>
      {inTelegram ? null : (
        <Button asChild size="sm">
          <a href={api.transcriptFile(page.show.show_key, page.id)} download>
            <Download /> {t("downloadTranscript")}
          </a>
        </Button>
      )}
      {me?.chat ? (
        <Button size="sm" disabled={send.isPending} aria-busy={send.isPending} onClick={() => send.mutate()}>
          <FileText /> {t("transcriptToChat")}
        </Button>
      ) : null}
    </>
  );
}

function Summary({ text, length, onTime }: { text: string; length: number; onTime: (at: number) => void }) {
  return (
    <div dir="auto" className="space-y-3 leading-relaxed">
      {text
        .split("\n")
        .filter((line) => line.trim())
        .map((line, index) => (
          <p key={index} dir="auto">
            <Timed text={line} length={length} onTime={onTime} />
          </p>
        ))}
      <CopyButton text={text} />
    </div>
  );
}

const LENGTHS = { brief: "lengthBrief", detailed: "lengthDetailed" } as const;

/** The short summary or the detailed one: the person's own choice first, the other a tap away. */
function SummaryTab({ page, onTime }: { page: EpisodePage; onTime: (at: number) => void }) {
  const { t } = useText();
  const own = useAi(page).state.data?.length;
  const [picked, setPicked] = useKept<SummaryLength | null>("length", null);
  const shown = picked ?? own;
  return (
    <>
      {shown ? (
        <div role="group" aria-label={t("aiLength")} className="mb-6 flex gap-2">
          {(Object.keys(LENGTHS) as SummaryLength[]).map((length) => (
            <Button
              key={length}
              size="sm"
              look={length === shown ? "brand" : undefined}
              aria-pressed={length === shown}
              onClick={() => setPicked(length)}
            >
              {t(LENGTHS[length])}
            </Button>
          ))}
        </div>
      ) : null}
      <AiTab
        key={shown}
        page={page}
        kind="summary"
        length={shown === own ? undefined : shown}
        intro={shown === "detailed" ? t("detailedIntro") : undefined}
      >
        {(state) => <Summary text={state.summary ?? ""} length={page.seconds} onTime={onTime} />}
      </AiTab>
    </>
  );
}

function Transcript({ page, onTime }: { page: EpisodePage; onTime: (at: number) => void }) {
  const text = useQuery({
    queryKey: ["transcript", page.show.show_key, page.id],
    queryFn: () => api.transcript(page.show.show_key, page.id),
    staleTime: Infinity,
  });
  // come back to, all of it is measured at once: a guessed height would put the page elsewhere
  const back = useNavigationType() === "POP";
  if (text.isPending) return <RowBones />;
  if (text.isLoadingError) return <Problem error={text.error} retry={() => void text.refetch()} />;
  return (
    <>
      <div className="mb-6 flex flex-wrap gap-2">
        <TranscriptFile page={page} />
        <CopyButton text={text.data.text} />
      </div>
      <ol className="space-y-3">
        {cues(text.data.text).map((cue, index) => (
          <li key={index} className={cn("flex gap-4", !back && "[contain-intrinsic-size:auto_4rem] [content-visibility:auto]")}>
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
    </>
  );
}

export function Episode() {
  const { t, date, length, rtl } = useText();
  const { show = "", episode = "" } = useParams();
  const { data: settings } = useSettings();
  const [tab, setTab] = useKept("tab", "notes");
  const tabRow = useKeptScroll("tabs");
  const query = useQuery({ queryKey: ["episode", show, episode], queryFn: () => api.episode(show, episode) });
  if (query.isPending)
    return (
      <div className="space-y-6">
        <Bone className="h-32" />
        <RowBones />
      </div>
    );
  if (query.isLoadingError) return <Problem error={query.error} retry={() => void query.refetch()} />;
  const page = query.data;
  // a search knows an episode by Apple's number: its address here is the show's own
  if (page.id !== episode) return <Navigate replace to={`/show/${show}/${page.id}`} />;
  const track = trackOf(page);
  const onTime = (at: number) => player.play(track, at);
  const tabs = [
    { value: "notes", text: t("showNotes") },
    ...(settings?.ai
      ? [
          { value: "summary", text: t("summary") },
          { value: "transcript", text: t("transcript") },
          { value: "ask", text: t("ask") },
        ]
      : []),
  ];
  return (
    <article>
      <title>{`${page.title} – Yourcast`}</title>
      <header className="flex flex-col gap-6 sm:flex-row">
        <Cover src={page.image} className="w-32 rounded-lg sm:w-44" />
        <div className="min-w-0 flex-1">
          <Link
            to={`/show/${show}`}
            dir="auto"
            className="name block w-fit max-w-full truncate font-medium text-link hover:underline"
          >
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
        <DownloadButton track={track} />
        <ShareButton title={page.title} link={page.share} show={show} episode={page.id} />
      </div>
      {inTelegram ? <p className="mt-3 max-w-3xl text-sm text-ink-soft">{t("sendOffline", { button: t("send") })}</p> : null}
      <Tabs.Root dir={rtl ? "rtl" : "ltr"} value={tab} onValueChange={setTab} className="mt-8 max-w-3xl">
        {tabs.length > 1 ? (
          <Tabs.List ref={tabRow} className="mb-6 flex gap-6 overflow-x-auto border-b border-line">
            {tabs.map((tab) => (
              <Tabs.Trigger
                key={tab.value}
                value={tab.value}
                className="min-h-11 shrink-0 border-b-3 border-transparent font-medium text-ink-soft transition-colors duration-200 data-[state=active]:border-brand data-[state=active]:text-ink"
              >
                {tab.text}
              </Tabs.Trigger>
            ))}
          </Tabs.List>
        ) : null}
        <Tabs.Content className="data-[state=active]:animate-enter" value="notes">
          <RichText lines={page.description} length={page.seconds} onTime={onTime} />
        </Tabs.Content>
        <Tabs.Content className="data-[state=active]:animate-enter" value="summary">
          <SummaryTab page={page} onTime={onTime} />
        </Tabs.Content>
        <Tabs.Content className="data-[state=active]:animate-enter" value="transcript">
          <AiTab page={page} kind="transcript">
            {() => <Transcript page={page} onTime={onTime} />}
          </AiTab>
        </Tabs.Content>
        <Tabs.Content className="data-[state=active]:animate-enter" value="ask">
          <AiTab page={page} kind="transcript" intro={t("askNeeds")}>
            {() => <Ask show={page.show.show_key} episode={page.id} length={page.seconds} onTime={onTime} />}
          </AiTab>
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
