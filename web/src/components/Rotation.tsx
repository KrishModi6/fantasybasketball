import { useState } from "react";
import { Link } from "react-router-dom";
import { ArrowUpRight, RotateCcw } from "lucide-react";
import { bestFive, positions } from "../lib/five";
import { fmt1, lastName, shortDate, signed } from "../lib/format";
import { useLineup, useTeam } from "../lib/queries";
import type { PlayerRow } from "../lib/types";
import { useWatchlist } from "../lib/watchlist";
import { useLeagueCtx } from "./Layout";
import { Hardwood, Jersey } from "./Identity";
import { ErrorBox, Injury, LoadingBlock, Segmented, SortTh, Term, useSort } from "./ui";

type Mode = "projection" | "recent";
type Key = "fp_pg" | "recent_fp_pg" | "xfp_pg" | "games_next7" | "value_pg";

export function Rotation({ teamId }: { teamId: number }) {
  const { league, openPlayer } = useLeagueCtx();
  const { data, isLoading, error } = useTeam(league.id, teamId);
  const lineup = useLineup(league.id, teamId);
  const [out, setOut] = useState<string[]>([]);
  const [focus, setFocus] = useState<string>();
  const [mode, setMode] = useState<Mode>("projection");
  const sort = useSort<Key>();
  const watch = useWatchlist();
  const points = league.settings?.scoring.kind !== "categories";
  const field = points ? "fp_pg" : "value_pg";
  const score = (p: PlayerRow) => mode === "recent" && points ? p.recent_fp_pg ?? NaN : p[field];
  const available = (data?.roster ?? []).filter(p => p.games_out <= 0 && !p.slot?.startsWith("IR") && p.games_next7 > 0);
  const baseline = bestFive(available, score);
  const five = bestFive(available.filter(p => !out.includes(p.id)), score);
  const selected = Object.values(five.slots);
  const day = lineup.data?.days[0];
  const courtName = (player: PlayerRow) => {
    const last = lastName(player.name);
    if (!selected.some(p => p !== player && lastName(p.name) === last)) return last;
    const first = player.name.split(" ")[0];
    return selected.some(p => p !== player && lastName(p.name) === last && p.name[0] === first[0])
      ? first : `${first[0]}. ${last}`;
  };
  const hover = (id?: string) => ({
    onMouseEnter: () => setFocus(id), onMouseLeave: () => setFocus(undefined),
    onFocus: () => setFocus(id), onBlur: () => setFocus(undefined),
  });
  if (error) return <ErrorBox error={error} />;
  if (isLoading || !data) return <LoadingBlock rows={13} />;
  const matchup = data.strength?.current;
  const scenario = new URLSearchParams({ a: String(teamId), b: String(matchup?.opponent_id), mp: String(matchup?.matchup_period) });
  out.forEach(id => scenario.append("sit", id));
  const sorted = sort.sort ? sort.apply(data.roster, (p, key) => p[key])
    : [...data.roster].sort((a, b) => b[field] - a[field]);
  const column = (key: Key, label: string) =>
    <SortTh dir={sort.dir(key)} onSort={() => sort.toggle(key)}>{label}</SortTh>;
  const toggle = (id: string) => setOut(ids => ids.includes(id) ? ids.filter(x => x !== id) : [...ids, id]);

  return <div className="rotation">
    <section className="unit">
      <header className="desk-heading">
        <h2>Best five</h2>
        {points && <Segmented label="Choose player performance" value={mode} onChange={setMode}
          options={[{value: "projection", label: "Projected"}, {value: "recent", label: "Last 10"}]} />}
      </header>
      <div className="floor">
        <Hardwood />
        {positions.map(pos => {
          const player = five.slots[pos];
          return <button className={`marker spot-${pos} ${player && player.id === focus ? "hot" : ""}`}
            key={pos + player?.id} disabled={!player} onClick={() => player && openPlayer(player.id)}
            aria-label={player ? `${pos}, ${player.name}, ${fmt1(score(player))}` : `${pos} unfilled`} {...hover(player?.id)}>
            <Jersey position={pos} />
            <span>{player ? courtName(player) : "Open"}</span>
            <b>{player ? fmt1(score(player)) : "–"}</b>
          </button>;
        })}
      </div>
      <div className="five-total" aria-live="polite">
        <span>{selected.length} / 5 spots · {points ? "Combined FP/G" : "Combined value/game"}</span>
        <strong>{fmt1(five.total)}</strong>
        {out.length > 0 && <b className="muted">{signed(five.total - baseline.total)}</b>}
      </div>
      {!!out.length && matchup && <Link className="scenario-link" to={`matchups?${scenario}`}>
        Test week {matchup.matchup_period} without {out.length === 1 ? data.roster.find(p => p.id === out[0])?.name : `${out.length} players`} ↗
      </Link>}
      <p className="model-note">Excludes IR, projected absences and players without a game in the next 7 days.{mode === "recent" && " Requires recent stats."}</p>
    </section>

    <section className="depth">
      <header className="desk-heading">
        <h2>Roster <span>{data.roster.length}</span></h2>
        {out.length > 0 && <button className="linkbtn" onClick={() => setOut([])}><RotateCcw size={13} /> Reset</button>}
        <Link to="team">Full roster <ArrowUpRight /></Link>
      </header>
      <div className="table-wrap">
        <table className="data">
          <thead><tr>
            <th aria-label="Include in best five" /><th>Player</th><th>Pos</th>
            {column(field, points ? "FP/G" : "Value")}
            {points && column("recent_fp_pg", "L10")}
            {points && column("xfp_pg", "xFP")}
            {column("games_next7", "Next 7")}
          </tr></thead>
          <tbody>{sorted.map(p => {
            const picked = selected.includes(p);
            const eligible = available.includes(p) && Number.isFinite(score(p));
            return <tr key={p.id} {...hover(p.id)}
              className={`${focus === p.id ? "focused" : ""} ${picked ? "in-five" : ""}`}>
              <td><input type="checkbox" aria-label={`Include ${p.name} in best five`} checked={eligible && !out.includes(p.id)}
                disabled={!eligible || (out.length >= 30 && !out.includes(p.id))} onChange={() => toggle(p.id)} /></td>
              <td><button className="linkbtn" onClick={() => openPlayer(p.id)}>
                {p.name}{watch?.saved.some(s => s.id === p.id) && <span className="accent" title="Watchlist"> ★</span>}
              </button><Injury status={p.injury_status} /> <small>{p.pro_team}</small></td>
              <td className="muted">{p.positions.join("/")}</td>
              <td className="n strong">{fmt1(p[field])}</td>
              {points && <td className="n">{fmt1(p.recent_fp_pg)}</td>}
              {points && <td className="n muted">{fmt1(p.xfp_pg)}</td>}
              <td className="n">{fmt1(p.games_next7)}</td>
            </tr>;
          })}</tbody>
        </table>
      </div>
      <div className="model-note">Uncheck players to test replacements on the court.{points && <> <Term t="xfp">xFP</Term> uses NBA tracking.</>}</div>
      <Link to="team?tab=lineup" className="lineup-link">
        <strong>Daily lineup</strong>
        {day && <span>{shortDate(day.date, true)} · {day.starters.length} starters{points && ` · ${fmt1(day.expected)} pts`}</span>}
        <ArrowUpRight size={15} />
      </Link>
    </section>
  </div>;
}
