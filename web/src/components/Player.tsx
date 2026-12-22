import { ChevronDown, FastForward, LoaderCircle, Moon, Pause, Play, Rewind } from "lucide-react";
import { Dialog as Radix } from "radix-ui";
import { useEffect, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { useText } from "@/i18n";
import { player, SLEEP_MINUTES, SPEEDS, usePlayer } from "@/lib/player";
import { clock } from "@/lib/time";
import { cn } from "@/lib/utils";
import { Cover } from "./parts";
import { Button } from "./ui/button";
import { Choice } from "./ui/choice";
import { Slider } from "./ui/slider";

function Toggle({ size = "icon" }: { size?: "icon" | "big" }) {
  const { t } = useText();
  const playing = usePlayer((state) => state.playing);
  const waiting = usePlayer((state) => state.waiting);
  return (
    <Button look="brand" size={size} aria-label={playing ? t("pause") : t("play")} aria-busy={waiting} onClick={player.toggle}>
      {waiting ? <LoaderCircle className="animate-spin" /> : playing ? <Pause fill="currentColor" /> : <Play fill="currentColor" />}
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
  const [dragged, setDragged] = useState<number | null>(null);
  const shown = dragged ?? time;
  const slider = (
    <Slider
      value={time}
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

function Failed() {
  const { t } = useText();
  const failed = usePlayer((state) => state.failed);
  const track = usePlayer((state) => state.track);
  if (!failed || !track) return null;
  return (
    <p role="alert" className="text-sm text-danger">
      {t("playError")}{" "}
      <a href={track.audio} target="_blank" rel="noopener noreferrer" className="underline">
        {t("openFile")}
      </a>
    </p>
  );
}

/** Over the whole screen: on a phone the bar opens it. */
function FullPlayer() {
  const { t } = useText();
  const track = usePlayer((state) => state.track);
  const expanded = usePlayer((state) => state.expanded);
  const { pathname } = useLocation();
  useEffect(() => player.expand(false), [pathname]);
  if (!track) return null;
  return (
    <Radix.Root open={expanded} onOpenChange={player.expand}>
      <Radix.Portal>
        <Radix.Content
          aria-describedby=""
          className="fixed inset-0 z-40 flex flex-col overflow-y-auto bg-paper px-6 pt-[calc(var(--tg-viewport-content-safe-area-inset-top,0px)+max(0.75rem,env(safe-area-inset-top)))] pb-[max(1.5rem,env(safe-area-inset-bottom))]"
        >
          <Radix.Title className="sr-only">{t("player")}</Radix.Title>
          <Radix.Close asChild>
            <Button look="ghost" size="icon" aria-label={t("close")} className="-ms-2">
              <ChevronDown />
            </Button>
          </Radix.Close>
          <div className="mx-auto flex w-full max-w-md flex-1 flex-col justify-center gap-6">
            <Cover src={track.image} className="mx-auto w-full max-w-[min(20rem,45dvh)] rounded-lg" />
            <div className="text-center">
              <Link to={`/show/${track.showKey}/${track.episode}`} dir="auto" className="line-clamp-3 text-xl font-semibold hover:underline">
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
    <aside aria-label={t("player")} className={cn("border-t border-line bg-paper", className)}>
      <span dir="ltr" className="block h-0.5 bg-surface-strong lg:hidden">
        <span className="block h-full bg-brand" style={{ width: `${duration ? (time / duration) * 100 : 0}%` }} />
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
