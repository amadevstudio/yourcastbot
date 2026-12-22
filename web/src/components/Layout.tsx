import { CircleUser, House, Library, Search } from "lucide-react";
import { useEffect } from "react";
import { NavLink, Outlet, ScrollRestoration, useLocation, useNavigate } from "react-router-dom";
import { useText } from "@/i18n";
import { telegramBack } from "@/lib/telegram";
import { cn } from "@/lib/utils";
import { PlayerBar } from "./Player";
import { SignInDialog } from "./SignIn";

const TABS = [
  { to: "/", text: "home", Icon: House },
  { to: "/search", text: "search", Icon: Search },
  { to: "/library", text: "library", Icon: Library },
  { to: "/account", text: "account", Icon: CircleUser },
] as const;

function Tabs({ className, item }: { className: string; item: string }) {
  const { t } = useText();
  return (
    <nav className={className}>
      {TABS.map(({ to, text, Icon }) => (
        <NavLink
          key={to}
          to={to}
          end={to === "/"}
          className={({ isActive }) => cn("rounded-md text-ink-soft hover:text-ink", item, isActive && "text-ink [&_svg]:fill-brand")}
        >
          <Icon aria-hidden className="size-6" />
          <span>{t(text)}</span>
        </NavLink>
      ))}
    </nav>
  );
}

export function Layout() {
  const { pathname } = useLocation();
  const navigate = useNavigate();
  const root = TABS.some(({ to }) => to === pathname);
  useEffect(() => telegramBack(!root, () => navigate(-1)), [root, navigate]);
  return (
    <div className="lg:grid lg:grid-cols-[var(--side-width)_minmax(0,1fr)]">
      <div className="sticky top-0 hidden h-dvh flex-col gap-8 border-e border-line px-4 py-6 lg:flex">
        <NavLink to="/" className="flex items-center gap-3 rounded-md px-3 text-xl font-bold">
          <img src="icon.png" alt="" className="size-9 rounded-sm" />
          Yourcast
        </NavLink>
        <Tabs className="flex flex-col gap-1" item="flex min-h-11 items-center gap-3 px-3 text-base font-medium hover:bg-surface" />
      </div>
      <main className="mx-auto min-h-dvh w-full max-w-(--page-width) px-(--page-gutter) pt-[calc(var(--tg-viewport-content-safe-area-inset-top,0px)+max(1.25rem,env(safe-area-inset-top)))] pb-[calc(var(--player-height)+var(--tabs-height)+env(safe-area-inset-bottom)+2rem)] lg:pt-8">
        <Outlet />
      </main>
      <div className="fixed inset-x-0 bottom-0 z-30">
        <PlayerBar />
        <Tabs
          className="grid h-[calc(var(--tabs-height)+env(safe-area-inset-bottom))] grid-cols-4 border-t border-line bg-paper pb-[env(safe-area-inset-bottom)] lg:hidden"
          item="flex flex-col items-center justify-center gap-0.5 text-xs"
        />
      </div>
      <SignInDialog />
      <ScrollRestoration />
    </div>
  );
}
