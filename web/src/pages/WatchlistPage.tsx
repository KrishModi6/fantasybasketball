import { Link } from "react-router-dom";
import { Bookmark, ArrowUpRight, Trash2 } from "lucide-react";
import { useLeagueCtx } from "../components/Layout";
import { Empty, ErrorBox, Injury, LoadingBlock, Notice, PageHead, Panel } from "../components/ui";
import { fmt1, shortDate } from "../lib/format";
import { usePlayer } from "../lib/queries";
import { useWatchlist, type Scout } from "../lib/watchlist";

export default function WatchlistPage() {
  const { league } = useLeagueCtx();
  const watch = useWatchlist()!;
  return <>
    <PageHead title="Watchlist" desc="Follow projections, availability and news. Your notes stay on this device for this league."
      actions={<Link className="btn primary" to={`/l/${league.id}/players?status=all`}>Browse players <ArrowUpRight /></Link>} />
    {watch.temporary && <Notice level="warn">Storage unavailable. Changes will only last for this session.</Notice>}
    {!watch.saved.length && <Panel><Empty title="No players saved">
      Open a player from search or any roster and select the bookmark to track them here.
    </Empty></Panel>}
    <div className="grid cols-2">{watch.saved.map(p => <ScoutCard key={p.id} entry={p} />)}</div>
  </>;
}

function ScoutCard({ entry }: { entry: Scout }) {
  const { league, teamName, openPlayer, myTeamId } = useLeagueCtx();
  const watch = useWatchlist()!;
  const { data: p, error, isLoading } = usePlayer(league.id, entry.id);
  const categories = league.settings?.scoring.kind === "categories";
  const team = p?.fantasy_team_id;
  const base = `/l/${league.id}`;
  const route = team == null ? "team?tab=improve" : team === myTeamId
    ? `trades?tab=shop&shop=${entry.id}&team=${team}`
    : `trades?tab=target&target=${entry.id}&from=${team}`;
  return <Panel className="scout-card" title={<button className="linkbtn" onClick={() => openPlayer(entry.id)}>
    <Bookmark size={15} fill="currentColor" /> {entry.name}</button>}
    actions={<button className="btn ghost icon" title="Remove from watchlist" aria-label={`Remove ${entry.name}`}
      onClick={() => {
        if (!entry.note || window.confirm("Remove this player and delete your note?")) watch.remove(entry.id);
      }}><Trash2 /></button>}>
    {isLoading && <LoadingBlock rows={2} />}
    {error && <ErrorBox error={error} />}
    {p && <div className="stack">
      <div className="row wrap between">
        <span>{p.pro_team} · {p.positions.join("/")} · {team == null && p.on_waivers ? "Waivers" : teamName(team)} <Injury status={p.injury_status} /></span>
        <strong>{fmt1(categories ? p.value_pg : p.fp_pg)} {categories ? "value/game" : "FP/G"}</strong>
      </div>
      <div className="scout-stats">
        {!categories && <><span>Last 10 <b>{fmt1(p.recent_fp_pg)}</b></span>
          <span>Expected FP/G <b>{fmt1(p.xfp_pg)}</b></span></>}
        <span>Minutes <b>{fmt1(p.mpg)}</b></span>
        <span>Games in 7 days <b>{fmt1(p.games_next7)}</b></span>
      </div>
      {p.injury_note && <span className="warn">{p.injury_note}</span>}
      {p.news[0] && <button className="linkbtn" onClick={() => openPlayer(p.id)}>{shortDate(p.news[0].published)} · {p.news[0].headline}</button>}
      <Link to={`${base}/${route}`}>{team == null ? "Compare pickups" : team === myTeamId ? "Find offers" : "Build an offer"} →</Link>
    </div>}
    <textarea className="input" aria-label={`Notes for ${entry.name}`} maxLength={2000} placeholder="Add a scouting note…"
      value={entry.note} onChange={e => watch.update({ ...entry, note: e.target.value })} />
  </Panel>;
}
