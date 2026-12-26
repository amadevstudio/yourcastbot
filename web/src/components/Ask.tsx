import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowUp } from "lucide-react";
import { Link } from "react-router-dom";
import { create } from "zustand";
import { useText } from "@/i18n";
import { api, type Answer, type Questions } from "@/lib/api";
import { useKept } from "@/lib/back";
import { askSignIn, useMe } from "@/lib/session";
import { Offer, Problem, RowBones, Timed, useProblem } from "./parts";
import { ConnectChat, OpenBot, useNoTelegram } from "./SignIn";
import { Button } from "./ui/button";

interface Asked {
  question: string;
  answer: Answer;
}
/** What was asked since the page was loaded, by show or episode: the server keeps none of it. */
const useAsked = create<Record<string, Asked[]>>(() => ({}));
const NONE: Asked[] = [];

interface Props {
  show: string;
  episode?: string;
  length?: number;
  onTime?: (at: number) => void;
}

/** Questions about an episode (its transcript) or about the whole show, as many a day as in the bot. */
export function Ask({ show, episode, length = 0, onTime }: Props) {
  const { t } = useText();
  const { data: me } = useMe();
  const noTelegram = useNoTelegram();
  const problem = useProblem();
  const queries = useQueryClient();
  const place = `${show}/${episode ?? ""}`;
  const asked = useAsked((state) => state[place] ?? NONE);
  const [typed, setTyped] = useKept("question", "");
  const may = useQuery({
    queryKey: ["questions"],
    queryFn: api.questions,
    enabled: me?.signed_in === true,
    staleTime: 0,
  });
  const ask = useMutation({
    mutationFn: (question: string) => api.ask(show, episode, question),
    onSuccess: (answer, question) => {
      if (answer.text) {
        useAsked.setState((state) => ({ [place]: [...(state[place] ?? NONE), { question, answer }] }));
        setTyped("");
      }
      if (answer.state !== "failed" && answer.state !== "no_transcript")
        queries.setQueryData<Questions>(["questions"], { state: answer.state, left: answer.left, limit: answer.limit });
    },
  });
  const intro = t(episode ? "askEpisodeText" : "askShowText");

  if (!me?.signed_in)
    return (
      <Offer text={intro}>
        <Button look="brand" onClick={() => askSignIn()}>
          {t("signIn")}
        </Button>
      </Offer>
    );
  if (may.isPending) return <RowBones rows={1} />;
  if (may.isLoadingError) return <Problem error={may.error} retry={() => void may.refetch()} />;
  const { state, left = 0, limit = 0 } = may.data;
  const question = typed.trim();
  return (
    <div className="space-y-6">
      {asked.map(({ question, answer }, index) => (
        <section key={index} className="animate-enter space-y-3">
          <h3 dir="auto" className="name font-semibold">
            {question}
          </h3>
          <div dir="auto" className="space-y-3 leading-relaxed">
            {(answer.text ?? "")
              .split("\n")
              .filter((line) => line.trim())
              .map((line, number) => (
                <p key={number} dir="auto" className="name">
                  <Timed text={line} length={length} onTime={onTime} />
                </p>
              ))}
          </div>
          {answer.cited?.length ? (
            <ol className="space-y-1">
              {answer.cited.map((item, number) => (
                <li key={item.id}>
                  <Link
                    to={`/show/${show}/${item.id}`}
                    className="flex min-h-11 items-center gap-2 text-link hover:underline"
                  >
                    <span dir="ltr" className="shrink-0 whitespace-nowrap">{`[${number + 1}]`}</span>
                    <span dir="auto" className="min-w-0 truncate">
                      {item.title}
                    </span>
                  </Link>
                </li>
              ))}
            </ol>
          ) : null}
          {episode ? null : (
            <p className="text-sm text-ink-soft">
              {t("askBasis", { transcripts: answer.transcripts ?? 0, descriptions: answer.descriptions ?? 0 })}
            </p>
          )}
        </section>
      ))}
      {state === "ok" ? (
        <form
          onSubmit={(event) => {
            event.preventDefault();
            if (question && !ask.isPending) ask.mutate(question);
          }}
        >
          {asked.length ? null : (
            <>
              <p className="mb-3">{intro}</p>
              <div className="mb-4 flex flex-wrap gap-2">
                {(episode
                  ? (["askTakeaways", "askAdvice", "askNames"] as const)
                  : (["askStart", "askLately", "askThemes"] as const)
                ).map((key) => (
                  <Button
                    key={key}
                    size="sm"
                    className="max-w-full shrink py-1 text-start whitespace-normal"
                    disabled={ask.isPending}
                    onClick={() => ask.mutate(t(key))}
                  >
                    {t(key)}
                  </Button>
                ))}
              </div>
            </>
          )}
          <div className="flex items-end gap-2">
            <textarea
              dir="auto"
              rows={2}
              value={typed}
              maxLength={1000}
              disabled={ask.isPending}
              onChange={(event) => setTyped(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
                  event.preventDefault();
                  event.currentTarget.form?.requestSubmit();
                }
              }}
              placeholder={t("askPlaceholder")}
              aria-label={t("askPlaceholder")}
              className="field-sizing-content max-h-48 min-h-20 min-w-0 flex-1 resize-none rounded-lg bg-surface px-4 py-3 placeholder:text-ink-soft"
            />
            <Button
              look="brand"
              size="icon"
              type="submit"
              aria-label={t("askSend")}
              disabled={!question || ask.isPending}
              aria-busy={ask.isPending}
            >
              <ArrowUp />
            </Button>
          </div>
          <p role="status" className="mt-2 text-sm text-ink-soft">
            {ask.isPending
              ? t("askThinking")
              : ask.isError
                ? problem(ask.error)
                : ask.data && !ask.data.text
                  ? t("askFailed")
                  : t("askLeft", { left })}
          </p>
        </form>
      ) : state === "no_chat" ? (
        <Offer text={t(noTelegram ? "needTelegram" : "needChat")}>
          <ConnectChat />
        </Offer>
      ) : (
        <Offer
          text={state === "no_plan" ? t("askNoPlan") : state === "limit" ? t("askLimit", { limit }) : t("askMonth")}
        >
          <OpenBot />
        </Offer>
      )}
    </div>
  );
}
