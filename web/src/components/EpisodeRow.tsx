import { ArrowDownToLine, Check } from "lucide-react";
import { Link } from "react-router-dom";
import { useText } from "@/i18n";
import type { EpisodeCard, ShowCard } from "@/lib/api";
import { nameOf, useDownloads } from "@/lib/downloads";
import { guestPlace, player, usePlayer, type Track } from "@/lib/player";
import { clock } from "@/lib/time";
import { cn } from "@/lib/utils";
import { Beat, Cover, PlayIcon } from "./parts";
import { Button } from "./ui/button";

/** Play or pause of one episode, wherever it stands. */
export function PlayButton({ track, position, look = "plain" }: { track: Track; position?: number; look?: "plain" | "brand" }) {
  const { t } = useText();
  const playing = usePlayer(
    (state) => state.playing && state.track?.episode === track.episode && state.track.showKey === track.showKey,
  );
  const current = usePlayer((state) => state.track?.episode === track.episode && state.track.showKey === track.showKey);
  return (
    <Button
      size="icon"
      look={playing ? "brand" : look}
      aria-label={`${playing ? t("pause") : t("play")}: ${track.title}`}
      onClick={() => (current ? player.toggle() : player.play(track, position))}
    >
      <PlayIcon playing={playing} />
    </Button>
  );
}

export function EpisodeRow({ show, episode }: { show: ShowCard; episode: EpisodeCard }) {
  const { t, date, length } = useText();
  const kept = useDownloads((state) => nameOf({ showKey: show.show_key, episode: episode.id }) in state.kept);
  const playing = usePlayer((state) => state.playing && state.track?.episode === episode.id && state.track.showKey === show.show_key);
  const place = episode.progress ?? guestPlace(show.show_key, episode.id);
  const left = place && !place.done ? (place.duration || episode.seconds) - place.position : 0;
  const track: Track = {
    showKey: show.show_key,
    episode: episode.id,
    title: episode.title,
    showTitle: show.title,
    image: episode.image,
    audio: episode.audio,
  };
  return (
    <li className="flex items-center gap-4 border-b border-line py-3 last:border-0">
      <div className="min-w-0 flex-1">
        <Link to={`/show/${show.show_key}/${episode.id}`} className="block rounded-sm hover:underline">
          <span dir="auto" className={cn("name line-clamp-2 font-medium", place?.done && "text-ink-soft")}>
            {episode.title}
          </span>
        </Link>
        <p className="mt-1 flex flex-wrap items-center gap-x-2 text-sm text-ink-soft">
          {playing ? <Beat /> : null}
          {kept ? <ArrowDownToLine role="img" aria-label={t("downloads")} className="size-4 text-ink" /> : null}
          <span>{date(episode.published)}</span>
          {place?.done ? (
            <span className="flex items-center gap-1">
              <Check className="size-4" /> {t("listened")}
            </span>
          ) : left > 0 ? (
            <span>{t("timeLeft", { time: length(left) })}</span>
          ) : episode.seconds ? (
            <span>{length(episode.seconds)}</span>
          ) : null}
        </p>
      </div>
      <PlayButton track={track} position={place && !place.done ? place.position : undefined} />
    </li>
  );
}

interface CardProps {
  to: string;
  title: string;
  showTitle: string;
  image?: string;
  note?: string;
  track?: Track;
  position?: number;
  duration?: number;
}

/** An episode outside its show's page: with the show's cover and name. */
export function EpisodeCardRow({ to, title, showTitle, image, note, track, position, duration }: CardProps) {
  return (
    <li className="flex items-center gap-4 rounded-md bg-surface p-3">
      <Link to={to} className="flex min-w-0 flex-1 items-center gap-4 rounded-sm">
        <Cover src={image} className="size-16 rounded-sm" />
        <span className="min-w-0 flex-1">
          <span dir="auto" className="name line-clamp-2 font-medium">
            {title}
          </span>
          <span className="mt-0.5 flex gap-2 text-sm text-ink-soft">
            <span dir="auto" className="name truncate">
              {showTitle}
            </span>
            {note ? <span className="shrink-0">{note}</span> : null}
          </span>
          {position && duration ? (
            <span
              dir="ltr"
              className="mt-2 block h-1 overflow-hidden rounded-full bg-surface-strong"
              role="img"
              aria-label={`${clock(position)} / ${clock(duration)}`}
            >
              <span className="block h-full bg-brand" style={{ width: `${Math.min(100, (position / duration) * 100)}%` }} />
            </span>
          ) : null}
        </span>
      </Link>
      {track ? <PlayButton track={track} position={position} look="brand" /> : null}
    </li>
  );
}
