import { keepPreviousData, useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowDownUp, ChevronDown, ExternalLink, MessageCircleQuestion, Star } from "lucide-react";
import { useDeferredValue, useState } from "react";
import { useParams } from "react-router-dom";
import { toast } from "sonner";
import { FollowButton, ShareButton } from "@/components/actions";
import { AdviceShelf } from "@/components/Advice";
import { Ask } from "@/components/Ask";
import { EpisodeRow } from "@/components/EpisodeRow";
import { More } from "@/components/More";
import { Bone, Cover, Folded, Problem, RichText, RowBones, Section, useProblem } from "@/components/parts";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import { useText } from "@/i18n";
import { api, type InChat as Choice, type ShowPage } from "@/lib/api";
import { useKept } from "@/lib/back";
import { knownShow } from "@/lib/known";
import { queries, useSettings } from "@/lib/session";
import { buzz } from "@/lib/telegram";
import { cn } from "@/lib/utils";

function Episodes({ show }: { show: ShowPage }) {
  const { t, count } = useText();
  const [typed, setTyped] = useKept("looked for", "");
  const [oldestFirst, setOldestFirst] = useKept("oldest first", false);
  const q = useDeferredValue(typed.trim());
  const list = useInfiniteQuery({
    queryKey: ["episodes", show.show_key, q, oldestFirst],
    queryFn: ({ pageParam }) => api.episodes(show.show_key, pageParam, q, oldestFirst),
    initialPageParam: 1,
    getNextPageParam: (last, _, page) => (page < last.pages ? page + 1 : undefined),
    placeholderData: keepPreviousData,
  });
  const episodes = list.data?.pages.flatMap((page) => page.episodes) ?? [];
  return (
    <section className="mt-10">
      <div className="mb-2 flex flex-wrap items-center gap-3">
        <h2 className="me-auto text-xl font-semibold">
          {count("episodeCount", list.data?.pages[0].count ?? show.count)}
        </h2>
        <input
          type="search"
          dir="auto"
          value={typed}
          maxLength={200}
          onChange={(event) => setTyped(event.target.value)}
          placeholder={t("findEpisode")}
          aria-label={t("findEpisode")}
          className="order-last h-11 min-w-0 flex-[1_0_100%] rounded-full bg-surface px-5 placeholder:text-ink-soft sm:order-none sm:max-w-64 sm:flex-1"
        />
        <Button size="sm" onClick={() => setOldestFirst(!oldestFirst)}>
          <ArrowDownUp /> {oldestFirst ? t("oldestFirst") : t("newestFirst")}
        </Button>
      </div>
      {list.isPending ? (
        <RowBones />
      ) : list.isLoadingError ? (
        <Problem error={list.error} retry={() => void list.refetch()} />
      ) : episodes.length ? (
        <ul>
          {episodes.map((episode) => (
            <EpisodeRow key={episode.id} show={show} episode={episode} />
          ))}
        </ul>
      ) : (
        <p className="py-10 text-center text-ink-soft">{t("noEpisodes")}</p>
      )}
      {list.hasNextPage ? <More busy={list.isFetchingNextPage} onMore={() => void list.fetchNextPage()} /> : null}
    </section>
  );
}

/** The same choices as on the podcast's page in the bot: a mark, and whether new episodes come to the chat. */
function InChat({ show, choice }: { show: ShowPage; choice: Choice }) {
  const { t } = useText();
  const problem = useProblem();
  const queries = useQueryClient();
  const change = useMutation({
    mutationFn: (next: { files?: boolean; mark?: number }) => api.choose(show.show_key, next),
    onMutate: () => buzz("choice"),
    onSuccess: (in_chat) =>
      queries.setQueryData<ShowPage>(["show", show.show_key], (page) => page && { ...page, in_chat }),
    onError: (error) => toast.error(problem(error)),
  });
  const mark = choice.mark ?? 0;
  return (
    <section className="mt-8 flex max-w-3xl flex-col gap-4 rounded-lg bg-surface p-6">
      <label className="flex min-h-11 items-center justify-between gap-4">
        <span>
          <span className="block font-medium">{t("filesToChat")}</span>
          <span className="block text-sm text-ink-soft">{t("filesToChatNote")}</span>
        </span>
        <Switch checked={choice.files} disabled={change.isPending} onChange={(files) => change.mutate({ files })} />
      </label>
      <div role="radiogroup" aria-label={t("yourMark")} className="flex flex-wrap items-center justify-between gap-x-4">
        <span className="font-medium">{t("yourMark")}</span>
        <span dir="ltr" className="-me-2 flex">
          {[1, 2, 3, 4, 5].map((value) => (
            <button
              key={value}
              type="button"
              role="radio"
              aria-checked={mark === value}
              aria-label={String(value)}
              disabled={change.isPending}
              onClick={() => change.mutate({ mark: mark === value ? 0 : value })}
              className="flex h-11 w-10 items-center justify-center"
            >
              <Star className={value <= mark ? "size-6 animate-tick fill-brand text-brand" : "size-6 text-ink-soft"} />
            </button>
          ))}
        </span>
      </div>
    </section>
  );
}

/** Some hosts give their feed for half a minute: what the list before said of the show is there at once. */
function Opening({ show }: { show: string }) {
  const [card] = useState(() => knownShow(queries, show));
  return (
    <div className="space-y-8">
      <div className="flex flex-col gap-6 sm:flex-row sm:items-end">
        {card ? <Cover src={card.image} className="w-40 rounded-lg sm:w-48" /> : <Bone className="size-40 sm:size-48" />}
        <div className="min-w-0 flex-1">
          {card ? (
            <>
              <h1 dir="auto" className="name text-3xl leading-tight font-bold text-balance">
                {card.title}
              </h1>
              {card.author ? (
                <p dir="auto" className="name mt-1 text-lg text-ink-soft">
                  {card.author}
                </p>
              ) : null}
              <Bone className="mt-4 h-11 w-44 rounded-full" />
            </>
          ) : (
            <Bone className="h-32" />
          )}
        </div>
      </div>
      <RowBones />
    </div>
  );
}

export function Show() {
  const { t, language } = useText();
  const { show: key = "" } = useParams();
  const { data: settings } = useSettings();
  const [asking, setAsking] = useKept("asking", false);
  const page = useQuery({ queryKey: ["show", key], queryFn: () => api.show(key) });
  // kept while the page is open: a show followed from the shelf stays there with its tick
  const alike = useQuery({ queryKey: ["similar", key, language], queryFn: () => api.similar(key, language), enabled: page.isSuccess, staleTime: Infinity });
  if (page.isPending) return <Opening show={key} />;
  if (page.isLoadingError) return <Problem error={page.error} retry={() => void page.refetch()} />;
  const show = page.data;
  const words = show.description.flat().reduce((sum, span) => sum + span.text.length, 0);
  return (
    <>
      <title>{`${show.title} – Yourcast`}</title>
      <header className="flex flex-col gap-6 sm:flex-row sm:items-end">
        <Cover src={show.image} className="w-40 rounded-lg sm:w-48" />
        <div className="min-w-0 flex-1">
          <h1 dir="auto" className="name text-3xl leading-tight font-bold text-balance">
            {show.title}
          </h1>
          {show.author ? (
            <p dir="auto" className="name mt-1 text-lg text-ink-soft">
              {show.author}
            </p>
          ) : null}
          {show.genres.length ? <p className="mt-1 text-sm text-ink-soft">{show.genres.join(" · ")}</p> : null}
          <div className="mt-4 flex flex-wrap gap-2">
            <FollowButton show={show} followed={show.followed} />
            <ShareButton title={show.title} link={show.share} show={key} />
            {show.site ? (
              <Button asChild look="outline" size="icon">
                <a href={show.site} target="_blank" rel="noopener noreferrer" aria-label={t("website")}>
                  <ExternalLink />
                </a>
              </Button>
            ) : null}
          </div>
        </div>
      </header>
      {show.description.length ? (
        <div className="mt-8 max-w-3xl">
          <Folded key={key} long={words > 420}>
            <RichText lines={show.description} />
          </Folded>
        </div>
      ) : null}
      {show.in_chat ? <InChat key={"chat" + key} show={show} choice={show.in_chat} /> : null}
      {alike.data?.length ? (
        <Section title={t("similarShows")}>
          <AdviceShelf key={"similar" + key} items={alike.data} shows />
        </Section>
      ) : null}
      {settings?.ai ? (
        <section className="mt-8 max-w-3xl">
          <button
            type="button"
            aria-expanded={asking}
            onClick={() => setAsking(!asking)}
            className="flex min-h-11 items-center gap-2 text-xl font-semibold"
          >
            <MessageCircleQuestion className="size-5 text-link" /> {t("askShow")}
            <ChevronDown className={cn("size-5 transition-transform duration-200", asking && "rotate-180")} />
          </button>
          {asking ? (
            <div className="mt-4 animate-enter">
              <Ask key={key} show={key} />
            </div>
          ) : null}
        </section>
      ) : null}
      <Episodes key={key} show={show} />
    </>
  );
}
