import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { InvitePanel } from "../components/Invite";
import { leagueSize, useLeagueCtx } from "../components/Layout";
import { AdminCode } from "../components/Rulings";
import { Dialog, ErrorBox, Notice, PageHead, Panel } from "../components/ui";
import { api, isLocalApp } from "../lib/api";
import { deleteAssistantHistory } from "../lib/assistantHistory";
import { useAuth } from "../lib/auth";
import { fmt0, record, relTime, shortDate, sourceLabel } from "../lib/format";
import { useMembers } from "../lib/queries";
import { useToast } from "../lib/toast";

export default function LeagueHubPage() {
  const { league } = useLeagueCtx();
  const isOwner = league.me?.role === "owner";
  return (
    <>
      <PageHead title="League"
        desc={`${leagueSize(league)} · ${sourceLabel[league.source]} · synced ${relTime(league.sync.last_synced_at)}`} />
      <div className="grid cols-main" style={{ alignItems: "start" }}>
        <div className="stack">
          <Standings />
          <Rules />
        </div>
        <div className="stack">
          {isOwner ? <InvitePanel league={league} /> : <Panel title="Invites"><p className="small muted">Only the league owner can invite people.</p></Panel>}
          <Members />
          <AdminCode />
          {isOwner && <OwnerSettings />}
          <Leave />
        </div>
      </div>
    </>
  );
}

function Standings() {
  const { league, myTeamId } = useLeagueCtx();
  const rows = [...league.teams].sort((a, b) => b.wins + b.ties / 2 - (a.wins + a.ties / 2) || b.points_for - a.points_for);
  const isPoints = league.settings?.scoring.kind !== "categories"; // a category league's sources don't say what theirs count
  // On the desktop app every team but yours would read "unclaimed", even for league mates who joined.
  const members = !isLocalApp();
  return (
    <Panel title="Standings" flush>
      <div className="table-wrap">
        <table className="data">
          <thead><tr><th className="n">#</th><th>Team</th><th className="hide-sm">Owner (ESPN)</th>{members && <th className="hide-sm">Courtside member</th>}<th className="n">W–L</th>{isPoints && <><th className="n">PF</th><th className="n hide-sm">PA</th></>}</tr></thead>
          <tbody>
            {rows.map((t, i) => (
              <tr key={t.id} className={t.id === myTeamId ? "mine" : ""}>
                <td className="n muted">{i + 1}</td>
                <td><Link to={`../team/${t.id}`} relative="path" style={{ color: "var(--text)" }}>{t.name}</Link></td>
                <td className="hide-sm muted">{t.owner_name ?? "–"}</td>
                {members && <td className="hide-sm">{t.claimed_by ?? <span className="faint">unclaimed</span>}</td>}
                <td className="n">{record(t.wins, t.losses, t.ties)}</td>
                {isPoints && <><td className="n">{fmt0(t.points_for)}</td><td className="n hide-sm">{fmt0(t.points_against)}</td></>}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Panel>
  );
}

const STAT_ORDER = ["PTS", "REB", "AST", "STL", "BLK", "TO", "3PM", "FGM", "FGA", "FTM", "FTA", "DD", "TD", "OREB", "DREB", "3PA", "PF"];

function Rules() {
  const { league } = useLeagueCtx();
  const qc = useQueryClient();
  const toast = useToast();
  const s = league.settings;
  const editable = league.me?.role === "owner" && league.source !== "espn";
  const [editing, setEditing] = useState(false);
  const [points, setPoints] = useState<Record<string, number>>(s?.scoring.points ?? {});
  const save = useMutation({
    mutationFn: () => api(`/api/leagues/${league.id}/settings`, { method: "PUT", body: { kind: "points", points } }),
    onSuccess: () => {
      toast("Scoring updated; projections and rankings recalculated.");
      setEditing(false);
      qc.invalidateQueries({ queryKey: ["league", league.id] });
    },
    onError: (e: Error) => toast(e.message, "err"),
  });
  if (!s) return null;
  // Every stat that scores points, the usual ones first.
  const shown = editing ? STAT_ORDER : [...new Set([...STAT_ORDER, ...Object.keys(s.scoring.points)])].filter((k) => s.scoring.points[k]);
  return (
    <Panel title="Scoring and rules"
      actions={editable && s.scoring.kind === "points" && !editing ? <button className="btn" onClick={() => setEditing(true)}>Edit scoring</button> : undefined}>
      {s.unsupported && s.unsupported.length > 0 && (
        <div style={{ marginBottom: 10 }}>
          <Notice level="warn">
            <strong>Courtside's numbers don't fully cover your league's scoring.</strong>
            {s.unsupported.map((line) => <div key={line}>{line}</div>)}
          </Notice>
        </div>
      )}
      <div className="grid cols-2" style={{ alignItems: "start" }}>
        {s.scoring.kind === "points" ? (
          <div className="table-wrap">
            <table className="data" aria-label="Points per stat">
              <thead><tr><th>Stat</th><th className="n">Points</th></tr></thead>
              <tbody>
                {shown.map((k) => (
                  <tr key={k}>
                    <td>{k}</td>
                    <td className="n">
                      {editing ? (
                        <input className="input" style={{ width: 64, textAlign: "right" }} type="number" step="0.5" aria-label={`${k} points`}
                          value={points[k] ?? 0} onChange={(e) => setPoints({ ...points, [k]: Number(e.target.value) })} />
                      ) : (
                        <span className={s.scoring.points[k]! < 0 ? "down" : ""}>{s.scoring.points[k]! > 0 ? "+" : ""}{s.scoring.points[k]}</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <dl className="kv"><dt>Categories</dt><dd>{s.scoring.categories.join(", ")}</dd></dl>
        )}
        <dl className="kv">
          <dt>Scoring</dt><dd>{s.scoring.kind === "points" ? "Head-to-head points" : "Head-to-head categories"}</dd>
          <dt>Lineup slots</dt><dd>{Object.entries(s.roster_slots).map(([k, v]) => (v > 1 ? `${k}×${v}` : k)).join(", ")}</dd>
          <dt>Lineup changes</dt><dd>{s.lineup_lock === "daily" ? "Daily, lock at tip-off" : "Weekly"}</dd>
          <dt>Regular season</dt><dd>{s.regular_season_matchups} weekly matchups</dd>
          <dt>Playoffs</dt><dd>{s.playoff_teams} teams, {s.playoff_round_weeks.join(" + ")} week rounds</dd>
          <dt>Adds per matchup</dt><dd>{s.acquisition_limit_per_matchup ?? "No limit"}</dd>
          <dt>Trade deadline</dt><dd>{s.trade_deadline ? shortDate(s.trade_deadline) : "–"}</dd>
        </dl>
      </div>
      {editing && (
        <div className="toolbar" style={{ marginTop: 10 }}>
          <button className="btn primary" onClick={() => save.mutate()} disabled={save.isPending}>Save scoring</button>
          <button className="btn" onClick={() => { setEditing(false); setPoints(s.scoring.points); }}>Cancel</button>
        </div>
      )}
      {league.source === "espn" && <p className="panel-foot">Mirrored from ESPN on every refresh.</p>}
    </Panel>
  );
}

function Members() {
  const { league, teams, teamName } = useLeagueCtx();
  const { user } = useAuth();
  const qc = useQueryClient();
  const toast = useToast();
  const { data } = useMembers(league.id);
  const isOwner = league.me?.role === "owner";
  const assign = useMutation({
    mutationFn: ({ uid, team }: { uid: string; team: number | null }) =>
      uid === user?.id
        ? api(`/api/leagues/${league.id}/members/me/team`, { body: { team_id: team } })
        : api(`/api/leagues/${league.id}/members/${uid}`, { method: "PATCH", body: { team_id: team } }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["league", league.id] }),
    onError: (e: Error) => toast(e.message, "err"),
  });
  return (
    <Panel title="Members" flush
      note={isLocalApp() ? "Each person runs Courtside on their own computer, so league mates who join with your code don't show up here." : undefined}>
      <div className="table-wrap">
        <table className="data">
          <thead><tr><th>Name</th><th>Role</th><th>Team</th></tr></thead>
          <tbody>
            {data?.map((m) => (
              <tr key={m.user_id}>
                <td>{m.display_name}<div className="tiny muted">joined {relTime(m.joined_at)}</div></td>
                <td className="muted">{m.role === "owner" ? "Owner" : "Member"}</td>
                <td>
                  {isOwner || m.user_id === user?.id ? (
                    <select className="select" value={m.team_id ?? ""} aria-label={`Team for ${m.display_name}`}
                      onChange={(e) => assign.mutate({ uid: m.user_id, team: e.target.value === "" ? null : Number(e.target.value) })}>
                      <option value="">None</option>
                      {teams.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
                    </select>
                  ) : m.team_id ? teamName(m.team_id) : <span className="faint">None</span>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Panel>
  );
}

function OwnerSettings() {
  const { user } = useAuth();
  const { league } = useLeagueCtx();
  const qc = useQueryClient();
  const toast = useToast();
  const nav = useNavigate();
  const [interval, setInterval] = useState(league.sync.interval_hours);
  const [s2, setS2] = useState("");
  const [swid, setSwid] = useState("");
  const [confirm, setConfirm] = useState(false);
  const save = useMutation({
    mutationFn: () => api(`/api/leagues/${league.id}`, {
      method: "PATCH",
      body: {
        sync_interval_hours: interval,
        ...(league.source === "espn" && (s2 || swid) ? { espn: { league_id: league.connector.espn_league_id, espn_s2: s2 || null, swid: swid || null } } : {}),
      },
    }),
    onSuccess: () => {
      toast("Settings saved.");
      setS2("");
      setSwid("");
      qc.invalidateQueries({ queryKey: ["league", league.id, "meta"] });
    },
    onError: (e: Error) => toast(e.message, "err"),
  });
  const del = useMutation({
    mutationFn: () => api(`/api/leagues/${league.id}`, { method: "DELETE" }),
    onSuccess: () => {
      deleteAssistantHistory(user!.id, league.id);
      qc.invalidateQueries({ queryKey: ["leagues"] });
      nav("/leagues", { replace: true });
    },
  });
  return (
    <Panel title="Data and sync">
      <div className="form">
        {league.sync.error && <ErrorBox error={new Error(league.sync.error)} />}
        <div className="field">
          <label htmlFor="iv">Automatic refresh</label>
          <select id="iv" className="select" value={interval} onChange={(e) => setInterval(Number(e.target.value))}>
            {[1, 2, 4, 6, 8, 12, 24].map((h) => <option key={h} value={h}>{h === 1 ? "Every hour" : `Every ${h} hours`}</option>)}
          </select>
        </div>
        {league.source === "espn" && (
          <>
            <p className="small muted">
              ESPN league <span className="mono">{league.connector.espn_league_id}</span>, {league.connector.has_cookies ? "private (cookies stored)" : "public"}
              {league.connector.shared_by ? `, connected with an invite code from ${league.connector.shared_by}` : ""}.
            </p>
            <div className="form-grid">
              <div className="field"><label htmlFor="s2u">Replace espn_s2</label><input id="s2u" className="input mono" value={s2} onChange={(e) => setS2(e.target.value)} autoComplete="off" /></div>
              <div className="field"><label htmlFor="swu">Replace SWID</label><input id="swu" className="input mono" value={swid} onChange={(e) => setSwid(e.target.value)} autoComplete="off" /></div>
            </div>
          </>
        )}
        <div className="row between">
          <button className="btn primary" onClick={() => save.mutate()} disabled={save.isPending}>Save</button>
          <button className="btn danger" onClick={() => setConfirm(true)}>Delete league</button>
        </div>
      </div>
      {confirm && (
        <Dialog title="Delete this league?" onClose={() => setConfirm(false)}>
          <Notice level="warn">Removes the league for every member, including posted trades and history. The ESPN league is not affected.</Notice>
          <div className="row" style={{ justifyContent: "flex-end" }}>
            <button className="btn" onClick={() => setConfirm(false)}>Cancel</button>
            <button className="btn danger" onClick={() => del.mutate()} disabled={del.isPending}>Delete league</button>
          </div>
        </Dialog>
      )}
    </Panel>
  );
}

function Leave() {
  const { league } = useLeagueCtx();
  const { user } = useAuth();
  const qc = useQueryClient();
  const nav = useNavigate();
  const leave = useMutation({
    mutationFn: () => api(`/api/leagues/${league.id}/members/${user!.id}`, { method: "DELETE" }),
    onSuccess: () => {
      deleteAssistantHistory(user!.id, league.id);
      qc.invalidateQueries({ queryKey: ["leagues"] });
      nav("/leagues", { replace: true });
    },
  });
  if (league.me?.role === "owner") return null;
  return <div><button className="btn danger" onClick={() => leave.mutate()}>Leave league</button></div>;
}
