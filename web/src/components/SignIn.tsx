import { useMutation } from "@tanstack/react-query";
import { Send } from "lucide-react";
import { Link, useLocation } from "react-router-dom";
import { toast } from "sonner";
import { useText } from "@/i18n";
import { api, type ProviderName } from "@/lib/api";
import { askSignIn, useMe, useSettings, useUi } from "@/lib/session";
import { openTelegram } from "@/lib/telegram";
import { useProblem } from "./parts";
import { Button } from "./ui/button";
import { Dialog } from "./ui/dialog";

/** Leaves for the provider and comes back to this page. */
export function useSignIn(add = false) {
  const { pathname, search } = useLocation();
  const problem = useProblem();
  return useMutation({
    mutationFn: (provider: ProviderName) => api.startSignIn(provider, pathname + search, add),
    onSuccess: ({ url }) => location.assign(url),
    onError: (error) => toast.error(problem(error)),
  });
}

export const useChatLink = () => `https://t.me/${useSettings().data?.bot ?? ""}`;
export const useBotLink = () => `${useChatLink()}?start=src_web`;

export function OpenBot({ look = "brand" }: { look?: "brand" | "plain" }) {
  const { t } = useText();
  const link = useBotLink();
  return (
    <Button look={look} onClick={() => openTelegram(link)}>
      <Send /> {t("openBot")}
    </Button>
  );
}

/** Without Telegram in the account the bot does not know whose chat it is; with it, only Start is missing. */
export function useNoTelegram(): boolean {
  const { data: me } = useMe();
  return me?.identities?.telegram === undefined;
}

export function ConnectChat() {
  const { t } = useText();
  const { data: settings } = useSettings();
  const missing = useNoTelegram();
  const add = useSignIn(true);
  if (!missing || !settings?.providers.includes("telegram")) return <OpenBot />;
  return (
    <Button look="brand" disabled={add.isPending || add.isSuccess} onClick={() => add.mutate("telegram")}>
      <Send /> {t("addTelegram")}
    </Button>
  );
}

export function SignInDialog() {
  const { t } = useText();
  const open = useUi((state) => state.signInOpen);
  const { data } = useSettings();
  const signIn = useSignIn();
  const providers = data?.providers ?? [];
  return (
    <Dialog open={open} onOpenChange={askSignIn} title={t("signIn")} text={providers.length || !data ? t("signInText") : t("signInNone")}>
      <div className="mt-6 flex flex-col gap-3">
        {providers.map((provider) => (
          <Button
            key={provider}
            look={provider === "telegram" ? "brand" : "outline"}
            disabled={signIn.isPending || signIn.isSuccess}
            onClick={() => signIn.mutate(provider)}
          >
            {provider === "telegram" ? t("withTelegram") : t("withGoogle")}
          </Button>
        ))}
        {data && !providers.length ? <OpenBot /> : null}
        <Link to="/privacy" onClick={() => askSignIn(false)} className="self-center p-2 text-sm text-link underline">
          {t("privacy")}
        </Link>
      </div>
    </Dialog>
  );
}
