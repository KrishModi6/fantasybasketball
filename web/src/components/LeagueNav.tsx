import { useEffect, useState } from "react";
import { Link, NavLink } from "react-router-dom";
import { ArrowUpRight, ChevronRight, Search, X } from "lucide-react";
import { leagueTabs } from "../lib/nav";
import { usePlayers } from "../lib/queries";
import { useWatchlist } from "../lib/watchlist";
import { useLeagueCtx } from "./Layout";
import { Dialog, ErrorBox } from "./ui";

type Tabs = ReturnType<typeof leagueTabs>;

export function DeskLinks({ tabs, menu }: { tabs: Tabs; menu: () => void }) {
  const destinations = ["Desk", "My team", "Matchups", "Players", "Trades", "Rankings", "League", "Watchlist"];
  return <nav className="desk-links" aria-label="League navigation">
    {destinations.map(name => {
      const t = tabs.find(tab => tab.label === name);
      return t && <NavLink key={t.to} to={t.to} end={t.end}>{t.label}</NavLink>;
    })}
    <button onClick={menu} aria-label="All sections">More</button>
  </nav>;
}

export function Sections({ tabs, close }: { tabs: Tabs; close?: () => void }) {
  const count = useWatchlist()?.saved.length;
  return <nav className="sections" aria-label="Sections">
    {tabs.map(t => {
      const heading = t.end ? "Workspace" : t.label === "Players" ? "Tools" : t.label === "Glossary" ? "Resources" : "";
      return <div key={t.to}>
        {heading && <div className="nav-caption">{heading}</div>}
        <NavLink to={t.to} end={t.end} onClick={close}>
          {t.label}
          {t.label === "Watchlist" && !!count && <span className="tag">{count}</span>}
        </NavLink>
      </div>;
    })}
  </nav>;
}

export function LeagueSearch({ tabs, close }: { tabs: Tabs; close: () => void }) {
  const { league, teams, openPlayer, teamName } = useLeagueCtx();
  const [query, setQuery] = useState("");
  const [term, setTerm] = useState("");
  useEffect(() => {
    const timer = setTimeout(() => setTerm(query.trim()), 180);
    return () => clearTimeout(timer);
  }, [query]);
  const q = query.trim().toLowerCase();
  const links = [
    ...tabs,
    { to: `/l/${league.id}/team?tab=lineup`, label: "Daily lineup" },
    { to: `/l/${league.id}/team?tab=improve`, label: "Waiver pickups" },
    { to: `/l/${league.id}/trades?tab=find`, label: "Find trades" },
  ].filter(t => t.label.toLowerCase().includes(q));
  const matches = teams.filter(t => (t.name + " " + t.abbrev).toLowerCase().includes(q));
  return <Dialog title="Search league" className="finder" onClose={close}>
    <div className="row">
      <Search size={18} />
      <input className="input wide" value={query} onChange={e => setQuery(e.target.value)}
        placeholder="Search players, teams or tools" aria-label="Search players, teams or tools"
        onKeyDown={e => {
          if (e.key === "Enter") e.currentTarget.closest(".finder")?.querySelector<HTMLElement>(".result-list :is(button,a)")?.click();
        }} />
      <button className="btn ghost icon" onClick={close} aria-label="Close search"><X /></button>
    </div>
    <div className="result-list">
      {q && term === query.trim() && league.settings &&
        <PlayerMatches key={term} term={term} owner={teamName} leagueId={league.id}
          select={id => { close(); openPlayer(id); }} />}
      {links.length > 0 && <h3 className="nav-caption">Go to</h3>}
      {links.map(t => <Link key={t.to} to={t.to} onClick={close}>{t.label}<ChevronRight /></Link>)}
      {matches.length > 0 && <h3 className="nav-caption">Teams</h3>}
      {matches.map(t => <Link key={t.id} to={`/l/${league.id}/team/${t.id}`} onClick={close}>{t.name}<ArrowUpRight /></Link>)}
    </div>
  </Dialog>;
}

function PlayerMatches({ term, leagueId, owner, select }: {
  term: string; leagueId: string; owner: (id: number | null) => string; select: (id: string) => void;
}) {
  const { data, error, isLoading } = usePlayers(leagueId, { status: "all", q: term, limit: 7 });
  return <>
    <h3 className="nav-caption">Players</h3>
    {error && <ErrorBox error={error} />}
    {isLoading && <p className="muted">Searching…</p>}
    {data?.players.length === 0 && <p className="muted">No matching players.</p>}
    {data?.players.map(p => <button key={p.id} onClick={() => select(p.id)}>
      {p.name} <span className="small muted">{p.pro_team} · {owner(p.fantasy_team_id)}</span>
    </button>)}
  </>;
}
