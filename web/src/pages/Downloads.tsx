import { RotateCw, Trash2, X } from "lucide-react";
import { useState } from "react";
import { Link, Navigate } from "react-router-dom";
import { Ring, TROUBLES } from "@/components/Download";
import { PlayButton } from "@/components/EpisodeRow";
import { useParts, More } from "@/components/More";
import { Cover, Notice, Section } from "@/components/parts";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { useText } from "@/i18n";
import { downloads, nameOf, taken, useDownloads, type Loading } from "@/lib/downloads";
import { installed } from "@/lib/install";
import { useOnline } from "@/lib/offline";
import { guestPlace, type Track } from "@/lib/player";
import { keepHere, knownPlace, useKeepLimit, useKeeps } from "@/lib/session";
import { inTelegram } from "@/lib/telegram";

function Row({ track, note, children }: { track: Track; note: React.ReactNode; children: React.ReactNode }) {
  return (
    <li className="flex items-center gap-3 border-b border-line py-3 last:border-0">
      <Link to={`/show/${track.showKey}/${track.episode}`} className="flex min-w-0 flex-1 items-center gap-4 rounded-sm">
        <Cover src={track.image} className="size-14 rounded-sm" />
        <span className="min-w-0 flex-1">
          <span dir="auto" className="name line-clamp-2 font-medium">
            {track.title}
          </span>
          <span dir="auto" className="name block truncate text-sm text-ink-soft">
            {track.showTitle}
          </span>
          <span className="block text-sm text-ink-soft">{note}</span>
        </span>
      </Link>
      {children}
    </li>
  );
}

function Coming({ item }: { item: Loading }) {
  const { t, size } = useText();
  const { track, done, size: whole, trouble } = item;
  const note = trouble ? (
    <span className="text-danger">{t(TROUBLES[trouble])}</span>
  ) : done ? (
    `${size(done)}${whole ? ` / ${size(whole)}` : ""}`
  ) : (
    t("waiting")
  );
  return (
    <Row track={track} note={note}>
      {trouble ? (
        <Button size="icon" aria-label={`${t("retry")}: ${track.title}`} onClick={() => void keepHere(track)}>
          <RotateCw />
        </Button>
      ) : (
        <span className="size-6 shrink-0">
          <Ring done={done} size={whole} />
        </span>
      )}
      <Button look="ghost" size="icon" aria-label={`${t("cancel")}: ${track.title}`} onClick={() => downloads.cancel(nameOf(track))}>
        <X />
      </Button>
    </Row>
  );
}

function placeOf(track: Track): number | undefined {
  const place = guestPlace(track.showKey, track.episode) ?? knownPlace(track);
  return place?.done ? undefined : place?.position;
}

/** What this browser keeps, and how much room it takes. */
export function Downloads() {
  const { t, size } = useText();
  const { ready, kept, loading, room } = useDownloads();
  const limit = useKeepLimit();
  const keeps = useKeeps();
  const online = useOnline();
  const [asking, setAsking] = useState(false);
  const all = Object.values(kept).sort((one, other) => other.at - one.at);
  const coming = Object.values(loading);
  const { shown, more } = useParts(all, 30);
  const used = all.reduce((sum, item) => sum + item.size, 0);
  if (!ready) return null;
  if (!keeps) return <Navigate replace to="/" />;
  return (
    <>
      <title>{`${t("downloads")} – Yourcast`}</title>
      <h1 className="text-3xl font-bold">{t("downloads")}</h1>
      <p className="mt-2 max-w-2xl text-ink-soft">
        {t("downloadsText")}
        {!limit ? null : <span className="mt-2 block text-ink">{t("keepUsed", { used: taken({ kept, loading }), count: limit })}</span>}
      </p>
      <div className="mb-8">
        {installed || inTelegram ? null : (
          <Link to="/install" className="inline-flex min-h-11 items-center text-link underline">
            {t("installTitle")}
          </Link>
        )}
      </div>
      {!all.length && !coming.length ? (
        <Notice title={t("downloadsEmpty")} text={t(online ? "downloadsEmptyText" : "downloadsEmptyOffline")}>
          {online ? (
            <Button asChild look="brand">
              <Link to="/search">{t("findShow")}</Link>
            </Button>
          ) : null}
        </Notice>
      ) : null}
      {coming.length ? (
        <ul className="mb-8">
          {coming.map((item) => (
            <Coming key={nameOf(item.track)} item={item} />
          ))}
        </ul>
      ) : null}
      {all.length ? (
        <Section
          title={room === null ? size(used) : t("storage", { used: size(used), room: size(room) })}
          action={
            <Button size="sm" look="danger" onClick={() => setAsking(true)}>
              {t("removeAll")}
            </Button>
          }
        >
          <ul>
            {shown.map((item) => (
              <Row key={nameOf(item)} track={item} note={size(item.size)}>
                <Button
                  look="ghost"
                  size="icon"
                  aria-label={`${t("removeKept")}: ${item.title}`}
                  onClick={() => void downloads.remove([nameOf(item)])}
                >
                  <Trash2 />
                </Button>
                <PlayButton track={item} position={placeOf(item)} />
              </Row>
            ))}
          </ul>
          {more ? <More onMore={more} /> : null}
        </Section>
      ) : null}
      <Dialog open={asking} onOpenChange={setAsking} title={t("removeAllTitle")}>
        <div className="mt-6 flex justify-end gap-2">
          <Button onClick={() => setAsking(false)}>{t("cancel")}</Button>
          <Button
            look="danger"
            onClick={() => {
              void downloads.remove(Object.keys(kept));
              setAsking(false);
            }}
          >
            {t("removeAll")}
          </Button>
        </div>
      </Dialog>
    </>
  );
}
