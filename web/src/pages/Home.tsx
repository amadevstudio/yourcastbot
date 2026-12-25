import { useQuery } from "@tanstack/react-query";
import { Search } from "lucide-react";
import { Link } from "react-router-dom";
import { AdviceShelf } from "@/components/Advice";
import { EpisodeCardRow } from "@/components/EpisodeRow";
import { GridBones, Problem, Section, ShowGrid } from "@/components/parts";
import { Button } from "@/components/ui/button";
import { useText } from "@/i18n";
import { api } from "@/lib/api";
import { useAdvice } from "@/lib/advice";
import { useLibrary } from "@/lib/library";
import { guestPlace, trackOfListening } from "@/lib/player";
import { useMe } from "@/lib/session";

export function Home() {
  const { t, language, date, length } = useText();
  const { data: me } = useMe();
  const signedIn = me?.signed_in === true;
  const listening = useQuery({ queryKey: ["progress"], queryFn: api.progress, enabled: signedIn, staleTime: 0 });
  const library = useLibrary();
  const advice = useAdvice().data;
  // popular ones have a shelf of their own right below
  const advised = advice?.personal ? [...advice.new, ...advice.seen].slice(0, 12) : [];
  const popular = useQuery({ queryKey: ["popular", language], queryFn: () => api.popular(language), staleTime: Infinity });
  const going = (listening.data ?? []).slice(0, 4).map((item) => ({
    ...item,
    position: guestPlace(item.show_key, item.episode)?.position ?? item.position, // listened to without a network
  }));
  const latest = (library.data?.latest ?? []).slice(0, 6);
  return (
    <>
      <title>Yourcast</title>
      {!signedIn ? (
        <header className="mb-10 rounded-lg bg-brand p-6 text-on-brand sm:p-10">
          <h1 className="max-w-2xl text-3xl leading-tight font-bold text-balance sm:text-4xl">{t("welcomeTitle")}</h1>
          <p className="mt-3 text-lg">{t("welcomeText")}</p>
          <Link
            to="/search"
            className="mt-6 flex min-h-12 max-w-xl items-center gap-3 rounded-full bg-paper px-5 text-ink-soft"
          >
            <Search aria-hidden className="size-5" /> {t("searchPlaceholder")}
          </Link>
        </header>
      ) : (
        <h1 className="sr-only">{t("home")}</h1>
      )}
      <div>
      {going.length ? (
        <Section title={t("continueListening")}>
          <ul className="grid grid-cols-1 gap-3 md:grid-cols-2">
            {going.map((item) => (
              <EpisodeCardRow
                key={item.show_key + item.episode}
                to={`/show/${item.show_key}/${item.episode}`}
                title={item.title}
                showTitle={item.show_title}
                image={item.image}
                note={item.duration > item.position ? t("timeLeft", { time: length(item.duration - item.position) }) : undefined}
                track={trackOfListening(item)}
                position={item.position}
                duration={item.duration}
              />
            ))}
          </ul>
        </Section>
      ) : null}
      {latest.length ? (
        <Section
          title={t("newEpisodes")}
          action={
            <Button asChild size="sm">
              <Link to="/library">{t("library")}</Link>
            </Button>
          }
        >
          <ul className="grid grid-cols-1 gap-3 md:grid-cols-2">
            {latest.map((item) => (
              <EpisodeCardRow
                key={item.show_key}
                to={`/show/${item.show_key}/${item.episode}`}
                title={item.title}
                showTitle={item.show_title}
                image={item.image}
                note={date(item.published)}
              />
            ))}
          </ul>
        </Section>
      ) : null}
      {advised.length ? (
        <Section
          title={t("forYou")}
          action={
            <Button asChild size="sm">
              <Link to="/for-you">{t("seeAll")}</Link>
            </Button>
          }
        >
          <AdviceShelf items={advised} fresh={advice?.new.length} />
        </Section>
      ) : null}
      {popular.isPending ? (
        <GridBones />
      ) : popular.isLoadingError ? (
        <Problem error={popular.error} retry={() => void popular.refetch()} />
      ) : popular.data.length ? (
        <Section title={t("popular")}>
          <ShowGrid shows={popular.data} />
        </Section>
      ) : null}
      </div>
    </>
  );
}
