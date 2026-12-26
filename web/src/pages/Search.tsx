import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Search as SearchIcon, X } from "lucide-react";
import { useEffect, useState } from "react";
import { Navigate, useSearchParams } from "react-router-dom";
import { FollowFeed } from "@/components/actions";
import { EpisodeCardRow } from "@/components/EpisodeRow";
import { More, useParts } from "@/components/More";
import { Cover, GridBones, Notice, Problem, Section, ShowGrid } from "@/components/parts";
import { Button } from "@/components/ui/button";
import { useText } from "@/i18n";
import { api, type FoundEpisode, type ShowCard } from "@/lib/api";
import { useKept } from "@/lib/back";
import { cn } from "@/lib/utils";

const PAUSE = 400; // a search goes once the typing stops

function FoundShows({ shows }: { shows: ShowCard[] }) {
  const { shown, more } = useParts(shows, 24);
  return (
    <>
      <ShowGrid shows={shown} />
      {more ? <More onMore={more} /> : null}
    </>
  );
}

const FEW = 3; // on a phone; a wide screen has two in a row, so one more there

/** The first few: the shows under them are what most came for. The rest by a tap, in place. */
function FoundEpisodes({ episodes, few }: { episodes: FoundEpisode[]; few: boolean }) {
  const { t } = useText();
  const [opened, setOpened] = useKept("all episodes", false);
  const all = opened || !few || episodes.length <= FEW;
  return (
    <>
      <ul className={cn("grid grid-cols-1 gap-3 md:grid-cols-2", !all && "max-md:[&>:nth-child(n+4)]:hidden")}>
        {(all ? episodes : episodes.slice(0, FEW + 1)).map((item) => (
          <EpisodeCardRow
            key={item.episode}
            to={`/show/${item.show_key}/${item.episode}`}
            title={item.title}
            showTitle={item.show_title}
            image={item.image}
          />
        ))}
      </ul>
      {all ? null : (
        <div className={cn("mt-4 flex justify-center", episodes.length === FEW + 1 && "md:hidden")}>
          <Button onClick={() => setOpened(true)}>{t("showMore")}</Button>
        </div>
      )}
    </>
  );
}

export function Search() {
  const { t } = useText();
  const [params, setParams] = useSearchParams();
  const asked = params.get("q") ?? "";
  const [typed, setTyped] = useState(asked);
  useEffect(() => {
    const next = typed.trim();
    if (next === asked) return;
    const timer = setTimeout(() => setParams(next ? { q: next } : {}, { replace: true }), PAUSE);
    return () => clearTimeout(timer);
  }, [typed, asked, setParams]);
  const found = useQuery({
    queryKey: ["search", asked],
    queryFn: () => api.search(asked),
    enabled: asked.length > 1,
    placeholderData: keepPreviousData,
    staleTime: 10 * 60_000,
    gcTime: 60 * 60_000, // Back from an episode finds the answer, however long it was listened to
  });
  const link = /^https?:/.test(asked);
  const data = asked.length > 1 ? found.data : undefined;
  if (data?.open && !found.isPlaceholderData)
    return <Navigate replace to={`/show/${data.open.show}${data.open.episode ? "/" + data.open.episode : ""}`} />;
  return (
    <>
      <title>{`${asked || t("search")} – Yourcast`}</title>
      <h1 className="sr-only">{t("search")}</h1>
      <form
        role="search"
        onSubmit={(event) => {
          event.preventDefault();
          setParams(typed.trim() ? { q: typed.trim() } : {}, { replace: true });
        }}
        className="relative"
      >
        <SearchIcon aria-hidden className="pointer-events-none absolute start-4 top-1/2 size-5 -translate-y-1/2 text-ink-soft" />
        <input
          type="search"
          autoFocus={!asked} // back to what was found, not to the keyboard over it
          dir="auto"
          enterKeyHint="search"
          value={typed}
          maxLength={600}
          onChange={(event) => setTyped(event.target.value)}
          placeholder={t("searchPlaceholder")}
          aria-label={t("searchPlaceholder")}
          className="h-13 w-full rounded-full bg-surface ps-12 pe-14 text-lg outline-offset-0 placeholder:text-ink-soft [&::-webkit-search-cancel-button]:hidden"
        />
        {typed ? (
          <Button look="ghost" size="icon" aria-label={t("clear")} onClick={() => setTyped("")} className="absolute end-1 top-1">
            <X />
          </Button>
        ) : null}
      </form>
      <div className={cn("mt-8", found.isPlaceholderData && "opacity-60")} aria-busy={found.isFetching}>
        {asked.length < 2 ? (
          <p className="mx-auto max-w-md py-10 text-center text-ink-soft">{t("searchHint")}</p>
        ) : found.isPending ? (
          <GridBones />
        ) : found.isLoadingError ? (
          <Problem error={found.error} retry={() => void found.refetch()} />
        ) : data?.feed ? (
          <div className="mx-auto flex max-w-md flex-col items-center gap-3 text-center">
            <Cover src={data.feed.image} className="size-40 rounded-md" />
            <h2 dir="auto" className="text-center text-2xl font-bold text-balance wrap-anywhere">
              {data.feed.title}
            </h2>
            {data.feed.author ? (
              <p dir="auto" className="text-center text-ink-soft">
                {data.feed.author}
              </p>
            ) : null}
            <p className="mb-2">{t("feedNote")}</p>
            <FollowFeed url={asked} />
          </div>
        ) : !data?.shows.length && !data?.episodes.length ? (
          <Notice
            title={link ? t("notFound") : t("nothingFound", { q: asked })}
            text={link ? t("linkUnknown") : t("nothingFoundText")}
          />
        ) : (
          <>
            {data.episodes.length ? (
              <Section title={t("episodes")}>
                <FoundEpisodes key={asked} episodes={data.episodes} few={data.shows.length > 0} />
              </Section>
            ) : null}
            {data.shows.length ? (
              <Section title={t("shows")}>
                <FoundShows key={asked} shows={data.shows} />
              </Section>
            ) : null}
          </>
        )}
      </div>
    </>
  );
}
