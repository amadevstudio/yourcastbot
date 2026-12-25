import { QueryClientProvider } from "@tanstack/react-query";
import { useEffect, useMemo } from "react";
import { createBrowserRouter, Outlet, RouterProvider, useSearchParams } from "react-router-dom";
import { toast, Toaster } from "sonner";
import { Layout } from "@/components/Layout";
import { Notice } from "@/components/parts";
import { languages, translator, TranslatorContext, useText } from "@/i18n";
import { queries, useUi } from "@/lib/session";
import { lookForSite } from "@/lib/sites";
import { comeBack, inTelegram, telegramReady } from "@/lib/telegram";
import { useDark } from "@/lib/theme";
import { Account } from "@/pages/Account";
import { Downloads } from "@/pages/Downloads";
import { Episode } from "@/pages/Episode";
import { ForYou } from "@/pages/ForYou";
import { Home } from "@/pages/Home";
import { Install } from "@/pages/Install";
import { Library } from "@/pages/Library";
import { Privacy } from "@/pages/Privacy";
import { Search } from "@/pages/Search";
import { Show } from "@/pages/Show";
import { Top } from "@/pages/Top";

const SIGN_IN_NEWS = {
  failed: "signInFailed",
  expired: "signInExpired",
  cancelled: "signInCancelled",
  conflict: "signInConflict",
} as const;

/** What came of a sign-in the server sent us back from: said once, then gone from the address. */
function SignInNews() {
  const { t } = useText();
  const [params, setParams] = useSearchParams();
  const news = params.get("signin");
  useEffect(() => {
    if (!news) return;
    if (news in SIGN_IN_NEWS) toast.error(t(SIGN_IN_NEWS[news as keyof typeof SIGN_IN_NEWS]), { id: "signin" });
    setParams(
      (now) => {
        now.delete("signin");
        return now;
      },
      { replace: true },
    );
  }, [news, t, setParams]);
  return <Outlet />;
}

function NotFound() {
  const { t } = useText();
  return <Notice title={t("notFound")} />;
}

comeBack();
const router = createBrowserRouter(
  [
    {
      element: <SignInNews />,
      children: [
        {
          element: <Layout />,
          children: [
            { path: "/", element: <Home /> },
            { path: "/top", element: <Top /> },
            { path: "/for-you", element: <ForYou /> },
            { path: "/search", element: <Search /> },
            { path: "/downloads", element: <Downloads /> },
            { path: "/show/:show", element: <Show /> },
            { path: "/show/:show/:episode", element: <Episode /> },
            { path: "/library", element: <Library /> },
            { path: "/account", element: <Account /> },
            { path: "/install", element: <Install /> },
            { path: "/privacy", element: <Privacy /> },
            { path: "*", element: <NotFound /> },
          ],
        },
      ],
    },
  ],
  { basename: new URL(document.baseURI).pathname },
);

export function App() {
  const language = useUi((state) => state.language);
  const dark = useDark();
  const text = useMemo(() => translator(language), [language]);
  useEffect(() => {
    const root = document.documentElement;
    root.lang = language;
    root.dir = languages[language].rtl ? "rtl" : "ltr";
  }, [language]);
  useEffect(() => {
    telegramReady();
    if (inTelegram) void lookForSite(queries); // a browser is on the site already
  }, []);
  return (
    <QueryClientProvider client={queries}>
      <TranslatorContext value={text}>
        <RouterProvider router={router} />
        <Toaster
          theme={dark ? "dark" : "light"}
          position="top-center"
          offset={{ top: "calc(var(--top-inset) + 1rem)" }}
          mobileOffset={{ top: "calc(var(--top-inset) + 0.5rem)" }}
          dir={text.rtl ? "rtl" : "ltr"}
          toastOptions={{ classNames: { toast: "font-sans! bg-paper! text-ink! border-line! rounded-md!" } }}
        />
      </TranslatorContext>
    </QueryClientProvider>
  );
}
