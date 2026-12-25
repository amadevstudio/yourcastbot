import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Sparkles } from "lucide-react";
import { Link, Navigate } from "react-router-dom";
import { toast } from "sonner";
import { AdviceRow } from "@/components/Advice";
import { Notice, Problem, RowBones, useProblem } from "@/components/parts";
import { Button } from "@/components/ui/button";
import { useText } from "@/i18n";
import { pickMore, useAdvice } from "@/lib/advice";
import { useMe } from "@/lib/session";
import { buzz } from "@/lib/telegram";

/** The whole list: new ones, "pick more" right under them so nothing jumps, and what was seen before, grey. */
export function ForYou() {
  const { t } = useText();
  const { data: me } = useMe();
  const advice = useAdvice();
  const queries = useQueryClient();
  const problem = useProblem();
  const more = useMutation({
    mutationFn: () => pickMore(queries),
    onMutate: () => buzz("choice"),
    onSuccess: (added) => {
      if (!added) toast(t("pickedNothing"));
    },
    onError: (error) => toast.error(problem(error)),
  });
  if ((me && !me.signed_in) || advice.data?.open === false) return <Navigate to="/" replace />;
  return (
    <>
      <title>{`${t("forYou")} – Yourcast`}</title>
      <h1 className="text-3xl font-bold">{t("forYou")}</h1>
      <p className="mt-2 mb-6 text-ink-soft">{t(advice.data && !advice.data.personal ? "forYouPopularText" : "forYouText")}</p>
      {advice.isPending ? (
        <RowBones />
      ) : advice.isLoadingError ? (
        <Problem error={advice.error} retry={() => void advice.refetch()} />
      ) : !advice.data.new.length && !advice.data.seen.length ? (
        <Notice title={t("forYouEmpty")} text={t("forYouEmptyText")}>
          <Button asChild look="brand">
            <Link to="/search">{t("findShow")}</Link>
          </Button>
        </Notice>
      ) : (
        <div className="max-w-3xl">
          {advice.data.new.length ? <h2 className="text-xl font-semibold">{t("adviceNew")}</h2> : null}
          <ul>
            {advice.data.new.map((item) => (
              <AdviceRow key={item.show.show_key} item={item} fresh />
            ))}
          </ul>
          <div className="mt-5 flex justify-center">
            <Button look="brand" className="w-full sm:w-auto" disabled={more.isPending} aria-busy={more.isPending} onClick={() => more.mutate()}>
              <Sparkles /> {t("pickMore")}
            </Button>
          </div>
          {advice.data.seen.length ? <h2 className="mt-10 text-xl font-semibold">{t("adviceSeen")}</h2> : null}
          <ul>
            {advice.data.seen.map((item) => (
              <AdviceRow key={item.show.show_key} item={item} fresh={false} />
            ))}
          </ul>
        </div>
      )}
    </>
  );
}
