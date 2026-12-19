import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { Link, Outlet, useLocation, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { useIsFetching, useMutation, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, Bell, ChevronDown, LogOut, Menu, Moon, RefreshCw, Search, Sun, Volume2, VolumeX, X } from "lucide-react";
import { api, isLocalApp, serverUrl } from "../lib/api";
import { useAuth } from "../lib/auth";
import { openAppMenu, openWhatsNew } from "../lib/desktop";
import { count, initials, relTime, shortDate, sourceLabel, syncFailedText, syncLabel } from "../lib/format";
import { canGoBack, leagueTabs, rememberPath } from "../lib/nav";
import { useActivity, useLeague, useLeagues, useModelCard } from "../lib/queries";
import { useAutoRefresh, useLeagueSocket, useLive, useRefreshOnSync } from "../lib/realtime";
import { useToast } from "../lib/toast";
import type { League, TeamRef } from "../lib/types";
import { InviteButton } from "./Invite";
import { DeskLinks, LeagueSearch, Sections } from "./LeagueNav";
import { WatchProvider } from "../lib/watchlist";
import { chime, soundEnabled } from "../lib/sound";
import { PlayerDrawer } from "./PlayerDrawer";
import { VersionBadge } from "./VersionBadge";
import { Dialog, ErrorBox, LoadingBlock, Notice } from "./ui";

export function BrandMark({ size = 31 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="2">
      <rect x="1" y="2" width="30" height="28" rx="2" />
      <path d="M3 2v6a13 13 0 0 0 26 0V2 M11 2v11h10V2 M12 13a4 4 0 0 0 8 0 M12 30a4 4 0 0 1 8 0" />
      <path d="M14 5h4" />
    </svg>
  );
}

export function ThemeToggle() {
  const [light, setLight] = useState(() => document.documentElement.dataset.theme === "light");
  const flip = () => {
    const next = !light;
    if (next) document.documentElement.dataset.theme = "light";
    else delete document.documentElement.dataset.theme;
    try {
      localStorage.setItem("cs.ui-theme", next ? "light" : "dark");
    } catch {
      /* storage unavailable */
    }
    setLight(next);
  };
  return (
    <button className="btn ghost icon" onClick={flip} aria-label={`Switch to ${light ? "dark" : "light"} theme`} title="Theme">
      {light ? <Moon /> : <Sun />}
    </button>
  );
}

/** Desktop app on Windows and Linux: the app menu (File, Edit, View, Window, Help), which has no menu bar there. */
export function AppMenuButton() {
  const desktop = window.courtside;
  if (!desktop?.openMenu || desktop.platform === "darwin") return null;
  return (
    <button className="btn ghost icon" onClick={(e) => openAppMenu(e.currentTarget)} aria-label="Menu" title="Menu"
      aria-haspopup="menu">
      <Menu />
    </button>
  );
}

/** Steps back through in-app history; with none (e.g. just after launch), goes to `fallback` instead. */
export function BackButton({ fallback }: { fallback?: string }) {
  const nav = useNavigate();
  const { pathname } = useLocation(); // re-renders on every navigation, so the button state stays current
  const back = canGoBack();
  const target = !back && fallback && fallback.replace(/\/$/, "") !== pathname.replace(/\/$/, "") ? fallback : null;
  return (
    <button className="btn ghost icon" onClick={() => (back ? nav(-1) : target && nav(target))} disabled={!back && !target}
      aria-label="Back" title="Back">
      <ArrowLeft />
    </button>
  );
}

/** Thin progress line while any query is in flight. */
export function FetchLine() {
  const n = useIsFetching();
  return n > 0 ? <div className="loading-line" aria-hidden="true" /> : null;
}

interface LeagueCtx {
  league: League;
  myTeamId: number | null;
  teamName: (id: number | null | undefined) => string;
  teams: TeamRef[];
  openPlayer: (id: string) => void;
  live: boolean; // today's games are on, so scores refresh every few minutes
}
const Ctx = createContext<LeagueCtx | null>(null);
export const useLeagueCtx = () => {
  const v = useContext(Ctx);
  if (!v) throw new Error("useLeagueCtx outside league layout");
  return v;
};

/**
 * How big the league is, for headers. Each desktop app keeps its own copy of the league, so league mates who
 * join with a code never become members on this computer: count teams there, members on a shared server.
 */
export const leagueSize = (league: League) =>
  isLocalApp() ? count(league.teams.length, "team") : count(league.member_count, "member");

function SyncStatus({ league }: { league: League }) {
  const qc = useQueryClient();
  const toast = useToast();
  const sync = useMutation({
    mutationFn: () =>
      api<{ status: string; error?: string | null; retry_at?: string | null }>(`/api/leagues/${league.id}/sync`, { method: "POST" }),
    onSuccess: (r) => {
      // Hosts with inline syncing return the finished result; others report "started" (and a failure by push).
      if (r?.status === "error") toast(syncFailedText(r.error, r.retry_at), "err");
      qc.invalidateQueries({ queryKey: ["league", league.id, "meta"] });
    },
    onError: (e: Error) => toast(e.message, "err"),
  });
  const s = sync.isPending ? "running" : league.sync.status;
  const retryAt = s === "error" ? league.sync.retry_at : null;
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => { // keeps "trying again in 4 min" counting down
    if (!league.sync.last_synced_at && !retryAt) return;
    setNow(Date.now());
    const timer = setInterval(() => setNow(Date.now()), 30_000);
    return () => clearInterval(timer);
  }, [retryAt, league.sync.last_synced_at]);
  const label = syncLabel(s, league.sync.last_synced_at, retryAt, now);
  const title = s === "error"
    ? `${league.sync.error ?? "The last refresh didn't finish."} Showing the data from ${relTime(league.sync.last_synced_at)}.`
    : `Auto-refresh every ${league.sync.interval_hours}h`;
  return (
    <div className="sync" title={title}>
      <span className={`dot ${s === "running" ? "run" : s === "error" ? (retryAt ? "warn" : "err") : ""}`} aria-hidden="true" />
      <span>{label}</span>
      <button className="btn ghost icon" onClick={() => sync.mutate()} disabled={s === "running" || sync.isPending} aria-label="Refresh league data" title="Refresh league data">
        <RefreshCw />
      </button>
    </div>
  );
}

function LeagueSwitch({ current }: { current: League | undefined }) {
  const { data } = useLeagues();
  const nav = useNavigate();
  return (
    <div className="switch-league">
      <span>{current?.name ?? "Leagues"}</span><ChevronDown size={15} />
      <select className="select league-select" aria-label="League" value={current?.id ?? ""}
        onChange={(e) => nav(e.target.value ? `/l/${e.target.value}` : "/leagues")}>
        {data?.map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}
        <option value="">All leagues / add a league…</option>
      </select>
    </div>
  );
}

function ActivityDialog({ id, close }: { id: string; close: () => void }) {
  const { data, isLoading, error } = useActivity(id);
  return <Dialog title="League activity" onClose={close}>
    {isLoading && <LoadingBlock rows={4} />}
    {error && <ErrorBox error={error} />}
    {data && !data.length && <p>No activity yet.</p>}
    <ul className="list feed">
      {data?.map(a => <li key={a.id}><time>{relTime(a.created_at)}</time>{a.message}</li>)}
    </ul>
    <button className="btn" onClick={close}>Done</button>
  </Dialog>;
}

export function LeagueLayout() {
  const { leagueId = "" } = useParams();
  const { data: league, error, isLoading } = useLeague(leagueId);
  const { data: model } = useModelCard();
  const { user, signOut } = useAuth();
  const [search, setSearch] = useSearchParams();
  const loc = useLocation();
  useEffect(() => rememberPath(loc.pathname, loc.search), [loc.pathname, loc.search]);
  useLeagueSocket(leagueId);
  const live = useLive(league);
  useRefreshOnSync(leagueId, league ? league.sync.last_synced_at : undefined, live);
  useAutoRefresh(league, live);

  const ctx = useMemo<LeagueCtx | null>(() => {
    if (!league) return null;
    const byId = new Map(league.teams.map((t) => [t.id, t]));
    return {
      league,
      myTeamId: league.me?.team_id ?? null,
      teams: league.teams,
      teamName: (id) => (id == null ? "Free agent" : byId.get(id)?.name ?? `Team ${id}`),
      openPlayer: (id) => {
        const next = new URLSearchParams(search);
        next.set("player", id);
        setSearch(next);
      },
      live,
    };
  }, [league, search, setSearch, live]);

  const playerId = search.get("player");
  const closePlayer = () => {
    const next = new URLSearchParams(search);
    next.delete("player");
    setSearch(next);
  };

  const base = `/l/${leagueId}`;
  const tabs = leagueTabs(base, Boolean(league?.me?.is_admin));
  const [modal, setModal] = useState<"search" | "nav" | "account" | "activity" | null>(null);
  const close = useCallback(() => setModal(null), []);
  const [sound, setSound] = useState(soundEnabled);
  const settings = league?.settings;
  const main = useRef<HTMLElement>(null);
  const storageKey = JSON.stringify(["cs.watch", isLocalApp() ? "desktop" : serverUrl(), user?.id, leagueId]);

  useEffect(() => {
    if (main.current) main.current.scrollTop = 0;
    close();
  }, [loc.pathname, close]);
  useEffect(() => {
    function shortcut(e: KeyboardEvent) {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        if (!document.querySelector('[role="dialog"]') && ctx) setModal("search");
      }
    }
    window.addEventListener("keydown", shortcut);
    return () => window.removeEventListener("keydown", shortcut);
  }, [ctx]);

  const toggleSound = () => {
    if (!sound) chime("confirm");
    setSound(!sound);
    try { localStorage.setItem("cs.sound", !sound ? "on" : "off"); } catch { /* Session only. */ }
  };
  return (
    <WatchProvider storageKey={storageKey} key={storageKey}>
      <div className="app" onClickCapture={e => {
        if (!sound || !(e.target instanceof Element)) return;
        const control = e.target.closest("a,button,input[type=checkbox]");
        if (!control || control.matches("[data-sound],:disabled")) return;
        chime(control.matches(".primary,[aria-label='Save to watchlist']") ? "confirm" : control.matches("a") ? "open" : "select");
      }}>
        <a className="skip-link" href="#main" onClick={e => { e.preventDefault(); main.current?.focus(); }}>Skip to content</a>
        <FetchLine />
        <header className="topbar">
          <AppMenuButton />
          <button className="btn ghost icon mobile-nav" aria-label="Open navigation" onClick={() => setModal("nav")}><Menu /></button>
          <Link to={base} className="brand" aria-label="League home"><BrandMark /><span>Courtside</span></Link>
          <DeskLinks tabs={tabs} menu={() => setModal("nav")} />
          <span className="spacer" />
          <button className="search-launch" aria-label="Search league" disabled={!ctx} onClick={() => setModal("search")}>
          <Search size={16} /><span className="search-label">Search players, teams, tools</span><kbd>{window.courtside?.platform === "darwin" ? "⌘" : "Ctrl"} K</kbd>
          </button>
          <button className="btn ghost icon" data-sound="" onClick={toggleSound} aria-pressed={sound}
            title={sound ? "Mute sound" : "Enable sound"} aria-label="Sound effects">{sound ? <Volume2 /> : <VolumeX />}</button>
          <ThemeToggle />
          <button className="btn ghost icon activity-launch" title="League activity" aria-label="League activity"
            onClick={() => setModal("activity")}><Bell />{live && <span className="dot live" />}</button>
          <button className="avatar" title={user?.display_name} aria-label="Account and league" onClick={() => setModal("account")}>
            {initials(user?.display_name || "Courtside")}
          </button>
        </header>
        <div className="desk-strip">
          {window.courtside && <BackButton fallback={base} />}
          <LeagueSwitch current={league} />
          {league && <span className="hide-sm">{league.season - 1}–{String(league.season).slice(2)}</span>}
          {settings && <span>Week {settings.current_matchup_period}</span>}
          {settings?.today && <span className="hide-sm">{shortDate(settings.today, true)}</span>}
          {live && <span className="live-label"><span className="dot live" />Live</span>}
          <div className="strip-actions">
            {league && <SyncStatus league={league} />}
            {league && <InviteButton league={league} />}
            <Link to={`${base}/assistant`}>Assistant</Link>
          </div>
        </div>
        <main id="main" className="main" tabIndex={-1} ref={main}>
          <div className="content">
            {isLoading && <LoadingBlock rows={8} />}
            {error && <ErrorBox error={error} />}
            {ctx && (
              <Ctx.Provider value={ctx}>
                {!ctx.league.settings && ctx.league.sync.status !== "running" && (
                  <Notice level="error">No data loaded for this league yet{ctx.league.sync.error ? `: ${ctx.league.sync.error}` : "."} Use Refresh to try again.</Notice>
                )}
                <Outlet />
                {playerId && <PlayerDrawer playerId={playerId} onClose={closePlayer} />}
                {modal === "search" && <LeagueSearch tabs={tabs} close={close} />}
              </Ctx.Provider>
            )}
          </div>
        </main>
        {modal === "nav" && <Dialog title="Courtside" className="mobile-menu" onClose={close}>
          <button className="btn ghost icon menu-close" aria-label="Close navigation" onClick={close}><X /></button>
          <Sections tabs={tabs} close={close} />
          {league && <SyncStatus league={league} />}
          <VersionBadge />
        </Dialog>}
        {modal === "activity" && <ActivityDialog id={leagueId} close={close} />}
        {modal === "account" && <Dialog title={user?.display_name || "Courtside"} onClose={close}>
          {league && <>
            <strong>{league.name} · {leagueSize(league)}</strong>
            <p className="muted">{league.me?.role === "owner" ? "League owner" : "Member"} · {sourceLabel[league.source]} · {league.season - 1}–{String(league.season).slice(2)}</p>
            <SyncStatus league={league} />
          </>}
          {model?.trained && model.trained_through && <p className="small muted">Model trained through {model.trained_through - 1}–{String(model.trained_through).slice(2)}</p>}
          <Link className="btn" to="/leagues">Manage leagues</Link>
          {window.courtside?.version && <button className="btn" onClick={() => { close(); openWhatsNew(); }}>What's new in {window.courtside.version}</button>}
          {!isLocalApp() && <button className="btn" onClick={signOut}><LogOut />Sign out</button>}
          <button className="btn primary" onClick={close}>Done</button>
        </Dialog>}
      </div>
    </WatchProvider>
  );
}
