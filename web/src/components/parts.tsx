import { ArrowDownToLine, Pause, Play, Podcast, WifiOff } from "lucide-react";
import { useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { useText } from "@/i18n";
import { ApiError, type Line, type ShowCard } from "@/lib/api";
import { useKept } from "@/lib/back";
import { useOnline } from "@/lib/offline";
import { useKeeps } from "@/lib/session";
import { pieces } from "@/lib/time";
import { cn } from "@/lib/utils";
import { Button } from "./ui/button";

/** A cover from the show's own host: gone or slow, it is a mark in its place, never a broken picture. */
export function Cover({ src, className }: { src?: string; className?: string }) {
  const [failed, setFailed] = useState<string | null>(null);
  const box = cn("aspect-square shrink-0 overflow-hidden rounded-md bg-surface-strong", className);
  if (!src || failed === src)
    return (
      <div className={cn(box, "flex items-center justify-center text-ink-soft")}>
        <Podcast className="size-2/5" aria-hidden />
      </div>
    );
  return (
    <span className={cn(box, "block")}>
      <img
        // one the browser has already is there at once; another comes up when it is here whole
        ref={(image) => {
          if (image?.complete) image.dataset.here = "";
        }}
        onLoad={(event) => (event.currentTarget.dataset.here = "")}
        src={src}
        alt=""
        loading="lazy"
        decoding="async"
        referrerPolicy="no-referrer"
        onError={() => setFailed(src)}
        className="size-full object-cover opacity-0 transition-opacity duration-300 data-here:opacity-100"
      />
    </span>
  );
}

export function Section({ title, action, children }: { title: string; action?: ReactNode; children: ReactNode }) {
  return (
    <section className="mt-10 animate-fade-in first:mt-0">
      <div className="mb-4 flex items-center justify-between gap-4">
        <h2 className="text-xl font-semibold">{title}</h2>
        {action}
      </div>
      {children}
    </section>
  );
}

export function ShowGrid({ shows }: { shows: ShowCard[] }) {
  return (
    <ul className="grid grid-cols-2 gap-x-4 gap-y-6 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-6">
      {shows.map((show) => (
        <li key={show.show_key}>
          <Link to={`/show/${show.show_key}`} className="group block rounded-md">
            <Cover src={show.image} className="w-full transition duration-200 group-active:scale-95" />
            <p dir="auto" className="name mt-2 line-clamp-2 font-medium group-hover:underline">
              {show.title}
            </p>
            {show.author ? (
              <p dir="auto" className="name line-clamp-1 text-sm text-ink-soft">
                {show.author}
              </p>
            ) : null}
          </Link>
        </li>
      ))}
    </ul>
  );
}

export const Bone = ({ className }: { className?: string }) => (
  <div className={cn("animate-pulse rounded-md bg-surface", className)} />
);

export function GridBones() {
  const { t } = useText();
  return (
    <div
      role="status"
      aria-label={t("loading")}
      className="grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-6"
    >
      {Array.from({ length: 6 }, (_, index) => (
        <Bone key={index} className="aspect-square" />
      ))}
    </div>
  );
}

export function RowBones({ rows = 5 }: { rows?: number }) {
  const { t } = useText();
  return (
    <div role="status" aria-label={t("loading")} className="space-y-3">
      {Array.from({ length: rows }, (_, index) => (
        <Bone key={index} className="h-20" />
      ))}
    </div>
  );
}

export function Notice({ title, text, children }: { title: string; text?: string; children?: ReactNode }) {
  return (
    <div className="mx-auto flex max-w-md flex-col items-center gap-3 py-16 text-center">
      <p className="text-xl font-semibold">{title}</p>
      {text ? <p className="text-ink-soft">{text}</p> : null}
      {children}
    </div>
  );
}

export function useProblem() {
  const { t } = useText();
  return (error: unknown): string => {
    const status = error instanceof ApiError ? error.status : -1;
    if (status === 0) return t("errorNetwork");
    if (status === 429) return t("errorSlow");
    if (status === 410) return t("showClosed");
    if (status === 503) return t("errorShow");
    return t("errorServer");
  };
}

/** What was never opened with a network. It comes by itself when there is one (session.ts), so nothing to try again. */
function NoNetwork() {
  const { t } = useText();
  const keeps = useKeeps();
  return (
    <div className="mx-auto flex max-w-xs flex-col items-center gap-5 py-14 text-center">
      <span className="flex size-20 items-center justify-center rounded-full bg-surface text-ink-soft">
        <WifiOff aria-hidden className="size-9" />
      </span>
      <p className="text-xl font-semibold text-balance">{t("opensOnline")}</p>
      {keeps ? (
        <Button asChild look="brand">
          <Link to="/downloads">
            <ArrowDownToLine /> {t("downloads")}
          </Link>
        </Button>
      ) : null}
    </div>
  );
}

export function Problem({ error, retry }: { error: unknown; retry: () => void }) {
  const { t } = useText();
  const problem = useProblem();
  const online = useOnline();
  if (!online && error instanceof ApiError && error.status === 0) return <NoNetwork />;
  if (error instanceof ApiError && (error.status === 404 || error.status === 422))
    return (
      <Notice title={t("notFound")} text={t("notFoundText")}>
        <Button asChild look="brand">
          <Link to="/search">{t("findShow")}</Link>
        </Button>
      </Notice>
    );
  // a show without a public feed: trying again brings nothing
  if (error instanceof ApiError && error.status === 410)
    return (
      <Notice title={t("showClosed")} text={t("showClosedText")}>
        <Button asChild look="brand">
          <Link to="/search">{t("findShow")}</Link>
        </Button>
      </Notice>
    );
  return (
    <Notice title={problem(error)}>
      <Button look="brand" onClick={retry}>
        {t("retry")}
      </Button>
    </Notice>
  );
}

/** A show's text: plain spans and links, a time in it plays from there. */
export function RichText({
  lines,
  length = 0,
  onTime,
}: {
  lines: Line[];
  length?: number;
  onTime?: (at: number) => void;
}) {
  return (
    <div dir="auto" className="space-y-3 leading-relaxed">
      {lines.map((line, index) => (
        <p key={index} dir="auto">
          {line.map((span, at) =>
            span.href ? (
              <a
                key={at}
                href={span.href}
                target="_blank"
                rel="noopener noreferrer nofollow"
                className="text-link underline"
              >
                {span.text}
              </a>
            ) : (
              <Timed key={at} text={span.text} length={length} onTime={onTime} />
            ),
          )}
        </p>
      ))}
    </div>
  );
}

export function Timed({ text, length, onTime }: { text: string; length: number; onTime?: (at: number) => void }) {
  if (!onTime) return text;
  return pieces(text, length).map((piece, index) =>
    piece.at === undefined ? (
      piece.text
    ) : (
      <button
        key={index}
        type="button"
        onClick={() => onTime(piece.at!)}
        className="font-medium text-link tabular-nums underline"
      >
        {piece.text}
      </button>
    ),
  );
}

/** Play or pause, the change of one into the other seen. */
export function PlayIcon({ playing }: { playing: boolean }) {
  const Icon = playing ? Pause : Play;
  return <Icon key={String(playing)} fill="currentColor" className="animate-tick" />;
}

/** This one is playing now. */
export const Beat = () => (
  <span aria-hidden className="flex h-3.5 items-end gap-0.5">
    {["", "[animation-delay:-0.6s]", "[animation-delay:-0.3s]"].map((delay) => (
      <span key={delay} className={cn("h-full w-0.75 origin-bottom animate-beat rounded-full bg-brand", delay)} />
    ))}
  </span>
);

/** Long text folded to a few lines. One on a page. */
export function Folded({ children, long }: { children: ReactNode; long: boolean }) {
  const { t } = useText();
  const [open, setOpen] = useKept("unfolded", false);
  if (!long) return children;
  return (
    <div>
      <div className={open ? "" : "max-h-36 overflow-hidden mask-b-from-60%"}>{children}</div>
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
        className="mt-2 min-h-11 font-medium text-link"
      >
        {open ? t("readLess") : t("readMore")}
      </button>
    </div>
  );
}

/** What is missing here, and the button that gets it. */
export const Offer = ({ text, children }: { text: ReactNode; children: ReactNode }) => (
  <div className="flex flex-col items-start gap-4 rounded-lg bg-surface p-6">
    <p>{text}</p>
    {children}
  </div>
);
