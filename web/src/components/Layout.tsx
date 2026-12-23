import { useIsFetching } from "@tanstack/react-query";
import { ArrowDownToLine, CircleUser, House, Library, Search, Star, WifiOff } from "lucide-react";
import { useEffect } from "react";
import { NavLink, Outlet, ScrollRestoration, useLocation, useNavigate } from "react-router-dom";
import { useText } from "@/i18n";
import { useOnline } from "@/lib/offline";
import { buzz, telegramBack } from "@/lib/telegram";
import { cn } from "@/lib/utils";
import { PlayerBar } from "./Player";
import { SignInDialog } from "./SignIn";

const TABS = [
  { to: "/", text: "home", Icon: House },
  { to: "/top", text: "top", Icon: Star },
  { to: "/search", text: "search", Icon: Search },
  { to: "/library", text: "library", Icon: Library },
  { to: "/account", text: "account", Icon: CircleUser },
] as const;

/** On a phone downloads are reached from the library: five places are what a thumb can tell apart. */
const WIDE = [...TABS.slice(0, 4), { to: "/downloads", text: "downloads", Icon: ArrowDownToLine } as const, TABS[4]];

function Tabs({ className, item, tabs }: { className: string; item: string; tabs: readonly (typeof WIDE)[number][] }) {
  const { t } = useText();
  return (
    <nav className={className}>
      {tabs.map(({ to, text, Icon }) => (
        <NavLink
          key={to}
          to={to}
          end={to === "/"}
          onClick={() => buzz("choice")}
          className={({ isActive }) => cn("rounded-md text-ink-soft transition-colors hover:text-ink [&_svg]:transition [&_svg]:duration-200", item, isActive && "text-ink [&_svg]:scale-110 [&_svg]:fill-brand")}
        >
          <Icon aria-hidden className="size-6" />
          <span className="max-w-full truncate low:max-lg:sr-only">{t(text)}</span>
        </NavLink>
      ))}
    </nav>
  );
}

/** A page on its way for longer than a moment: a line at the top, under the status bar. */
function LoadingLine() {
  const coming = useIsFetching({ predicate: ({ state }) => state.status === "pending" }) > 0;
  return (
    <div
      aria-hidden
      className={cn(
        "pointer-events-none fixed inset-x-0 top-(--top-inset) z-30 h-0.5 overflow-hidden transition-opacity duration-200",
        coming ? "delay-200" : "opacity-0",
      )}
    >
      <div className="h-full w-2/5 animate-run rounded-full bg-brand" />
    </div>
  );
}

export function Layout() {
  const { pathname } = useLocation();
  const navigate = useNavigate();
  const root = TABS.some(({ to }) => to === pathname);
  const online = useOnline();
  const { t } = useText();
  // opened from the bot right on a show's page there is nothing behind it: back is the first screen
  useEffect(
    () => telegramBack(!root, () => (window.history.state?.idx > 0 ? navigate(-1) : navigate("/"))),
    [root, pathname, navigate],
  );
  return (
    <div className="lg:grid lg:grid-cols-[var(--side-width)_minmax(0,1fr)]">
      <div className="sticky top-0 hidden h-dvh flex-col gap-8 border-e border-line px-4 py-6 lg:flex">
        <NavLink to="/" className="flex items-center gap-3 rounded-md px-3 text-xl font-bold">
          <img src="icon.png" alt="" className="size-9 rounded-sm" />
          Yourcast
        </NavLink>
        <Tabs tabs={WIDE} className="flex flex-col gap-1" item="flex min-h-11 items-center gap-3 px-3 text-base font-medium hover:bg-surface" />
      </div>
      {/* the page goes under the phone's status bar, its words never do */}
      <div className="fixed inset-x-0 top-0 z-20 h-(--top-inset) bg-paper" />
      <LoadingLine />
      <main className="mx-auto min-h-dvh w-full max-w-(--page-width) px-(--page-gutter) pt-[calc(var(--top-inset)+1.25rem)] pb-[calc(var(--player-height)+var(--tabs-height)+var(--bottom-inset)+2rem)] lg:pt-8">
        {online ? null : (
          <NavLink to="/downloads" role="status" className="mb-6 flex items-center gap-3 rounded-md bg-surface p-4">
            <WifiOff aria-hidden className="size-5 shrink-0" /> {t("offline")}
          </NavLink>
        )}
        <div key={pathname} className="animate-enter">
          <Outlet />
        </div>
      </main>
      <div className="fixed inset-x-0 bottom-0 z-30">
        <PlayerBar />
        <Tabs
          tabs={TABS}
          className="grid h-[calc(var(--tabs-height)+var(--bottom-inset))] grid-cols-5 border-t border-line bg-paper pb-(--bottom-inset) lg:hidden"
          item="flex min-w-0 flex-col items-center justify-center gap-0.5 text-xs tracking-tight"
        />
      </div>
      <SignInDialog />
      <ScrollRestoration />
    </div>
  );
}
