import { useQuery } from "@tanstack/react-query";
import { ChevronDown, FastForward, FileMusic, Moon, Rewind } from "lucide-react";
import { Dialog as Radix } from "radix-ui";
import { useEffect, useRef, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { useText } from "@/i18n";
import { api } from "@/lib/api";
import { useOnline } from "@/lib/offline";
import { player, SLEEP_MINUTES, SPEEDS, usePlayer } from "@/lib/player";
import { useKeeps, useMe } from "@/lib/session";
import { buzz, openTelegram } from "@/lib/telegram";
import { clock } from "@/lib/time";
import { cn } from "@/lib/utils";
import { SendButton } from "./actions";
import { Cover, PlayIcon } from "./parts";
import { Button } from "./ui/button";
import { Choice } from "./ui/choice";
import { Slider } from "./ui/slider";

function Toggle({ size = "icon" }: { size?: "icon" | "big" }) {
  const { t } = useText();
  const playing = usePlayer((state) => state.playing);
  const waiting = usePlayer((state) => state.waiting);
  const press = () => {
    buzz("tap");
    player.toggle();
  };
  return (
    <Button look="brand" size={size} aria-label={playing ? t("pause") : t("play")} aria-busy={waiting} onClick={press}>
      <PlayIcon playing={playing} />
    </Button>
  );
}

function Skip({ seconds }: { seconds: number }) {
  const { t } = useText();
  return (
    <Button look="ghost" size="icon" aria-label={t(seconds < 0 ? "skipBack" : "skipForward")} onClick={() => player.skip(seconds)}>
      {seconds < 0 ? <Rewind /> : <FastForward />}
    </Button>
  );
}

function Seek({ wide }: { wide?: boolean }) {
  const { t } = useText();
  const time = usePlayer((state) => state.time);
  const duration = usePlayer((state) => state.duration);
  const buffered = usePlayer((state) => state.buffered);
  const [dragged, setDragged] = useState<number | null>(null);
  const shown = dragged ?? time;
  const slider = (
    <Slider
      value={time}
      ready={buffered}
      max={duration}
      label={t("position")}
      valueText={`${clock(shown)} / ${clock(duration)}`}
      onCommit={player.seek}
      onDrag={setDragged}
    />
  );
  const from = <span className="shrink-0 text-sm whitespace-nowrap text-ink-soft tabular-nums">{clock(shown)}</span>;
  const to = <span className="shrink-0 text-sm whitespace-nowrap text-ink-soft tabular-nums">{duration ? `-${clock(duration - shown)}` : ""}</span>;
  return wide ? (
    <div dir="ltr">
      {slider}
      <div className="mt-1 flex justify-between">
        {from}
        {to}
      </div>
    </div>
  ) : (
    <div dir="ltr" className="flex items-center gap-3">
      {from}
      {slider}
      {to}
    </div>
  );
}

function Speed() {
  const { t } = useText();
  const speed = usePlayer((state) => state.speed);
  return (
    <Choice
      label={t("speed")}
      value={String(speed)}
      options={SPEEDS.map((value) => ({ value: String(value), text: `${value}×` }))}
      onChange={(value) => player.setSpeed(Number(value))}
    />
  );
}

function SleepTimer() {
  const { t, length } = useText();
  const sleep = usePlayer((state) => state.sleep);
  const [chosen, setChosen] = useState("off");
  return (
    <Choice
      label={t("sleepTimer")}
      icon={<Moon />}
      shown={sleep ? undefined : t("sleepTimer")}
      value={sleep ? chosen : "off"}
      options={[
        { value: "off", text: t("sleepOff") },
        ...SLEEP_MINUTES.map((minutes) => ({ value: String(minutes), text: length(minutes * 60) })),
      ]}
      onChange={(next) => {
        setChosen(next);
        player.setSleep(next === "off" ? null : { until: Date.now() + Number(next) * 60_000 });
      }}
    />
  );
}

/** The file does not come from its host. The bot gets it by its own way: to a chat it knows at once, else by its link. */
function Failed() {
  const { t } = useText();
  const failed = usePlayer((state) => state.failed);
  const slow = usePlayer((state) => state.slow);
  const track = usePlayer((state) => state.track);
  const online = useOnline();
  const keeps = useKeeps();
  const { data: me } = useMe();
  const { data: page } = useQuery({
    queryKey: ["episode", track?.showKey, track?.episode],
    queryFn: () => api.episode(track!.showKey, track!.episode),
    enabled: track !== null && online && (failed || slow),
  });
  if (!track || !(failed || slow)) return null;
  if (!online)
    return failed ? (
      <p role="alert" className="text-sm text-ink-soft">
        {t(keeps ? "playOffline" : "errorNetwork")}
      </p>
    ) : null;
  return (
    <div role="alert" className="flex flex-wrap items-center justify-center gap-x-4 gap-y-2 text-sm lg:justify-start">
      {failed ? (
        <p className="text-danger">
          {t("playError")}{" "}
          <a href={track.audio} target="_blank" rel="noopener noreferrer" className="underline">
            {t("openFile")}
          </a>
        </p>
      ) : (
        <p className="text-ink-soft">{t("playSlow")}</p>
      )}
      {!page ? null : me?.chat ? (
        <SendButton page={page} />
      ) : (
        <Button look="outline" onClick={() => openTelegram(page.share)}>
          <FileMusic /> {t("send")}
        </Button>
      )}
    </div>
  );
}

const FOLD = 90; // so many pixels down fold the player away

/** Over the whole screen: on a phone the bar opens it. What plays is always in reach: on a low screen (a browser's own
    bars, a phone on its side) the cover gives way, never the buttons. */
function FullPlayer() {
  const { t } = useText();
  const track = usePlayer((state) => state.track);
  const expanded = usePlayer((state) => state.expanded);
  const { pathname } = useLocation();
  const playing = usePlayer((state) => state.playing);
  const from = useRef(0);
  const [held, setHeld] = useState(false);
  const [pulled, setPulled] = useState(0);
  useEffect(() => player.expand(false), [pathname]);
  if (!track) return null;
  const drop = () => {
    setHeld(false);
    if (pulled > FOLD) player.expand(false); // it goes on down from under the finger
    else setPulled(0);
  };
  return (
    <Radix.Root open={expanded} onOpenChange={player.expand}>
      <Radix.Portal>
        <Radix.Content
          aria-describedby=""
          onCloseAutoFocus={() => setPulled(0)}
          style={{ translate: `0 ${pulled}px` }}
          className={cn(
            held || "transition-[translate] duration-200",
            "data-[state=closed]:animate-sheet-out data-[state=open]:animate-sheet-in fixed inset-x-0 top-0 z-40 flex h-dvh flex-col overflow-hidden bg-paper px-6 pt-[calc(var(--top-inset)+0.5rem)] pb-[max(1rem,var(--bottom-inset))]",
          )}
        >
          <Radix.Title className="sr-only">{t("player")}</Radix.Title>
          <Radix.Close asChild>
            <Button look="ghost" size="icon" aria-label={t("close")} className="-ms-2 low:absolute low:z-10">
              <ChevronDown />
            </Button>
          </Radix.Close>
          <div className="mx-auto flex min-h-0 w-full max-w-md flex-1 flex-col justify-center gap-[clamp(0.5rem,2.5dvh,1.5rem)] low:max-w-3xl low:flex-row low:items-center low:gap-10">
            <div
              className="@container-size flex max-h-80 min-h-16 flex-1 touch-none items-center justify-center low:h-full low:max-h-none low:flex-none low:basis-2/5"
              onPointerDown={(event) => {
                from.current = event.clientY;
                setHeld(true);
                event.currentTarget.setPointerCapture(event.pointerId);
              }}
              onPointerMove={(event) => held && setPulled(Math.max(0, event.clientY - from.current))}
              onPointerUp={drop}
              onPointerCancel={drop}
            >
              <Cover src={track.image} className={cn(
                  "pointer-events-none w-[min(100cqw,100cqh)] rounded-lg transition-transform duration-300",
                  playing || "scale-90",
                )}
              />
            </div>
            <div className="flex flex-col gap-[clamp(0.5rem,2.5dvh,1.5rem)] low:min-w-0 low:flex-1">
              <div className="text-center">
                <Link to={`/show/${track.showKey}/${track.episode}`} dir="auto" className="line-clamp-2 text-xl font-semibold hover:underline low:line-clamp-1">
                  {track.title}
                </Link>
                <Link to={`/show/${track.showKey}`} dir="auto" className="mt-1 block truncate text-ink-soft hover:underline">
                  {track.showTitle}
                </Link>
              </div>
              <Seek wide />
              <div dir="ltr" className="flex items-center justify-center gap-6">
                <Skip seconds={-15} />
                <Toggle size="big" />
                <Skip seconds={30} />
              </div>
              <Failed />
              <div className="flex justify-center gap-3">
                <Speed />
                <SleepTimer />
              </div>
            </div>
          </div>
        </Radix.Content>
      </Radix.Portal>
    </Radix.Root>
  );
}

/** The bar at the bottom of every screen once something has been played. */
export function PlayerBar({ className }: { className?: string }) {
  const { t } = useText();
  const track = usePlayer((state) => state.track);
  const time = usePlayer((state) => state.time);
  const duration = usePlayer((state) => state.duration);
  if (!track) return null;
  return (
    <aside aria-label={t("player")} className={cn("animate-enter border-t border-line bg-paper", className)}>
      <span dir="ltr" className="block h-0.5 bg-surface-strong lg:hidden">
        <span className="block h-full bg-brand transition-[width] duration-300 ease-linear" style={{ width: `${duration ? (time / duration) * 100 : 0}%` }} />
      </span>
      <div className="flex min-h-(--player-height) items-center gap-4 px-(--page-gutter) lg:grid lg:grid-cols-[minmax(0,1fr)_minmax(0,1.4fr)_minmax(0,1fr)]">
        <button
          type="button"
          aria-label={`${t("openPlayer")}: ${track.title}`}
          onClick={() => player.expand(true)}
          className="flex min-w-0 flex-1 items-center gap-3 rounded-sm text-start"
        >
          <Cover src={track.image} className="size-12 rounded-sm" />
          <span className="min-w-0">
            <span dir="auto" className="name block truncate font-medium">
              {track.title}
            </span>
            <span dir="auto" className="name block truncate text-sm text-ink-soft">
              {track.showTitle}
            </span>
          </span>
        </button>
        <div className="hidden lg:block">
          <div dir="ltr" className="flex items-center justify-center gap-2">
            <Skip seconds={-15} />
            <Toggle />
            <Skip seconds={30} />
          </div>
          <Seek />
        </div>
        <div className="hidden justify-end gap-2 lg:flex">
          <Speed />
          <SleepTimer />
        </div>
        <div className="lg:hidden">
          <Toggle />
        </div>
      </div>
      <div className="px-(--page-gutter) pb-2 empty:hidden">
        <Failed />
      </div>
      <FullPlayer />
    </aside>
  );
}
