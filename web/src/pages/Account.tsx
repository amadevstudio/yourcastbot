import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { toast } from "sonner";
import { useProblem } from "@/components/parts";
import { OpenBot, useSignIn } from "@/components/SignIn";
import { Button } from "@/components/ui/button";
import { Choice } from "@/components/ui/choice";
import { Dialog } from "@/components/ui/dialog";
import { Switch } from "@/components/ui/switch";
import { languages, useText } from "@/i18n";
import { api, type AiChoices, type Language, type Me } from "@/lib/api";
import { installed } from "@/lib/install";
import { askSignIn, setLanguage, setTheme, signOut, useMe, useSettings, useUi } from "@/lib/session";
import { useSites } from "@/lib/sites";
import { buzz, inTelegram, openBrowser } from "@/lib/telegram";
import { cn } from "@/lib/utils";

/** `narrow`: what stands at the end is small, it never goes under the words. */
const Row = ({ title, note, narrow, children }: { title: string; note?: ReactNode; narrow?: boolean; children?: ReactNode }) => (
  <div className={cn("flex min-h-16 items-center justify-between gap-x-4 gap-y-2 border-b border-line py-3 last:border-0", !narrow && "flex-wrap")}>
    <div className="min-w-0">
      <p className="font-medium">{title}</p>
      {note ? <p className="text-sm text-ink-soft">{note}</p> : null}
    </div>
    {children}
  </div>
);

function WaysIn({ me }: { me: Me }) {
  const { t } = useText();
  const { data: settings } = useSettings();
  const add = useSignIn(true);
  const names = { telegram: "Telegram", google: "Google" } as const;
  const shown = (["telegram", "google"] as const).filter(
    (name) => me.identities?.[name] !== undefined || settings?.providers.includes(name),
  );
  return (
    <section>
      <h2 className="mt-8 mb-2 text-xl font-semibold">{t("waysIn")}</h2>
      {shown.map((name) => {
        const own = me.identities?.[name];
        // Google refuses to sign in inside another app's window: there it is added from a browser
        const elsewhere = own === undefined && name === "google" && inTelegram;
        return (
          <Row key={name} title={names[name]} note={elsewhere ? t("googleInBrowser") : <bdi>{own}</bdi>}>
            {own === undefined ? (
              <Button
                size="sm"
                disabled={add.isPending || add.isSuccess}
                onClick={() => (elsewhere ? openBrowser(new URL("account", document.baseURI).href) : add.mutate(name))}
              >
                {t("add")}
              </Button>
            ) : null}
          </Row>
        );
      })}
      <Row title={t("botChat")} note={t(me.chat ? "chatOn" : me.identities?.telegram === undefined ? "needTelegram" : "needChat")}>
        <OpenBot look="plain" />
      </Row>
    </section>
  );
}

const KINDS = { episodes: "aiEpisodes", voice: "aiVoice", studio: "aiStudio" } as const;

/** What /settings, AI, has in the bot: the same choices, changed in either place. */
function Ai() {
  const { t } = useText();
  const { data: settings } = useSettings();
  const problem = useProblem();
  const queries = useQueryClient();
  const key = ["aiChoices"];
  const { data } = useQuery({ queryKey: key, queryFn: api.aiChoices, enabled: settings?.ai === true, staleTime: 0 });
  const change = useMutation({
    mutationFn: api.chooseAi,
    onMutate: () => buzz("choice"),
    onSuccess: (now) => {
      queries.setQueryData<AiChoices>(key, now);
      void queries.invalidateQueries({ queryKey: ["ai"] }); // an episode's summary is one of the language and the length
    },
    onError: (error) => toast.error(problem(error)),
  });
  if (!data) return null;
  const kinds = (Object.keys(KINDS) as (keyof typeof KINDS)[]).filter((kind) => data.languages[kind]);
  return (
    <section>
      <h2 className="mt-8 mb-2 text-xl font-semibold">{t("aiTitle")}</h2>
      <p className="text-sm text-ink-soft">{t("aiNote")}</p>
      {kinds.map((kind) => (
        <Row key={kind} title={t(KINDS[kind])}>
          <Choice
            label={t(KINDS[kind])}
            value={data.languages[kind]!}
            options={[
              { value: "original", text: t("aiOriginal") },
              { value: "mine", text: t("aiMine") },
            ]}
            onChange={(language) => change.mutate({ languages: { [kind]: language } })}
          />
        </Row>
      ))}
      <Row title={t("aiLength")} note={t("aiLengthNote")}>
        <Choice
          label={t("aiLength")}
          value={data.length}
          options={[
            { value: "brief", text: t("lengthBrief") },
            { value: "detailed", text: t("lengthDetailed") },
          ]}
          onChange={(length) => change.mutate({ length })}
        />
      </Row>
      <label className="block">
        <Row title={t("aiAuto")} note={t(data.auto && !data.plan ? "aiAutoWaits" : "aiAutoNote")} narrow>
          <Switch checked={data.auto} disabled={change.isPending} onChange={(auto) => change.mutate({ auto })} />
        </Row>
      </label>
      {typeof data.models === "boolean" ? (
        <label className="block">
          <Row title={t("aiModels")} note={t("aiModelsNote")} narrow>
            <Switch checked={data.models} disabled={change.isPending} onChange={(models) => change.mutate({ models })} />
          </Row>
        </label>
      ) : null}
    </section>
  );
}

/** Which of the app's addresses "Open on the site" leads to. In a browser the person is at one of them already. */
function Site() {
  const { t } = useText();
  const { sites, own, open, silent, choose } = useSites();
  if (sites.length < 2) return null;
  const host = (site: string) => new URL(site).host;
  return (
    <Row
      title={t("siteTitle")}
      note={
        <>
          {t("siteNote")}
          <span role="status" className="block">
            {open === null ? t("noSiteAnswers") : open && open !== own ? t("siteSilent", { site: host(open) }) : null}
          </span>
        </>
      }
    >
      {own === null ? (
        <Button size="sm" disabled aria-busy>
          {t("siteChecking")}
        </Button>
      ) : (
        <Choice
          label={t("siteTitle")}
          value={own}
          options={sites.map((site) => ({ value: site, text: host(site), trouble: silent.includes(site) ? t("siteTrouble") : undefined }))}
          onChange={choose}
        />
      )}
    </Row>
  );
}

function Leaving() {
  const { t } = useText();
  const problem = useProblem();
  const [asking, setAsking] = useState(false);
  const leave = useMutation({
    mutationFn: (how: "here" | "everywhere" | "delete") =>
      signOut(() => (how === "delete" ? api.deleteAccount() : api.signOut(how === "everywhere"))),
    onSuccess: () => setAsking(false),
    onError: (error) => toast.error(problem(error)),
  });
  return (
    <section className="mt-8">
      <div className="flex flex-wrap gap-2">
      {/* a Mini App is its Telegram's: signed out, it would sign in again at once */}
      {inTelegram ? null : (
        <Button look="outline" onClick={() => leave.mutate("here")}>
          {t("signOut")}
        </Button>
      )}
      <Button look="outline" onClick={() => leave.mutate("everywhere")}>
        {t("signOutAll")}
      </Button>
      <Button look="danger" onClick={() => setAsking(true)}>
        {t("deleteAccount")}
      </Button>
      </div>
      <p className="mt-3 max-w-xl text-sm text-ink-soft">{t("signOutNote")}</p>
      <Dialog open={asking} onOpenChange={setAsking} title={t("deleteTitle")} text={t("deleteText")}>
        <div className="mt-6 flex justify-end gap-2">
          <Button onClick={() => setAsking(false)}>{t("cancel")}</Button>
          <Button look="danger" disabled={leave.isPending} onClick={() => leave.mutate("delete")}>
            {t("deleteYes")}
          </Button>
        </div>
      </Dialog>
    </section>
  );
}

export function Account() {
  const { t, language } = useText();
  const { data: me } = useMe();
  const theme = useUi((state) => state.theme);
  return (
    <div className="max-w-2xl">
      <title>{`${t("account")} – Yourcast`}</title>
      <h1 className="text-3xl font-bold">{me?.signed_in && me.name ? <bdi>{me.name}</bdi> : t("account")}</h1>
      {me?.signed_in ? (
        <WaysIn me={me} />
      ) : (
        <div className="mt-6 flex flex-col items-start gap-4 rounded-lg bg-surface p-6">
          <p>{t("signInText")}</p>
          <Button look="brand" onClick={() => askSignIn()}>
            {t("signIn")}
          </Button>
        </div>
      )}
      <section className="mt-8">
        <Row title={t("language")} note={t("languageNote")}>
          <Choice<Language>
            label={t("language")}
            value={language}
            options={Object.entries(languages).map(([value, { name }]) => ({ value: value as Language, text: name }))}
            onChange={setLanguage}
          />
        </Row>
        <Row title={t("theme")}>
          <Choice
            label={t("theme")}
            value={theme}
            options={[
              { value: "system", text: t("themeSystem") },
              { value: "light", text: t("themeLight") },
              { value: "dark", text: t("themeDark") },
            ]}
            onChange={setTheme}
          />
        </Row>
        {inTelegram ? <Site /> : null}
        {installed ? null : (
          <Row title={t("installTitle")} note={t("keepHereNote")}>
            <Button asChild size="sm">
              <Link to="/install">{t("install")}</Link>
            </Button>
          </Row>
        )}
      </section>
      {me?.signed_in && me.chat ? <Ai /> : null}
      {me?.signed_in ? <Leaving /> : null}
      <Link to="/privacy" className="mt-8 inline-flex min-h-11 items-center text-link underline">
        {t("privacy")}
      </Link>
    </div>
  );
}
