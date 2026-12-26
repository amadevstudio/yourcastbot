import { keepPreviousData, useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { Star } from "lucide-react";
import { Link, useSearchParams } from "react-router-dom";
import { More } from "@/components/More";
import { Cover, Notice, Problem, RowBones } from "@/components/parts";
import { Button } from "@/components/ui/button";
import { Choice } from "@/components/ui/choice";
import { useText } from "@/i18n";
import { api } from "@/lib/api";
import { useKeptScroll } from "@/lib/back";

/** The bot's charts: by the marks its listeners give, everyone's or of one language, by topic. */
export function Top() {
  const { t, count, language } = useText();
  const [params, setParams] = useSearchParams();
  const topics = useKeptScroll("topics");
  const own = params.get("own") === "1";
  const genre = Number(params.get("genre")) || 0;
  const choose = (next: { own?: boolean; genre?: number }) => {
    const [whose, topic] = [next.own ?? own, next.genre ?? genre];
    setParams({ ...(whose ? { own: "1" } : {}), ...(topic ? { genre: String(topic) } : {}) }, { replace: true });
  };
  const genres = useQuery({
    queryKey: ["genres", language, own],
    queryFn: () => api.genres(language, own),
    staleTime: 60 * 60_000,
    placeholderData: keepPreviousData,
  });
  const list = useInfiniteQuery({
    queryKey: ["top", language, own, genre],
    queryFn: ({ pageParam }) => api.top(language, own, genre, pageParam),
    initialPageParam: 1,
    getNextPageParam: (last, _, page) => (last.more ? page + 1 : undefined),
    staleTime: 10 * 60_000,
  });
  const shows = list.data?.pages.flatMap((page) => page.shows) ?? [];
  return (
    <>
      <title>{`${t("top")} – Yourcast`}</title>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-3xl font-bold">{t("top")}</h1>
        <Choice
          label={t("topWhose")}
          value={own ? "own" : "all"}
          options={[
            { value: "all", text: t("topEveryone") },
            { value: "own", text: t("topOwn") },
          ]}
          onChange={(value) => choose({ own: value === "own", genre: 0 })}
        />
      </div>
      <p className="mt-2 text-ink-soft">{t("topText")}</p>
      <ul ref={topics} className="-mx-(--page-gutter) mt-4 mb-6 flex gap-2 overflow-x-auto px-(--page-gutter) pb-2">
        {[{ id: 0, name: t("topAll") }, ...(genres.data ?? [])].map((item) => (
          <li key={item.id} className="shrink-0 whitespace-nowrap">
            <Button size="sm" look={item.id === genre ? "brand" : "plain"} aria-pressed={item.id === genre} onClick={() => choose({ genre: item.id })}>
              {item.name}
            </Button>
          </li>
        ))}
      </ul>
      {list.isPending ? (
        <RowBones rows={8} />
      ) : list.isLoadingError ? (
        <Problem error={list.error} retry={() => void list.refetch()} />
      ) : !shows.length ? (
        <Notice title={t("topEmpty")} />
      ) : (
        <ol className="grid grid-cols-1 gap-x-8 md:grid-cols-2">
          {shows.map((show, index) => (
            <li key={show.show_key} className="border-b border-line">
              <Link to={`/show/${show.show_key}`} className="flex items-center gap-4 rounded-sm py-3">
                <span className="min-w-9 shrink-0 text-center text-lg font-semibold whitespace-nowrap text-ink-soft tabular-nums">{index + 1}</span>
                <Cover src={show.image} className="size-16 rounded-sm" />
                <span className="min-w-0 flex-1">
                  <span dir="auto" className="name line-clamp-2 font-medium">
                    {show.title}
                  </span>
                  {show.author ? (
                    <span dir="auto" className="name block truncate text-sm text-ink-soft">
                      {show.author}
                    </span>
                  ) : null}
                  <span className="mt-0.5 flex items-center gap-1 text-sm text-ink-soft">
                    <Star aria-hidden className="size-4 fill-brand text-brand" />
                    <span className="font-medium text-ink">{show.rate}</span> {count("voteCount", show.votes)}
                  </span>
                </span>
              </Link>
            </li>
          ))}
        </ol>
      )}
      {list.hasNextPage ? <More busy={list.isFetchingNextPage} onMore={() => void list.fetchNextPage()} /> : null}
    </>
  );
}
