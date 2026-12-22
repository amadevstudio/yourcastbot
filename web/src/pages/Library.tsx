import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { EpisodeCardRow } from "@/components/EpisodeRow";
import { GridBones, Notice, Problem, Section, ShowGrid } from "@/components/parts";
import { Button } from "@/components/ui/button";
import { useText } from "@/i18n";
import { api } from "@/lib/api";
import { askSignIn, useMe } from "@/lib/session";

export function Library() {
  const { t, date } = useText();
  const { data: me } = useMe();
  const library = useQuery({ queryKey: ["library"], queryFn: api.library, enabled: me?.signed_in === true });
  return (
    <>
      <title>{`${t("library")} – Yourcast`}</title>
      <h1 className="mb-6 text-3xl font-bold">{t("library")}</h1>
      {!me?.signed_in ? (
        <Notice title={t("libraryEmpty")} text={t("signInText")}>
          <Button look="brand" onClick={() => askSignIn()}>
            {t("signIn")}
          </Button>
        </Notice>
      ) : library.isPending ? (
        <GridBones />
      ) : library.isError ? (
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
            <ShowGrid shows={library.data.shows} />
          </Section>
          {library.data.latest.length ? (
            <Section title={t("latestEpisodes")}>
              <ul className="grid gap-3 md:grid-cols-2">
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
