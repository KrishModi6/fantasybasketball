import { useEffect, useMemo, useState, type ReactNode } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Distribution, MarginChart, OddsLine, SERIES_A, SERIES_B } from "../components/charts";
import { useLeagueCtx } from "../components/Layout";
import { Delta, DropName, Empty, ErrorBox, Kpi, Kpis, LoadingBlock, PageHead, Panel, PlayerName, Term } from "../components/ui";
import { askPath } from "../lib/ai";
import { api } from "../lib/api";
import { dayTime, fmt0, fmt1, pct, pctRest, shortDate } from "../lib/format";
import { useAiStatus } from "../lib/queries";
import type { OddsHistory, SimCategory, SimResult, SimTeam, WeekMatchup, WeekOption, WeekResult } from "../lib/types";

interface WeekData {
  weeks: WeekOption[];
  matchup_period: number | null;
  matchups: WeekMatchup[];
  final?: boolean; // a week already played: `results` instead of `matchups`
  results?: WeekResult[];
  scoring: string;
}

const weekName = (w: WeekOption) => (w.is_playoff ? "Playoffs" : `Week ${w.matchup_period}`);
export const weekLabel = (w: WeekOption) =>
  `${weekName(w)} (${shortDate(w.start)}–${shortDate(w.end)})${w.is_current ? ", live" : w.is_final ? ", final" : ""}`;

export default function MatchupsPage() {
  const { league, myTeamId, teams, teamName } = useLeagueCtx();
  const ai = useAiStatus();
  const [params, setParams] = useSearchParams();
  const mpParam = params.get("mp") ? Number(params.get("mp")) : undefined;
  const week = useQuery({
    queryKey: ["league", league.id, "matchups", mpParam ?? "current"],
    queryFn: () => api<WeekData>(`/api/leagues/${league.id}/matchups${mpParam ? `?matchup_period=${mpParam}` : ""}`),
    placeholderData: keepPreviousData,
  });
  const mp = week.data?.matchup_period ?? null;
  const final = Boolean(week.data?.final); // a week already played: its results, nothing to simulate
  const isPoints = week.data?.scoring === "points";
  const projHead = isPoints ? <Term t="pts_wk_team">Proj</Term> : <Term t="cats_won" />;
  const shownWeek = week.data?.weeks.find((w) => w.matchup_period === mp);

  // Selected pairing: URL params, else my matchup this week, else the first one. A finished week only has its
  // real matchups to show, so a pairing from another week falls back to the default there.
  const urlA = params.get("a") ? Number(params.get("a")) : null;
  const urlB = params.get("b") ? Number(params.get("b")) : null;
  const pairings = useMemo(() => (final ? week.data?.results ?? [] : week.data?.matchups ?? []), [week.data, final]);
  const defaultPair = useMemo<[number, number] | null>(() => {
    const mine = pairings.find((m) => m.home_id === myTeamId || m.away_id === myTeamId);
    if (mine) return mine.home_id === myTeamId ? [mine.home_id, mine.away_id] : [mine.away_id, mine.home_id];
    if (pairings[0]) return [pairings[0].home_id, pairings[0].away_id];
    return teams.length > 1 ? [teams[0]!.id, teams[1]!.id] : null;
  }, [pairings, myTeamId, teams]);
  const urlPairPlayed = pairings.some((m) => (m.home_id === urlA && m.away_id === urlB) || (m.home_id === urlB && m.away_id === urlA));
  const useUrl = urlA != null && urlB != null && (!final || urlPairPlayed);
  const a = (useUrl ? urlA : null) ?? defaultPair?.[0] ?? null;
  const b = (useUrl ? urlB : null) ?? defaultPair?.[1] ?? null;

  const [exclude, setExclude] = useState<string[]>([]);
  useEffect(() => setExclude([]), [a, b, mp]);

  const setPair = (na: number, nb: number) => {
    const next = new URLSearchParams(params);
    next.set("a", String(na));
    next.set("b", String(nb));
    setParams(next, { replace: true });
  };
  const setWeek = (m: number) => {
    const next = new URLSearchParams(params);
    next.set("mp", String(m));
    setParams(next, { replace: true });
  };

  const sim = useQuery({
    queryKey: ["league", league.id, "simulate", a, b, mp, [...exclude].sort().join(",")],
    queryFn: () => api<SimResult>(`/api/leagues/${league.id}/matchups/simulate`, {
      body: { team_a: a, team_b: b, matchup_period: mp, exclude },
    }),
    enabled: a != null && b != null && a !== b && mp != null && !final,
    placeholderData: keepPreviousData,
    staleTime: 5 * 60_000,
  });
  const toggle = (pid: string) => setExclude((xs) => (xs.includes(pid) ? xs.filter((x) => x !== pid) : [...xs, pid]));

  const odds = useQuery({
    queryKey: ["league", league.id, "odds", mp, a, b],
    queryFn: () => api<OddsHistory>(`/api/leagues/${league.id}/matchups/odds?matchup_period=${mp}&team_a=${a}&team_b=${b}`),
    enabled: a != null && b != null && a !== b && mp != null,
  });
  // The live simulation is the latest point, when it's this pairing and nobody is sitting out.
  const s = sim.data;
  const nowOdds = s && s.is_current && s.matchup_period === mp && exclude.length === 0
    && s.teams[0].team_id === a && s.teams[1].team_id === b
    ? { a_win: s.teams[0].win_prob, b_win: s.teams[1].win_prob, a_score: s.teams[0].accrued, b_score: s.teams[1].accrued }
    : null;
  const oddsPanel = odds.data && a != null && b != null
    ? <OddsByDay data={odds.data} aName={teamName(a)} bName={teamName(b)} now={final ? null : nowOdds} />
    : null;

  return (
    <>
      <PageHead title="Matchups"
        desc="Each matchup is simulated 10,000 times game by game: who plays, how big a night each player has, and who fills in when a starter sits. Uncheck players to test lineup decisions. Pick a past week to see its final scores." />
      {week.error && <ErrorBox error={week.error} />}
      {week.isLoading && <LoadingBlock rows={6} />}
      {week.data && week.data.weeks.length === 0 && <Panel><Empty title="The fantasy season is over" /></Panel>}
      {week.data && week.data.weeks.length > 0 && (
        <>
          <div className="toolbar">
            <label className="field-inline"><span className="label">Week</span>
              <select className="select" value={mp ?? ""} onChange={(e) => setWeek(Number(e.target.value))}>
                {week.data.weeks.map((w) => <option key={w.matchup_period} value={w.matchup_period}>{weekLabel(w)}</option>)}
              </select>
            </label>
            {!final && <>
            <span className="sep" />
            <label className="field-inline"><span className="label">Team A</span>
              <select className="select" value={a ?? ""} onChange={(e) => setPair(Number(e.target.value), b ?? 0)}>
                {teams.map((t) => <option key={t.id} value={t.id} disabled={t.id === b}>{t.name}{t.id === myTeamId ? " (you)" : ""}</option>)}
              </select>
            </label>
            <label className="field-inline"><span className="label">Team B</span>
              <select className="select" value={b ?? ""} onChange={(e) => setPair(a ?? 0, Number(e.target.value))}>
                {teams.map((t) => <option key={t.id} value={t.id} disabled={t.id === a}>{t.name}{t.id === myTeamId ? " (you)" : ""}</option>)}
              </select>
            </label>
            {exclude.length > 0 && <button className="btn" onClick={() => setExclude([])}>Reset lineups ({exclude.length} sitting)</button>}
            {sim.isFetching && <span className="small muted">Simulating…</span>}
            {ai.data?.enabled && a != null && b != null && mp != null && (
              <Link className="btn" to={askPath(league.id, {
                prompt: `Game plan for ${teamName(a)} vs ${teamName(b)} in matchup week ${mp}: who is favoured and why, `
                  + `which players swing it, and which lineup or streaming moves would most help ${teamName(a)}?`,
              })}>Ask AI</Link>
            )}
            </>}
          </div>

          {final && (
            <div className="stack">
              <WeekResults title={`${shownWeek ? weekName(shownWeek) : `Week ${mp}`} results`}
                rows={week.data.results ?? []} points={week.data.scoring === "points"} myTeamId={myTeamId}
                selected={a != null && b != null ? [a, b] : null}
                onSelect={(r) => (r.away_id === myTeamId ? setPair(r.away_id, r.home_id) : setPair(r.home_id, r.away_id))} />
              {oddsPanel}
            </div>
          )}

          {!final && week.data.matchups.length > 0 && (
            <Panel title={`${week.data.weeks.find((w) => w.matchup_period === mp)?.is_playoff ? "Playoff" : `Week ${mp}`} schedule`} flush
              note="Quick estimates from the season model. Select a row to simulate it.">
              <div className="table-wrap">
                <table className="data">
                  <thead><tr><th>Home</th><th className="n">{projHead}</th><th className="n"><Term t="win_prob" /></th><th className="hide-sm" style={{ width: 140 }} /><th className="n"><Term t="win_prob" /></th><th className="n">{projHead}</th><th>Away</th></tr></thead>
                  <tbody>
                    {week.data.matchups.map((m) => {
                      const active = (m.home_id === a && m.away_id === b) || (m.home_id === b && m.away_id === a);
                      return (
                        <tr key={`${m.home_id}-${m.away_id}`} className={`clickable ${active ? "selected" : ""}`} onClick={() => setPair(m.home_id, m.away_id)}>
                          <td>{m.home_name}</td>
                          <td className="n">{isPoints ? fmt0(m.home_proj) : fmt1(m.home_cats)}</td>
                          <td className="n">{pct(m.home_win_prob)}</td>
                          <td className="hide-sm"><div className="wpbar"><span style={{ width: `${m.home_win_prob * 100}%` }} /></div></td>
                          <td className="n">{pctRest(m.home_win_prob)}</td>
                          <td className="n">{isPoints ? fmt0(m.away_proj) : fmt1(m.away_cats)}</td>
                          <td>{m.away_name}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </Panel>
          )}

          {!final && sim.error && <ErrorBox error={sim.error} />}
          {!final && sim.isLoading && <LoadingBlock rows={10} />}
          {!final && sim.data && <SimView r={sim.data} exclude={exclude} onToggle={toggle} busy={sim.isFetching} extra={oddsPanel} />}
        </>
      )}
    </>
  );
}

/** A finished week: ESPN's final scores, the winner in bold, your matchup marked and summed up. With ``onSelect``,
 * a row can be picked to see how its odds moved (``selected`` is the pair shown). */
export function WeekResults({ title, rows, points, myTeamId, selected, onSelect }: {
  title: string; rows: WeekResult[]; points: boolean; myTeamId: number | null;
  selected?: [number, number] | null; onSelect?: (r: WeekResult) => void;
}) {
  const score = (v: number) => (points ? fmt1(v) : fmt0(v));
  const mine = rows.find((r) => r.home_id === myTeamId || r.away_id === myTeamId);
  let note = points ? "Final scores from ESPN." : "Categories won, from ESPN.";
  if (mine) {
    const home = mine.home_id === myTeamId;
    const [me, them, foe] = home ? [mine.home_score, mine.away_score, mine.away_name] : [mine.away_score, mine.home_score, mine.home_name];
    const verb = mine.winner === "TIE" ? "tied" : (mine.winner === "HOME") === home ? "beat" : "lost to";
    note = `You ${verb} ${foe}, ${score(me)} to ${score(them)}.`;
  }
  if (onSelect && rows.length > 1) note += " Select a row to see how its odds moved.";
  return (
    <Panel title={title} flush note={note}>
      {rows.length === 0 ? <Empty title="No matchups this week" /> : (
        <div className="table-wrap">
          <table className="data">
            <thead><tr><th>Home</th><th className="n">{points ? "Pts" : "Cats"}</th><th className="n">{points ? "Pts" : "Cats"}</th><th>Away</th><th className="n hide-sm">Margin</th></tr></thead>
            <tbody>
              {rows.map((r) => {
                const homeWon = r.winner === "HOME";
                const awayWon = r.winner === "AWAY";
                const margin = Math.abs(r.home_score - r.away_score);
                const picked = selected != null && selected.includes(r.home_id) && selected.includes(r.away_id);
                const cls = [r === mine && "mine", onSelect && "clickable", onSelect && picked && "selected"].filter(Boolean).join(" ");
                return (
                  <tr key={`${r.home_id}-${r.away_id}`} className={cls} onClick={onSelect ? () => onSelect(r) : undefined}>
                    <td className={homeWon ? "strong" : ""}>{r.home_name}{r.home_id === myTeamId ? " (you)" : ""}</td>
                    <td className={`n ${homeWon ? "strong" : "muted"}`}>{score(r.home_score)}</td>
                    <td className={`n ${awayWon ? "strong" : "muted"}`}>{score(r.away_score)}</td>
                    <td className={awayWon ? "strong" : ""}>
                      {r.away_name}{r.away_id === myTeamId ? " (you)" : ""}
                      {r.consolation && <span className="small muted"> · consolation</span>}
                    </td>
                    <td className="n hide-sm">{r.winner === "TIE" ? "Tie" : score(margin)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </Panel>
  );
}

const DAY_MS = 86_400_000;
const NOON_MS = 12 * 3_600_000;
const oddsTime = new Intl.DateTimeFormat("en-US", {
  weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit", timeZoneName: "short",
});

interface OddsRow { key: string; day: string; a: ReactNode; b: ReactNode; change: number | null; score: string; saved: string }

/**
 * How a matchup's win chance moved through its week, from the odds Courtside saved at each refresh: a chart of
 * every reading and a row for each day with the odds going into its games. Ends with the result of a finished
 * week, or with the live simulation (``now``) during one.
 */
export function OddsByDay({ data, aName, bName, now }: {
  data: OddsHistory; aName: string; bName: string;
  now?: { a_win: number; b_win: number; a_score: number | null; b_score: number | null } | null;
}) {
  if (!data.scheduled || data.days.length === 0) return null;
  const score = (v: number) => (data.scoring === "points" ? fmt1(v) : fmt0(v));
  let note = "The odds going into each day's games, as Courtside had them when it refreshed your league.";
  if (data.days.some((d) => !d.odds)) {
    note += " Courtside refreshes only while it's open, so a day it wasn't open before tip-off has none.";
  }
  if (data.points.length === 0) {
    return (
      <Panel title="Win chance by day" note={note}>
        <Empty title="No odds saved for this week">
          <span className="small muted">Courtside saves each matchup's odds whenever it refreshes your league, starting with version 0.6.10. Weeks before that have none.</span>
        </Empty>
      </Panel>
    );
  }

  const rows: OddsRow[] = [];
  let prev: number | null = null;
  for (const d of data.days) {
    const o = d.odds;
    const day = d.date ? shortDate(d.date, true) : `Day ${d.period}`;
    if (!o) {
      // Odds taken once the games had started aren't the odds going into them, so the row stays empty, but
      // it says Courtside did refresh that day (opened after tip-off) instead of "Not refreshed".
      const late = d.after_tip;
      rows.push({ key: String(d.period), day, a: "–", b: "–", change: null, score: "",
        saved: late ? `After tip-off (first: ${dayTime(late.at)})` : "Not refreshed" });
      continue;
    }
    rows.push({ key: String(d.period), day, a: pct(o.a_win), b: pct(o.b_win), change: prev == null ? null : o.a_win - prev,
      score: `${score(o.a_score)} – ${score(o.b_score)}`, saved: dayTime(o.at) });
    prev = o.a_win;
  }
  const r = data.result;
  if (r) {
    const word = (side: "A" | "B") => (r.winner === "TIE" ? "Tied" : r.winner === side ? "Won" : "Lost");
    rows.push({ key: "final", day: "Final", a: <span className="strong">{word("A")}</span>, b: <span className="strong">{word("B")}</span>,
      change: null, score: `${score(r.a_score)} – ${score(r.b_score)}`, saved: "" });
  } else if (now) {
    rows.push({ key: "now", day: "Now", a: <span className="strong">{pct(now.a_win)}</span>, b: <span className="strong">{pct(now.b_win)}</span>,
      change: prev == null ? null : now.a_win - prev,
      score: now.a_score != null && now.b_score != null ? `${score(now.a_score)} – ${score(now.b_score)}` : "", saved: "Latest" });
  }

  const start = data.start ? Date.parse(data.start) : null;
  const end = data.end ? Date.parse(data.end) : null;
  let chart: ReactNode = null;
  if (start != null && end != null && end > start) {
    const n = Math.round((end - start) / DAY_MS);
    const label = (t: number) => new Date(t + NOON_MS).toLocaleDateString("en-US",
      n > 8 ? { day: "numeric", timeZone: "America/New_York" } : { weekday: "short", timeZone: "America/New_York" });
    const days = Array.from({ length: n }, (_, i) => ({ t: start + i * DAY_MS, label: label(start + i * DAY_MS) }));
    const points: { key: string; t: number; v: number; odds: NonNullable<typeof now> }[] = data.points.map((p, i) => ({
      key: `${p.at}-${i}`, t: Date.parse(p.at), v: p.a_win, odds: p,
    }));
    if (now) points.push({ key: "now", t: Math.min(Date.now(), end), v: now.a_win, odds: now });
    chart = (
      <div style={{ padding: "12px 14px 4px" }}>
        <OddsLine key={`${data.matchup_period}:${data.team_a}:${data.team_b}`} points={points} start={start} end={end} days={days}
          label={`${aName}'s chance to win through the week`} renderReading={({ key, t, odds }) => <>
            <strong>{key === "now" ? "Now · live simulation" : oddsTime.format(t)}</strong>
            <div className="odds-chart-tip-row"><span className="legend"><i style={{ background: SERIES_A }} />{aName}</span><strong className="num">{pct(odds.a_win)}</strong></div>
            <div className="odds-chart-tip-row"><span className="legend"><i style={{ background: SERIES_B }} />{bName}</span><strong className="num">{pct(odds.b_win)}</strong></div>
            {odds.a_score != null && odds.b_score != null && <div className="odds-chart-tip-row muted">
              <span>Score</span><span className="num">{score(odds.a_score)} – {score(odds.b_score)}</span>
            </div>}
          </>} />
        <div className="row wrap small muted" style={{ marginTop: 4, gap: 14 }}>
          <span className="legend"><i style={{ background: SERIES_A }} />{aName}'s chance to win</span>
          <span>Dashed line: 50%</span>
          <span>Hover or tap a point for details.</span>
        </div>
      </div>
    );
  }

  return (
    <Panel title="Win chance by day" note={note} flush>
      {chart}
      <div className="table-wrap">
        <table className="data">
          <thead>
            <tr>
              <th>Day</th>
              <th className="n"><span className="legend"><i style={{ background: SERIES_A }} /></span> {aName}</th>
              <th className="n"><span className="legend"><i style={{ background: SERIES_B }} /></span> {bName}</th>
              <th className="n">Change</th>
              <th className="n hide-sm">Score then</th>
              <th className="hide-sm">Saved</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.key}>
                <td>{row.day}</td>
                <td className="n">{row.a}</td>
                <td className="n">{row.b}</td>
                <td className="n">{row.change == null ? <span className="faint">–</span> : <Delta value={row.change * 100} digits={0} suffix="%" />}</td>
                <td className="n hide-sm muted">{row.score}</td>
                <td className="hide-sm small muted">{row.saved}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Panel>
  );
}

export function SimView({ r, exclude, onToggle, busy, extra }: {
  r: SimResult; exclude: string[]; onToggle: (pid: string) => void; busy: boolean; extra?: ReactNode;
}) {
  const [ta, tb] = r.teams;
  const isPoints = r.scoring === "points";
  const accrued = r.is_current && isPoints && (ta.accrued || tb.accrued);
  const close = r.categories?.most_competitive ?? [];
  const deciding = r.categories?.deciding ?? [];
  return (
    <div className="stack" style={{ opacity: busy ? 0.65 : 1 }} aria-busy={busy}>
      <Kpis label="Simulation result">
        <Kpi k={<><span className="legend"><i style={{ background: SERIES_A }} /></span> {ta.name} · <Term t="win_prob">win chance</Term></>} v={pct(ta.win_prob)} tone="accent"
          s={isPoints ? <>{fmt0(ta.mean)} pts, <Term t="range80" /> {fmt0(ta.p10)}–{fmt0(ta.p90)}</> : `${fmt1(r.categories?.a_cats_mean)} categories won on average`} />
        <Kpi k={<><span className="legend"><i style={{ background: SERIES_B }} /></span> {tb.name} · <Term t="win_prob">win chance</Term></>} v={<span style={{ color: SERIES_B }}>{pct(tb.win_prob)}</span>}
          s={isPoints ? <>{fmt0(tb.mean)} pts, <Term t="range80" /> {fmt0(tb.p10)}–{fmt0(tb.p90)}</> : `${fmt1(r.categories?.b_cats_mean)} categories won on average`} />
        {isPoints && <Kpi k={<Term t="margin" />} v={<Delta value={r.margin.mean} digits={0} />} s={<><Term t="range80" /> {fmt0(r.margin.p10)} to {fmt0(r.margin.p90)}</>} />}
        <Kpi k={<Term t="player_games" />} v={`${fmt1(ta.games)} / ${fmt1(tb.games)}`} s={`${r.days_simulated} day${r.days_simulated === 1 ? "" : "s"}, ${shortDate(r.start)}–${shortDate(r.end)}`} />
        {accrued ? <Kpi k="Already scored" v={`${fmt0(ta.accrued)} – ${fmt0(tb.accrued)}`} /> : null}
        <Kpi k={<Term t="tie" />} v={pct(r.tie_prob, 1)} s={`${r.sims.toLocaleString()} simulations`} />
      </Kpis>

      {extra}

      <div className="grid cols-2" style={{ alignItems: "start" }}>
        <Panel title={isPoints ? "Score distribution" : "Production distribution (fantasy-point scale)"}>
          <Distribution bins={r.bins} label={`Simulated ${isPoints ? "scores" : "production"} for both teams`}
            series={[{ hist: ta.hist, color: SERIES_A, mean: ta.mean, name: ta.name }, { hist: tb.hist, color: SERIES_B, mean: tb.mean, name: tb.name }]} />
          <div className="row wrap" style={{ marginTop: 6, gap: 14 }}>
            <span className="legend"><i style={{ background: SERIES_A }} />{ta.name}, median {fmt0(ta.median)}</span>
            <span className="legend"><i style={{ background: SERIES_B }} />{tb.name}, median {fmt0(tb.median)}</span>
          </div>
        </Panel>
        {isPoints ? (
          <Panel title="Winning margin" note={`${ta.name} minus ${tb.name}.`}>
            <MarginChart bins={r.margin.bins} hist={r.margin.hist} label="Distribution of the winning margin" />
          </Panel>
        ) : (
          <Panel title="Categories" flush
            note={deciding.length > 0 && <>Close categories most likely to decide the week: <strong>{deciding.join(", ")}</strong>.{close.length > 0 && <> Closest to even: {close.join(", ")}.</>}</>}>
            <div className="table-wrap">
              <table className="data">
                <thead><tr><th>Category</th><th className="n">{ta.abbrev || "A"}</th><th className="n">Win</th><th className="n">{tb.abbrev || "B"}</th><th className="n">Win</th><th className="n"><Term t="cat_decides" /></th></tr></thead>
                <tbody>{r.categories?.rows.map((c) => <CategoryRow key={c.category} c={c} />)}</tbody>
              </table>
            </div>
          </Panel>
        )}
      </div>

      <div className="grid cols-2" style={{ alignItems: "start" }}>
        {r.key_players && r.key_players.length > 0 && <KeyPlayers r={r} />}
        <div className="stack">
          {r.teams.map((t, i) => t.opportunities && t.opportunities.length > 0 && (
            <Opportunities key={t.team_id} t={t} color={i ? SERIES_B : SERIES_A} sitting={exclude.length > 0} later={!r.is_current} />
          ))}
        </div>
      </div>

      <Panel title="Day by day" flush>
        <DayTable a={ta} b={tb} />
      </Panel>

      <div className="grid cols-2" style={{ alignItems: "start" }}>
        <PlayerSimTable t={ta} exclude={exclude} onToggle={onToggle} color={SERIES_A} />
        <PlayerSimTable t={tb} exclude={exclude} onToggle={onToggle} color={SERIES_B} />
      </div>
      <p className="small muted">
        Swing: how much more often the team wins when the player has a big week (top quarter of his simulated outcomes) than a quiet one (bottom quarter).
        A fixed random seed is used, so sitting a player gives a clean before/after comparison.
        {r.precision && <> With {r.sims.toLocaleString()} simulations the win chances can be off by about {pct(2 * r.precision.standard_error, 1)} either way.
          {!r.precision.converged && " That's rougher than usual."}</>}
      </p>
    </div>
  );
}

/** A category's projected totals with the range they land in 8 times in 10, and each team's chance to win it. */
function CategoryRow({ c }: { c: SimCategory }) {
  if (c.modelled === false) {
    return <tr><td>{c.category}</td><td colSpan={5} className="muted">Not projected, so it counts as a coin flip.</td></tr>;
  }
  const f = (v: number) => (c.category.endsWith("%") ? (v * 100).toFixed(1) : fmt1(v));
  const total = (mean: number, lo?: number, hi?: number) => (
    <td className="n">{f(mean)}{lo != null && hi != null && <div className="tiny faint">{f(lo)}–{f(hi)}</div>}</td>
  );
  return (
    <tr>
      <td>{c.category}</td>
      {total(c.a_mean, c.a_p10, c.a_p90)}
      <td className={`n ${c.a_win > 0.5 ? "strong" : "muted"}`}>{pct(c.a_win)}</td>
      {total(c.b_mean, c.b_p10, c.b_p90)}
      <td className={`n ${c.b_win > 0.5 ? "strong" : "muted"}`}>{pct(c.b_win)}</td>
      <td className="n muted">{pct(c.decides)}</td>
    </tr>
  );
}

/** The players on either side whose week moves the result the most. */
function KeyPlayers({ r }: { r: SimResult }) {
  const { openPlayer } = useLeagueCtx();
  const [ta] = r.teams;
  return (
    <Panel title="Key players" flush>
      <div className="table-wrap">
        <table className="data">
          <thead><tr><th>Player</th><th>Team</th><th className="n"><Term t="sim_pts" /></th><th className="n"><Term t="swing" /></th></tr></thead>
          <tbody>
            {r.key_players?.map((p) => (
              <tr key={p.player_id}>
                <td><PlayerName name={p.name} onOpen={() => openPlayer(p.player_id)} /></td>
                <td><span className="legend"><i style={{ background: p.team_id === ta.team_id ? SERIES_A : SERIES_B }} />{r.teams.find((t) => t.team_id === p.team_id)?.name}</span></td>
                <td className="n">{fmt0(p.mean)}</td>
                <td className="n"><Delta value={p.swing * 100} digits={0} suffix="%" /></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Panel>
  );
}

/** The free agents who'd raise a team's chance to win the week the most. */
function Opportunities({ t, color, sitting, later }: { t: SimTeam; color: string; sitting: boolean; later: boolean }) {
  const { openPlayer } = useLeagueCtx();
  return (
    <Panel title={<span className="legend"><i style={{ background: color }} />Best pickups for {t.name}</span>} flush
      note={sitting ? "With the players you've unchecked below sitting out." : undefined}
      foot={later ? "In a later week an open or streamed spot already counts as a typical pickup. These would do more than that one." : undefined}>
      <div className="table-wrap">
        <table className="data">
          <thead><tr><th>Add</th><th>Drop</th><th className="n">Games</th><th className="n"><Term t="win_gain" /></th></tr></thead>
          <tbody>
            {t.opportunities?.map((m) => (
              <tr key={m.add}>
                <td><PlayerName name={m.add_name} onOpen={() => openPlayer(m.add)} sub={m.on_waivers ? "waivers" : undefined} /></td>
                <td className="wrap"><DropName m={m} onOpen={openPlayer} /></td>
                <td className="n">{fmt1(m.games_this_week)}</td>
                <td className="n">{m.win_prob_gain != null ? <Delta value={m.win_prob_gain * 100} suffix="%" /> : <span className="faint">–</span>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Panel>
  );
}

function DayTable({ a, b }: { a: SimTeam; b: SimTeam }) {
  const periods = Array.from(new Set([...a.by_day, ...b.by_day].map((d) => d.period))).sort((x, y) => x - y);
  const get = (t: SimTeam, p: number) => t.by_day.find((d) => d.period === p);
  const max = Math.max(1, ...a.by_day.map((d) => d.mean), ...b.by_day.map((d) => d.mean));
  return (
    <div className="table-wrap">
      <table className="data">
        <thead><tr><th>Day</th><th className="n">{a.abbrev || "A"} pts</th><th className="n">Games</th><th className="hide-sm" style={{ width: "28%" }} /><th className="n">{b.abbrev || "B"} pts</th><th className="n">Games</th><th className="hide-sm" style={{ width: "28%" }} /></tr></thead>
        <tbody>
          {periods.map((p) => {
            const da = get(a, p);
            const db = get(b, p);
            const date = da?.date ?? db?.date;
            return (
              <tr key={p}>
                <td>{date ? shortDate(date, true) : `Day ${p}`}</td>
                <td className="n">{fmt0(da?.mean ?? 0)}</td>
                <td className="n muted">{fmt1(da?.games ?? 0)}</td>
                <td className="hide-sm"><div className="bar"><span style={{ width: `${((da?.mean ?? 0) / max) * 100}%`, background: SERIES_A }} /></div></td>
                <td className="n">{fmt0(db?.mean ?? 0)}</td>
                <td className="n muted">{fmt1(db?.games ?? 0)}</td>
                <td className="hide-sm"><div className="bar"><span style={{ width: `${((db?.mean ?? 0) / max) * 100}%`, background: SERIES_B }} /></div></td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function PlayerSimTable({ t, exclude, onToggle, color }: { t: SimTeam; exclude: string[]; onToggle: (pid: string) => void; color: string }) {
  const { openPlayer } = useLeagueCtx();
  return (
    <Panel title={<span className="row" style={{ gap: 6 }}><span className="legend"><i style={{ background: color }} /></span>{t.name}</span>} flush>
      <div className="table-wrap">
        <table className="data">
          <thead>
            <tr><th style={{ width: 44 }}>Plays</th><th>Player</th><th className="n"><Term t="sim_games" /></th><th className="n"><Term t="sim_starts" /></th><th className="n"><Term t="sim_pts" /></th><th className="n hide-sm"><Term t="range80" /></th><th className="n"><Term t="swing" /></th></tr>
          </thead>
          <tbody>
            {t.players.map((p) => {
              const sitting = exclude.includes(p.player_id);
              return (
                <tr key={p.player_id} style={{ opacity: sitting ? 0.5 : 1 }}>
                  <td><input type="checkbox" checked={!sitting} onChange={() => onToggle(p.player_id)} aria-label={`${sitting ? "Play" : "Sit"} ${p.name}`} /></td>
                  <td><PlayerName name={p.name} injury={p.injury_status} onOpen={() => openPlayer(p.player_id)}
                    sub={p.pickup ? <>{p.pro_team} · <Term t="typical_pickup">typical pickup</Term></> : p.pro_team} /></td>
                  <td className="n">{fmt1(p.games)}</td>
                  <td className="n muted">{fmt1(p.starts)}</td>
                  <td className="n strong">{fmt0(p.mean)}</td>
                  <td className="n hide-sm muted">{fmt0(p.p10)}–{fmt0(p.p90)}</td>
                  <td className="n">{p.swing ? <Delta value={p.swing * 100} digits={0} suffix="%" /> : <span className="faint">–</span>}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </Panel>
  );
}
