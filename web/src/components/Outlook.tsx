import { useId, useState } from "react";
import { Link } from "react-router-dom";
import { ArrowUpRight } from "lucide-react";
import { fmt0, pct } from "../lib/format";
import type { WeeklyPoints } from "../lib/types";
import { useLeagueCtx } from "./Layout";
import { Empty, ErrorBox, LoadingBlock, Segmented } from "./ui";

type Week = WeeklyPoints["teams"][number]["weeks"][number];
type Metric = "win_prob" | "proj";

export function Outlook({ weeks, teamId, error }: { weeks?: Week[]; teamId: number; error: unknown }) {
  const { league } = useLeagueCtx();
  const [mode, setMode] = useState<Metric>("win_prob");
  const points = league.settings?.scoring.kind !== "categories";
  const metric = points ? mode : "win_prob";
  const future = weeks?.filter(w => w[metric] != null && w.matchup_period <= (league.settings?.regular_season_matchups ?? Infinity));
  return <section className="forecast">
    <header className="desk-heading">
      <h2>Season outlook</h2>
      {points && <Segmented label="Outlook metric" value={metric} onChange={setMode}
        options={[{ label: "Win odds", value: "win_prob" }, { label: "Points", value: "proj" }]} />}
    </header>
    {error ? <ErrorBox error={error} /> : !future ? <LoadingBlock rows={5} /> : future.length
      ? <WeekChart key={metric} weeks={future} teamId={teamId} metric={metric} />
      : <Empty title="No more regular season projections" />}
  </section>;
}

function WeekChart({ weeks, teamId, metric }: { weeks: Week[]; teamId: number; metric: Metric }) {
  const { teamName } = useLeagueCtx();
  const fill = useId();
  const [focus, setFocus] = useState<number | null>(null);
  const odds = metric === "win_prob";
  const format = odds ? pct : fmt0;
  const values = weeks.map(w => w[metric]!);
  const max = odds ? 1 : Math.max(100, Math.ceil(Math.max(...values) / 400) * 400);
  const width = 600, height = 164;
  const x = (i: number) => weeks.length === 1 ? width / 2 : width * i / (weeks.length - 1);
  const y = (value: number) => height * (1 - value / max);
  const current = focus === null ? null : weeks[focus];
  const labelEvery = Math.ceil(weeks.length / 12);
  const path = values.map((v, i) => `${i ? "L" : "M"}${x(i)},${y(v)}`).join(" ");
  return <>
    <div className="forecast-note" aria-live="polite">
      {current ? <>Week {current.matchup_period} · {current.opponent_id == null ? "Bye" : `vs ${teamName(current.opponent_id)}`}
        <b>{format(current[metric])}{odds ? " to win" : " pts"}</b></> :
        <><i />{teamName(teamId)} <span>·</span> {odds ? "Win probability" : "Projected points"}</>}
    </div>
    <div className="plot" onMouseLeave={() => setFocus(null)}>
      {[0, 1, 2, 3, 4].map(i => <div className="axis" key={i} style={{ top: `${25 * i}%` }}>
        <span>{format(max * (4 - i) / 4)}</span></div>)}
      <svg viewBox={`0 0 ${width} ${height}`} preserveAspectRatio="none" aria-hidden="true">
        <defs><linearGradient id={fill} x2="0" y2="1">
          <stop stopColor="var(--accent)" stopOpacity=".12" /><stop offset="1" stopColor="var(--accent)" stopOpacity=".01" />
        </linearGradient></defs>
        {weeks.length > 1 && <path d={`${path} L${width},${height} L0,${height} Z`} fill={`url(#${fill})`} />}
        <path className="trace" d={path} pathLength={1} fill="none" stroke="var(--accent)" strokeWidth="1.8" vectorEffect="non-scaling-stroke" />
      </svg>
      {weeks.map((w, i) => {
        const label = `Week ${w.matchup_period}, ${format(values[i])} ${odds ? "to win" : "projected points"}`;
        const target = w.opponent_id == null ? "team?tab=schedule" :
          `matchups?mp=${w.matchup_period}&a=${teamId}&b=${w.opponent_id}`;
        return <Link key={w.matchup_period} to={target} aria-label={label}
          onMouseEnter={() => setFocus(i)} onFocus={() => setFocus(i)} onBlur={() => setFocus(null)}
          className={`plot-stop ${weeks.length < 9 ? "force-label" : ""} ${focus === i ? "selected" : ""}`}
          style={{ left: `${x(i) / width * 100}%`, width: `${Math.min(10, 100 / Math.max(1, weeks.length - 1))}%` }}>
          <i style={{ top: `${100 * y(values[i]) / height}%` }} />
          {i % labelEvery === 0 && <span>W{w.matchup_period}</span>}
        </Link>;
      })}
    </div>
    <Link className="outlook-link" to="team?tab=schedule">Full schedule <ArrowUpRight size={14} /></Link>
  </>;
}
