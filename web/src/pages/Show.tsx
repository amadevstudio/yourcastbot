import { keepPreviousData, useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { ArrowDownUp, ExternalLink } from "lucide-react";
import { useDeferredValue, useState } from "react";
import { useParams } from "react-router-dom";
import { FollowButton, ShareButton } from "@/components/actions";
import { EpisodeRow } from "@/components/EpisodeRow";
import { Bone, Cover, Folded, Problem, RichText, RowBones } from "@/components/parts";
import { Button } from "@/components/ui/button";
import { useText } from "@/i18n";
import { api, type ShowPage } from "@/lib/api";

function Episodes({ show }: { show: ShowPage }) {
  const { t, count } = useText();
  const [typed, setTyped] = useState("");
  const [oldestFirst, setOldestFirst] = useState(false);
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
        <h2 className="me-auto text-xl font-semibold">{count("episodeCount", list.data?.pages[0].count ?? show.count)}</h2>
        <input
          type="search"
          dir="auto"
          value={typed}
          maxLength={200}
          onChange={(event) => setTyped(event.target.value)}
          placeholder={t("findEpisode")}
          aria-label={t("findEpisode")}
          className="h-11 min-w-0 flex-1 rounded-full bg-surface px-5 placeholder:text-ink-soft sm:max-w-64"
        />
        <Button size="sm" onClick={() => setOldestFirst(!oldestFirst)}>
          <ArrowDownUp /> {oldestFirst ? t("oldestFirst") : t("newestFirst")}
        </Button>
      </div>
      {list.isPending ? (
        <RowBones />
      ) : list.isError ? (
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
      {list.hasNextPage ? (
        <div className="mt-6 flex justify-center">
          <Button disabled={list.isFetchingNextPage} onClick={() => void list.fetchNextPage()}>
            {t("showMore")}
          </Button>
        </div>
      ) : null}
    </section>
  );
}

export function Show() {
  const { t } = useText();
  const { show: key = "" } = useParams();
  const page = useQuery({ queryKey: ["show", key], queryFn: () => api.show(key) });
  if (page.isPending)
    return (
      <div className="space-y-8">
        <div className="flex gap-6">
          <Bone className="size-32 sm:size-48" />
          <Bone className="h-32 flex-1" />
        </div>
        <RowBones />
      </div>
    );
  if (page.isError) return <Problem error={page.error} retry={() => void page.refetch()} />;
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
            <ShareButton title={show.title} />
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
      <Episodes key={key} show={show} />
    </>
  );
}
