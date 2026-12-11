import { useState } from "react";
import { Link } from "react-router-dom";
import { ArrowUpRight, ChevronLeft, ChevronRight } from "lucide-react";
import { GamesPanel } from "../components/GamesPanel";
import { useLeagueCtx } from "../components/Layout";
import { Rotation } from "../components/Rotation";
import { Outlook } from "../components/Outlook";
import { Delta, Empty, ErrorBox, LoadingBlock, Notice, Panel, PlayerName, Term } from "../components/ui";
import { fmt0, fmt1, pct, projRecord, record, relTime, serverTime, shortDate, signed } from "../lib/format";
import { useActivity, useClaimTeam, useNews, useRankings, useTeamReport, useWeekly } from "../lib/queries";
import { useToast } from "../lib/toast";
import type { TeamStrength } from "../lib/types";

export function OverviewPage() {
  const { league, myTeamId } = useLeagueCtx();
  const s = league.settings;
  const rankings = useRankings(league.id, Boolean(s));
  const teams = rankings.data?.teams ?? [];
  const mine = teams.find(t => t.team_id === myTeamId);
  const weekly = useWeekly(league.id, Boolean(s && myTeamId != null));
  const weeks = weekly.data?.teams.find(t => t.team_id === myTeamId)?.weeks;
  const featured = mine?.current ? mine : teams.find(t => t.current);
  return (
    <div className="desk">
      {myTeamId == null && s && <ClaimTeam />}
      {rankings.error && <ErrorBox error={rankings.error} />}
      {(rankings.isLoading || (!s && league.sync.status === "running")) && <LoadingBlock rows={10} />}
      {rankings.data && <>
        <header className="team-line">
          <div>
            <h1>{mine?.name ?? league.name}</h1>
            <span>{league.teams.length} teams &nbsp; / &nbsp; {s?.scoring.kind === "categories" ? "Head-to-head categories" : "Head-to-head points"}</span>
          </div>
          {mine && <dl>
            <div><dt>Record</dt><dd>{record(mine.wins, mine.losses, mine.ties)}</dd></div>
            <div><dt>Power rank</dt><dd>#{mine.rank}<small> / {teams.length}</small></dd></div>
            {s?.scoring.kind !== "categories" && <div><dt>Pts / week</dt>
              <dd>{fmt0(mine.ppw)} <small className={mine.ppw_vs_avg < 0 ? "down" : "up"} title="vs league average">{signed(mine.ppw_vs_avg, 0)}</small></dd></div>}
            <div><dt>Proj. record</dt><dd>{projRecord(mine)}</dd></div>
            <div><dt>Playoffs</dt><dd>{pct(mine.playoff_odds, 1)}</dd></div>
            <div><dt>Title</dt><dd>{pct(mine.title_odds, 1)}</dd></div>
          </dl>}
        </header>
        <div className="desk-body">
          <div className="desk-work">
            {mine && <Rotation teamId={mine.team_id} key={mine.team_id} />}
            {mine && <div className="desk-lower">
              <Outlook weeks={weeks} teamId={mine.team_id} error={weekly.error} />
              <QuickMoves teamId={mine.team_id} />
            </div>}
            <GamesPanel />
            <NewsPanel />
          </div>
          <aside className="desk-league">
            {mine && !mine.current && <Notice>No matchup scheduled for your team. <Link to="team?tab=schedule">View schedule</Link></Notice>}
            {featured && <Matchup key={`${myTeamId}-${featured.current?.matchup_period}`} first={featured} teams={teams} />}
            <Leaderboard teams={teams} />
            <ActivityPanel />
          </aside>
        </div>
      </>}
    </div>
  );
}

function Matchup({ first, teams }: { first: TeamStrength; teams: TeamStrength[] }) {
  const { teamName } = useLeagueCtx();
  const [selected, setSelected] = useState(first.team_id);
  const seen = new Set<number>();
  const pairs = [first, ...teams].filter(t => {
    if (!t.current || seen.has(t.team_id) || seen.has(t.current.opponent_id)) return false;
    seen.add(t.team_id);
    seen.add(t.current.opponent_id);
    return true;
  });
  const index = Math.max(0, pairs.findIndex(t => t.team_id === selected));
  const team = pairs[index];
  const c = team.current!;
  const cycle = (step: number) => setSelected(pairs[(index + step + pairs.length) % pairs.length].team_id);
  const left = Math.round(c.win_prob * 100);
  return <section className="match-desk">
    <header className="desk-heading">
      <h2>Week {c.matchup_period} matchup</h2>
      {pairs.length > 1 && <div className="row">
        <button className="linkbtn" aria-label="Previous matchup" onClick={() => cycle(-1)}><ChevronLeft /></button>
        <span className="muted">{index + 1} / {pairs.length}</span>
        <button className="linkbtn" aria-label="Next matchup" onClick={() => cycle(1)}><ChevronRight /></button>
      </div>}
    </header>
    <div aria-live="polite" key={team.team_id} className="score-lines">
      <div><span>Projected</span><span>Win %</span></div>
      <Link to={`team/${team.team_id}`}><i /><b>{team.name}</b><strong>{fmt1(c.proj_score)}</strong><span>{left}%</span></Link>
      <Link to={`team/${c.opponent_id}`}><i /><b>{teamName(c.opponent_id)}</b><strong>{fmt1(c.opp_proj_score)}</strong><span>{100 - left}%</span></Link>
      <div className="wpbar"><span style={{width: pct(c.win_prob, 2)}} /></div>
      <Link className="match-link" to={`matchups?a=${team.team_id}&b=${c.opponent_id}&mp=${c.matchup_period}`}>
        Simulate matchup <ArrowUpRight size={15} />
      </Link>
    </div>
  </section>;
}

function Leaderboard({ teams }: { teams: TeamStrength[] }) {
  const { myTeamId } = useLeagueCtx();
  return <section className="board">
    <header className="desk-heading"><h2>Power rankings</h2><Link to="rankings">All stats <ArrowUpRight /></Link></header>
    <div className="board-row board-header"><span>#</span><span>Team</span><span>Power</span><span>Playoffs</span></div>
    <div className="board-list">
      {teams.map(t => (
        <Link key={t.team_id} className={`board-row${t.team_id === myTeamId ? " me" : ""}`} to={`team/${t.team_id}`}>
          <span>{t.rank}</span>
          <b title={t.name}>{t.name}</b>
          <span>{pct(t.power_score, 1)}</span>
          <span>{pct(t.playoff_odds)}</span>
        </Link>
      ))}
    </div>
  </section>;
}

function ClaimTeam() {
  const { league, teams, teamName } = useLeagueCtx();
  const toast = useToast();
  const claim = useClaimTeam(league.id);
  const pick = (id: number) =>
    claim.mutate(id, { onSuccess: () => toast(`Saved. Courtside will open ${teamName(id)} as your team from now on.`) });
  return (
    <Notice>
      <div className="row wrap between">
        <span>Which team is yours? Pick it once and Courtside remembers it, with lineup advice, add/drop moves and trade ideas for it.</span>
        <select className="select" defaultValue="" onChange={(e) => e.target.value && pick(Number(e.target.value))} aria-label="Claim a team">
          <option value="" disabled>Choose team…</option>
          {teams.map((t) => <option key={t.id} value={t.id} disabled={Boolean(t.claimed_by)}>{t.name}{t.claimed_by ? ` (${t.claimed_by})` : ""}</option>)}
        </select>
      </div>
      {claim.error && <div className="error-text">{(claim.error as Error).message}</div>}
    </Notice>
  );
}

function QuickMoves({ teamId }: { teamId: number }) {
  const { league, openPlayer } = useLeagueCtx();
  const { data, isLoading, error } = useTeamReport(league.id, teamId);
  return (
    <Panel title="Waiver options" flush actions={<Link to={`team/${teamId}?tab=improve`} className="small">Compare moves ↗</Link>}>
      {isLoading && <div style={{ padding: 10 }}><LoadingBlock rows={3} /></div>}
      {error && <ErrorBox error={error} />}
      {data && data.moves.length === 0 && <Empty title="No free agent improves this roster" />}
      {data && data.moves.length > 0 && (
        <div className="table-wrap">
          <table className="data">
            <thead><tr><th>Add</th><th>Drop</th><th className="n"><Term t="move_wk">Pts/wk</Term></th></tr></thead>
            <tbody>
              {data.moves.slice(0, 4).map((m) => (
                <tr key={m.add + m.drop} title={m.reasons.join(", ")}>
                  <td><PlayerName name={m.add_name} onOpen={() => openPlayer(m.add)} /></td>
                  <td><PlayerName name={m.drop_name} onOpen={() => openPlayer(m.drop)} /></td>
                  <td className="n"><Delta value={m.delta_per_week} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Panel>
  );
}

function ActivityPanel() {
  const { league } = useLeagueCtx();
  const { data, error, isLoading } = useActivity(league.id);
  return (
    <Panel title="League activity">
      {error && <ErrorBox error={error} />}
      {isLoading && <LoadingBlock rows={2} />}
      {data && data.length === 0 && <p className="small muted">No activity yet.</p>}
      <ul className="list feed">
        {data?.slice(0, 10).map((a) => (
          <li key={a.id} className="small">
            <time dateTime={a.created_at}>{relTime(a.created_at)}</time>
            {a.kind === "sync_error" && league.sync.status === "ok" && league.sync.last_synced_at &&
              serverTime(league.sync.last_synced_at) > serverTime(a.created_at)
              ? <span className="muted" title={a.message}>Refresh failed. Data synced successfully afterward.</span>
              : <span className={a.kind === "injury" ? "warn" : a.kind === "sync_error" ? "down" : ""}>{a.message}</span>}
          </li>
        ))}
      </ul>
    </Panel>
  );
}

function NewsPanel() {
  const { league, openPlayer, teamName } = useLeagueCtx();
  const { data, isLoading, error } = useNews(league.id);
  const items = (data ?? []).slice().sort((a, b) =>
    Number(Boolean(b.players?.some((p) => p.fantasy_team_id))) - Number(Boolean(a.players?.some((p) => p.fantasy_team_id))));
  return (
    <Panel title="NBA news" note="Shown for context. Headlines do not change projections.">
      {error && <ErrorBox error={error} />}
      {isLoading && <LoadingBlock rows={2} />}
      {data && items.length === 0 && <p className="small muted">No recent headlines.</p>}
      <ul className="list">
        {items.slice(0, 8).map((n) => (
          <li key={n.id} className="small">
            <div>{n.link ? <a href={n.link} target="_blank" rel="noreferrer" style={{ color: "var(--text)" }}>{n.headline}</a> : n.headline}</div>
            <div className="tiny muted">
              {n.published ? shortDate(n.published) : ""}
              {n.players?.map((p) => (
                <span key={p.id}>
                  {" · "}<button className="linkbtn muted" onClick={() => openPlayer(p.id)}>{p.name}</button>
                  {p.fantasy_team_id ? ` (${teamName(p.fantasy_team_id)})` : " (FA)"}
                </span>
              ))}
            </div>
          </li>
        ))}
      </ul>
    </Panel>
  );
}
