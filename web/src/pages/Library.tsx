import { ArrowDownToLine } from "lucide-react";
import { Link } from "react-router-dom";
import { EpisodeCardRow } from "@/components/EpisodeRow";
import { More, useParts } from "@/components/More";
import { GridBones, Notice, Problem, Section, ShowGrid } from "@/components/parts";
import { Button } from "@/components/ui/button";
import { useText } from "@/i18n";
import { useLibrary } from "@/lib/library";
import { askSignIn, useKeeps, useMe } from "@/lib/session";

export function Library() {
  const { t, date } = useText();
  const { data: me } = useMe();
  const library = useLibrary();
  const keeps = useKeeps();
  const { shown, more } = useParts(library.data?.shows ?? [], 24);
  return (
    <>
      <title>{`${t("library")} – Yourcast`}</title>
      <div className="mb-6 flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-3xl font-bold">{t("library")}</h1>
        {keeps ? (
          <Button asChild size="sm">
            <Link to="/downloads">
              <ArrowDownToLine /> {t("downloads")}
            </Link>
          </Button>
        ) : null}
      </div>
      {!me?.signed_in ? (
        <Notice title={t("libraryEmpty")} text={t("signInText")}>
          <Button look="brand" onClick={() => askSignIn()}>
            {t("signIn")}
          </Button>
        </Notice>
      ) : library.isPending ? (
        <GridBones />
      ) : library.isLoadingError ? (
        <Problem error={library.error} retry={() => void library.refetch()} />
      ) : !library.data.shows.length ? (
        <Notice title={t("libraryEmpty")} text={t("libraryEmptyText")}>
          <Button asChild look="brand">
            <Link to="/search">{t("findShow")}</Link>
          </Button>
        </Notice>
      ) : (
        <>
          <Section title={t("shows")}>
            <ShowGrid shows={shown} />
            {more ? <More onMore={more} /> : null}
          </Section>
          {library.data.latest.length ? (
            <Section title={t("latestEpisodes")}>
              <ul className="grid grid-cols-1 gap-3 md:grid-cols-2">
                {library.data.latest.map((item) => (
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
        </>
      )}
    </>
  );
}
