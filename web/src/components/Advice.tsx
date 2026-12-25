import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import { toast } from "sonner";
import { useText } from "@/i18n";
import type { Advised } from "@/lib/api";
import { notInterested, trackOfAdvice, useSeen } from "@/lib/advice";
import { buzz } from "@/lib/telegram";
import { cn } from "@/lib/utils";
import { FollowButton, FollowPlus } from "./actions";
import { PlayButton } from "./EpisodeRow";
import { Cover } from "./parts";
import { Button } from "./ui/button";

/** Why it is advised, in words that are true: the server says which of them are. */
export function useReason() {
  const { t } = useText();
  return ({ reason, because }: Advised) =>
    reason === "because"
      ? t("reasonBecause", { show: because })
      : reason === "genre"
        ? t("reasonGenre", { show: because })
        : reason === "similar"
          ? t("reasonSimilar", { show: because })
          : reason === "popular"
            ? t("popular")
            : "";
}

const New = () => {
  const { t } = useText();
  return <span className="shrink-0 rounded-full bg-brand px-2.5 py-0.5 text-xs font-semibold text-on-brand">{t("adviceNew")}</span>;
};

/** Covers in a row that scrolls sideways. `shows`: a show each, followed at once by its plus; else an episode to play. */
export function AdviceShelf({ items, fresh, shows }: { items: Advised[]; fresh?: number; shows?: boolean }) {
  return (
    <ul className="-mx-(--page-gutter) flex gap-3 overflow-x-auto px-(--page-gutter) pb-2">
      {items.map((item, index) => (
        <ShelfCard key={item.show.show_key} item={item} look={shows ? "show" : index < (fresh ?? 0) ? "new" : "seen"} />
      ))}
    </ul>
  );
}

function ShelfCard({ item, look }: { item: Advised; look: "show" | "new" | "seen" }) {
  const card = useSeen<HTMLLIElement>(item.show.show_key, look === "new");
  const track = trackOfAdvice(item);
  const show = `/show/${item.show.show_key}`;
  return (
    <li ref={card} className="w-36 shrink-0 sm:w-40">
      <div className="relative">
        <Link to={look === "show" ? show : `${show}/${item.episode}`} tabIndex={-1} aria-hidden className="block">
          <Cover src={item.show.image} className={cn("w-full transition duration-200 active:scale-95", look === "seen" && "opacity-60 grayscale")} />
        </Link>
        {look === "new" ? (
          <span className="pointer-events-none absolute start-2 top-2 flex">
            <New />
          </span>
        ) : null}
        <span className="absolute end-2 bottom-2">
          {look === "show" ? <FollowPlus show={item.show} /> : track ? <PlayButton track={track} look="brand" /> : null}
        </span>
      </div>
      <Link to={look === "show" ? show : `${show}/${item.episode}`} className="mt-2 block rounded-sm hover:underline">
        <span dir="auto" className={cn("name line-clamp-2 font-medium", look === "seen" && "text-ink-soft")}>
          {look === "show" ? item.show.title : item.title}
        </span>
      </Link>
      <p dir="auto" className="name line-clamp-1 text-sm text-ink-soft">
        {look === "show" ? item.show.author : item.show.title}
      </p>
    </li>
  );
}

/** One advised episode with everything to do about it. */
export function AdviceRow({ item, fresh }: { item: Advised; fresh: boolean }) {
  const { t, date, length } = useText();
  const queries = useQueryClient();
  const reason = useReason();
  const [followed, setFollowed] = useState(false);
  const card = useSeen<HTMLLIElement>(item.show.show_key, fresh);
  const track = trackOfAdvice(item);
  const show = `/show/${item.show.show_key}`;
  const hide = useMutation({
    mutationFn: () => notInterested(queries, item.show.show_key),
    onMutate: () => buzz("choice"),
    onSuccess: () => toast(t("notInterestedDone")),
  });
  return (
    <li ref={card} className="border-b border-line py-4 last:border-0">
      <div className="flex items-center gap-4">
        <Link to={show} tabIndex={-1} aria-hidden className={cn("shrink-0", !fresh && "opacity-60 grayscale")}>
          <Cover src={item.show.image} className="size-20" />
        </Link>
        <div className="min-w-0 flex-1">
          <p className="flex items-center gap-2 text-sm text-ink-soft">
            <Link to={show} dir="auto" className="name truncate hover:underline">
              {item.show.title}
            </Link>
            {fresh ? <New /> : null}
          </p>
          <Link to={`${show}/${item.episode}`} className="mt-0.5 block rounded-sm hover:underline">
            <span dir="auto" className={cn("name line-clamp-2 font-medium", !fresh && "text-ink-soft")}>
              {item.title}
            </span>
          </Link>
          <p className="mt-0.5 flex flex-wrap gap-x-2 text-sm text-ink-soft">
            {item.published ? <span>{date(item.published)}</span> : null}
            {item.seconds ? <span>{length(item.seconds)}</span> : null}
          </p>
        </div>
        {track ? <PlayButton track={track} look={fresh ? "brand" : "plain"} /> : null}
      </div>
      <p dir="auto" className="mt-2 text-sm text-ink-soft">
        {reason(item)}
      </p>
      <div className="mt-2 flex flex-wrap gap-2">
        <FollowButton show={item.show} followed={followed} size="sm" look="plain" onChange={setFollowed} source="for_you" />
        <Button size="sm" look="ghost" className="text-ink-soft" disabled={hide.isPending} onClick={() => hide.mutate()}>
          {t("notInterested")}
        </Button>
      </div>
    </li>
  );
}
