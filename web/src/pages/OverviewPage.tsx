import "@fontsource-variable/geist";
import "@fontsource-variable/jetbrains-mono";
import "../overview-design.css";
import { Link } from "react-router-dom";
import { GamesPanel } from "../components/GamesPanel";
import { useLeagueCtx } from "../components/Layout";
import { Delta, DropName, Empty, ErrorBox, Kpi, Kpis, LoadingBlock, Notice, PageHead, Panel, PlayerName, Term } from "../components/ui";
import { count, fmt0, nearLabel, ordinal, pct, pctRest, powerMix, projRecord, projRecordNote, record, relTime, shortDate, weekDigits } from "../lib/format";
import { useActivity, useClaimTeam, useNews, useRankings, useTeamReport } from "../lib/queries";
import { useToast } from "../lib/toast";
import type { TeamStrength } from "../lib/types";

export function OverviewPage() {
  const { league, myTeamId } = useLeagueCtx();
  const rankings = useRankings(league.id, Boolean(league.settings));
  const teams = rankings.data?.teams ?? [];
  const mine = teams.find((t) => t.team_id === myTeamId) ?? null;
  const s = league.settings;
  const isPoints = s?.scoring.kind !== "categories";
  const opp = mine?.current ? teams.find((t) => t.team_id === mine.current!.opponent_id) : undefined;

  return (
        <div className="overview-design ds-bg-canvas ds-text-ink ds-font-ui">
      <PageHead
        title={mine ? mine.name : league.name}
        desc={mine ? mine.explanation.summary : "League view. Claim your team to get recommendations for it."}
      />
      {myTeamId == null && s && <ClaimTeam />}
      {s?.unsupported && s.unsupported.length > 0 && (
        <Notice level="warn">Courtside's numbers don't fully cover your league's scoring. <Link to="league">See why</Link></Notice>
      )}
      {rankings.error && <ErrorBox error={rankings.error} />}
      {rankings.isLoading && <LoadingBlock rows={10} />}
      {mine && (
        <Kpis label="Your team">
          <Kpi k={<Term t="power">Power rank</Term>} v={`${mine.rank} / ${teams.length}`} s={<>{ordinal(mine.ros_rank)} for the <Term t="power_ros">rest of season</Term></>} />
          {isPoints && <Kpi k={<Term t="pts_wk_team">Points per week</Term>} v={fmt0(mine.ppw)} s={<><Delta value={mine.ppw_vs_avg} digits={0} /> <Term t="vs_avg">vs league average</Term></>} />}
          <Kpi k={<Term t="proj_record">Projected record</Term>} v={projRecord(mine)}
            s={`currently ${record(mine.wins, mine.losses, mine.ties)}${mine.byes ? `, ${count(mine.byes, "bye week")}` : ""}`} />
          <Kpi k={<Term t="playoffs">Playoff odds</Term>} v={pct(mine.playoff_odds)} s={mine.avg_seed ? `average seed ${mine.avg_seed.toFixed(1)}` : "5,000 simulated seasons"} />
          <Kpi k={<Term t="title">Title odds</Term>} v={pct(mine.title_odds)} />
          {mine.current && (
            <Kpi k={<>Week {mine.current.matchup_period} <Term t="win_prob">win probability</Term></>} v={pct(mine.current.win_prob)}
              tone={mine.current.win_prob >= 0.5 ? "up" : "down"}
              s={`${isPoints ? `${fmt0(mine.current.proj_score)} – ${fmt0(mine.current.opp_proj_score)} ` : ""}vs ${opp?.name ?? "opponent"}`} />
          )}
        </Kpis>
      )}
      {rankings.data && (
        <div className="stack">
          {teams.length === 0 && <Empty title="No teams yet">Teams will appear here once the league has teams.</Empty>}
          {teams.length > 0 && (
            <Panel title="Power rankings" flush actions={<Link to="rankings" className="small">Details</Link>}>
              <div className="table-wrap">
                <table className="data">
                  <thead>
                    <tr>
                      <th className="n">#</th><th>Team</th>{isPoints && <th className="n"><Term t="pts_wk_team" /></th>}{isPoints && <th className="n hide-sm"><Term t="vs_avg" /></th>}
                      <th className="n"><Term t="power">{nearLabel(teams[0]?.near_weeks).replace("weeks", "wks")}</Term></th><th className="n"><Term t="power_ros">ROS</Term></th><th className="n hide-sm">Record</th><th className="n hide-sm"><Term t="proj_record" /></th><th className="n"><Term t="playoffs" /></th><th className="n"><Term t="title" /></th>
                    </tr>
                  </thead>
                  <tbody>
                    {teams.map((t) => (
                      <tr key={t.team_id} className={t.team_id === myTeamId ? "mine" : ""}>
                        <td className="n muted">{t.rank}</td>
                        <td><Link to={`team/${t.team_id}`} style={{ color: "var(--text)" }}>{t.name}</Link></td>
                        {isPoints && <td className="n">{fmt0(t.ppw)}</td>}
                        {isPoints && <td className="n hide-sm"><Delta value={t.ppw_vs_avg} digits={0} /></td>}
                        <td className="n strong" title={powerMix(t, "near")}>{pct(t.power_score)}</td>
                        <td className="n muted" title={powerMix(t, "ros")}>{pct(t.ros_score)}</td>
                        <td className="n hide-sm">{record(t.wins, t.losses, t.ties)}</td>
                        <td className="n hide-sm" title={projRecordNote(t)}>{projRecord(t)}</td>
                        <td className="n">{pct(t.playoff_odds)}</td>
                        <td className="n">{pct(t.title_odds)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <p className="panel-foot">Ranked by the share of the league each team beats in a week, projected over this week and the next two and blended with its scores so far. ROS is the same over the rest of the season. Odds from 5,000 simulated seasons of the actual schedule.</p>
            </Panel>
          )}
          <div className="grid cols-main" style={{ alignItems: "start" }}>
            <div className="stack">
              {mine?.current && opp && <ThisWeek me={mine} opp={opp} isPoints={isPoints} />}
              <GamesPanel />
              {myTeamId != null && <QuickMoves teamId={myTeamId} />}
            </div>
            <div className="stack">
              <ActivityPanel />
              <NewsPanel />
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

function ThisWeek({ me, opp, isPoints }: { me: TeamStrength; opp: TeamStrength; isPoints: boolean }) {
  const c = me.current!;
  return (
    <Panel title={`Week ${c.matchup_period} matchup`} flush
      actions={<Link to={`matchups?a=${me.team_id}&b=${c.opponent_id}`} className="small">Simulate</Link>}>
      <div className="table-wrap">
        <table className="data">
          <thead><tr><th>Team</th>{isPoints && <th className="n"><Term t="pts_wk_team">Projected</Term></th>}<th className="n"><Term t="win_prob" /></th><th style={{ width: "40%" }} className="hide-sm" /></tr></thead>
          <tbody>
            <tr className="mine">
              <td>{me.name}</td>{isPoints && <td className="n">{fmt0(c.proj_score)}</td>}<td className="n strong">{pct(c.win_prob)}</td>
              <td className="hide-sm" rowSpan={2}>
                <div className="wpbar" role="img" aria-label={`${me.name} ${pct(c.win_prob)}`}><span style={{ width: `${c.win_prob * 100}%` }} /></div>
              </td>
            </tr>
            <tr>
              <td>{opp.name}</td>{isPoints && <td className="n">{fmt0(c.opp_proj_score)}</td>}<td className="n">{pctRest(c.win_prob)}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </Panel>
  );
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

export function QuickMoves({ teamId }: { teamId: number }) {
  const { league, openPlayer } = useLeagueCtx();
  const { data, isLoading } = useTeamReport(league.id, teamId);
  return (
    <Panel title="Best add/drop moves" flush actions={<Link to={`team/${teamId}?tab=improve`} className="small">All suggestions</Link>}>
      {isLoading && <div style={{ padding: 10 }}><LoadingBlock rows={3} /></div>}
      {data && data.moves.length === 0 && <Empty title="No free agent improves this roster" />}
      {data && data.moves.length > 0 && (
        <div className="table-wrap">
          <table className="data">
            <thead><tr><th>Add</th><th>Drop</th><th className="hide-sm">Why</th><th className="n"><Term t="move_wk">{league.settings?.scoring.kind === "categories" ? "Cats/wk" : "Pts/wk"}</Term></th></tr></thead>
            <tbody>
              {data.moves.slice(0, 4).map((m) => (
                <tr key={`${m.add}:${m.drop ?? ""}`}>
                  <td><PlayerName name={m.add_name} onOpen={() => openPlayer(m.add)} /></td>
                  <td className="wrap"><DropName m={m} onOpen={openPlayer} /></td>
                  <td className="hide-sm muted">{m.reasons.join(", ")}</td>
                  <td className="n"><Delta value={m.delta_per_week} digits={weekDigits(league.settings?.scoring.kind)} /></td>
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
  const { data } = useActivity(league.id);
  return (
    <Panel title="League activity">
      {data && data.length === 0 && <p className="small muted">No activity yet.</p>}
      <ul className="list feed">
        {data?.slice(0, 10).map((a) => (
          <li key={a.id} className="small">
            <time dateTime={a.created_at}>{relTime(a.created_at)}</time>
            <span className={a.kind === "injury" ? "warn" : a.kind === "sync_error" ? "down" : ""}>{a.message}</span>
          </li>
        ))}
      </ul>
    </Panel>
  );
}

function NewsPanel() {
  const { league, openPlayer, teamName } = useLeagueCtx();
  const { data } = useNews(league.id);
  const items = (data ?? []).slice().sort((a, b) =>
    Number(Boolean(b.players?.some((p) => p.fantasy_team_id))) - Number(Boolean(a.players?.some((p) => p.fantasy_team_id))));
  return (
    <Panel title="NBA news" note="Shown for context. Headlines do not change projections.">
      {items.length === 0 && <p className="small muted">No recent headlines.</p>}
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
