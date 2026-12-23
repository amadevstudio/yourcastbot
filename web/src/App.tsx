import { QueryClientProvider } from "@tanstack/react-query";
import { useEffect, useMemo, useSyncExternalStore } from "react";
import { createBrowserRouter, Outlet, RouterProvider, useSearchParams } from "react-router-dom";
import { toast, Toaster } from "sonner";
import { Layout } from "@/components/Layout";
import { Notice } from "@/components/parts";
import { languages, translator, TranslatorContext, useText } from "@/i18n";
import { queries, useUi } from "@/lib/session";
import { comeBack } from "@/lib/telegram";
import { Account } from "@/pages/Account";
import { Downloads } from "@/pages/Downloads";
import { Episode } from "@/pages/Episode";
import { Home } from "@/pages/Home";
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
            { path: "/search", element: <Search /> },
            { path: "/downloads", element: <Downloads /> },
            { path: "/show/:show", element: <Show /> },
            { path: "/show/:show/:episode", element: <Episode /> },
            { path: "/library", element: <Library /> },
            { path: "/account", element: <Account /> },
            { path: "/privacy", element: <Privacy /> },
            { path: "*", element: <NotFound /> },
          ],
        },
      ],
    },
  ],
  { basename: new URL(document.baseURI).pathname },
);

const darkDevice = matchMedia("(prefers-color-scheme: dark)");
const onDevice = (changed: () => void) => {
  darkDevice.addEventListener("change", changed);
  return () => darkDevice.removeEventListener("change", changed);
};

export function App() {
  const language = useUi((state) => state.language);
  const theme = useUi((state) => state.theme);
  const device = useSyncExternalStore(onDevice, () => darkDevice.matches);
  const text = useMemo(() => translator(language), [language]);
  const dark = theme === "dark" || (theme === "system" && device);
  useEffect(() => {
    const root = document.documentElement;
    root.lang = language;
    root.dir = languages[language].rtl ? "rtl" : "ltr";
    root.dataset.theme = dark ? "dark" : "light";
  }, [language, dark]);
  return (
    <QueryClientProvider client={queries}>
      <TranslatorContext value={text}>
        <RouterProvider router={router} />
        <Toaster
          theme={dark ? "dark" : "light"}
          position="top-center"
          dir={text.rtl ? "rtl" : "ltr"}
          toastOptions={{ classNames: { toast: "font-sans" } }}
        />
      </TranslatorContext>
    </QueryClientProvider>
  );
}
